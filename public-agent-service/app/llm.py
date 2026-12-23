"""The model on Groq (OpenAI-compatible chat completions), streamed as it writes."""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from openai import APIConnectionError, AsyncOpenAI, InternalServerError, RateLimitError

from app.config import settings

logger = logging.getLogger("public_agent.llm")
_client: AsyncOpenAI | None = None


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # {"id", "name", "arguments"}


def client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(
            api_key=settings.PUBLIC_AGENT_GROQ_API_KEY.strip() or "not-set",
            base_url=settings.PUBLIC_AGENT_BASE_URL,
            timeout=settings.PUBLIC_AGENT_TIMEOUT_SECONDS,
            max_retries=0,  # retried in _open: the SDK would wait as long as Groq asks on a 429
        )
    return _client


def _retry_after(error: RateLimitError) -> float | None:
    """Seconds Groq asks us to wait before trying again, if it says."""
    headers = error.response.headers if error.response is not None else {}
    for name, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        try:
            return float(headers[name]) * scale
        except (KeyError, TypeError, ValueError):
            continue
    return None


async def _open(request: dict[str, Any]):
    """Start the completion. Over the per-minute limit with a short wait, wait and try again:
    the visitor sees a slightly slower reply instead of an error."""
    rate_tries = other_tries = 0
    while True:
        try:
            return await client().chat.completions.create(**request)
        except RateLimitError as error:
            wait = _retry_after(error)
            if rate_tries >= settings.PUBLIC_AGENT_RATE_RETRIES or wait is None or wait > settings.PUBLIC_AGENT_RATE_MAX_WAIT_SECONDS:
                raise
            rate_tries += 1
            logger.warning("Groq rate limit: waiting %.1f s before trying again", wait)
            await asyncio.sleep(wait)
        except (APIConnectionError, InternalServerError):
            if other_tries:  # one more try, as before, for a dropped connection or a server error
                raise
            other_tries += 1


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, dict) else getattr(value, name, None)


def _usage(chunk: Any) -> Any:
    """Groq's token counts, on the last chunks: as usage, inside x_groq, or both (logged once)."""
    return _field(chunk, "usage") or _field(_field(chunk, "x_groq"), "usage")


def _log_usage(usage: Any) -> None:
    """cached_tokens is the part of the prompt Groq reused from an earlier call (prompt caching)."""
    if not usage:
        return
    cached = _field(_field(usage, "prompt_tokens_details"), "cached_tokens") or 0
    logger.info("Groq usage prompt_tokens=%s cached_tokens=%s completion_tokens=%s",
                _field(usage, "prompt_tokens"), cached, _field(usage, "completion_tokens"))


async def stream(messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                 on_text: Callable[[str], Awaitable[None] | None], tool_choice: str = "auto") -> Reply:
    """One completion. Text is handed to on_text as it arrives; tool calls are collected.
    tool_choice "required" makes the model call one of the tools instead of writing an answer."""
    request: dict[str, Any] = {
        "model": settings.PUBLIC_AGENT_MODEL,
        "messages": messages,
        "max_tokens": settings.PUBLIC_AGENT_MAX_TOKENS,
        "stream": True,
        "stream_options": {"include_usage": True},  # token counts in the stream, to see prompt caching work
    }
    if tools:
        request["tools"] = tools
        request["tool_choice"] = tool_choice
    if settings.PUBLIC_AGENT_REASONING_EFFORT.strip():
        request["reasoning_effort"] = settings.PUBLIC_AGENT_REASONING_EFFORT.strip()

    text: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    usage = None
    async for chunk in await _open(request):
        usage = _usage(chunk) or usage
        if not chunk.choices:
            continue
        if chunk.choices[0].finish_reason == "length":
            # Thinking and answer share max_tokens: the reply was cut. Visible in the log so the limit can be raised.
            logger.warning("Reply cut at PUBLIC_AGENT_MAX_TOKENS (%d)", settings.PUBLIC_AGENT_MAX_TOKENS)
        delta = chunk.choices[0].delta
        if delta.content:
            text.append(delta.content)
            result = on_text(delta.content)
            if result is not None:
                await result
        for part in delta.tool_calls or []:
            call = calls.setdefault(part.index, {"id": "", "name": "", "arguments": ""})
            call["id"] = part.id or call["id"]
            if part.function:
                call["name"] += part.function.name or ""
                call["arguments"] += part.function.arguments or ""

    _log_usage(usage)
    tool_calls = []
    for call in calls.values():
        try:
            arguments = json.loads(call["arguments"] or "{}")
        except ValueError:
            logger.warning("Unreadable arguments for %s", call["name"])
            arguments = {}
        tool_calls.append({"id": call["id"], "name": call["name"], "arguments": arguments if isinstance(arguments, dict) else {}})
    return Reply(text="".join(text).strip(), tool_calls=tool_calls)
