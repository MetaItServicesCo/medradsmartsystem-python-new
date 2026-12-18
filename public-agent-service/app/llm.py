"""The model on Groq (OpenAI-compatible chat completions), streamed as it writes."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from openai import AsyncOpenAI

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
            max_retries=1,
        )
    return _client


async def stream(messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                 on_text: Callable[[str], Awaitable[None] | None], tool_choice: str = "auto") -> Reply:
    """One completion. Text is handed to on_text as it arrives; tool calls are collected.
    tool_choice "required" makes the model call one of the tools instead of writing an answer."""
    request: dict[str, Any] = {
        "model": settings.PUBLIC_AGENT_MODEL,
        "messages": messages,
        "max_tokens": settings.PUBLIC_AGENT_MAX_TOKENS,
        "stream": True,
    }
    if tools:
        request["tools"] = tools
        request["tool_choice"] = tool_choice
    if settings.PUBLIC_AGENT_REASONING_EFFORT.strip():
        request["reasoning_effort"] = settings.PUBLIC_AGENT_REASONING_EFFORT.strip()

    text: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    async for chunk in await client().chat.completions.create(**request):
        if not chunk.choices:
            continue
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

    tool_calls = []
    for call in calls.values():
        try:
            arguments = json.loads(call["arguments"] or "{}")
        except ValueError:
            logger.warning("Unreadable arguments for %s", call["name"])
            arguments = {}
        tool_calls.append({"id": call["id"], "name": call["name"], "arguments": arguments if isinstance(arguments, dict) else {}})
    return Reply(text="".join(text).strip(), tool_calls=tool_calls)
