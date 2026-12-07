"""The four jobs (stats, scan, apply, undo), their lock and their progress.

The web server and the CLI are both thin layers over `Job` + `execute`. At most one job
runs at a time, enforced by an flock on data/run.lock, which also works between the
web server and a CLI process.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import logging
import os
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

import httpx

from . import config, db, model
from .immich import Immich, ImmichError, asset_meta, blocker_from_error

log = logging.getLogger("autorotate")

KINDS = ("stats", "scan", "apply", "undo")
FETCH_CONCURRENCY = 8
CHUNK = 64


class JobError(RuntimeError):
    """A job refused to run or failed in a way worth showing as-is."""


class JobBusy(RuntimeError):
    def __init__(self, holder: dict[str, Any] | None):
        kind = (holder or {}).get("kind", "?")
        super().__init__(f"A job is already running: {kind}")
        self.holder = holder or {}


# --- lock -------------------------------------------------------------------


class RunLock:
    def __init__(self) -> None:
        self.path = config.DATA_DIR / "run.lock"
        self.fd: int | None = None

    def acquire(self, info: dict[str, Any]) -> None:
        config.ensure_dirs()
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            raise JobBusy(holder()) from None
        self.fd = fd
        self.write(info)

    def write(self, info: dict[str, Any]) -> None:
        assert self.fd is not None
        data = json.dumps({**info, "pid": os.getpid()}).encode()
        os.ftruncate(self.fd, 0)
        os.pwrite(self.fd, data, 0)

    def release(self) -> None:
        if self.fd is not None:
            os.ftruncate(self.fd, 0)
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None


def holder() -> dict[str, Any] | None:
    """Who holds the lock, or None when nobody does."""
    path = config.DATA_DIR / "run.lock"
    if not path.exists():
        return None
    fd = os.open(path, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            raw = os.pread(fd, 4096, 0)
            try:
                return json.loads(raw) if raw else {"kind": "?"}
            except ValueError:
                return {"kind": "?"}
        fcntl.flock(fd, fcntl.LOCK_UN)
        return None
    finally:
        os.close(fd)


def recover() -> int:
    """At start-up: runs still marked running belong to a process that died."""
    if holder() is not None:
        return 0
    conn = db.connect()
    try:
        return db.mark_interrupted(conn)
    finally:
        conn.close()


# --- job --------------------------------------------------------------------


class Job:
    def __init__(self, kind: str, params: dict[str, Any], source: str):
        if kind not in KINDS:
            raise ValueError(kind)
        self.kind = kind
        self.params = params
        self.source = source
        self.run_id: int | None = None
        self.phase = "starting"
        self.detail = ""
        self.processed = 0
        self.total: int | None = None
        self.candidates = 0
        self.error_count = 0
        self.errors: deque[str] = deque(maxlen=10)
        self.result: dict[str, Any] | None = None
        self.status = "running"
        self.stop_event = threading.Event()
        self._phase_started = time.monotonic()
        self._phase_processed = 0
        self._last_flush = 0.0
        self.lock = RunLock()

    # lifecycle

    def claim(self) -> None:
        """Take the lock and open the run row. Raises JobBusy."""
        self.lock.acquire({"kind": self.kind, "source": self.source})
        conn = db.connect()
        try:
            self.run_id = db.start_run(conn, self.kind, self.params)
        finally:
            conn.close()
        self.lock.write({"kind": self.kind, "source": self.source, "run_id": self.run_id})

    def request_stop(self) -> None:
        self.stop_event.set()

    @property
    def stopping(self) -> bool:
        return self.stop_event.is_set()

    # progress

    def set_phase(self, phase: str, total: int | None = None) -> None:
        self.phase = phase
        self.total = total
        self.processed = 0
        self.detail = ""
        self._phase_started = time.monotonic()

    def add_error(self, msg: str) -> None:
        self.error_count += 1
        self.errors.append(msg)
        log.warning(msg)

    def flush(self, conn: sqlite3.Connection, force: bool = False) -> None:
        t = time.monotonic()
        if force or t - self._last_flush > 1.0:
            assert self.run_id is not None
            db.update_run(conn, self.run_id, processed=self.processed, total=self.total)
            self._last_flush = t

    def eta_seconds(self) -> float | None:
        if not self.total or self.processed <= 0:
            return None
        elapsed = time.monotonic() - self._phase_started
        return elapsed / self.processed * (self.total - self.processed)

    def progress(self) -> dict[str, Any]:
        eta = self.eta_seconds()
        return {
            "kind": self.kind,
            "run_id": self.run_id,
            "source": self.source,
            "phase": self.phase,
            "detail": self.detail,
            "processed": self.processed,
            "total": self.total,
            "eta_seconds": None if eta is None else round(eta),
            "candidates": self.candidates,
            "error_count": self.error_count,
            "errors": list(self.errors),
            "stopping": self.stopping,
            "stoppable": True,
            "status": self.status,
            "params": self.params,
        }


ClassifierFactory = Callable[[], model.Classifier]


async def execute(
    job: Job,
    settings: config.Settings,
    *,
    classifier: ClassifierFactory | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Run a claimed job to the end. Always releases the lock and closes the run row."""
    assert job.run_id is not None, "claim() first"
    conn = db.connect()
    try:
        async with Immich(settings, transport=transport) as imm:
            version = await check_version(imm)
            db.update_run(conn, job.run_id, immich_version=version)
            runner = {"stats": run_stats, "scan": run_scan, "apply": run_apply, "undo": run_undo}[
                job.kind
            ]
            if job.kind == "scan":
                result = await runner(job, imm, conn, classifier or default_classifier)
            else:
                result = await runner(job, imm, conn)
        job.result = result
        job.status = "stopped" if job.stopping else "done"
    except Exception as e:  # noqa: BLE001 - every failure must end up on the run row
        log.exception("job %s failed", job.kind)
        job.status = "failed"
        job.result = {"error": str(e)}
    finally:
        job.phase = "done"
        try:
            db.update_run(
                conn,
                job.run_id,
                status=job.status,
                finished_at=db.now(),
                processed=job.processed,
                total=job.total,
                result=job.result,
            )
        finally:
            conn.close()
            job.lock.release()
    return job.result or {}


