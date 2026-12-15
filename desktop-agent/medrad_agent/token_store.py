"""The device token, kept between restarts so the app works after a reboot.

On Windows it is encrypted with DPAPI for the signed-in Windows user, so the
file is useless copied to another account or machine. MedRad can revoke the
token at any time (Who is tracked -> revoke), and it stops working when the
person's password changes.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from .config import TOKEN_FILE

log = logging.getLogger(__name__)


def _protect(data: bytes) -> bytes:
    if sys.platform == "win32":
        import win32crypt  # pywin32

        return win32crypt.CryptProtectData(data, "MedRad Agent", None, None, None, 0)
    return data


def _unprotect(data: bytes) -> bytes:
    if sys.platform == "win32":
        import win32crypt

        return win32crypt.CryptUnprotectData(data, None, None, None, 0)[1]
    return data


def save(token: str, path: Path = TOKEN_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_protect(token.encode()))
    if sys.platform != "win32":
        os.chmod(path, 0o600)


def load(path: Path = TOKEN_FILE) -> str | None:
    try:
        return _unprotect(path.read_bytes()).decode() or None
    except FileNotFoundError:
        return None
    except Exception as exc:  # noqa: BLE001 - a damaged file means signing in again, not a crash
        log.warning("saved sign-in unreadable, signing in again: %s", exc)
        return None


def clear(path: Path = TOKEN_FILE) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
