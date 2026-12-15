"""One running copy per Windows user.

The running copy listens on a random localhost port and writes the port and a
random secret into the user's own app folder. A second launch (a pairing link,
the installer, a double-click) reads them, hands its message over and exits.
Another Windows user cannot read that folder, so cannot reach this copy.

Messages: "show", "quit", or "link <medrad-agent://...>".
"""

from __future__ import annotations

import json
import logging
import secrets
import socket
import threading
from collections.abc import Callable
from pathlib import Path

from .config import INSTANCE_FILE

log = logging.getLogger(__name__)


def send(message: str, path: Path = INSTANCE_FILE, timeout: float = 2.0) -> bool:
    """Hand a message to the running copy. False if there is none."""
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
        with socket.create_connection(("127.0.0.1", int(info["port"])), timeout=timeout) as conn:
            conn.sendall(f"{info['secret']}\n{message}\n".encode())
            return conn.recv(8) == b"ok"
    except (OSError, ValueError, KeyError):
        return False


class Listener:
    """Accepts messages for the running copy and passes them to `on_message` (on its own thread)."""

    def __init__(self, on_message: Callable[[str], None], path: Path = INSTANCE_FILE) -> None:
        self.on_message = on_message
        self.path = path
        self.secret = secrets.token_hex(16)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"port": self.port, "secret": self.secret}), encoding="utf-8")
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.settimeout(2.0)
                    data = b""
                    while data.count(b"\n") < 2 and len(data) < 4096:
                        chunk = conn.recv(1024)
                        if not chunk:
                            break
                        data += chunk
                    secret, _, rest = data.decode(errors="ignore").partition("\n")
                    if not secrets.compare_digest(secret, self.secret):
                        continue
                    conn.sendall(b"ok")
                    self.on_message(rest.strip())
                except OSError as exc:
                    log.debug("instance message failed: %s", exc)

    def close(self) -> None:
        try:
            self.sock.close()
        finally:
            try:
                if json.loads(self.path.read_text(encoding="utf-8")).get("port") == self.port:
                    self.path.unlink()
            except (OSError, ValueError):
                pass
