"""HTTP client for MedRad's tracking device API (/api/v1/tracking/device/...).

Retry policy is the reason this file exists. A laptop moves between networks,
sleeps mid-request and sits behind captive portals; a failed upload is normal.

* transport failures and 5xx are retried with exponential backoff and jitter,
  so agents that lost the same office wifi don't come back in lockstep;
* 429 honours ``Retry-After``;
* 401 is never retried: the device was signed out, revoked, or the person's
  password changed. The only cure is signing in again;
* other 4xx are permanent.

Nothing here clears the local outbox; only a 2xx does that, in storage.py.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Sequence
from datetime import date
from typing import Any

import httpx

from . import __version__
from .config import API_PREFIX, HTTP_TIMEOUT_SEC, SERVER_URL

log = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})
MAX_ATTEMPTS = 4
BASE_BACKOFF_SEC = 1.0
MAX_BACKOFF_SEC = 30.0


class ServerError(RuntimeError):
    """The request failed; keep what is queued and try later."""


class AuthExpired(ServerError):
    """The device token is no longer valid. The person must sign in again."""


class PermanentError(ServerError):
    """MedRad refused this request and will refuse it again unchanged."""

    def __init__(self, message: str, status: int = 0, detail: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.detail = detail


class ServerClient:
    def __init__(self, server_url: str = SERVER_URL, token: str | None = None, timeout: float = HTTP_TIMEOUT_SEC) -> None:
        self.server_url = server_url.rstrip("/")
        self._client = httpx.Client(
            base_url=self.server_url + API_PREFIX,
            timeout=timeout,
            headers={"User-Agent": f"medrad-agent/{__version__}"},
        )
        self.token = token

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ServerClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def screen_socket_url(self) -> str:
        base = self.server_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
        return f"{base}{API_PREFIX}/ws/tracking/agent"

    # -- endpoints ---------------------------------------------------------

    def login(self, username: str, password: str, name: str, os_name: str) -> dict[str, Any]:
        """Sign this laptop in. The token is returned once; MedRad keeps only its hash."""
        payload = self._request(
            "POST",
            "/tracking/device/login",
            json={"username": username, "password": password, "kind": "desktop", "name": name, "os_name": os_name},
            auth=False,
        )
        self.token = payload["device_token"]
        return payload

    def pair(self, code: str, name: str, os_name: str) -> dict[str, Any]:
        """Connect this laptop with a one-time code shown in MedRad; no password involved."""
        payload = self._request(
            "POST", "/tracking/device/pair", json={"code": code, "name": name, "os_name": os_name}, auth=False,
        )
        self.token = payload["device_token"]
        return payload

    def state(self) -> dict[str, Any]:
        """What MedRad says now: checked in or not, consent needed or not, and should_track."""
        return self._request("GET", "/tracking/device/state")

    def consent(self, version: str) -> dict[str, Any]:
        return self._request("POST", "/tracking/device/consent", json={"version": version})

    def upload_blocks(self, blocks: list[dict], days: Sequence[date] = ()) -> dict[str, Any]:
        """Upload the complete view of `days`: blocks MedRad no longer receives for
        those days are removed, so a re-segmented day converges."""
        return self._request(
            "POST",
            "/tracking/device/activity",
            json={"blocks": blocks, "days": [d.isoformat() for d in days]},
        )

    def logout(self) -> None:
        self._request("POST", "/tracking/device/logout")
        self.token = None

    # -- transport ---------------------------------------------------------

    def _request(self, method: str, path: str, *, json: dict | None = None, auth: bool = True) -> dict[str, Any]:
        headers: dict[str, str] = {}
        if auth:
            if not self.token:
                raise AuthExpired("not signed in")
            headers["Authorization"] = f"Bearer {self.token}"

        last_error: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.request(method, path, json=json, headers=headers)
            except httpx.TransportError as exc:
                last_error = exc
                if attempt == MAX_ATTEMPTS:
                    break
                self._sleep_before_retry(attempt, reason=type(exc).__name__, path=path)
                continue

            if response.status_code == 401:
                raise AuthExpired(_detail(response) or "This laptop is signed out.")

            if response.status_code in RETRYABLE_STATUS and attempt < MAX_ATTEMPTS:
                self._sleep_before_retry(
                    attempt, reason=str(response.status_code), path=path, retry_after=response.headers.get("Retry-After"),
                )
                continue

            if response.is_success:
                if not response.content:
                    return {}
                try:
                    return response.json()
                except ValueError:
                    # A proxy page while MedRad restarts, say: not an answer, try later.
                    raise ServerError(f"MedRad gave an unexpected answer ({response.status_code})") from None

            detail = _detail(response)
            raise PermanentError(detail or f"{method} {path} failed: {response.status_code}", response.status_code, detail)

        raise ServerError(f"Cannot reach MedRad ({last_error})")

    @staticmethod
    def _sleep_before_retry(attempt: int, *, reason: str, path: str, retry_after: str | None = None) -> None:
        if retry_after and retry_after.isdigit():
            delay = min(float(retry_after), MAX_BACKOFF_SEC)
        else:
            delay = min(BASE_BACKOFF_SEC * (2 ** (attempt - 1)), MAX_BACKOFF_SEC)
            # Jitter keeps agents from retrying in lockstep; scheduling noise, not a secret.
            delay += random.uniform(0, delay * 0.3)  # noqa: S311
        log.warning("retrying %s in %.1fs (attempt %d/%d, reason=%s)", path, delay, attempt, MAX_ATTEMPTS, reason)
        time.sleep(delay)


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail", "")
    except Exception:
        return response.text[:200]
    return detail if isinstance(detail, str) else str(detail)[:200]
