"""Samples to blocks.

Thousands of 15-second samples become a readable handful of contiguous runs.
Two rules here are not cosmetic:

* A missing run of samples becomes an explicit ``offline`` block. A sample only
  vouches for its own interval; if the agent was not running, that time is
  *unknown*, not a continuation of whatever came before it.
* ``offline`` blocks are never absorbed into their neighbours, however short.
  An unexplained gap has to stay visible, because this system genuinely cannot
  tell a closed laptop in a client meeting from someone who went home.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta

from .config import GAP_TOLERANCE_SEC, MIN_BLOCK_SEC, SAMPLE_INTERVAL_SEC

OFFLINE = "offline"


def rollup(conn: sqlite3.Connection, day: date) -> list[dict]:
    """Return the blocks for one local day, oldest first."""
    from .storage import load_samples

    rows = load_samples(conn, day)
    if not rows:
        return []

    interval = timedelta(seconds=SAMPLE_INTERVAL_SEC)
    gap_limit = timedelta(seconds=GAP_TOLERANCE_SEC)

    blocks: list[dict] = []
    previous: datetime | None = None

    for row in rows:
        stamp = datetime.fromisoformat(row["ts_utc"])
        gap = previous is not None and (stamp - previous) > gap_limit

        if gap:
            blocks.append(_new_block(OFFLINE, previous + interval, stamp))

        if not blocks or blocks[-1]["app"] != row["app"] or gap:
            blocks.append(_new_block(row["app"], stamp, stamp + interval))
        else:
            blocks[-1]["end"] = stamp + interval

        _accumulate(blocks[-1], row)
        previous = stamp

    merged = _absorb_short_blocks(blocks)

    result: list[dict] = []
    for block in merged:
        minutes = round((block["end"] - block["start"]).total_seconds() / 60)
        if minutes < 1:
            continue
        result.append(
            {
                "app": block["app"],
                "started_at": block["start"],
                "ended_at": block["end"],
                "minutes": minutes,
                "titles": block["titles"][:6],
                "local_day": day,
                # Activity intensity — counts only, never content. active_samples
                # over samples is the "working vs present-but-idle" signal; the
                # raw counts are the supporting evidence behind it.
                "keys": block["keys"],
                "clicks": block["clicks"],
                "scrolls": block["scrolls"],
                "mouse_px": block["mouse_px"],
                "active_samples": block["active_samples"],
                "samples": block["samples"],
            }
        )
    return result


def _new_block(app: str, start: datetime, end: datetime) -> dict:
    return {
        "app": app,
        "start": start,
        "end": end,
        "titles": [],
        "keys": 0,
        "clicks": 0,
        "scrolls": 0,
        "mouse_px": 0,
        "active_samples": 0,
        "samples": 0,
    }


def _accumulate(block: dict, row) -> None:
    title = row["title"]
    if title and title not in block["titles"]:
        block["titles"].append(title)

    # An offline block is a gap the agent wasn't running for; it has no samples
    # and no input to attribute.
    if block["app"] == OFFLINE:
        return

    keys, clicks = row["keys"], row["clicks"]
    scrolls, mouse_px = row["scrolls"], row["mouse_px"]
    block["keys"] += keys
    block["clicks"] += clicks
    block["scrolls"] += scrolls
    block["mouse_px"] += mouse_px
    block["samples"] += 1
    if keys or clicks or scrolls or mouse_px:
        block["active_samples"] += 1


def _extend(target: dict, block: dict) -> None:
    target["end"] = block["end"]
    for title in block["titles"]:
        if title not in target["titles"]:
            target["titles"].append(title)
    # Absorbing a block folds its activity in too, or the merged block would
    # under-report the input that happened during the piece it swallowed.
    for field in ("keys", "clicks", "scrolls", "mouse_px", "active_samples", "samples"):
        target[field] += block[field]


def _absorb_short_blocks(blocks: list[dict]) -> list[dict]:
    """A 30-second glance at Slack is an interruption, not a work block.

    Absorbing the interruption is only half the job. Once it is gone, the run
    that follows it belongs to the same stretch of work as the run before it —
    so adjacent blocks of the same app are rejoined. Without that second step,
    a morning with twenty brief Slack checks reports twenty-one consecutive
    'code' blocks instead of one, which is noise in the timesheet and twenty
    extra rows of payload for every summary.

    An ``offline`` block on either side always breaks the chain: unknown time
    must never be bridged.
    """
    merged: list[dict] = []
    for block in blocks:
        duration = (block["end"] - block["start"]).total_seconds()
        previous = merged[-1] if merged else None

        if previous is None or previous["app"] == OFFLINE or block["app"] == OFFLINE:
            merged.append(block)
            continue

        if duration < MIN_BLOCK_SEC or previous["app"] == block["app"]:
            _extend(previous, block)
        else:
            merged.append(block)
    return merged


def to_payload(blocks: list[dict], tz_name: str | None) -> list[dict]:
    """Wire format for POST /v1/blocks."""
    return [
        {
            "started_at": b["started_at"].isoformat(),
            "ended_at": b["ended_at"].isoformat(),
            "app": b["app"],
            "titles": b["titles"],
            "minutes": b["minutes"],
            "tz": tz_name,
            "local_day": b["local_day"].isoformat(),
            "keys": b["keys"],
            "clicks": b["clicks"],
            "scrolls": b["scrolls"],
            "mouse_px": b["mouse_px"],
            "active_samples": b["active_samples"],
            "samples": b["samples"],
        }
        for b in blocks
    ]