async def check_version(imm: Immich) -> str:
    v = await imm.version()
    version = f"{v.get('major')}.{v.get('minor')}.{v.get('patch')}"
    log.info("Immich v%s", version)
    if v.get("major") != config.REQUIRED_MAJOR:
        raise JobError(
            f"Immich v{version}: this tool is built against v{config.REQUIRED_MAJOR}.x. "
            "The edit API is Beta and the search fields are deprecated; check /api/spec "
            "and adapt the client before going further."
        )
    return version


_classifier: model.Classifier | None = None
_classifier_lock = threading.Lock()


def default_classifier() -> model.Classifier:
    global _classifier
    with _classifier_lock:
        if _classifier is None:
            _classifier = model.Classifier()
        return _classifier


# --- stats ------------------------------------------------------------------


async def list_assets(job: Job, imm: Immich, body: dict[str, Any]) -> list[dict[str, Any]]:
    metas: list[dict[str, Any]] = []
    async for page in imm.search(body):
        metas.extend(asset_meta(a) for a in page)
        job.processed = len(metas)
        job.detail = f"{len(metas)} photos found"
        if job.stopping:
            break
    return metas


async def run_stats(job: Job, imm: Immich, conn: sqlite3.Connection) -> dict[str, Any]:
    job.set_phase("counting")
    metas = await list_assets(job, imm, Immich.search_body())
    scanned = db.scanned_ids(conn)
    years: dict[str, list[int]] = {}
    cameras: dict[tuple[str | None, str | None], list[int]] = {}
    for m in metas:
        year = (m["taken_at"] or "")[:4] or "unknown"
        is_scanned = int(m["id"] in scanned)
        y = years.setdefault(year, [0, 0])
        y[0] += 1
        y[1] += is_scanned
        c = cameras.setdefault((m["make"], m["model"]), [0, 0])
        c[0] += 1
        c[1] += is_scanned
    job.flush(conn, force=True)
    return {
        "total": len(metas),
        "complete": not job.stopping,
        "years": [{"year": k, "count": v[0], "scanned": v[1]} for k, v in sorted(years.items())],
        "cameras": [
            {"make": k[0], "model": k[1], "count": v[0], "scanned": v[1]}
            for k, v in sorted(cameras.items(), key=lambda kv: -kv[1][0])
        ],
    }


# --- scan -------------------------------------------------------------------


def _cache_path(asset_id: str):
    return config.DATA_DIR / "cache" / f"{asset_id}.jpg"


