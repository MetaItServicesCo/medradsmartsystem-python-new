"""Claude's plain account of one person's desktop activity for one day.

Carried over from Tracker. The activity blocks are the record; the summary
describes them, for HR and the super admin to read, and a separate verdict says
whether the laptop activity looked productive and why. It never touches pay.
Claude sees the apps, window titles the agent kept, times and input counts --
never anything typed.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.config import settings


logger = logging.getLogger("medrad.tracking_summary")

CATEGORIES = [
    "development", "communication", "meetings", "research", "documentation",
    "admin", "idle", "locked", "offline", "uncategorized",
]
VERDICTS = ["productive", "partly_productive", "not_productive", "cant_tell"]

_SYSTEM_PROMPT = """You summarise one employee's laptop activity log for one day. \
HR and a manager read the summary, so accuracy matters more than readability.

Rules:
- In summary and entries, describe ONLY what the log literally shows. Keep any \
judgement of the day out of them; it belongs in productivity alone.
- Group the blocks into a small number of entries. Merge adjacent blocks that \
clearly belong to the same task.
- Prefer a vague true statement over a specific guessed one. "Chrome, topic not \
recorded" is correct; naming a task you inferred from a partial title is not.
- Three non-work states mean different things. "locked" = the laptop was locked \
and the person was away from it. "idle" = unlocked but untouched, which often \
means reading, a call, or an in-person conversation. Time inside a shift with no \
block at all = the app was not running (laptop closed, asleep, or off), so that \
time is simply unknown: call it "offline", never absence or inactivity.
- Each block carries input counts (keys, clicks) and active_ratio (the share of \
the block that saw any input). These are COUNTS ONLY, never what was typed. Low \
input in a known app is consistent with reading, reviewing or watching, NOT \
necessarily idleness. Treat input as supporting evidence, never as a score.
- Confidence "low" for any entry where the app is known but the work is not; \
"high" only when a window title states the task outright.
- In not_captured, list the kinds of work this log cannot see: meetings, phone \
calls, in-person discussion, reading on paper, field work away from the laptop, \
and any stretch the laptop was off.
- Times are local, 24-hour HH:MM. Keep descriptions factual and short. No \
markdown, no emojis.

