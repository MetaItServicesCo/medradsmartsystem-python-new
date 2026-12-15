"""Keyboard and mouse activity counting.

This module observes global input so the timesheet can tell *actively working*
from *present but idle* — someone reading a long document with the laptop
unlocked looks identical to someone who walked away, until you measure input.

It counts events. It never records **what** was typed.

That distinction is the whole design, not a nicety. The keyboard callback is
handed the actual key by the OS hook; it increments a counter and returns
without ever reading, storing, comparing, or logging the key value. There is no
code path here that can reconstruct a keystroke, a word, or a password — by
construction, not by policy. Logging keystroke content would break the privacy
promise the project makes to employees and is not needed to produce a timesheet.

A global input hook is a heavier tool than the rest of the agent: it raises
antivirus false positives more often, and on macOS it needs Accessibility
permission. Those are deployment costs documented in the README, not reasons to
capture more than counts.
"""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ActivitySnapshot:
    """Input counted during one sampling interval. Counts only — no content."""

    keys: int = 0
    clicks: int = 0
    scrolls: int = 0
    mouse_px: int = 0

    @property
    def any_input(self) -> bool:
        return bool(self.keys or self.clicks or self.scrolls or self.mouse_px)


class ActivityCounter:
    """Accumulates global input event counts between reads.

    pynput runs its listeners on their own threads, so every counter mutation is
    guarded by a lock and reads are atomic snapshots. `snapshot()` returns the
    counts since the previous call and resets them, which lines up with the
    agent taking one sample per interval.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._keys = 0
        self._clicks = 0
        self._scrolls = 0
        self._mouse_px = 0.0
        self._last_pos: tuple[int, int] | None = None
        self._keyboard_listener = None
        self._mouse_listener = None
        self._running = False

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> bool:
        """Begin listening. Returns False if the platform refused the hook
        (e.g. missing macOS permission) — the agent then runs without intensity
        metrics rather than failing to track at all."""
        if self._running:
            return True
        try:
            from pynput import keyboard, mouse

            self._keyboard_listener = keyboard.Listener(on_press=self._on_press)
            self._mouse_listener = mouse.Listener(
                on_move=self._on_move, on_click=self._on_click, on_scroll=self._on_scroll
            )
            self._keyboard_listener.start()
            self._mouse_listener.start()
            self._running = True
            log.info("activity counter started")
            return True
        except Exception as exc:
            log.warning("activity counter unavailable, continuing without it: %s", exc)
            self._teardown()
            return False

    def stop(self) -> None:
        self._teardown()

    def _teardown(self) -> None:
        for listener in (self._keyboard_listener, self._mouse_listener):
            if listener is not None:
                try:
                    listener.stop()
                except Exception:
                    pass
        self._keyboard_listener = None
        self._mouse_listener = None
        self._running = False

    # -- callbacks (run on pynput's threads) -------------------------------
    #
    # These are deliberately blind. `_on_press` receives the key and does not
    # look at it. Keep it that way.

    def _on_press(self, _key: object) -> None:
        with self._lock:
            self._keys += 1

    def _on_click(self, _x: int, _y: int, _button: object, pressed: bool) -> None:
        if pressed:  # count the press, not the release, so one click is one count
            with self._lock:
                self._clicks += 1

    def _on_scroll(self, _x: int, _y: int, _dx: int, _dy: int) -> None:
        with self._lock:
            self._scrolls += 1

    def _on_move(self, x: int, y: int) -> None:
        # Accumulate travel distance rather than raw event count: it is a
        # steadier signal and does not depend on the OS's move-event frequency.
        with self._lock:
            if self._last_pos is not None:
                dx = x - self._last_pos[0]
                dy = y - self._last_pos[1]
                self._mouse_px += math.hypot(dx, dy)
            self._last_pos = (x, y)

    # -- read --------------------------------------------------------------

    def snapshot(self) -> ActivitySnapshot:
        """Return counts since the last snapshot and reset them."""
        with self._lock:
            snap = ActivitySnapshot(
                keys=self._keys,
                clicks=self._clicks,
                scrolls=self._scrolls,
                mouse_px=int(self._mouse_px),
            )
            self._keys = 0
            self._clicks = 0
            self._scrolls = 0
            self._mouse_px = 0.0
            # Keep _last_pos: distance is measured across intervals, not reset
            # to zero at each read.
        return snap
