import pytest

from autorotate import db, jobs


async def run(kind, params, settings, fake, stub=None):
    job = jobs.Job(kind, params, source="test")
    job.claim()
    await jobs.execute(
        job, settings, transport=fake.transport, classifier=(lambda: stub) if stub else None
    )
    return job


def statuses():
    conn = db.connect()
    try:
        return {r["id"]: dict(r) for r in conn.execute("SELECT * FROM asset")}
    finally:
        conn.close()


async def test_scan_finds_candidates_and_skips_edited(settings, fake, stub_classifier):
    up = fake.add(0)
    side = fake.add(90)
    flip = fake.add(180)
    other = fake.add(270)
    edited = fake.add(90, edited=True)

    job = await run("scan", {"threshold": 0.6}, settings, fake, stub_classifier)
    assert job.status == "done", job.result
    rows = statuses()
    assert rows[up]["status"] == "upright"
    assert rows[side]["status"] == "candidate" and rows[side]["pred_angle"] == 90
    assert rows[flip]["pred_angle"] == 180
    assert rows[other]["pred_angle"] == 270
    assert all(rows[a]["verified"] == 1 for a in (side, flip, other))
    assert rows[edited]["status"] == "skipped_edited"
    assert job.result["candidates"] == 3
    # Nothing written to Immich by a scan
    assert not [c for c in fake.calls if c[0] in ("PUT", "DELETE")]


async def test_scan_is_resumable_and_rescan_keeps_decisions(settings, fake, stub_classifier):
    a = fake.add(90)
    b = fake.add(90)
    await run("scan", {}, settings, fake, stub_classifier)
    conn = db.connect()
    db.save_decisions(conn, [{"id": a, "accept": True, "angle": 90}])
    conn.close()

    fake.add(0)
    job = await run("scan", {}, settings, fake, stub_classifier)
    assert job.result["scanned"] == 1  # only the new one

    job = await run("scan", {"rescan": True}, settings, fake, stub_classifier)
    assert job.result["scanned"] == 2  # b and the new one, not the accepted a
    assert statuses()[a]["status"] == "accepted"
    assert statuses()[b]["status"] == "candidate"


async def test_scan_filters_by_make(settings, fake, stub_classifier):
    fake.add(90, make="samsung")
    fake.add(90, make="HTC")
    job = await run("scan", {"make": "HTC"}, settings, fake, stub_classifier)
    assert job.result["found"] == 1


async def test_apply_and_undo_roundtrip(settings, fake, stub_classifier):
    a = fake.add(90)
    b = fake.add(180)
    c = fake.add(270)
    await run("scan", {}, settings, fake, stub_classifier)
    conn = db.connect()
    db.save_decisions(
        conn,
        [
            {"id": a, "accept": True, "angle": 90},
            {"id": b, "accept": True, "angle": 180},
            {"id": c, "accept": False, "angle": 270},
        ],
    )
    conn.close()

    job = await run("apply", {"limit": 1, "album": True}, settings, fake)
    assert job.status == "done", job.result
    first = job.result["applied"]
    assert len(first) == 1

    job = await run("apply", {"limit": 20, "album": True}, settings, fake)
    assert sorted(first + job.result["applied"]) == sorted([a, b])
    assert fake.assets[a]["_edits"][0]["parameters"] == {"angle": 90}
    assert fake.assets[b]["_edits"][0]["parameters"] == {"angle": 180}
    assert fake.assets[c]["_edits"] == []  # rejected, untouched
    album = next(iter(fake.albums.values()))
    assert sorted(album) == sorted([a, b])

    job = await run("undo", {"all": True}, settings, fake)
    assert sorted(job.result["undone"]) == sorted([a, b])
    assert fake.assets[a]["_edits"] == [] and fake.assets[b]["_edits"] == []
    rows = statuses()
    assert rows[a]["status"] == rows[b]["status"] == "undone"


async def test_apply_skips_asset_edited_after_scan(settings, fake, stub_classifier):
    a = fake.add(90)
    await run("scan", {}, settings, fake, stub_classifier)
    conn = db.connect()
    db.save_decisions(conn, [{"id": a, "accept": True, "angle": 90}])
    conn.close()
    fake.assets[a]["_edits"] = [{"id": "x", "action": "crop", "parameters": {}}]

    job = await run("apply", {"limit": 20, "album": False}, settings, fake)
    assert job.result["skipped_edited"] == [a]
    assert fake.assets[a]["_edits"][0]["action"] == "crop"
    assert statuses()[a]["status"] == "skipped_edited"


