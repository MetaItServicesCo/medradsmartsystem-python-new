"""Local SQLite store — the agent's outbox.

Sync state is only ever advanced after the server acknowledges with a 2xx, so an
offline stretch recovers instead of vanishing. That is the whole point of
keeping a local database at all.

Each sample records the **local** calendar day at the moment it is taken. That
one column removes an entire class of timezone bug: deriving the day later from
a UTC timestamp puts work done after midnight local — or before 05:00, depending
on the offset — onto the wrong day, and the mistake is invisible in any
UTC-based test.

Sync is tracked **per day, by fingerprint**, not per block. The rollup
re-segments as samples arrive (a short run is absorbed into its neighbour, then
grows and stands alone again), so "which blocks have I sent" is not a stable
question. "Does the server's view of this day match mine" is.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .config import DB_DIR, LOCAL_RETENTION_DAYS, db_path_for

SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc     TEXT NOT NULL,
    local_day  TEXT NOT NULL,
    app        TEXT NOT NULL,
    title      TEXT,
    idle       INTEGER NOT NULL DEFAULT 0,
    keys       INTEGER NOT NULL DEFAULT 0,
    clicks     INTEGER NOT NULL DEFAULT 0,
    scrolls    INTEGER NOT NULL DEFAULT 0,
    mouse_px   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_samples_day ON samples(local_day, ts_utc);

-- The last view of a day the server acknowledged, as a fingerprint of that
-- day's whole block list.
CREATE TABLE IF NOT EXISTS synced_days (
    local_day   TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    synced_at   TEXT NOT NULL
);

-- Superseded by synced_days: per-block sync state cannot express a day whose
-- block boundaries were recomputed. Dropping it only forces one redundant
-- re-upload, which the server treats as a no-op.
DROP TABLE IF EXISTS sent_blocks;
"""


# Columns added after the first release. Local stores are disposable outboxes,
# but a laptop that upgraded mid-week still has an old-shape table, so we add
# missing columns in place rather than forcing the day's queued data to be
# dropped.
_ADDED_COLUMNS = {
    "keys": "INTEGER NOT NULL DEFAULT 0",
    "clicks": "INTEGER NOT NULL DEFAULT 0",
    "scrolls": "INTEGER NOT NULL DEFAULT 0",
    "mouse_px": "INTEGER NOT NULL DEFAULT 0",
}


def _ensure_columns(conn: sqlite3.Connection) -> None:
    have = {row["name"] for row in conn.execute("PRAGMA table_info(samples)")}
    for name, ddl in _ADDED_COLUMNS.items():
        if name not in have:
            conn.execute(f"ALTER TABLE samples ADD COLUMN {name} {ddl}")
    conn.commit()


def connect(path: Path | None = None, employee_id: int | None = None) -> sqlite3.Connection:
    """Open the local store for one employee.

    Exactly one of `path` (tests, explicit override) or `employee_id` is needed;
    passing neither is a programming error rather than a silent fallback to a
    shared machine-wide file.
    """
    if path is None:
        if employee_id is None:
            raise ValueError("connect() needs either a path or an employee_id")
        path = db_path_for(employee_id)

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    _ensure_columns(conn)
    return conn


