"""Live screen streaming for the desktop tracker.

While the person is checked in, this holds a WebSocket open to MedRad. It
captures **nothing** until the server says an admin is actually watching (a start
signal, sent when the first viewer connects); then it grabs the screen the viewer
picked (the main one unless told otherwise), JPEG-encodes a downscaled frame a few times a second, and pushes it. On the stop
signal it goes idle again. So a screen is only ever captured while someone is
looking, and only while the person is checked in.

Everything heavy (websockets, Pillow) is imported lazily so the rest of the agent
still runs on a machine or a test box that doesn't have them.
"""

from __future__ import annotations

import io
import json
import logging
import threading
import time

log = logging.getLogger(__name__)

MAX_WIDTH = 1280  # downscale wide screens; plenty to see what's happening
JPEG_QUALITY = 45  # small frames beat crisp ones over a relay
FPS = 3
RETRY_SECONDS = 5


class ScreenStreamer(threading.Thread):
    """Runs while the person is checked in, on its own daemon thread."""

    def __init__(self, ws_url: str, token: str) -> None:
        super().__init__(daemon=True)
        self._ws_url = ws_url  # MedRad's /api/v1/ws/tracking/agent
        self._token = token
        self._stop = threading.Event()
        self._viewing = threading.Event()  # set only while an admin is watching
        self._screen = 0  # which screen to send: 0 is the main one

    def request_stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        try:
            from websockets.exceptions import ConnectionClosed
            from websockets.sync.client import connect
        except Exception:  # noqa: BLE001
            log.info("websockets not installed; live screen view disabled")
            return

        _match_screen_grabber_dpi()
        headers = {"Authorization": f"Bearer {self._token}"}
        last_problem = None
        while not self._stop.is_set():
            try:
                with connect(self._ws_url, additional_headers=headers, open_timeout=10) as ws:
                    if last_problem is not None:
                        log.info("screen view connection restored")
                    last_problem = None
                    self._pump(ws, ConnectionClosed)
            except Exception as exc:  # noqa: BLE001 — connection issues are normal; retry
                if self._stop.is_set():
                    break
                problem = f"{type(exc).__name__}: {exc}"
                if problem != last_problem:  # once per new reason, not every few seconds
                    log.info("screen view not connected: %s", problem)
                    last_problem = problem
                self._stop.wait(RETRY_SECONDS)

    def _pump(self, ws, connection_closed: type[Exception]) -> None:
        """One connection: interleave draining control messages with sending
        frames, on this one thread — no second socket, no lock."""
        interval = 1.0 / FPS
        next_frame = 0.0
        self._screen = 0  # the server assumes the main screen on every new connection
        reported = None
        while not self._stop.is_set():
            try:
                msg = ws.recv(timeout=0.05)
                self._on_control(msg)
            except TimeoutError:
                pass
            except connection_closed:
                return

            if not self._viewing.is_set():
                self._stop.wait(0.05)
                continue

            now = time.monotonic()
            if now < next_frame:
                time.sleep(min(0.02, next_frame - now))
                continue
            screens = list_screens()
            try:
                if len(screens) != reported:
                    ws.send(json.dumps({"screens": len(screens)}))
                    reported = len(screens)
            except connection_closed:
                return
            frame = _capture_jpeg(screens, self._screen)
            if frame is not None:
                try:
                    ws.send(frame)
                except connection_closed:
                    return
            next_frame = time.monotonic() + interval

    def _on_control(self, msg: str | bytes) -> None:
        text = msg.decode(errors="ignore") if isinstance(msg, bytes) else msg
        try:
            data = json.loads(text)
        except ValueError:
            return
        cmd = data.get("cmd") if isinstance(data, dict) else None
        if cmd == "start":
            self._viewing.set()
        elif cmd == "stop":
            self._viewing.clear()
        elif cmd == "screen":
            index = data.get("index")
            if isinstance(index, int) and not isinstance(index, bool) and index >= 0:
                self._screen = index


def _match_screen_grabber_dpi() -> None:
    """Pillow grabs in physical pixels (per-monitor DPI aware); list the screens the
    same way on this thread, or a scaled second screen would be cropped wrong."""
    try:
        import ctypes

        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-3))  # PER_MONITOR_AWARE
    except Exception:  # noqa: BLE001 - not Windows or older Windows
        pass


def list_screens() -> list[tuple[int, int, int, int]]:
    """Each screen's (left, top, right, bottom) on the desktop: the main one first,
    then the others left to right. Empty if they can't be listed."""
    try:
        import win32api

        found = []
        for handle, _dc, rect in win32api.EnumDisplayMonitors():
            is_main = bool(win32api.GetMonitorInfo(handle)["Flags"] & 1)  # MONITORINFOF_PRIMARY
            found.append((not is_main, rect[0], rect[1], tuple(rect)))
        return [entry[3] for entry in sorted(found)]
    except Exception:  # noqa: BLE001
        return []


def _capture_jpeg(screens: list[tuple[int, int, int, int]], index: int) -> bytes | None:
    try:
        from PIL import ImageGrab
    except Exception:  # noqa: BLE001
        return None
    try:
        if 0 < index < len(screens):
            img = ImageGrab.grab(bbox=screens[index], all_screens=True)
        else:
            img = ImageGrab.grab()  # the main screen, also when the picked one was unplugged
        if img.width > MAX_WIDTH:
            height = round(img.height * MAX_WIDTH / img.width)
            img = img.resize((MAX_WIDTH, height))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=JPEG_QUALITY)
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001 — a failed grab must not kill the session
        log.debug("screen capture failed: %s", exc)
        return None
