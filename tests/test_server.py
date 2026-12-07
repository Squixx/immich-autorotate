import time

import pytest
from fastapi.testclient import TestClient

from autorotate.web.server import COOKIE, State, create_app

TOKEN = "s3cret-token"
BASE = "http://127.0.0.1:8765"
H = {"X-Autorotate": "1"}


@pytest.fixture
def client(settings, fake, stub_classifier):
    state = State(settings, TOKEN, 8765, transport=fake.transport)
    with TestClient(create_app(state), base_url=BASE, follow_redirects=False) as c:
        yield c


def login(c):
    r = c.get(f"/?token={TOKEN}")
    assert r.status_code == 303
    assert r.headers["location"] == "/"
    sc = r.headers["set-cookie"].lower()
    assert "httponly" in sc and "samesite=strict" in sc
    return c


def wait_idle(c):
    for _ in range(200):
        if c.get("/api/job", headers=H).json()["job"] is None:
            return c.get("/api/job", headers=H).json()["last"]
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_wrong_host_is_rejected(client):
    login(client)
    r = client.get("/api/status", headers={**H, "Host": "evil.example:8765"})
    assert r.status_code == 403
    r = client.get("/api/status", headers={**H, "Host": "127.0.0.1:9999"})
    assert r.status_code == 403


def test_no_token_no_access(client):
    assert client.get("/").status_code == 401
    assert client.get("/api/status", headers=H).status_code == 401
    assert client.get("/static/app.js").status_code == 401
    assert client.get("/?token=wrong").status_code == 403


def test_static_files_served(client):
    login(client)
    for name in ("app.js", "i18n.js", "style.css"):
        assert client.get(f"/static/{name}").status_code == 200
    assert client.get("/static/index.html").status_code == 404
    assert client.get("/static/..%2Fserver.py").status_code == 404


def test_api_needs_header(client):
    login(client)
    assert client.get("/api/status").status_code == 403
    assert client.get("/api/status", headers=H).status_code == 200


def test_foreign_origin_rejected(client):
    login(client)
    r = client.post("/api/stats", headers={**H, "Origin": "https://evil.example"})
    assert r.status_code == 403


def test_no_cors_headers(client):
    login(client)
    r = client.options(
        "/api/apply",
        headers={
            "Origin": BASE,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-autorotate",
        },
    )
    assert "access-control-allow-origin" not in r.headers


def test_api_key_never_leaves_server(client, settings):
    login(client)
    for path in ("/api/status", "/api/job", "/api/runs", "/api/applied", "/api/review"):
        assert settings.api_key not in client.get(path, headers=H).text


def test_full_flow(client, fake):
    login(client)
    side = fake.add(90)
    fake.add(0)
    st = client.get("/api/status", headers=H).json()
    assert st["version"] == "3.4.2" and st["version_ok"] and st["key_ok"]

    assert client.post("/api/scan", json={"threshold": 0.6}, headers=H).status_code == 200
    last = wait_idle(client)
    assert last["status"] == "done", last

    page = client.get("/api/review", headers=H).json()
    assert page["total"] == 1 and page["items"][0]["id"] == side

    r = client.get(f"/img/{side}?angle=90")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    big = client.get(f"/img/{side}?angle=90&size=1440")
    assert big.status_code == 200 and big.headers["content-type"] == "image/jpeg"
    assert client.get(f"/img/{side}?angle=90&size=5000").status_code == 404
    assert client.get("/img/../../etc/passwd").status_code == 404
    assert client.get("/img/00000000-0000-4000-8000-000000000000").status_code == 404

    bad = client.post(
        "/api/review", headers=H, json={"decisions": [{"id": side, "accept": True, "angle": 45}]}
    )
    assert bad.status_code == 422
    ok = client.post(
        "/api/review", headers=H, json={"decisions": [{"id": side, "accept": True, "angle": 90}]}
    )
    assert ok.json() == {"saved": 1, "cant_fix": 0}

    assert client.get("/api/apply/preview", headers=H).json()["count"] == 1
    assert (
        client.post("/api/apply", json={"limit": 20, "album": False}, headers=H).status_code == 200
    )
    last = wait_idle(client)
    assert last["result"]["applied"] == [side]
    assert fake.assets[side]["_edits"][0]["parameters"]["angle"] == 90

    applied = client.get("/api/applied", headers=H).json()["applied"]
    assert applied[0]["url"] == f"https://immich.test/photos/{side}"

    wrong = client.post("/api/undo", json={"all": True, "confirm": 5}, headers=H)
    assert wrong.status_code == 422
    assert client.post("/api/undo", json={"all": True, "confirm": 1}, headers=H).status_code == 200
    wait_idle(client)
    assert fake.assets[side]["_edits"] == []


