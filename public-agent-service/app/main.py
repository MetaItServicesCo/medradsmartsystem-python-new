"""Website agent HTTP surface. Private: only the MedRad backend calls it, with the internal key."""
from __future__ import annotations

import json
import logging
import secrets
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app import anam, kb
from app.config import settings
from app.graph import answer
from app.prompts import UNAVAILABLE

logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
logger = logging.getLogger("public_agent.main")



@asynccontextmanager
async def lifespan(_app: FastAPI):
    await kb.sync()  # open the Chroma index and load the models; until then the agent does not answer
    yield


app = FastAPI(title="MedRad website agent", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=2000)


class Contact(BaseModel):
    """What the visitor told the agent about themself, kept by the backend with the chat."""
    name: str | None = Field(None, max_length=320)
    email: str | None = Field(None, max_length=320)
    phone: str | None = Field(None, max_length=320)
    company: str | None = Field(None, max_length=320)
    role: str | None = Field(None, max_length=320)
    team_size: str | None = Field(None, max_length=320)
    needs: str | None = Field(None, max_length=320)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    spoken: bool = False
    history: list[Turn] = Field(default_factory=list, max_length=60)
    contact: Contact = Field(default_factory=Contact)
    consent: Literal["none", "asked", "given", "declined"] = "none"
    messages: int = Field(default=0, ge=0, le=1000)  # visitor messages earlier in this chat
    escalated: bool = False                           # the chat was already passed to a person
    asked: dict[str, list[int]] = Field(default_factory=dict, max_length=10)  # topic -> message numbers it was asked at


def _require_internal(key: str | None) -> None:
    expected = settings.INTERNAL_KEY.strip()
    if not expected or not key or not secrets.compare_digest(key, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid internal credentials.")


@app.get("/health")
async def health() -> dict[str, object]:
    return {
        "status": "ok",
        # No search, no answers: the backend then hides the assistant from new visitors.
        "chat": settings.chat_ready() and kb.ready(),
        "video": settings.video_ready(),
        "name": settings.PUBLIC_AGENT_NAME,
        "model": settings.PUBLIC_AGENT_MODEL,
        "daily_video_minutes": settings.PUBLIC_AGENT_DAILY_VIDEO_MINUTES,
        "max_video_seconds": settings.ANAM_MAX_SESSION_SECONDS,
        "search": kb.ready(),
    }


@app.post("/internal/v1/chat")
async def chat(payload: ChatRequest, x_internal_key: str | None = Header(None, alias="X-Internal-Key")) -> StreamingResponse:
    """The answer as it is written: one JSON object per line, {"type": "delta"} then {"type": "done"}."""
    _require_internal(x_internal_key)
    if not settings.chat_ready():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="The website agent is switched off.")
    contact = {k: v for k, v in payload.contact.model_dump().items() if v}

    async def lines():
        wrote = False
        try:
            async for event in answer(payload.message, payload.spoken, [t.model_dump() for t in payload.history],
                                      contact, payload.consent, payload.messages, payload.escalated, payload.asked):
                wrote = wrote or event["type"] == "delta"
                yield json.dumps(event) + "\n"
        except Exception:  # noqa: BLE001 - a model outage still gets a polite reply, never a broken stream
            logger.exception("Website agent run failed")
            if not wrote:
                yield json.dumps({"type": "delta", "text": UNAVAILABLE}) + "\n"
            yield json.dumps({"type": "done", "saved": {}, "ask_consent": False, "escalate": None, "asked": None,
                              "failed": True}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


@app.post("/internal/v1/avatar-token")
async def avatar_token(x_internal_key: str | None = Header(None, alias="X-Internal-Key")) -> dict[str, str]:
    _require_internal(x_internal_key)
    if not settings.video_ready():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Video is switched off.")
    try:
        return {"session_token": await anam.session_token()}
    except anam.AnamError as exc:
        logger.warning("%s", exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="The video assistant could not start.") from exc
