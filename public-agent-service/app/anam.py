"""A short-lived Anam session token, so the browser can show the avatar without ever seeing our key.

llmId CUSTOMER_CLIENT_V1 switches Anam's own AI off: the avatar only speaks the
text our agent gives it.
"""
from __future__ import annotations

from typing import Any

import httpx

from app.config import settings


class AnamError(Exception):
    pass


def token_request() -> dict[str, Any]:
    persona: dict[str, Any] = {
        "name": settings.PUBLIC_AGENT_NAME,
        "avatarId": settings.ANAM_AVATAR_ID.strip(),
        "voiceId": settings.ANAM_VOICE_ID.strip(),
        "llmId": "CUSTOMER_CLIENT_V1",
        "maxSessionLengthSeconds": settings.ANAM_MAX_SESSION_SECONDS,
    }
    if settings.ANAM_LANGUAGE_CODE.strip():
        persona["languageCode"] = settings.ANAM_LANGUAGE_CODE.strip()
    if settings.ANAM_AVATAR_MODEL.strip():
        persona["avatarModel"] = settings.ANAM_AVATAR_MODEL.strip()
    # The token is only good for starting one session within two minutes.
    return {"personaConfig": persona, "expiresInSeconds": 120, "maxSessions": 1}


async def session_token() -> str:
    url = settings.ANAM_API_URL.rstrip("/") + "/v1/auth/session-token"
    headers = {"Authorization": f"Bearer {settings.ANAM_API_KEY.strip()}"}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(url, json=token_request(), headers=headers)
    except httpx.HTTPError as exc:
        raise AnamError(f"Anam unreachable: {type(exc).__name__}") from exc
    if response.status_code != 200:
        # Anam's message, never our key: the key is only in the request header.
        raise AnamError(f"Anam refused the session ({response.status_code}): {response.text[:200]}")
    token = (response.json() or {}).get("sessionToken")
    if not isinstance(token, str) or not token:
        raise AnamError("Anam sent no session token")
    return token
