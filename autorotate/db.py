"""sqlite state: one row per Immich asset, one row per job run.

WAL mode so the web page can read while a job writes. Every caller opens its own
connection; they are cheap and that keeps threads and processes out of each other's way.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS asset (
  id            TEXT PRIMARY KEY,
  taken_at      TEXT,
  make          TEXT,
  model         TEXT,
  exif_orient   TEXT,
  p0 REAL, p90 REAL, p180 REAL, p270 REAL,
  pred_angle    INTEGER,
  verified      INTEGER,
  status        TEXT NOT NULL,
  final_angle   INTEGER,
  scanned_at    TEXT,
  decided_at    TEXT,
  applied_at    TEXT,
  error         TEXT
);
CREATE INDEX IF NOT EXISTS asset_status ON asset(status);

CREATE TABLE IF NOT EXISTS run (
  id INTEGER PRIMARY KEY, kind TEXT, started_at TEXT, finished_at TEXT,
  status TEXT,
  processed INTEGER, total INTEGER,
  immich_version TEXT, params TEXT, result TEXT
);
"""

STATUSES = (
    "upright",
    "candidate",
    "accepted",
    "rejected",
    "applied",
    "undone",
    "skipped_edited",
    "error",
)

# A rescan never touches these: they carry a decision or a change in Immich.
DECIDED = ("accepted", "rejected", "applied", "undone")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    config.ensure_dirs()
    conn = sqlite3.connect(config.DATA_DIR / "state.db", timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    return conn


# --- runs -------------------------------------------------------------------


def start_run(conn: sqlite3.Connection, kind: str, params: dict[str, Any]) -> int:
    cur = conn.execute(
        "INSERT INTO run (kind, started_at, status, processed, total, params)"
        " VALUES (?, ?, 'running', 0, NULL, ?)",
        (kind, now(), json.dumps(params)),
    )
    conn.commit()
    return int(cur.lastrowid)


def update_run(conn: sqlite3.Connection, run_id: int, **fields: Any) -> None:
    if not fields:
        return
    for k in ("params", "result"):
        if k in fields and not isinstance(fields[k], str | None):
            fields[k] = json.dumps(fields[k])
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE run SET {cols} WHERE id = ?", (*fields.values(), run_id))
    conn.commit()


def mark_interrupted(conn: sqlite3.Connection) -> int:
    cur = conn.execute(
        "UPDATE run SET status = 'interrupted', finished_at = ? WHERE status = 'running'",
        (now(),),
    )
    conn.commit()
    return cur.rowcount


def get_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM run WHERE id = ?", (run_id,)).fetchone()
    return _run_dict(row) if row else None


def recent_runs(conn: sqlite3.Connection, limit: int = 20) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM run ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_run_dict(r) for r in rows]


def last_result(conn: sqlite3.Connection, kind: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM run WHERE kind = ? AND status = 'done' ORDER BY id DESC LIMIT 1",
        (kind,),
    ).fetchone()
    return _run_dict(row) if row else None


def _run_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    for k in ("params", "result"):
        if d.get(k):
            with contextlib.suppress(ValueError):
                d[k] = json.loads(d[k])
    return d


# --- assets -----------------------------------------------------------------


def known_ids(conn: sqlite3.Connection, ids: Sequence[str]) -> dict[str, str]:
    """Map id -> status for the ids that are already in the table."""
    out: dict[str, str] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        q = f"SELECT id, status FROM asset WHERE id IN ({','.join('?' * len(chunk))})"
        out.update({r["id"]: r["status"] for r in conn.execute(q, chunk)})
    return out


