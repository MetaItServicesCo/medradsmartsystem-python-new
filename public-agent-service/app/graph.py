"""The website agent as a LangGraph.

    think ──(tool calls)──> act ──> think
      └──(text)──> END

think   one streamed model call with the rules, the whole guide and the chat so far;
        the answer goes out word by word as the model writes it.
act     runs save_contact / ask_permission (only when lead capture is switched on).
        The model asks; code decides: a contact value is kept only if the visitor
        said it, and permission buttons only show once a name and an email or
        phone are saved.

The service holds no state and no database access: the backend sends the chat
and contact so far, and receives the answer plus what was saved.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, AsyncIterator, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app import contact as contact_rules
from app import llm
from app.config import settings
from app.prompts import FALLBACK, TOOLS, state_note, system_prompt

logger = logging.getLogger("public_agent.graph")
MAX_TOOL_ROUNDS = 3
# Markdown marks would be read aloud or shown as symbols; the prompt asks for none.
_MARKS = re.compile(r"[*_`#]+")


class State(TypedDict, total=False):
    messages: list[dict[str, Any]]
    visitor_text: str
    contact: dict[str, str]
    consent: str
    saved: dict[str, Any]
    ask_consent: bool
    pending: list[dict[str, Any]]
    rounds: int
    calls: int


async def think(state: State) -> State:
    write = get_stream_writer()
    rounds = state.get("rounds", 0)
    tools = TOOLS if settings.PUBLIC_AGENT_LEADS and rounds < MAX_TOOL_ROUNDS else []

    def on_text(text: str) -> None:
        cleaned = _MARKS.sub("", text)
        if cleaned:
            write({"type": "delta", "text": cleaned})

    reply = await llm.stream(state["messages"], tools, on_text)
    calls = state.get("calls", 0) + 1
    if reply.tool_calls and tools:
        assistant = {"role": "assistant", "content": reply.text or None, "tool_calls": [
            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
            for c in reply.tool_calls
        ]}
        return {"messages": state["messages"] + [assistant], "pending": reply.tool_calls, "calls": calls}
    return {"pending": [], "calls": calls}


async def act(state: State) -> State:
    contact = dict(state.get("contact") or {})
    saved = dict(state.get("saved") or {})
    ask = state.get("ask_consent", False)
    results = []
    for call in state.get("pending", []):
        args = call["arguments"]
        if call["name"] == "save_contact":
            kept, refused = [], []
            for field in ("name", "email", "phone", "company"):
                if args.get(field) in (None, ""):
                    continue
                value = contact_rules.check(field, args[field], state["visitor_text"])
                if value:
                    contact[field] = saved[field] = value
                    kept.append(field)
                else:
                    refused.append(field)
            if isinstance(args.get("interest"), str) and args["interest"].strip():
                saved["interest"] = " ".join(args["interest"].split())[:200]
            if args.get("wants_person") is True:
                saved["wants_person"] = True
            result = f"Saved: {', '.join(kept) or 'nothing'}."
            if refused:
                result += f" Not saved, because the visitor did not give it in this chat or it is not valid: {', '.join(refused)}. Ask them for it."
        elif call["name"] == "ask_permission":
            if state.get("consent") == "given":
                result = "Permission was already given; their details are with the MedRad team."
            elif contact.get("name") and (contact.get("email") or contact.get("phone")):
                ask = True
                result = "The Yes/No buttons are now showing. Ask the visitor to tap one."
            else:
                result = "Not shown: first save their name and an email or phone number."
        else:
            result = "Unknown tool."
        results.append({"role": "tool", "tool_call_id": call["id"], "content": result})
    return {"messages": state["messages"] + results, "contact": contact, "saved": saved,
            "ask_consent": ask, "rounds": state.get("rounds", 0) + 1}


def _after_think(state: State) -> str:
    return "act" if state.get("pending") else END


_builder = StateGraph(State)
_builder.add_node("think", think)
_builder.add_node("act", act)
_builder.add_edge(START, "think")
_builder.add_conditional_edges("think", _after_think, ["act", END])
_builder.add_edge("act", "think")
graph = _builder.compile()


async def answer(message: str, spoken: bool, history: list[dict[str, str]],
                 contact: dict[str, str], consent: str) -> AsyncIterator[dict[str, Any]]:
    """Run one visitor message, yielding {"type": "delta", "text"} as it is written, then "done"."""
    turns = [{"role": t["role"], "content": t["text"]} for t in history]
    current = f"(spoken) {message}" if spoken else message
    messages = [{"role": "system", "content": system_prompt()}, *turns,
                {"role": "system", "content": state_note(contact, consent, spoken)},
                {"role": "user", "content": current}]
    visitor_text = "\n".join([t["text"] for t in history if t["role"] == "user"] + [message])
    started, first, final = time.monotonic(), None, {}
    async for mode, chunk in graph.astream(
        {"messages": messages, "visitor_text": visitor_text, "contact": dict(contact), "consent": consent,
         "saved": {}, "ask_consent": False, "rounds": 0, "calls": 0},
        {"recursion_limit": 20}, stream_mode=["custom", "values"],
    ):
        if mode == "custom":
            if first is None:
                first = time.monotonic() - started
            yield chunk
        else:
            final = chunk
    if first is None:  # the model wrote nothing: never leave the visitor without a reply
        yield {"type": "delta", "text": FALLBACK}
    # Timings only: never what the visitor wrote.
    logger.info("answer first_text_ms=%s total_ms=%d model_calls=%d spoken=%s",
                None if first is None else int(first * 1000), int((time.monotonic() - started) * 1000),
                final.get("calls", 0), spoken)
    yield {"type": "done", "saved": final.get("saved", {}), "ask_consent": final.get("ask_consent", False)}