def test_second_job_gets_409(client, fake):
    from autorotate import jobs

    login(client)
    held = jobs.Job("stats", {}, source="cli")
    held.claim()
    try:
        r = client.post("/api/stats", headers=H)
        assert r.status_code == 409
        assert "stats" in r.json()["detail"]
        cur = client.get("/api/job", headers=H).json()["job"]
        assert cur["kind"] == "stats" and cur["stoppable"] is False
    finally:
        held.lock.release()


def test_cookie_value_is_token(client):
    login(client)
    assert client.cookies.get(COOKIE) == TOKEN


def test_cant_fix_tab(client, fake):
    login(client)
    live = fake.add(90, live=True)
    other = fake.add(180, live=True)
    client.post("/api/scan", json={"threshold": 0.6}, headers=H)
    wait_idle(client)
    items = client.get("/api/review", headers=H).json()["items"]
    assert {i["blocker"] for i in items} == {"live"}
    r = client.post(
        "/api/review",
        headers=H,
        json={"decisions": [{"id": i, "accept": True, "angle": 90} for i in (live, other)]},
    )
    assert r.json() == {"saved": 2, "cant_fix": 2}

    cf = client.get("/api/cantfix", headers=H).json()["items"]
    assert sorted(i["id"] for i in cf) == sorted([live, other])
    assert client.get("/api/status", headers=H).json()["counts"]["cant_fix"] == 2

    bad = client.post("/api/cantfix", json={"id": live, "action": "delete"}, headers=H)
    assert bad.status_code == 422
    assert client.post("/api/cantfix", json={"id": live, "action": "reject"}, headers=H).json()
    # unlinked in Immich, then sent back to the Apply queue
    fake.assets[other]["livePhotoVideoId"] = None
    assert client.post("/api/cantfix", json={"id": other, "action": "retry"}, headers=H).json()
    again = client.post("/api/cantfix", json={"id": other, "action": "retry"}, headers=H)
    assert again.status_code == 409
    assert client.get("/api/cantfix", headers=H).json()["items"] == []

    client.post("/api/apply", json={"limit": 20, "album": False}, headers=H)
    assert wait_idle(client)["result"]["applied"] == [other]
    assert fake.assets[live]["_edits"] == []


def test_review_streams_and_undoes(client, fake):
    login(client)
    ids = [fake.add(90) for _ in range(7)]
    client.post("/api/scan", json={"threshold": 0.6}, headers=H)
    wait_idle(client)

    first = client.get("/api/review?limit=3", headers=H).json()
    assert first["total"] == 7 and len(first["items"]) == 3
    got = [i["id"] for i in first["items"]]
    # decide the first two while "scrolling": the next batch must not skip or repeat
    for d in got[:2]:
        r = client.post(
            "/api/review",
            headers=H,
            json={"decisions": [{"id": d, "accept": d == got[0], "angle": 90}]},
        )
        assert r.json()["saved"] == 1
    nxt = client.get(f"/api/review?limit=10&after={got[-1]}", headers=H).json()
    assert nxt["total"] == 5
    got += [i["id"] for i in nxt["items"]]
    assert sorted(got) == sorted(ids) and len(set(got)) == 7

    assert client.get("/api/review?after=nope", headers=H).status_code == 422

    # undo puts it back as a candidate, with its card
    u = client.post("/api/review/undo", json={"id": got[1]}, headers=H)
    assert u.status_code == 200 and u.json()["item"]["status"] == "candidate"
    assert client.get("/api/review", headers=H).json()["total"] == 6
    assert client.post("/api/review/undo", json={"id": got[1]}, headers=H).status_code == 409

    # once applied, review undo refuses and points at the Applied tab
    client.post("/api/apply", json={"limit": 20, "album": False}, headers=H)
    assert wait_idle(client)["result"]["applied"] == [got[0]]
    r = client.post("/api/review/undo", json={"id": got[0]}, headers=H)
    assert r.status_code == 409 and "Applied" in r.json()["detail"]