Productivity verdict (productivity and productivity_note):
- Judge only the checked-in time (the shifts), from the laptop log. Work time \
is time in work apps or on work sites: business software, email, office \
documents, spreadsheets, accounting, MedRad, work chat, research for the job. \
Non-work time is entertainment, social media, shopping, games, personal video \
or news, read from the app or window title.
- "productive": most of the checked-in time the log covers is work, with \
little locked or non-work time. "partly_productive": clear work, but long \
locked or non-work stretches too. "not_productive": the covered time is \
mostly non-work or locked.
- "cant_tell" when the log cannot support a verdict: the laptop was offline \
for most of the shift, the apps are too unclear to call work or not, or the \
day is too short to judge. Choose it rather than guessing; field work, calls \
and meetings happen away from the laptop.
- Idle time inside a work app is not non-work by itself: it is often reading \
or a call.
- productivity_note: one to three plain sentences (max ~60 words) giving the \
reason with the minutes behind it, for example how much checked-in time was \
in work apps and how long the laptop was locked or offline."""

_TOOL = {
    "name": "record_day_summary",
    "description": "Record the factual summary of the day's laptop activity and the productivity verdict.",
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "summary": {
                "type": "string",
                "description": "Two or three plain sentences (max ~70 words) on what the log shows for the day.",
            },
            "entries": {
                "type": "array",
                "maxItems": 20,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "start": {"type": "string", "description": "Local HH:MM"},
                        "end": {"type": "string", "description": "Local HH:MM"},
                        "minutes": {"type": "integer"},
                        "category": {"type": "string", "enum": CATEGORIES},
                        "description": {"type": "string", "description": "One short factual line."},
                        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                    },
                    "required": ["start", "end", "minutes", "category", "description", "confidence"],
                },
            },
            "not_captured": {
                "type": "array",
                "maxItems": 8,
                "items": {"type": "string"},
                "description": "Short items: kinds of work this log cannot see.",
            },
            "productivity": {"type": "string", "enum": VERDICTS},
            "productivity_note": {
                "type": "string",
                "description": "One to three plain sentences (max ~60 words): why, with the minutes behind it.",
            },
        },
        "required": ["summary", "entries", "not_captured", "productivity", "productivity_note"],
    },
}


class SummaryUnavailable(Exception):
    """Claude is switched off or not configured on this server."""


def enabled() -> bool:
    return bool(settings.AI_EXTRACTION_ENABLED and settings.ANTHROPIC_API_KEY.strip())


def model_name() -> str:
    return settings.TRACKING_AI_MODEL.strip() or settings.AI_EXTRACTION_MODEL


def _hhmm(moment: datetime, zone: ZoneInfo) -> str:
    # Stored instants are naive UTC.
    return moment.replace(tzinfo=ZoneInfo("UTC")).astimezone(zone).strftime("%H:%M")


def prompt_payload(blocks: list[Any], shifts: list[tuple[datetime, Optional[datetime]]], tz: str) -> dict:
    """What Claude is shown: the shifts and each block in local time, input as counts."""
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    return {
        "shifts": [
            {"start": _hhmm(a, zone), "end": _hhmm(b, zone) if b else "still checked in"}
            for a, b in shifts
        ],
        "blocks": [
            {
                "start": _hhmm(block.started_at, zone),
                "end": _hhmm(block.ended_at, zone),
                "app": block.app,
                "minutes": block.minutes,
                "titles": list(block.titles or [])[:8],
                "keys": block.keys,
                "clicks": block.clicks,
                "active_ratio": round(block.active_samples / block.samples, 2) if block.samples else None,
            }
            for block in blocks
        ],
    }


def _clean(result: dict) -> dict:
    entries = []
    for entry in list(result.get("entries") or [])[:20]:
        if not isinstance(entry, dict):
            continue
        entries.append({
            "start": str(entry.get("start") or "")[:5],
            "end": str(entry.get("end") or "")[:5],
            "minutes": int(entry.get("minutes") or 0),
            "category": entry.get("category") if entry.get("category") in CATEGORIES else "uncategorized",
            "description": str(entry.get("description") or "")[:300],
            "confidence": entry.get("confidence") if entry.get("confidence") in ("high", "medium", "low") else "low",
        })
    return {
        "summary": str(result.get("summary") or "").strip()[:2000],
        "entries": entries,
        "not_captured": [str(item)[:200] for item in list(result.get("not_captured") or [])[:8]],
        "productivity": result.get("productivity") if result.get("productivity") in VERDICTS else "cant_tell",
        "productivity_note": str(result.get("productivity_note") or "").strip()[:1000],
    }


def write_summary(payload: dict, day: str) -> dict:
    """Ask Claude for the day's summary. Raises SummaryUnavailable when switched
    off, and any other error when the call fails; nothing is stored here."""
    if not enabled():
        raise SummaryUnavailable()
    import anthropic

    model = model_name()
    client = anthropic.Anthropic(
        api_key=settings.ANTHROPIC_API_KEY,
        timeout=float(settings.TRACKING_AI_TIMEOUT_SECONDS),
        max_retries=1,
    )
    message = client.messages.create(
        model=model,
        max_tokens=2000,
        system=[{"type": "text", "text": _SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        tools=[_TOOL],
        tool_choice={"type": "tool", "name": "record_day_summary"},
        messages=[{
            "role": "user",
            "content": f"Activity log for {day}:\n{json.dumps(payload, separators=(',', ':'))}",
        }],
    )
    usage = getattr(message, "usage", None)
    if usage is not None:
        logger.info("tracking_summary model=%s input_tokens=%s output_tokens=%s",
                    model, getattr(usage, "input_tokens", "?"), getattr(usage, "output_tokens", "?"))
    for block in message.content:
        if getattr(block, "type", None) == "tool_use" and getattr(block, "name", None) == "record_day_summary":
            cleaned = _clean(dict(block.input or {}))
            if cleaned["summary"]:
                return cleaned
    raise RuntimeError("Claude returned no summary")
