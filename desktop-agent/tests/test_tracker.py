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


def test_an_unexpected_error_does_not_stop_tracking(agent, monkeypatch):
    """Whatever goes wrong once, the loop carries on: the window would otherwise
    keep saying "Tracking" while nothing is checked, sent or streamed."""
    import threading

    from medrad_agent import tracker as tracker_module

    tracker, medrad, events = agent
    monkeypatch.setattr(tracker_module, "STATE_POLL_SEC", 0)
    monkeypatch.setattr(tracker_module, "_TICK_SEC", 0.01)
    monkeypatch.setattr(tracker_module, "_RECOVER_SEC", 0.01)
    calls = {"n": 0}

    def flaky_state():
        calls["n"] += 1
        if calls["n"] == 2:
            raise ValueError("something nobody expected")
        return ON

    medrad.state = flaky_state
    thread = threading.Thread(target=tracker.run, daemon=True)
    thread.start()
    deadline = datetime.now() + timedelta(seconds=5)
    while calls["n"] < 5 and datetime.now() < deadline:
        thread.join(0.02)
    tracker.request_stop()
    thread.join(2)
    assert calls["n"] >= 5, "the loop died after the unexpected error"
    assert "offline" in events


def test_a_web_page_instead_of_an_answer_is_offline_not_a_crash():
    import httpx

    from medrad_agent.api import ServerClient

    page = httpx.MockTransport(lambda request: httpx.Response(200, text="<html>MedRad is updating</html>"))
    client = ServerClient("https://medrad.example", token="trk_x")
    client._client = httpx.Client(base_url="https://medrad.example/api/v1", transport=page)
    with pytest.raises(ServerError):
        client.state()