async def test_undo_leaves_changed_edits_alone(settings, fake, stub_classifier):
    a = fake.add(90)
    await run("scan", {}, settings, fake, stub_classifier)
    conn = db.connect()
    db.save_decisions(conn, [{"id": a, "accept": True, "angle": 90}])
    conn.close()
    await run("apply", {"limit": 20, "album": False}, settings, fake)
    # user adds a crop in the Immich editor afterwards
    fake.assets[a]["_edits"].append({"id": "y", "action": "crop", "parameters": {}})

    job = await run("undo", {"asset": a}, settings, fake)
    assert job.result["kept"] == [a]
    assert len(fake.assets[a]["_edits"]) == 2
    assert statuses()[a]["status"] == "applied"


async def test_album_recreated_when_deleted(settings, fake, stub_classifier):
    a, b = fake.add(90), fake.add(90)
    await run("scan", {}, settings, fake, stub_classifier)
    conn = db.connect()
    db.save_decisions(conn, [{"id": x, "accept": True, "angle": 90} for x in (a, b)])
    conn.close()
    job = await run("apply", {"limit": 1, "album": True}, settings, fake)
    first = job.result["applied"][0]
    fake.albums.clear()  # deleted in Immich
    job = await run("apply", {"limit": 1, "album": True}, settings, fake)
    assert job.result["album_error"] is None
    assert list(fake.albums.values()) == [[({a, b} - {first}).pop()]]


async def test_wrong_major_refuses(settings, fake, stub_classifier):
    fake.version = {"major": 4, "minor": 0, "patch": 0}
    fake.add(90)
    job = await run("scan", {}, settings, fake, stub_classifier)
    assert job.status == "failed"
    assert "v4.0.0" in job.result["error"]
    assert statuses() == {}


async def test_lock_blocks_second_job(settings, fake):
    first = jobs.Job("stats", {}, source="test")
    first.claim()
    second = jobs.Job("scan", {}, source="test")
    with pytest.raises(jobs.JobBusy) as e:
        second.claim()
    assert e.value.holder["kind"] == "stats"
    assert jobs.holder()["run_id"] == first.run_id
    first.lock.release()
    assert jobs.holder() is None


async def test_recover_marks_interrupted(settings, fake):
    conn = db.connect()
    rid = db.start_run(conn, "scan", {})
    conn.close()
    assert jobs.recover() == 1
    conn = db.connect()
    assert db.get_run(conn, rid)["status"] == "interrupted"
    conn.close()


async def test_stop_flag_stops_scan(settings, fake, stub_classifier, monkeypatch):
    monkeypatch.setattr(jobs, "CHUNK", 2)
    for _ in range(6):
        fake.add(90)
    job = jobs.Job("scan", {}, source="test")
    job.claim()
    orig = jobs._classify_chunk

    def stop_after_first(*a, **kw):
        rows = orig(*a, **kw)
        job.request_stop()
        return rows

    monkeypatch.setattr(jobs, "_classify_chunk", stop_after_first)
    await jobs.execute(job, settings, transport=fake.transport, classifier=lambda: stub_classifier)
    assert job.status == "stopped"
    assert job.processed == 2
    # and it resumes from there
    monkeypatch.setattr(jobs, "_classify_chunk", orig)
    job2 = await run("scan", {}, settings, fake, stub_classifier)
    assert job2.result["scanned"] == 4


async def test_stats(settings, fake, stub_classifier):
    fake.add(0, year=2013, make="HTC")
    fake.add(90, year=2014)
    fake.add(0, year=2014)
    await run("scan", {"make": "HTC"}, settings, fake, stub_classifier)
    job = await run("stats", {}, settings, fake)
    years = {y["year"]: (y["count"], y["scanned"]) for y in job.result["years"]}
    assert years == {"2013": (1, 1), "2014": (2, 0)}
    cams = {(c["make"]): c["count"] for c in job.result["cameras"]}
    assert cams == {"samsung": 2, "HTC": 1}


async def test_search_follows_next_page(settings, fake):
    from autorotate.immich import Immich

    ids = {fake.add(0) for _ in range(5)}
    async with Immich(settings, transport=fake.transport) as imm:
        body = {**Immich.search_body(), "size": 2}
        pages = [p async for p in imm.search(body)]
    assert [len(p) for p in pages] == [2, 2, 1]
    assert {a["id"] for p in pages for a in p} == ids
