"""Screen view: which screen is captured, and what the agent tells MedRad."""
import json
import sys
import types

from PIL import Image, ImageGrab

from medrad_agent import screen


def test_screens_main_first_then_left_to_right(monkeypatch):
    rects = {1: (-1920, 0, 0, 1080), 2: (0, 0, 2560, 1440), 3: (2560, 0, 4480, 1080)}
    fake = types.SimpleNamespace(
        EnumDisplayMonitors=lambda: [(3, None, rects[3]), (1, None, rects[1]), (2, None, rects[2])],
        GetMonitorInfo=lambda handle: {"Flags": 1 if handle == 2 else 0},
    )
    monkeypatch.setitem(sys.modules, "win32api", fake)
    assert screen.list_screens() == [rects[2], rects[1], rects[3]]


def test_screens_unknown_when_they_cannot_be_listed(monkeypatch):
    monkeypatch.setitem(sys.modules, "win32api", None)  # import fails
    assert screen.list_screens() == []


def _record_grabs(monkeypatch):
    calls = []

    def grab(**kwargs):
        calls.append(kwargs)
        return Image.new("RGB", (1920, 1080))

    monkeypatch.setattr(ImageGrab, "grab", grab)
    return calls


def test_capture_the_picked_screen(monkeypatch):
    calls = _record_grabs(monkeypatch)
    screens = [(0, 0, 1920, 1080), (-1920, 0, 0, 1080)]
    assert screen._capture_jpeg(screens, 1)
    assert calls == [{"bbox": (-1920, 0, 0, 1080), "all_screens": True}]


def test_main_screen_and_unplugged_screen_capture_as_before(monkeypatch):
    calls = _record_grabs(monkeypatch)
    screens = [(0, 0, 1920, 1080)]
    assert screen._capture_jpeg(screens, 0)
    assert screen._capture_jpeg(screens, 1)  # the second screen was unplugged
    assert screen._capture_jpeg([], 1)  # screens could not be listed
    assert calls == [{}, {}, {}]


def test_control_messages():
    streamer = screen.ScreenStreamer("ws://x", "t")
    streamer._on_control('{"cmd":"start"}')
    assert streamer._viewing.is_set()
    streamer._on_control('{"cmd": "screen", "index": 1}')
    assert streamer._screen == 1
    for nonsense in ('{"cmd": "screen", "index": -1}', '{"cmd": "screen", "index": true}',
                     '{"cmd": "screen", "index": "2"}', "not json", "[]"):
        streamer._on_control(nonsense)
    assert streamer._screen == 1
    streamer._on_control(b'{"cmd":"stop"}')
    assert not streamer._viewing.is_set()


class _Closed(Exception):
    pass


class _FakeSocket:
    """Says start, then picks screen 2, then the connection drops."""

    def __init__(self, streamer):
        self.streamer = streamer
        self.inbox = ['{"cmd":"start"}']
        self.sent = []

    def recv(self, timeout):
        if self.inbox:
            return self.inbox.pop(0)
        frames = [item for item in self.sent if isinstance(item, bytes)]
        if len(frames) == 2 and not self.streamer._screen:
            return '{"cmd": "screen", "index": 1}'
        if len(frames) >= 4:
            raise _Closed()
        raise TimeoutError()

    def send(self, item):
        self.sent.append(item)


def test_pump_reports_screens_once_and_follows_the_pick(monkeypatch):
    two = [(0, 0, 1920, 1080), (1920, 0, 3840, 1080)]
    monkeypatch.setattr(screen, "list_screens", lambda: two)
    captured = []
    monkeypatch.setattr(screen, "_capture_jpeg", lambda screens, index: captured.append(index) or b"jpg")
    monkeypatch.setattr(screen, "FPS", 1000)
    streamer = screen.ScreenStreamer("ws://x", "t")
    socket = _FakeSocket(streamer)
    streamer._pump(socket, _Closed)
    notes = [json.loads(item) for item in socket.sent if isinstance(item, str)]
    assert notes == [{"screens": 2}]
    assert captured[:2] == [0, 0] and captured[-1] == 1
