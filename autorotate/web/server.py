"""Local web UI. Binds 127.0.0.1 only; holds the Immich key and runs the jobs.

Any website open in the same browser can send requests to 127.0.0.1, and this server
can change Immich, so every request passes four checks:
  1. bound to 127.0.0.1 only;
  2. Host header must be 127.0.0.1:<port> or localhost:<port> (no DNS rebinding);
  3. a per-start random token, exchanged once for an HttpOnly SameSite=Strict cookie;
  4. /api/* also needs the header X-Autorotate: 1, which a cross-site request can't
     send without a CORS preflight that this server never answers.
"""

from __future__ import annotations

import asyncio
import io
import logging
import re
import secrets
import threading
import time
import webbrowser
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from PIL import Image
from pydantic import BaseModel, Field

from .. import config, db, jobs, model
from ..immich import Immich, ImmichError

log = logging.getLogger("autorotate.web")

STATIC = Path(__file__).parent / "static"
COOKIE = "autorotate_session"
UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
VIEW_SIZES = (400, 800, 1440)  # 1440 is the size of the Immich preview itself


class State:
    def __init__(
        self,
        settings: config.Settings,
        token: str,
        port: int,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.settings = settings
        self.token = token
        self.port = port
        self.transport = transport
        self.job: jobs.Job | None = None
        self.task: asyncio.Task | None = None
        self.last: dict[str, Any] | None = None
        self.immich: Immich | None = None
        self._status_cache: tuple[float, dict[str, Any]] | None = None

    @property
    def allowed_hosts(self) -> set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    @property
    def allowed_origins(self) -> set[str]:
        return {f"http://{h}" for h in self.allowed_hosts}


# --- request models ---------------------------------------------------------


class ScanIn(BaseModel):
    taken_before: str | None = None
    taken_after: str | None = None
    make: str | None = None
    model: str | None = None
    unknown_make: bool = False
    threshold: float = Field(config.DEFAULT_THRESHOLD, ge=0.25, le=1.0)
    rescan: bool = False


class Decision(BaseModel):
    id: str
    accept: bool
    angle: int


class ReviewIn(BaseModel):
    decisions: list[Decision]


class UndecideIn(BaseModel):
    id: str


class CantFixIn(BaseModel):
    id: str
    action: str = Field(pattern="^(retry|reject)$")


class ApplyIn(BaseModel):
    limit: int = Field(config.DEFAULT_APPLY_LIMIT, ge=1, le=100_000)
    album: bool = True


class UndoIn(BaseModel):
    asset: str | None = None
    all: bool = False
    confirm: int | None = None


# --- app --------------------------------------------------------------------


def create_app(state: State) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        n = jobs.recover()
        if n:
            log.info("marked %d interrupted run(s)", n)
        state.immich = Immich(state.settings, transport=state.transport)
        try:
            yield
        finally:
            if state.job and state.task and not state.task.done():
                state.job.request_stop()
                with suppress(TimeoutError, asyncio.CancelledError):
                    await asyncio.wait_for(state.task, timeout=30)
            await state.immich.aclose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.s = state

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.headers.get("host", "") not in state.allowed_hosts:
            return Response("Forbidden host", status_code=403)
        origin = request.headers.get("origin")
        if origin is not None and origin not in state.allowed_origins:
            return Response("Forbidden origin", status_code=403)

        path = request.url.path
        given = request.query_params.get("token")
        if path == "/" and given is not None:
            if not secrets.compare_digest(given, state.token):
                return Response("Wrong token", status_code=403)
            resp = RedirectResponse("/", status_code=303)
            resp.set_cookie(COOKIE, state.token, httponly=True, samesite="strict", path="/")
            return resp

        cookie = request.cookies.get(COOKIE, "")
        if not secrets.compare_digest(cookie, state.token):
            if path == "/":
                return HTMLResponse(
                    "<!doctype html><meta charset=utf-8><title>autorotate</title>"
                    "<p style='font:16px system-ui;margin:3rem'>No session. Open the link "
                    "with <code>?token=</code> that <code>autorotate web</code> "
                    "printed in the terminal.</p>",
                    status_code=401,
                )
            return Response("No session", status_code=401)
        if path.startswith("/api/") and request.headers.get("x-autorotate") != "1":
            return Response("Missing X-Autorotate header", status_code=403)
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    # --- pages --------------------------------------------------------------

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/static/{name}")
    async def static(name: str) -> FileResponse:
        if name not in ("app.js", "i18n.js", "style.css"):
            raise HTTPException(404)
        return FileResponse(STATIC / name, headers={"Cache-Control": "no-store"})

    # --- status and jobs ----------------------------------------------------

    @app.get("/api/status")
    async def status(fresh: bool = False) -> dict[str, Any]:
        cached = state._status_cache
        if cached and not fresh and time.monotonic() - cached[0] < 60:
            remote = cached[1]
        else:
            remote = await _remote_status(state)
            state._status_cache = (time.monotonic(), remote)
        conn = db.connect()
        try:
            counts = db.status_counts(conn)
        finally:
            conn.close()
        return {
            **remote,
            "immich_url": state.settings.immich_url,
            "counts": counts,
            "model_present": model.model_present(),
            "album": config.ALBUM_NAME,
        }

    @app.get("/api/job")
    async def job() -> dict[str, Any]:
        return {"job": _current(state), "last": state.last}

    @app.post("/api/job/stop")
    async def stop() -> dict[str, Any]:
        if state.job and state.task and not state.task.done():
            state.job.request_stop()
            return {"stopping": True}
        if jobs.holder():
            raise HTTPException(409, "The running job was started from the CLI; stop it there.")
        return {"stopping": False}

    @app.post("/api/stats")
    async def stats_start() -> dict[str, Any]:
        return _start(state, "stats", {})

    @app.get("/api/stats")
    async def stats_last() -> dict[str, Any] | None:
        conn = db.connect()
        try:
            run = db.last_result(conn, "stats")
        finally:
            conn.close()
        return run and {"run_id": run["id"], "finished_at": run["finished_at"], **run["result"]}

    @app.post("/api/scan")
    async def scan_start(body: ScanIn) -> dict[str, Any]:
        params = body.model_dump()
        for k in ("taken_before", "taken_after"):
            params[k] = _iso(params[k])
        for k in ("make", "model"):
            params[k] = (params[k] or "").strip() or None
        return _start(state, "scan", params)

    # --- review -------------------------------------------------------------

    @app.get("/api/review")
    async def review(
        filter: str = "all", after: str | None = None, limit: int = config.REVIEW_BATCH
    ) -> dict[str, Any]:
        if after is not None and not UUID.match(after):
            raise HTTPException(422, "Not a valid asset id")
        conn = db.connect()
        try:
            items, total = db.review_batch(conn, filter, max(1, min(limit, 200)), after)
        finally:
            conn.close()
        return {"items": [_card(state, r) for r in items], "total": total}

    @app.post("/api/review")
    async def review_save(body: ReviewIn) -> dict[str, Any]:
        for d in body.decisions:
            if not UUID.match(d.id):
                raise HTTPException(422, f"Not a valid asset id: {d.id}")
            if d.accept and d.angle not in (90, 180, 270):
                raise HTTPException(422, f"Angle {d.angle} for {d.id}: must be 90, 180 or 270")
        conn = db.connect()
        try:
            n, cant_fix = db.save_decisions(conn, [d.model_dump() for d in body.decisions])
        finally:
            conn.close()
        return {"saved": n, "cant_fix": cant_fix}

    @app.post("/api/review/undo")
    async def review_undo(body: UndecideIn) -> dict[str, Any]:
        if not UUID.match(body.id):
            raise HTTPException(422, "Not a valid asset id")
        conn = db.connect()
        try:
            ok = db.undecide(conn, body.id)
            row = db.get_asset(conn, body.id)
        finally:
            conn.close()
        if not ok:
            status = row["status"] if row else "unknown"
            msg = (
                "Already rotated in Immich; undo it on the Applied tab."
                if status == "applied"
                else f"Can't take this back (status: {status})."
            )
            raise HTTPException(409, msg)
        return {"item": _card(state, row)}

    # --- apply / undo -------------------------------------------------------

    @app.get("/api/apply/preview")
    async def apply_preview() -> dict[str, Any]:
        conn = db.connect()
        try:
            rows = db.assets_with_status(conn, "accepted")
        finally:
            conn.close()
        return {"count": len(rows), "items": [_card(state, r) for r in rows]}

    @app.post("/api/apply")
    async def apply_start(body: ApplyIn) -> dict[str, Any]:
        return _start(state, "apply", body.model_dump())

    @app.get("/api/applied")
    async def applied() -> dict[str, Any]:
        conn = db.connect()
        try:
            a = db.assets_with_status(conn, "applied")
            s = db.assets_with_status(conn, "skipped_edited")
        finally:
            conn.close()
        return {"applied": [_card(state, r) for r in a], "skipped": [_card(state, r) for r in s]}

    @app.get("/api/cantfix")
    async def cant_fix() -> dict[str, Any]:
        conn = db.connect()
        try:
            rows = db.assets_with_status(conn, "cant_fix")
        finally:
            conn.close()
        return {"items": [_card(state, r) for r in rows]}

    @app.post("/api/cantfix")
    async def cant_fix_resolve(body: CantFixIn) -> dict[str, Any]:
        if not UUID.match(body.id):
            raise HTTPException(422, "Not a valid asset id")
        conn = db.connect()
        try:
            ok = db.resolve_cant_fix(conn, body.id, body.action)
        finally:
            conn.close()
        if not ok:
            raise HTTPException(409, "That photo is no longer in Can't fix.")
        state._status_cache = None
        return {"ok": True}

    @app.post("/api/undo")
    async def undo_start(body: UndoIn) -> dict[str, Any]:
        if body.asset:
            if not UUID.match(body.asset):
                raise HTTPException(422, "Not a valid asset id")
            return _start(state, "undo", {"asset": body.asset})
        if not body.all:
            raise HTTPException(422, "asset or all")
        conn = db.connect()
        try:
            n = len(db.assets_with_status(conn, "applied"))
        finally:
            conn.close()
        if body.confirm != n:
            raise HTTPException(422, f"Type the number ({n}) to confirm.")
        return _start(state, "undo", {"all": True})

    @app.get("/api/runs")
    async def runs() -> list[dict[str, Any]]:
        conn = db.connect()
        try:
            return db.recent_runs(conn, 20)
        finally:
            conn.close()

    # --- images -------------------------------------------------------------

    @app.get("/img/{asset_id}")
    async def img(asset_id: str, angle: int = 0, size: int = 400) -> Response:
        if not UUID.match(asset_id) or angle not in (0, 90, 180, 270) or size not in VIEW_SIZES:
            raise HTTPException(404)
        suffix = "" if size == 400 else f"_{size}"
        view = config.DATA_DIR / "cache" / "view" / f"{asset_id}_{angle}{suffix}.jpg"
        if not view.exists():
            src = config.DATA_DIR / "cache" / f"{asset_id}.jpg"
            if not src.exists():
                conn = db.connect()
                try:
                    known = db.get_asset(conn, asset_id) is not None
                finally:
                    conn.close()
                if not known:  # never proxy arbitrary Immich assets
                    raise HTTPException(404)
                assert state.immich is not None
                try:
                    src.write_bytes(await state.immich.preview(asset_id))
                except (ImmichError, httpx.HTTPError) as e:
                    raise HTTPException(502, str(e)) from None
            await asyncio.to_thread(_render_view, src, view, angle, size)
        return FileResponse(
            view, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"}
        )

    return app


def _render_view(src: Path, dst: Path, angle: int, size: int) -> None:
    img = model.load_image(src.read_bytes())
    img = model.rotate_cw(img, angle)
    img.thumbnail((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    tmp = dst.with_suffix(".tmp")
    tmp.write_bytes(buf.getvalue())
    tmp.replace(dst)


def _iso(d: str | None) -> str | None:
    if not d:
        return None
    return d if "T" in d else f"{d}T00:00:00.000Z"


def _card(state: State, r: dict[str, Any]) -> dict[str, Any]:
    conf = max((r.get(k) or 0.0) for k in ("p90", "p180", "p270"))
    return {
        "id": r["id"],
        "taken_at": r.get("taken_at"),
        "make": r.get("make"),
        "model": r.get("model"),
        "pred_angle": r.get("pred_angle"),
        "final_angle": r.get("final_angle"),
        "angle": r.get("final_angle") or r.get("pred_angle") or 0,
        "confidence": round(conf, 3),
        "status": r.get("status"),
        "error": r.get("error"),
        "blocker": r.get("blocker"),
        "applied_at": r.get("applied_at"),
        "url": state.settings.photo_url(r["id"]),
    }


def _start(state: State, kind: str, params: dict[str, Any]) -> dict[str, Any]:
    if state.task and not state.task.done():
        kind_ = state.job.kind if state.job else "?"
        raise HTTPException(409, f"A job is already running: {kind_}")
    job = jobs.Job(kind, params, source="web")
    try:
        job.claim()
    except jobs.JobBusy as e:
        held = f"{e.holder.get('kind')} ({e.holder.get('source', '?')})"
        raise HTTPException(409, f"A job is already running: {held}") from None
    state.job = job
    state._status_cache = None

    async def run() -> None:
        await jobs.execute(job, state.settings, transport=state.transport)
        state.last = job.progress() | {"result": job.result}

    state.task = asyncio.create_task(run())
    return {"run_id": job.run_id}


def _current(state: State) -> dict[str, Any] | None:
    if state.job and state.task and not state.task.done():
        return state.job.progress()
    h = jobs.holder()
    if not h:
        return None
    # A job started from the CLI: progress comes from its run row.
    run = None
    if h.get("run_id"):
        conn = db.connect()
        try:
            run = db.get_run(conn, int(h["run_id"]))
        finally:
            conn.close()
    return {
        "kind": h.get("kind"),
        "run_id": h.get("run_id"),
        "source": h.get("source", "cli"),
        "phase": "running (CLI)",
        "detail": "",
        "processed": (run or {}).get("processed") or 0,
        "total": (run or {}).get("total"),
        "eta_seconds": None,
        "candidates": None,
        "error_count": 0,
        "errors": [],
        "stopping": False,
        "stoppable": False,
        "status": "running",
        "params": (run or {}).get("params"),
    }


async def _remote_status(state: State) -> dict[str, Any]:
    assert state.immich is not None
    out: dict[str, Any] = {
        "version": None,
        "version_ok": False,
        "version_error": None,
        "key_ok": False,
        "key_error": None,
    }
    try:
        v = await state.immich.version()
        out["version"] = f"{v.get('major')}.{v.get('minor')}.{v.get('patch')}"
        out["version_ok"] = v.get("major") == config.REQUIRED_MAJOR
    except (ImmichError, httpx.HTTPError) as e:
        out["version_error"] = str(e)
    try:
        await state.immich.check_key()
        out["key_ok"] = True
    except ImmichError as e:
        hint = ""
        if e.status == 401:
            hint = " The API key is invalid or revoked."
        elif e.status == 403:
            hint = " Probably missing the asset.read permission."
        out["key_error"] = f"{e.message}{hint}"
    except httpx.HTTPError as e:
        out["key_error"] = str(e)
    return out


def serve(port: int = config.DEFAULT_PORT, open_browser: bool = True) -> None:
    import uvicorn

    host = config.HOST
    if host != "127.0.0.1":  # pragma: no cover - guard against a future edit
        raise SystemExit("autorotate web only binds to 127.0.0.1")
    settings = config.load_settings()
    token = secrets.token_urlsafe(32)
    state = State(settings, token, port)
    app = create_app(state)
    url = f"http://127.0.0.1:{port}/?token={token}"
    print(f"autorotate running at {url}\nCtrl-C stops the server and any running job.", flush=True)
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(
        app, host=host, port=port, log_level="warning", server_header=False, proxy_headers=False
    )
