"""Live screen streaming for the desktop tracker.

While the person is checked in, this holds a WebSocket open to MedRad. It
captures **nothing** until the server says an admin is actually watching (a start
signal, sent when the first viewer connects); then it grabs the primary screen,
JPEG-encodes a downscaled frame a few times a second, and pushes it. On the stop
signal it goes idle again. So a screen is only ever captured while someone is
looking, and only while the person is checked in.

Everything heavy (websockets, Pillow) is imported lazily so the rest of the agent
still runs on a machine or a test box that doesn't have them.
"""

from __future__ import annotations

import io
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

    def request_stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        try:
            from websockets.exceptions import ConnectionClosed
            from websockets.sync.client import connect
        except Exception:  # noqa: BLE001
            log.info("websockets not installed; live screen view disabled")
            return

        headers = {"Authorization": f"Bearer {self._token}"}
        while not self._stop.is_set():
            try:
                with connect(self._ws_url, additional_headers=headers, open_timeout=10) as ws:
                    self._pump(ws, ConnectionClosed)
            except Exception as exc:  # noqa: BLE001 — connection issues are normal; retry
                if self._stop.is_set():
                    break
                log.debug("screen stream connect failed: %s", exc)
                self._stop.wait(RETRY_SECONDS)

    def _pump(self, ws, connection_closed: type[Exception]) -> None:
        """One connection: interleave draining control messages with sending
        frames, on this one thread — no second socket, no lock."""
        interval = 1.0 / FPS
        next_frame = 0.0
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
            frame = _capture_jpeg()
            if frame is not None:
                try:
                    ws.send(frame)
                except connection_closed:
                    return
            next_frame = time.monotonic() + interval

    def _on_control(self, msg: str | bytes) -> None:
        text = msg.decode(errors="ignore") if isinstance(msg, bytes) else msg
        if '"start"' in text:
            self._viewing.set()
        elif '"stop"' in text:
            self._viewing.clear()


def _capture_jpeg() -> bytes | None:
    try:
        from PIL import ImageGrab
    except Exception:  # noqa: BLE001
        return None
    try:
        img = ImageGrab.grab()  # primary screen
        if img.width > MAX_WIDTH:
            height = round(img.height * MAX_WIDTH / img.width)
            img = img.resize((MAX_WIDTH, height))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=JPEG_QUALITY)
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001 — a failed grab must not kill the session
        log.debug("screen capture failed: %s", exc)
        return None
