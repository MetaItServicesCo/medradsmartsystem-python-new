"""MedRad's address and the medrad-agent:// pairing link.

The link MedRad's "Connect this laptop" button opens looks like
    medrad-agent://pair?server=https%3A%2F%2Fmedrad.example.com&code=ABCD-2345
It only fills in the pairing screen; the person still presses Connect, so a link
from anywhere else cannot connect the laptop to another server unnoticed.

medrad-agent://wake, opened by MedRad after a check-in, only starts the app (or
has it ask MedRad at once); it carries nothing.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .config import SERVER_FILE, SERVER_URL

SCHEME = "medrad-agent"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def normalize_server(value: str) -> str | None:
    """https://host[:port] (http only for this machine), or None if it is not a usable address."""
    text = (value or "").strip()
    if not text:
        return None
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        port = parts.port  # raises on a malformed port
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        return None
    if parts.scheme == "http" and host not in _LOCAL_HOSTS:
        return None  # activity and screens never travel unencrypted
    if parts.scheme not in ("http", "https"):
        return None
    netloc = f"[{host}]" if ":" in host else host
    if port:
        netloc += f":{port}"
    return f"{parts.scheme}://{netloc}{parts.path.rstrip('/')}"


def parse_link(link: str) -> dict[str, str] | None:
    """{"code": ..., "server": ...} from a pairing link, or None if it is not one."""
    try:
        parts = urlsplit((link or "").strip())
    except ValueError:
        return None
    if parts.scheme.lower() != SCHEME:
        return None
    action = (parts.netloc or parts.path.strip("/")).lower()
    if action != "pair":
        return None
    query = parse_qs(parts.query)
    code = (query.get("code") or [""])[0].strip()[:32]
    server = normalize_server((query.get("server") or [""])[0]) or ""
    return {"code": code, "server": server}


def is_wake_link(link: str) -> bool:
    """medrad-agent://wake, which MedRad opens after a check-in on this computer."""
    try:
        parts = urlsplit((link or "").strip())
    except ValueError:
        return False
    return parts.scheme.lower() == SCHEME and (parts.netloc or parts.path.strip("/")).lower() == "wake"


def saved_server(path: Path = SERVER_FILE) -> str:
    try:
        return normalize_server(path.read_text(encoding="utf-8")) or ""
    except OSError:
        return normalize_server(SERVER_URL) or ""


def save_server(server: str, path: Path = SERVER_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(server, encoding="utf-8")
