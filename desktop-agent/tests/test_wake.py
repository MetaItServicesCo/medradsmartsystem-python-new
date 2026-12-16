"""medrad-agent://wake after a check-in: look at once, or start tracking again."""
from types import SimpleNamespace

from medrad_agent.app import AgentApp


class _Thread:
    def __init__(self, alive):
        self.alive = alive

    def is_alive(self):
        return self.alive


def _app(screen="status", alive=True):
    calls = []
    app = SimpleNamespace(
        screen=screen, client="client",
        tracker=SimpleNamespace(poll_now=lambda: calls.append("poll_now")),
        tracker_thread=_Thread(alive),
        _start_tracking=lambda client: calls.append(("restart", client)),
        root=SimpleNamespace(deiconify=lambda: calls.append("show"), lift=lambda: None),
    )
    return app, calls


def test_running_tracker_looks_now_without_showing_the_window():
    app, calls = _app()
    AgentApp._wake(app)
    assert calls == ["poll_now"]


def test_stopped_tracker_is_started_again():
    app, calls = _app(alive=False)
    AgentApp._wake(app)
    assert calls == [("restart", "client")]


def test_waiting_on_the_person_shows_the_window():
    app, calls = _app(screen="consent")
    AgentApp._wake(app)
    assert calls == ["show"]