async def run_scan(
    job: Job, imm: Immich, conn: sqlite3.Connection, classifier: ClassifierFactory
) -> dict[str, Any]:
    p = job.params
    threshold = float(p.get("threshold") or config.DEFAULT_THRESHOLD)
    rescan = bool(p.get("rescan"))
    loop = asyncio.get_running_loop()

    if not model.model_present():
        job.set_phase("downloading model", total=model.MODEL_SIZE)

        def on_progress(done: int, total: int) -> None:
            job.processed, job.total = done, total
            job.detail = f"{done / 1e6:.0f} / {total / 1e6:.0f} MB"

        await model.ensure_model(on_progress)
    job.set_phase("loading model")
    clf = await loop.run_in_executor(None, classifier)

    job.set_phase("searching")
    body = Immich.search_body(
        taken_before=p.get("taken_before"),
        taken_after=p.get("taken_after"),
        make=p.get("make"),
        model=p.get("model"),
        unknown_make=bool(p.get("unknown_make")),
    )
    metas = await list_assets(job, imm, body)
    if job.stopping:
        return {"found": len(metas), "scanned": 0}

    known = db.known_ids(conn, [m["id"] for m in metas])
    db.set_blockers(conn, {m["id"]: m["blocker"] for m in metas if m["id"] in known})
    conn.commit()
    todo = [
        m
        for m in metas
        if m["id"] not in known
        or known[m["id"]] == "error"
        or (rescan and known[m["id"]] not in db.DECIDED)
    ]
    edited = [m for m in todo if m["is_edited"]]
    todo = [m for m in todo if not m["is_edited"]]
    if edited:
        db.upsert_scanned(conn, [_row(m, status="skipped_edited") for m in edited])
        conn.commit()

    job.set_phase("scanning", total=len(todo))
    job.detail = f"{len(metas)} found, {len(metas) - len(todo) - len(edited)} already scanned"
    sem = asyncio.Semaphore(FETCH_CONCURRENCY)

    async def fetch(m: dict[str, Any]) -> tuple[dict[str, Any], bytes | Exception]:
        async with sem:
            try:
                return m, await imm.preview(m["id"])
            except (ImmichError, httpx.HTTPError) as e:
                return m, e

    def fetch_chunk(chunk: list[dict[str, Any]]) -> asyncio.Future:
        return asyncio.gather(*(fetch(m) for m in chunk))

    chunks = [todo[i : i + CHUNK] for i in range(0, len(todo), CHUNK)]
    pending = fetch_chunk(chunks[0]) if chunks else None
    new_candidates = 0
    for idx in range(len(chunks)):
        assert pending is not None
        fetched = await pending
        pending = fetch_chunk(chunks[idx + 1]) if idx + 1 < len(chunks) else None
        rows = await loop.run_in_executor(None, _classify_chunk, clf, fetched, threshold, job)
        db.upsert_scanned(conn, rows)
        conn.commit()
        n = sum(1 for r in rows if r["status"] == "candidate")
        new_candidates += n
        job.candidates += n
        job.processed += len(rows)
        job.flush(conn)
        if job.stopping:
            if pending is not None:
                pending.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await pending
            break
    job.flush(conn, force=True)
    return {
        "found": len(metas),
        "scanned": job.processed,
        "candidates": new_candidates,
        "skipped_edited": len(edited),
        "errors": job.error_count,
    }