def known_stores() -> list[Path]:
    """Per-employee databases present on this machine, newest first."""
    if not DB_DIR.exists():
        return []
    stores = sorted(DB_DIR.glob("employee-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    return stores


def now_utc() -> datetime:
    return datetime.now(UTC)


def local_today() -> date:
    return datetime.now().astimezone().date()


def local_tz_name() -> str:
    return str(datetime.now().astimezone().tzinfo)


def work_day(local_moment: datetime, cutoff_hour: int) -> date:
    """The work day a LOCAL-time moment belongs to.

    A report is filed under the date on the employee's own laptop. The day runs
    from `cutoff_hour` to the same hour next day, so a shift that happens to cross
    local midnight still counts as one day (the day it started). For a daytime
    shift the cutoff simply falls in the quiet early morning, so the work day
    equals the laptop's calendar date. `local_moment` must already be in the
    laptop's local zone.
    """
    return (local_moment - timedelta(hours=cutoff_hour)).date()


def local_shift_day(cutoff_hour: int, moment: datetime | None = None) -> date:
    """The current work day in the laptop's OWN timezone. Uses the OS local clock
    directly (no IANA name needed), so it is correct on any machine, Windows
    included."""
    local = (moment or now_utc()).astimezone()  # OS local time
    return work_day(local, cutoff_hour)


def record_sample(
    conn: sqlite3.Connection,
    *,
    app: str,
    title: str | None,
    idle: bool,
    keys: int = 0,
    clicks: int = 0,
    scrolls: int = 0,
    mouse_px: int = 0,
    taken_at: datetime | None = None,
    day: date | None = None,
) -> None:
    stamp = taken_at or now_utc()
    conn.execute(
        "INSERT INTO samples (ts_utc, local_day, app, title, idle, keys, clicks, scrolls, mouse_px) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (
            stamp.isoformat(timespec="seconds"),
            (day or stamp.astimezone().date()).isoformat(),
            app,
            title,
            int(idle),
            keys,
            clicks,
            scrolls,
            mouse_px,
        ),
    )
    conn.commit()


def load_samples(conn: sqlite3.Connection, day: date) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT ts_utc, app, title, idle, keys, clicks, scrolls, mouse_px "
        "FROM samples WHERE local_day = ? ORDER BY ts_utc",
        (day.isoformat(),),
    ).fetchall()


def day_fingerprint(blocks: list[dict]) -> str:
    """A stable digest of one day's blocks.

    Covers every field the server stores, so any change — a block growing, two
    blocks merging, a short interruption being absorbed, or activity counts
    accumulating inside stable boundaries — produces a different fingerprint and
    triggers a re-sync. Omitting the counts here would freeze them at their
    first upload for any block whose start/end did not move.
    """
    material = [
        [
            b["app"],
            b["started_at"].isoformat(),
            b["ended_at"].isoformat(),
            b["minutes"],
            list(b["titles"]),
            b.get("keys", 0),
            b.get("clicks", 0),
            b.get("scrolls", 0),
            b.get("mouse_px", 0),
            b.get("active_samples", 0),
            b.get("samples", 0),
        ]
        for b in blocks
    ]
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


def day_needs_sync(conn: sqlite3.Connection, day: date, fingerprint: str) -> bool:
    row = conn.execute(
        "SELECT fingerprint FROM synced_days WHERE local_day = ?", (day.isoformat(),)
    ).fetchone()
    return row is None or row["fingerprint"] != fingerprint


def mark_day_synced(conn: sqlite3.Connection, day: date, fingerprint: str) -> None:
    """Called only after a 2xx. Until this runs, the day stays queued."""
    conn.execute(
        """INSERT INTO synced_days (local_day, fingerprint, synced_at)
           VALUES (?,?,?)
           ON CONFLICT(local_day) DO UPDATE SET
               fingerprint = excluded.fingerprint,
               synced_at   = excluded.synced_at""",
        (day.isoformat(), fingerprint, now_utc().isoformat(timespec="seconds")),
    )
    conn.commit()


def prune(conn: sqlite3.Connection, retention_days: int = LOCAL_RETENTION_DAYS) -> int:
    """Drop samples older than the retention window, for days the server has
    acknowledged.

    A day that never synced — the laptop was offline for a fortnight, the server
    was down — keeps its samples regardless of age. Erring towards keeping data
    costs a few megabytes; erring the other way silently destroys the only copy
    of someone's week.
    """
    cutoff = (local_today() - timedelta(days=retention_days)).isoformat()
    cursor = conn.execute(
        """DELETE FROM samples
           WHERE local_day <= ?
             AND local_day IN (SELECT local_day FROM synced_days)""",
        (cutoff,),
    )
    conn.commit()
    return cursor.rowcount
