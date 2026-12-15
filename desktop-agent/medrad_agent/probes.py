"""Platform layer — the only OS-specific code in the agent.

Each probe answers three questions: what window is in front, is the workstation
locked, and how long since the last input. Everything above this module is
platform-independent.
"""

from __future__ import annotations

import logging
import os
import platform
import sys
from pathlib import Path

log = logging.getLogger(__name__)


class WindowsProbe:
    def __init__(self) -> None:
        import ctypes

        import psutil
        import win32gui
        import win32process

        self.ctypes = ctypes
        self.gui = win32gui
        self.proc = win32process
        self.psutil = psutil

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        self._LII = LASTINPUTINFO

    def active_window(self) -> tuple[str | None, str | None]:
        hwnd = self.gui.GetForegroundWindow()
        if not hwnd:
            return None, None
        title = self.gui.GetWindowText(hwnd)
        try:
            _, pid = self.proc.GetWindowThreadProcessId(hwnd)
            app = self.psutil.Process(pid).name().replace(".exe", "")
        except Exception:
            app = "unknown"
        return app, title

    def is_locked(self) -> bool:
        # When the workstation is locked the input desktop belongs to Winlogon,
        # so an ordinary user process can no longer open it.
        DESKTOP_READOBJECTS = 0x0001
        handle = self.ctypes.windll.user32.OpenInputDesktop(0, False, DESKTOP_READOBJECTS)
        if not handle:
            return True
        self.ctypes.windll.user32.CloseDesktop(handle)
        return False

    def idle_seconds(self) -> float:
        lii = self._LII()
        lii.cbSize = self.ctypes.sizeof(lii)
        self.ctypes.windll.user32.GetLastInputInfo(self.ctypes.byref(lii))
        millis = self.ctypes.windll.kernel32.GetTickCount() - lii.dwTime
        return millis / 1000.0


class MacProbe:
    def __init__(self) -> None:
        from AppKit import NSWorkspace
        from Quartz import (
            CGEventSourceSecondsSinceLastEventType,
            CGWindowListCopyWindowInfo,
            kCGEventSourceStateHIDSystemState,
            kCGNullWindowID,
            kCGWindowListOptionOnScreenOnly,
        )

        self.ws = NSWorkspace
        self._idle_fn = CGEventSourceSecondsSinceLastEventType
        self._hid = kCGEventSourceStateHIDSystemState
        self._winlist = CGWindowListCopyWindowInfo
        self._opts = kCGWindowListOptionOnScreenOnly
        self._null = kCGNullWindowID

    def active_window(self) -> tuple[str | None, str | None]:
        info = self.ws.sharedWorkspace().activeApplication() or {}
        app = info.get("NSApplicationName", "unknown")
        pid = info.get("NSApplicationProcessIdentifier")
        title = None
        # Needs Accessibility + Screen Recording permission, granted via MDM.
        try:
            for window in self._winlist(self._opts, self._null) or []:
                if window.get("kCGWindowOwnerPID") == pid and window.get("kCGWindowName"):
                    title = window["kCGWindowName"]
                    break
        except Exception:
            pass
        return app, title

    def is_locked(self) -> bool:
        try:
            from Quartz import CGSessionCopyCurrentDictionary

            session = CGSessionCopyCurrentDictionary()
            return bool(session and session.get("CGSSessionScreenIsLocked", 0))
        except Exception:
            return False

    def idle_seconds(self) -> float:
        return float(self._idle_fn(self._hid, 0xFFFFFFFF))  # kCGAnyInputEventType


class LinuxProbe:
    def __init__(self) -> None:
        import shutil
        import subprocess

        self.sp = subprocess
        if not shutil.which("xdotool"):
            raise RuntimeError("xdotool not installed (sudo apt install xdotool)")

    def _run(self, *args: str) -> str:
        try:
            return self.sp.check_output(args, text=True, timeout=3).strip()
        except Exception:
            return ""

    def active_window(self) -> tuple[str | None, str | None]:
        window_id = self._run("xdotool", "getactivewindow")
        if not window_id:
            return None, None
        title = self._run("xdotool", "getwindowname", window_id)
        pid = self._run("xdotool", "getwindowpid", window_id)
        app = "unknown"
        if pid:
            try:
                app = Path(f"/proc/{pid}/comm").read_text().strip()
            except Exception:
                pass
        return app, title

    def is_locked(self) -> bool:
        session_id = os.environ.get("XDG_SESSION_ID", "")
        if session_id:
            out = self._run("loginctl", "show-session", session_id, "-p", "LockedHint")
            if "=" in out:
                return out.split("=")[1].strip().lower() == "yes"
        return False

    def idle_seconds(self) -> float:
        out = self._run("xprintidle")
        return float(out) / 1000.0 if out.isdigit() else 0.0


def make_probe():
    system = platform.system()
    try:
        if system == "Windows":
            return WindowsProbe()
        if system == "Darwin":
            return MacProbe()
        return LinuxProbe()
    except Exception as exc:
        sys.exit(
            f"Cannot start tracker on {system}: {exc}\n"
            f"See agent/requirements.txt for the per-platform dependencies."
        )
