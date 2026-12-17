"""One call to the model on Groq (OpenAI-compatible chat completions)."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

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


async def complete(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
    request: dict[str, Any] = {
        "model": settings.PUBLIC_AGENT_MODEL,
        "messages": messages,
        "max_tokens": settings.PUBLIC_AGENT_MAX_TOKENS,
    }
    if tools:
        request["tools"] = tools
        request["tool_choice"] = "auto"
    if settings.PUBLIC_AGENT_REASONING_EFFORT.strip():
        request["reasoning_effort"] = settings.PUBLIC_AGENT_REASONING_EFFORT.strip()
    response = await client().chat.completions.create(**request)
    message = response.choices[0].message
    calls = []
    for call in message.tool_calls or []:
        try:
            arguments = json.loads(call.function.arguments or "{}")
        except (TypeError, ValueError):
            logger.warning("Unreadable arguments for %s", call.function.name)
            arguments = {}
        calls.append({"id": call.id, "name": call.function.name, "arguments": arguments if isinstance(arguments, dict) else {}})
    return Reply(text=(message.content or "").strip(), tool_calls=calls)