def _row(m: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return {
        "id": m["id"],
        "taken_at": m["taken_at"],
        "make": m["make"],
        "model": m["model"],
        "exif_orient": m["exif_orient"],
        "blocker": m["blocker"],
        **kw,
    }


def _classify_chunk(
    clf: model.Classifier,
    fetched: list[tuple[dict[str, Any], bytes | Exception]],
    threshold: float,
    job: Job,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    ok: list[tuple[dict[str, Any], bytes, Any]] = []
    for m, data in fetched:
        if isinstance(data, Exception):
            job.add_error(f"{m['id']}: fetching preview failed: {data}")
            rows.append(_row(m, status="error", error=str(data)[:500]))
            continue
        try:
            ok.append((m, data, model.load_image(data)))
        except Exception as e:  # noqa: BLE001 - corrupt previews are per-asset errors
            job.add_error(f"{m['id']}: preview unreadable: {e}")
            rows.append(_row(m, status="error", error=f"decode: {e}"[:500]))
    if ok:
        results = model.classify(clf, [img for _, _, img in ok], threshold)
        for (m, data, _), r in zip(ok, results, strict=True):
            status = "candidate" if r.pop("candidate") else "upright"
            if status == "candidate":
                _cache_path(m["id"]).write_bytes(data)
            rows.append(_row(m, status=status, **r))
    return rows


# --- apply ------------------------------------------------------------------


def _album_file():
    return config.DATA_DIR / "album.json"


async def _add_to_album(imm: Immich, ids: list[str]) -> str:
    f = _album_file()
    album_id = json.loads(f.read_text())["id"] if f.exists() else None
    for attempt in range(2):
        if album_id is None:
            album_id = await imm.create_album(config.ALBUM_NAME)
            f.write_text(json.dumps({"id": album_id, "name": config.ALBUM_NAME}))
        try:
            for i in range(0, len(ids), 500):
                await imm.add_to_album(album_id, ids[i : i + 500])
            return album_id
        except ImmichError as e:
            # Album deleted in Immich since we created it: make a new one, once.
            if attempt == 0 and e.status in (400, 404):
                album_id = None
                continue
            raise
    raise JobError("album")  # pragma: no cover


async def run_apply(job: Job, imm: Immich, conn: sqlite3.Connection) -> dict[str, Any]:
    limit = int(job.params.get("limit") or config.DEFAULT_APPLY_LIMIT)
    # Photos Immich is known to refuse never take a slot of the limit.
    cant_fix = db.unblock_accepted(conn)
    rows = db.assets_with_status(conn, "accepted", limit=limit)
    job.set_phase("applying", total=len(rows))
    applied: list[str] = []
    skipped: list[str] = []
    for r in rows:
        if job.stopping:
            break
        aid = r["id"]
        try:
            angle = int(r["final_angle"])
            if await imm.get_edits(aid):
                # Someone was in the Immich editor after the scan. Hands off.
                db.set_status(conn, aid, "skipped_edited", error="already had edits at apply time")
                skipped.append(aid)
            else:
                await imm.rotate(aid, angle)
                db.set_status(conn, aid, "applied", applied_at=db.now(), error=None)
                applied.append(aid)
        except ImmichError as e:
            blocker = blocker_from_error(e.message) if e.status == 400 else None
            if blocker:
                # Not an error worth retrying: Immich won't edit this one at all.
                db.set_status(conn, aid, "cant_fix", blocker=blocker, error=e.message[:500])
                cant_fix.append(aid)
            else:
                job.add_error(f"{aid}: {e}")
                db.set_status(conn, aid, "accepted", error=str(e)[:500])
        except (httpx.HTTPError, ValueError, TypeError) as e:
            job.add_error(f"{aid}: {e}")
            db.set_status(conn, aid, "accepted", error=str(e)[:500])
        job.processed += 1
        job.flush(conn)

    album_id = None
    album_error = None
    if job.params.get("album") and applied:
        job.detail = "updating album"
        try:
            album_id = await _add_to_album(imm, applied)
        except (ImmichError, httpx.HTTPError) as e:
            album_error = str(e)
            job.add_error(f"album: {e}")
    return {
        "applied": applied,
        "skipped_edited": skipped,
        "cant_fix": cant_fix,
        "errors": job.error_count,
        "album_id": album_id,
        "album_error": album_error,
    }


# --- undo -------------------------------------------------------------------


def _is_our_rotation(edits: list[dict[str, Any]], angle: int | None) -> bool:
    return (
        len(edits) == 1
        and edits[0].get("action") == "rotate"
        and (edits[0].get("parameters") or {}).get("angle") == angle
    )


async def run_undo(job: Job, imm: Immich, conn: sqlite3.Connection) -> dict[str, Any]:
    asset = job.params.get("asset")
    if asset:
        r = db.get_asset(conn, asset)
        if r is None or r["status"] != "applied":
            raise JobError(f"{asset} does not have status 'applied'")
        rows = [r]
    elif job.params.get("all"):
        rows = db.assets_with_status(conn, "applied")
    else:
        raise JobError("undo needs 'asset' or 'all'")
    job.set_phase("undoing", total=len(rows))
    undone: list[str] = []
    kept: list[str] = []
    for r in rows:
        if job.stopping:
            break
        aid = r["id"]
        try:
            edits = await imm.get_edits(aid)
            if not edits:
                db.set_status(conn, aid, "undone", error=None)
                undone.append(aid)
            elif _is_our_rotation(edits, r["final_angle"]):
                await imm.delete_edits(aid)
                db.set_status(conn, aid, "undone", error=None)
                undone.append(aid)
            else:
                # Edits changed after apply (a crop, a different angle). DELETE would
                # wipe that work, so leave it to the Immich editor.
                msg = "edits changed after apply; undo it in the Immich editor"
                db.set_status(conn, aid, "applied", error=msg)
                job.add_error(f"{aid}: {msg}")
                kept.append(aid)
        except (ImmichError, httpx.HTTPError) as e:
            job.add_error(f"{aid}: {e}")
            db.set_status(conn, aid, "applied", error=str(e)[:500])
        job.processed += 1
        job.flush(conn)
    return {"undone": undone, "kept": kept, "errors": job.error_count}
