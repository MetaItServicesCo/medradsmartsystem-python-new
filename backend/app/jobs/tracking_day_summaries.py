"""Writes each tracked person's AI day summary and productivity verdict once
their day is over, so HR sees the verdicts without opening every day.

Runs in a background thread of the backend (it needs the same AI settings)
every half hour; a PostgreSQL advisory lock lets only one backend worker do a
run. A day is written once it has ended in the person's zone and no shift that
began on it is still open. A summary written earlier ("so far", or before
verdicts existed) is rewritten once if the activity changed or it has no
verdict.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.models.attendance import AttendanceEvent
from app.models.tracking import TrackingActivityBlock, TrackingDaySummary
from app.models.user import User
from app.utils import tracking_summary
from app.utils.attendance_rules import DEFAULT_EVENT_TIMEZONE
from app.utils.facility_access import is_facility_scoped_user

logger = logging.getLogger("medrad.tracking_summary_job")

# Stable signed 64-bit key reserved for this job (rental billing uses ...2026).
_LOCK_KEY = 684_732_019_2031
INTERVAL_SECONDS = 30 * 60
LOOKBACK_DAYS = 3
MAX_PER_RUN = 40


def _person_zone(db: Session, user_id: int) -> str:
    """The zone of their latest scan, as the Tracking overview shows them."""
    row = (
        db.query(AttendanceEvent.timezone)
        .filter(AttendanceEvent.user_id == user_id)
        .order_by(AttendanceEvent.event_time.desc(), AttendanceEvent.id.desc())
        .first()
    )
    return (row[0] if row else None) or DEFAULT_EVENT_TIMEZONE


def _due(db: Session, now: datetime) -> list[tuple[int, Any]]:
    """(user_id, local_day) pairs with activity whose summary is missing, has no
    verdict, or was written from different activity."""
    since = (now - timedelta(days=LOOKBACK_DAYS)).date()
    activity = (
        db.query(
            TrackingActivityBlock.user_id,
            TrackingActivityBlock.local_day,
            func.count(TrackingActivityBlock.id),
            func.coalesce(func.sum(TrackingActivityBlock.minutes), 0),
        )
        .filter(TrackingActivityBlock.local_day >= since)
        .group_by(TrackingActivityBlock.user_id, TrackingActivityBlock.local_day)
        .all()
    )
    written = {
        (row.user_id, row.local_day): row
        for row in db.query(TrackingDaySummary).filter(TrackingDaySummary.local_day >= since).all()
    }
    due = []
    for user_id, day, count, minutes in activity:
        row = written.get((user_id, day))
        if row is None or not row.productivity or row.block_count != count or row.minutes != int(minutes):
            due.append((user_id, day))
    return sorted(due, key=lambda pair: (pair[1], pair[0]))


def run_tracking_summaries(db: Session, now: Optional[datetime] = None) -> dict[str, int]:
    """One pass: write every finished day that is due. Never raises for one day."""
    # Imported here: the endpoint module pulls in the whole API stack.
    from app.api.v1.endpoints.tracking import (
        _belongs_to_day, _day_bounds, _day_shift_pieces, write_day_summary,
    )

    if not tracking_summary.enabled():
        return {"written": 0, "failed": 0, "off": 1}
    now = now or datetime.utcnow()
    engine = db.get_bind()
    lock = None
    if engine.dialect.name == "postgresql":
        lock = engine.connect()
        if not lock.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": _LOCK_KEY}).scalar():
            lock.close()
            return {"written": 0, "failed": 0, "already_running": 1}
    written = failed = 0
    try:
        for user_id, day in _due(db, now):
            if written + failed >= MAX_PER_RUN:
                break
            user = db.query(User).filter(User.id == user_id).first()
            if user is None or is_facility_scoped_user(user):
                continue
            tz = _person_zone(db, user_id)
            try:
                start, end = _day_bounds(day, tz)
            except Exception:
                tz = DEFAULT_EVENT_TIMEZONE
                start, end = _day_bounds(day, tz)
            if now < end:
                continue  # the day is not over where they are
            pieces = _day_shift_pieces(db, user_id, start, end, _belongs_to_day(db, user_id, start, end))
            if any(b > now for _, b in pieces):
                continue  # a shift that began this day is still open
            try:
                write_day_summary(db, user, day, tz, None)
                written += 1
            except Exception:
                db.rollback()
                failed += 1
                logger.exception("Nightly tracking summary failed for user %s on %s", user_id, day)
    finally:
        if lock is not None:
            try:
                lock.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK_KEY})
                lock.commit()
            finally:
                lock.close()
    if written or failed:
        logger.info("Tracking day summaries: written=%s failed=%s", written, failed)
    return {"written": written, "failed": failed}


def start_tracking_summary_worker() -> None:
    """Start the half-hourly pass in a daemon thread, when AI is switched on."""
    if not tracking_summary.enabled():
        return
    from app.db.base import SessionLocal

    def loop() -> None:
        time.sleep(120)  # let the app finish starting
        while True:
            db = SessionLocal()
            try:
                run_tracking_summaries(db)
            except Exception:
                logger.exception("Tracking day summary pass failed; it will retry")
            finally:
                db.close()
            time.sleep(INTERVAL_SECONDS)

    threading.Thread(target=loop, name="tracking-day-summaries", daemon=True).start()
