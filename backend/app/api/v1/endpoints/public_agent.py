"""The AI assistant on the public website: chat and video avatar.

No sign-in. The thinking is done by the website agent service
(public-agent-service, private network, internal key); this file keeps each
visitor's chat in Redis, applies the limits and starts the avatar. It writes
nothing to the database: the name and contact details a visitor gives are kept
only with their chat in Redis, gone 5 minutes after the last message.

Switched on and configured in the service's own settings; when the service is
off or unreachable every route here says the assistant is unavailable.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
import redis
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import settings
from app.utils.rate_limit import enforce_rate_limit, request_ip

logger = logging.getLogger(__name__)
router = APIRouter()

SERVICE_URL = os.getenv("PUBLIC_AGENT_SERVICE_URL", "http://public_agent:8300").rstrip("/")
SESSION_SECONDS = 5 * 60             # a chat is forgotten 5 minutes after its last message
MAX_MESSAGES = 30                    # per chat
MAX_VIDEO_STARTS = 3                 # per chat
HISTORY_TURNS = 12                   # turns sent to the agent with each message (fewer tokens a minute)
UNAVAILABLE = "The assistant is not available right now."
EXPIRED = "This chat has ended. Please start a new one."
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")

_health: dict[str, Any] = {"at": 0.0, "value": None}
# One pooled client for the streamed answers; the read timeout is per piece, not the whole answer.
_stream_client = httpx.Client(timeout=httpx.Timeout(40, connect=3))


class SessionIn(BaseModel):
    session_id: str = Field(min_length=20, max_length=64)


class ChatIn(SessionIn):
    message: str = Field(min_length=1, max_length=1000)
    spoken: bool = False


# ------------------------------------------------------------------ plumbing

def _redis() -> redis.Redis:
    return redis.Redis.from_url(settings.REDIS_URL, decode_responses=True, socket_timeout=1, socket_connect_timeout=1)


def _key(session_id: str) -> str:
    return "medrad:public-agent:session:" + hashlib.sha256(session_id.encode()).hexdigest()


def _video_key() -> str:
    return "medrad:public-agent:video-seconds:" + datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _service_health() -> dict[str, Any]:
    """What the agent service can do now; asked at most every 30 seconds."""
    if _health["value"] is not None and time.time() - _health["at"] < 30:
        return _health["value"]
    try:
        value = httpx.get(f"{SERVICE_URL}/health", timeout=3).json()
    except (httpx.HTTPError, ValueError):
        value = {}
    if not settings.ASSISTANT_INTERNAL_KEY.strip():
        value = {}
    _health.update(at=time.time(), value=value)
    return value


def _call(path: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
    try:
        response = httpx.post(f"{SERVICE_URL}{path}", json=body, timeout=timeout,
                              headers={"X-Internal-Key": settings.ASSISTANT_INTERNAL_KEY})
    except httpx.HTTPError as exc:
        logger.warning("Website agent unreachable: %s", type(exc).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE) from exc
    if response.status_code != 200:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE if response.status_code != 502 else 502,
                            "The video assistant could not start." if path.endswith("avatar-token") else UNAVAILABLE)
    return response.json()


def _load(store: redis.Redis, session_id: str) -> dict[str, Any]:
    raw = store.get(_key(session_id))
    if not raw:
        raise HTTPException(status.HTTP_404_NOT_FOUND, EXPIRED)
    return json.loads(raw)


def _save(store: redis.Redis, session_id: str, chat: dict[str, Any]) -> None:
    store.set(_key(session_id), json.dumps(chat), ex=SESSION_SECONDS)


def _store() -> redis.Redis:
    store = _redis()
    try:
        store.ping()
    except redis.RedisError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE) from exc
    return store


def _limit(request: Request, bucket: str, limit: int, window: int) -> None:
    enforce_rate_limit(bucket=f"public-agent-{bucket}", identity=request_ip(request), limit=limit,
                       window_seconds=window, message="Too many messages. Please wait a moment and try again.")


def _has_card_number(text: str) -> bool:
    for match in _CARD.finditer(text):
        digits = [int(d) for d in re.sub(r"\D", "", match.group())][::-1]
        if sum(d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2) for i, d in enumerate(digits)) % 10 == 0:
            return True
    return False


# ------------------------------------------------------------------ routes

@router.get("/status")
def agent_status(request: Request) -> dict[str, Any]:
    """Whether the widget should show at all, and whether video is on."""
    _limit(request, "status", 60, 60)
    health = _service_health()
    return {"enabled": bool(health.get("chat")), "video": bool(health.get("video")), "name": health.get("name") or "Assistant"}


@router.post("/session")
def start_session(request: Request) -> dict[str, Any]:
    _limit(request, "session", 10, 3600)
    health = _service_health()
    if not health.get("chat"):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE)
    session_id = secrets.token_urlsafe(24)
    _save(_store(), session_id, {"history": [], "contact": {}, "consent": "none",
                                 "messages": 0, "video_starts": 0, "video": None})
    return {"session_id": session_id, "name": health.get("name") or "Assistant", "video": bool(health.get("video"))}


@router.post("/chat")
def chat(payload: ChatIn, request: Request) -> StreamingResponse:
    """The answer as Server-Sent Events while it is written: "delta" events, then one "done"."""
    _limit(request, "chat", 20, 60)
    store = _store()
    chat_state = _load(store, payload.session_id)
    if chat_state["messages"] >= MAX_MESSAGES:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "This chat has reached its limit. Please start a new one.")
    message = " ".join(payload.message.split())
    if not message:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Type a message first.")
    if _has_card_number(message):
        # Never stored and never sent to the agent or its AI provider.
        card = "Please don't share card numbers here. I can't take payments, and this chat isn't the place for them."
        return _events(iter([_sse("delta", {"text": card}), _sse("done", {"consent": None})]))
    body = {"message": message, "spoken": payload.spoken, "history": chat_state["history"][-HISTORY_TURNS:],
            "contact": chat_state["contact"], "consent": chat_state["consent"],
            "messages": chat_state["messages"], "escalated": bool(chat_state.get("escalation")),
            # Each topic's message numbers (chats from before this change kept one number).
            "asked": {k: (v if isinstance(v, list) else [v])[-10:] for k, v in chat_state.get("asked", {}).items()}}
    try:
        upstream = _stream_client.send(_stream_client.build_request(
            "POST", f"{SERVICE_URL}/internal/v1/chat", json=body,
            headers={"X-Internal-Key": settings.ASSISTANT_INTERNAL_KEY}), stream=True)
    except httpx.HTTPError as exc:
        logger.warning("Website agent unreachable: %s", type(exc).__name__)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE) from exc
    if upstream.status_code != 200:
        upstream.close()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE)

    def relay():
        answer, done = [], {}
        try:
            for line in upstream.iter_lines():
                if not line:
                    continue
                event = json.loads(line)
                if event.get("type") == "delta":
                    answer.append(event["text"])
                    yield _sse("delta", {"text": event["text"]})
                elif event.get("type") == "done":
                    done = event
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Website agent stream broke: %s", type(exc).__name__)
        finally:
            upstream.close()
        if not answer:
            yield _sse("delta", {"text": UNAVAILABLE})
        _remember(store, payload, message, "".join(answer).strip(), done)
        yield _sse("done", {"consent": None})  # no contact permission buttons: no leads are stored

    return _events(relay())


def _remember(store: redis.Redis, payload: ChatIn, message: str, answer: str, done: dict[str, Any]) -> None:
    """Save the turn, the details the agent saved (with the chat only) and the escalation flag.
    Re-read first: the stream took a while."""
    try:
        chat_state = _load(store, payload.session_id)
    except HTTPException:
        return
    saved = done.get("saved") or {}
    for field in ("name", "email", "phone", "company", "role", "team_size", "needs"):
        if isinstance(saved.get(field), str) and saved[field]:
            chat_state["contact"][field] = saved[field][:320]
    asked, topics = done.get("asked"), chat_state.setdefault("asked", {})
    if isinstance(asked, str) and asked and (asked[:40] in topics or len(topics) < 10):
        # What the agent asked the visitor about, and at which messages: it paces its questions and never repeats one.
        times = topics.get(asked[:40], [])
        times = times if isinstance(times, list) else [times]
        topics[asked[:40]] = (times + [chat_state["messages"]])[-10:]
    escalate = done.get("escalate") or {}
    if escalate and not chat_state.get("escalation"):
        # The escalation-to-a-person flag: raised once per chat, kept with the chat and logged for the team.
        reason, kind = str(escalate.get("reason") or "")[:200], str(escalate.get("kind") or "no_answer")[:40]
        chat_state["escalation"] = {"kind": kind, "reason": reason,
                                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        logger.warning("Website chat escalated to a person: chat %s, %s: %s",
                       hashlib.sha256(payload.session_id.encode()).hexdigest()[:12], kind.replace("_", " "), reason)
    chat_state["history"] += [{"role": "user", "text": ("(spoken) " if payload.spoken else "") + message},
                              {"role": "assistant", "text": answer}]
    chat_state["messages"] += 1
    _save(store, payload.session_id, chat_state)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _events(stream) -> StreamingResponse:
    # Same headers as the staff assistant's stream, so proxies pass each piece on at once.
    return StreamingResponse(stream, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/avatar/start")
def avatar_start(payload: SessionIn, request: Request) -> dict[str, Any]:
    """A one-use Anam token for this chat, within the daily video minutes."""
    _limit(request, "avatar", 6, 3600)
    health = _service_health()
    if not health.get("video"):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Video is not available right now. You can keep chatting here.")
    store = _store()
    chat_state = _load(store, payload.session_id)
    if chat_state["video_starts"] >= MAX_VIDEO_STARTS:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Video can't be started again in this chat. You can keep chatting here.")
    _end_video(store, chat_state)
    reserve = int(health.get("max_video_seconds") or 300)
    cap = int(health.get("daily_video_minutes") or 0) * 60
    key = _video_key()
    used = store.incrby(key, reserve)
    store.expire(key, 2 * 86400)
    if used > cap:
        store.decrby(key, reserve)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Video is resting for today. You can keep chatting here.")
    try:
        token = _call("/internal/v1/avatar-token", {}, timeout=20)["session_token"]
    except HTTPException:
        store.decrby(key, reserve)
        raise
    chat_state["video_starts"] += 1
    chat_state["video"] = {"started": time.time(), "reserved": reserve, "key": key}
    _save(store, payload.session_id, chat_state)
    return {"session_token": token, "max_seconds": reserve}


@router.post("/avatar/end")
def avatar_end(payload: SessionIn, request: Request) -> dict[str, bool]:
    """Video closed: give back the minutes it didn't use."""
    _limit(request, "avatar-end", 20, 3600)
    store = _store()
    chat_state = _load(store, payload.session_id)
    _end_video(store, chat_state)
    _save(store, payload.session_id, chat_state)
    return {"ok": True}


def _end_video(store: redis.Redis, chat_state: dict[str, Any]) -> None:
    video: Optional[dict[str, Any]] = chat_state.get("video")
    if not video:
        return
    # Counted from when the token was given, plus a little for connecting: never less than Anam bills.
    used = min(video["reserved"], int(time.time() - video["started"]) + 10)
    if video["reserved"] > used:
        store.decrby(video["key"], video["reserved"] - used)
    chat_state["video"] = None