def upsert_scanned(conn: sqlite3.Connection, rows: Iterable[dict[str, Any]]) -> None:
    """Write scan results. Decision columns are reset, which is fine because callers
    never pass an asset whose status is in DECIDED."""
    conn.executemany(
        """
        INSERT INTO asset (id, taken_at, make, model, exif_orient, p0, p90, p180, p270,
                           pred_angle, verified, status, final_angle, scanned_at, error)
        VALUES (:id, :taken_at, :make, :model, :exif_orient, :p0, :p90, :p180, :p270,
                :pred_angle, :verified, :status, :final_angle, :scanned_at, :error)
        ON CONFLICT(id) DO UPDATE SET
          taken_at = excluded.taken_at, make = excluded.make, model = excluded.model,
          exif_orient = excluded.exif_orient,
          p0 = excluded.p0, p90 = excluded.p90, p180 = excluded.p180, p270 = excluded.p270,
          pred_angle = excluded.pred_angle, verified = excluded.verified,
          status = excluded.status, final_angle = excluded.final_angle,
          scanned_at = excluded.scanned_at, error = excluded.error,
          decided_at = NULL, applied_at = NULL
        """,
        [
            {
                "p0": None,
                "p90": None,
                "p180": None,
                "p270": None,
                "pred_angle": None,
                "verified": None,
                "final_angle": None,
                "error": None,
                "exif_orient": None,
                "scanned_at": now(),
                **r,
            }
            for r in rows
        ],
    )


def status_counts(conn: sqlite3.Connection) -> dict[str, int]:
    counts = dict.fromkeys(STATUSES, 0)
    for r in conn.execute("SELECT status, COUNT(*) AS n FROM asset GROUP BY status"):
        counts[r["status"]] = r["n"]
    return counts


def _confidence_sql() -> str:
    return "MAX(COALESCE(p90,0), COALESCE(p180,0), COALESCE(p270,0))"


def review_page(
    conn: sqlite3.Connection, page: int, size: int, flt: str
) -> tuple[list[dict[str, Any]], int]:
    where = ["status = 'candidate'"]
    args: list[Any] = []
    if flt == "verified":
        where.append("verified = 1")
    elif flt in ("90", "180", "270"):
        where.append("pred_angle = ?")
        args.append(int(flt))
    w = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM asset WHERE {w}", args).fetchone()[0]
    rows = conn.execute(
        f"SELECT *, {_confidence_sql()} AS confidence FROM asset WHERE {w}"
        " ORDER BY COALESCE(verified, 0) DESC, confidence DESC, id"
        " LIMIT ? OFFSET ?",
        (*args, size, page * size),
    ).fetchall()
    return [dict(r) for r in rows], total


def save_decisions(conn: sqlite3.Connection, decisions: Sequence[dict[str, Any]]) -> int:
    """One page of review decisions, all or nothing. Only touches rows that are still
    candidates, so a stale page can't overwrite an apply that happened in between."""
    ts = now()
    changed = 0
    with conn:
        for d in decisions:
            status = "accepted" if d["accept"] else "rejected"
            cur = conn.execute(
                "UPDATE asset SET status = ?, final_angle = ?, decided_at = ?"
                " WHERE id = ? AND status = 'candidate'",
                (status, d["angle"] if d["accept"] else None, ts, d["id"]),
            )
            changed += cur.rowcount
    return changed


def assets_with_status(
    conn: sqlite3.Connection, status: str, limit: int | None = None
) -> list[dict[str, Any]]:
    order = {
        "accepted": "decided_at, id",
        "applied": "applied_at DESC, id",
    }.get(status, "id")
    q = f"SELECT * FROM asset WHERE status = ? ORDER BY {order}"
    args: list[Any] = [status]
    if limit is not None:
        q += " LIMIT ?"
        args.append(limit)
    return [dict(r) for r in conn.execute(q, args)]


def get_asset(conn: sqlite3.Connection, asset_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM asset WHERE id = ?", (asset_id,)).fetchone()
    return dict(row) if row else None


def set_status(conn: sqlite3.Connection, asset_id: str, status: str, **fields: Any) -> None:
    fields["status"] = status
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE asset SET {cols} WHERE id = ?", (*fields.values(), asset_id))
    conn.commit()


def scanned_ids(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT id FROM asset WHERE status != 'error'")}
