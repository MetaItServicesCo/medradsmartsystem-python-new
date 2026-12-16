"""The tracking engine: follows MedRad's attendance, never its own buttons.

Every 30 seconds it asks MedRad for this device's state. While `should_track` is
true (the person is checked in, not on a break, and has agreed to the notice)
it samples the foreground window every 15 seconds, uploads the day's blocks
every minute, and keeps the screen-view socket open if screen view is on. When
MedRad says stop (check-out, break, consent withdrawn, tracking switched off)
it stops sampling, closes the socket and uploads what is left.

The whole shift is filed under the day of its check-in, so a night shift that
runs past midnight stays one day in HR's view.

Samples wait in a local SQLite outbox, so an offline stretch is uploaded when
the network returns. MedRad keeps only blocks that fall inside a shift.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from . import storage
from .activity import ActivityCounter, ActivitySnapshot
from .api import AuthExpired, ServerClient, ServerError
from .config import IDLE_THRESHOLD_SEC, SAMPLE_INTERVAL_SEC, STATE_POLL_SEC, UPLOAD_INTERVAL_SEC
from .privacy import filter_title
from .rollup import rollup, to_payload

log = logging.getLogger(__name__)

LOCKED = "locked"
IDLE = "idle"
# MedRad accepts a day's full view for this many days back (AUTHORITATIVE_DAYS_BACK).
RESEND_DAYS = 2
_TICK_SEC = 0.5
_RECOVER_SEC = 30  # after an unexpected error, wait this long and carry on

Emit = Callable[[str, Any], None]


def shift_day(state: dict[str, Any], now: datetime | None = None) -> date:
    """The local day of the check-in that opened this shift; today if MedRad gave none."""
    started = state.get("shift_started_at")
    if started:
        try:
            return datetime.fromisoformat(started.replace("Z", "+00:00")).astimezone().date()
        except ValueError:
            pass
    return (now or storage.now_utc()).astimezone().date()


class Tracker:
    """Owns sampling, uploads and the screen socket for one signed-in device."""

    def __init__(
        self,
        client: ServerClient,
        emit: Emit,
        probe=None,
        activity: ActivityCounter | None = None,
        streamer_factory: Callable[[str, str], Any] | None = None,
        conn: sqlite3.Connection | None = None,
    ) -> None:
        self.client = client
        self.emit = emit
        self.probe = probe
        self.activity = activity
        self.streamer_factory = streamer_factory
        self.conn = conn
        self.state: dict[str, Any] = {}
        self.day: date | None = None
        self.sampling = False
        self.streamer = None
        self.upload_interval = UPLOAD_INTERVAL_SEC
        self._stop = threading.Event()
        self._poll_now = threading.Event()

    def poll_now(self) -> None:
        """Ask MedRad again on the next tick (after consent, say), from any thread."""
        self._poll_now.set()

    def request_stop(self) -> None:
        self._stop.set()

    # -- what MedRad says --------------------------------------------------

    def apply_state(self, state: dict[str, Any]) -> None:
        self.state = state
        self.upload_interval = int(state.get("upload_interval_sec") or UPLOAD_INTERVAL_SEC)
        features = state.get("features") or {}
        track = bool(state.get("should_track"))
        if self.conn is None and state.get("device_id") is not None:
            self.conn = storage.connect(employee_id=int(state["device_id"]))

        want_sampling = track and bool(features.get("desktop_activity"))
        if want_sampling and not self.sampling:
            self.day = shift_day(state)
            if self.activity is not None:
                self.emit("metrics", self.activity.start())
            self.sampling = True
        elif not want_sampling and self.sampling:
            self.sampling = False
            if self.activity is not None:
                self.activity.stop()
            self.flush()
        elif want_sampling:
            self.day = shift_day(state)

        want_screen = track and bool(features.get("screen_view"))
        if want_screen and self.streamer is None and self.streamer_factory is not None:
            self.streamer = self.streamer_factory(self.client.screen_socket_url, self.client.token)
            self.streamer.start()
        elif not want_screen and self.streamer is not None:
            self.streamer.request_stop()
            self.streamer = None

    def poll_state(self) -> bool:
        """Ask MedRad and apply the answer. False once this device is signed out."""
        try:
            state = self.client.state()
        except AuthExpired:
            self.emit("auth_lost", None)
            return False
        except ServerError as exc:
            # Offline: keep doing what we were doing; samples queue locally.
            self.emit("offline", str(exc))
            return True
        self.apply_state(state)
        self.emit("state", state)
        return True

    # -- sampling ----------------------------------------------------------

    def sample_once(self) -> str:
        locked = self.probe.is_locked()
        idle = (not locked) and self.probe.idle_seconds() >= IDLE_THRESHOLD_SEC
        app, raw_title = self.probe.active_window()
        app = (app or "unknown").lower()
        if locked:
            state, title = LOCKED, None
        elif idle:
            state, title = IDLE, None
        else:
            state, title = app, filter_title(app, raw_title)
        # Always drain the counter so it stays aligned to the interval; a locked
        # or idle sample gets no input attributed to it.
        counts = self.activity.snapshot() if self.activity else ActivitySnapshot()
        attribute = not (locked or idle)
        storage.record_sample(
            self.conn,
            app=state,
            title=title,
            idle=bool(locked or idle),
            keys=counts.keys if attribute else 0,
            clicks=counts.clicks if attribute else 0,
            scrolls=counts.scrolls if attribute else 0,
            mouse_px=counts.mouse_px if attribute else 0,
            day=self.day,
        )
        return state

    # -- upload ------------------------------------------------------------

    def _days_to_send(self) -> list[date]:
        oldest = (storage.local_today() - timedelta(days=RESEND_DAYS)).isoformat()
        rows = self.conn.execute("SELECT DISTINCT local_day FROM samples WHERE local_day >= ?", (oldest,)).fetchall()
        return sorted(date.fromisoformat(row["local_day"]) for row in rows)

    def flush(self) -> tuple[int, int]:
        """Send the complete view of every recent day whose blocks changed.
        Returns (blocks sent, blocks still queued). A failure keeps them queued."""
        if self.conn is None or not (self.state.get("features") or {}).get("desktop_activity"):
            return 0, 0
        payload: list[dict] = []
        days: list[date] = []
        fingerprints: dict[date, str] = {}
        for day in self._days_to_send():
            blocks = rollup(self.conn, day)
            fingerprint = storage.day_fingerprint(blocks)
            if storage.day_needs_sync(self.conn, day, fingerprint):
                fingerprints[day] = fingerprint
                days.append(day)
                payload.extend(blocks)
        if not days:
            return 0, 0
        try:
            self.client.upload_blocks(to_payload(payload, storage.local_tz_name()), days)
        except AuthExpired:
            raise
        except ServerError as exc:
            log.warning("upload deferred, %d block(s) queued: %s", len(payload), exc)
            return 0, len(payload)
        for day in days:
            storage.mark_day_synced(self.conn, day, fingerprints[day])
        storage.prune(self.conn)
        return len(payload), 0

    # -- loop --------------------------------------------------------------

    def run(self) -> None:
        next_poll = time.monotonic()
        next_sample = time.monotonic()
        next_upload = time.monotonic() + self.upload_interval
        try:
            while not self._stop.is_set():
                now = time.monotonic()
                try:
                    if now >= next_poll or self._poll_now.is_set():
                        self._poll_now.clear()
                        next_poll = now + STATE_POLL_SEC
                        if not self.poll_state():
                            return
                    if self.sampling and now >= next_sample:
                        next_sample = now + SAMPLE_INTERVAL_SEC
                        self.sample_once()
                    if now >= next_upload:
                        next_upload = time.monotonic() + self.upload_interval
                        try:
                            self.flush()
                        except AuthExpired:
                            self.emit("auth_lost", None)
                            return
                except Exception as exc:  # noqa: BLE001
                    # Never let one surprise end tracking while the window still says "Tracking".
                    log.exception("tracking loop error; carrying on")
                    self.emit("offline", str(exc))
                    self._stop.wait(_RECOVER_SEC)
                    continue
                self._stop.wait(_TICK_SEC)
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        if self.streamer is not None:
            self.streamer.request_stop()
            self.streamer = None
        if self.sampling and self.activity is not None:
            self.activity.stop()
        self.sampling = False
        try:
            self.flush()
        except ServerError as exc:
            log.warning("final upload incomplete: %s", exc)
