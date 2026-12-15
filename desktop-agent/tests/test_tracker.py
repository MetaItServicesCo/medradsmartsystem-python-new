"""The tracking engine against a stand-in MedRad: it follows MedRad's answer,
keeps activity queued while offline, and stops when signed out."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from medrad_agent import storage
from medrad_agent.api import AuthExpired, ServerError
from medrad_agent.tracker import Tracker, shift_day

ON = {"device_id": 7, "should_track": True, "features": {"desktop_activity": True, "screen_view": False},
      "shift_started_at": "2026-12-15T13:58:00Z", "upload_interval_sec": 60}
OFF = dict(ON, should_track=False)


class FakeMedRad:
    screen_socket_url = "ws://medrad/api/v1/ws/tracking/agent"
    token = "trk_test"

    def __init__(self):
        self.answer = ON
        self.uploads = []
        self.fail_upload = None

    def state(self):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def upload_blocks(self, blocks, days):
        if self.fail_upload:
            raise self.fail_upload
        self.uploads.append((blocks, list(days)))
        return {}


class Probe:
    def is_locked(self):
        return False

    def idle_seconds(self):
        return 0

    def active_window(self):
        return "EXCEL", "Budget.xlsx"


@pytest.fixture
def agent(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDRAD_AGENT_DB", str(tmp_path / "agent.db"))
    events = []
    medrad = FakeMedRad()
    tracker = Tracker(medrad, emit=lambda kind, payload: events.append(kind), probe=Probe())
    return tracker, medrad, events


def fill(tracker, minutes=5):
    start = datetime.now(UTC) - timedelta(minutes=minutes + 1)
    for i in range(minutes * 4):
        storage.record_sample(tracker.conn, app="excel", title=None, idle=False,
                              taken_at=start + timedelta(seconds=15 * i), day=tracker.day)


def test_shift_day_is_the_check_in_day():
    moment = datetime(2026, 12, 15, 13, 58, tzinfo=UTC)
    assert shift_day({"shift_started_at": "2026-12-15T13:58:00Z"}) == moment.astimezone().date()
    assert shift_day({}) == datetime.now(UTC).astimezone().date()


def test_follows_medrad(agent):
    tracker, medrad, events = agent
    assert tracker.poll_state() and tracker.sampling and events[-1] == "state"
    assert tracker.sample_once() == "excel"
    medrad.answer = OFF
    tracker.poll_state()
    assert not tracker.sampling


def test_offline_keeps_tracking_and_queues(agent):
    tracker, medrad, events = agent
    tracker.poll_state()
    medrad.answer = ServerError("no network")
    assert tracker.poll_state() and tracker.sampling and events[-1] == "offline"
    fill(tracker)
    medrad.fail_upload = ServerError("no network")
    sent, queued = tracker.flush()
    assert sent == 0 and queued >= 1 and medrad.uploads == []
    medrad.fail_upload = None
    sent, queued = tracker.flush()
    assert sent >= 1 and queued == 0 and medrad.uploads[-1][1] == [tracker.day]
    assert tracker.flush() == (0, 0)


def test_signed_out_stops(agent):
    tracker, medrad, events = agent
    medrad.answer = AuthExpired("signed out")
    assert tracker.poll_state() is False and events[-1] == "auth_lost"


def test_nothing_sent_without_desktop_activity(agent):
    tracker, medrad, _ = agent
    medrad.answer = dict(ON, features={"desktop_activity": False, "screen_view": True})
    tracker.poll_state()
    assert not tracker.sampling and tracker.flush() == (0, 0)
