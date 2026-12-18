"""The website agent as a LangGraph (MedRad_Public_Agent_Spec §5.1).

    START ─▶ call_llm ──exists_action──▶ take_action ──▶ call_llm …
                 └──── no tool call ───▶ END   (the answer streams word by word)
                                         take_action ──escalated──▶ END

call_llm     one streamed model call: persona and rules, the state line, the chat so far.
take_action  runs the tools the model asked for. The model asks; code decides:
             search_kb          the guide's sections that answer the query, or no_evidence
             escalate_to_human  raises the escalation flag; a fixed reply, no model text
             save_contact       kept only if the visitor said it            } lead capture,
             ask_permission     buttons only once name + email or phone     } only when on
Guards (code, not the model):
  - After a search finds nothing, the model must either search again with other words
    or escalate (tool_choice "required"): it cannot write an answer with no evidence.
  - Two searches with nothing found, or the loop running out with nothing found:
    escalated by code, without another model call.
  - At most 4 tool rounds per message; then the model answers from what it has.
  - Search unavailable: a fixed reply and no model call. There is no whole-guide mode.
  - A long chat (PUBLIC_AGENT_ESCALATE_AFTER messages) without permission to contact
    raises the flag once, and the model mentions a representative.

The service holds no visitor state: the backend sends the chat, contact, message count and
whether the chat was already escalated, and receives the answer plus what changed.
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
from app import kb, llm
from app.config import settings
from app.prompts import (ASK_CONTACT, ESCALATE_TOOL, ESCALATED, NO_ANSWER, NOT_CAUGHT, SEARCH_DOWN,
                         SEARCH_TOOL, TOOLS, state_note, system_prompt)

logger = logging.getLogger("public_agent.graph")
MAX_TOOL_ROUNDS = 4
MAX_EMPTY_SEARCHES = 2
# Markdown marks would be read aloud or shown as symbols; the prompt asks for none.
_MARKS = re.compile(r"[*_`#]+")
NO_EVIDENCE = ("no_evidence: the MedRad guide has nothing that answers this. Do not answer it. "
               "Search once more with different words, or call escalate_to_human.")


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
    searches: int
    empty: int          # searches this message that found nothing
    evidence: bool      # a search this message found something
    escalate: dict[str, str] | None
    said: bool          # text has already gone to the visitor
    tail: str           # the last character of it
    final: bool


def _tools(state: State) -> tuple[list[dict[str, Any]], str]:
    """The tools the model may call now, and whether it must call one."""
    if state.get("rounds", 0) >= MAX_TOOL_ROUNDS:
        return [], "auto"
    if state.get("empty") and not state.get("evidence"):
        return [SEARCH_TOOL, ESCALATE_TOOL], "required"
    return [SEARCH_TOOL, ESCALATE_TOOL] + (TOOLS if settings.PUBLIC_AGENT_LEADS else []), "auto"


def _escalate(state: State, reason: str) -> State:
    """Raise the flag and send the fixed reply: nothing the model might have made up."""
    nothing_found = bool(state.get("empty")) and not state.get("evidence") and not state.get("said")
    text = (NO_ANSWER if nothing_found else "") + ESCALATED
    contact = state.get("contact") or {}
    if (settings.PUBLIC_AGENT_LEADS and state.get("consent") != "given"
            and not (contact.get("name") and (contact.get("email") or contact.get("phone")))):
        text += ASK_CONTACT
    space = " " if state.get("said") and not state.get("tail", " ").isspace() else ""
    get_stream_writer()({"type": "delta", "text": space + text})
    reason = " ".join(str(reason or "").split())[:200] or "the visitor needs a person"
    return {"escalate": {"reason": reason}, "final": True, "said": True, "pending": []}


async def call_llm(state: State) -> State:
    write = get_stream_writer()
    tools, choice = _tools(state)
    said, tail = state.get("said", False), state.get("tail", "")

    def on_text(text: str) -> None:
        nonlocal said, tail
        cleaned = _MARKS.sub("", text)
        # When a tool is required there is no evidence: whatever text comes is never shown.
        if cleaned and choice != "required":
            said, tail = True, cleaned[-1]
            write({"type": "delta", "text": cleaned})

    reply = await llm.stream(state["messages"], tools, on_text, choice)
    calls = state.get("calls", 0) + 1
    offered = {t["function"]["name"] for t in tools}
    asked = [c for c in reply.tool_calls if c["name"] in offered]
    if asked:
        assistant = {"role": "assistant", "content": reply.text or None, "tool_calls": [
            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
            for c in asked
        ]}
        return {"messages": state["messages"] + [assistant], "pending": asked, "calls": calls, "said": said, "tail": tail}
    if choice == "required":
        return {**_escalate({**state, "said": said, "tail": tail}, "not in the guide"), "calls": calls}
    return {"pending": [], "calls": calls, "said": said, "tail": tail}


async def _search_kb(args: dict[str, Any]) -> tuple[str, bool]:
    """The tool's text for the model, and whether anything relevant was found."""
    query = " ".join(str(args.get("query") or "").split())[:300]
    if not query:
        return "No query given. Call search_kb with a short search query.", False
    found = await kb.search(query)
    if not found:
        return NO_EVIDENCE, False
    return "\n\n".join(f"[{c['section']}]\n{c['content']}" for c in found), True


async def take_action(state: State) -> State:
    contact = dict(state.get("contact") or {})
    saved = dict(state.get("saved") or {})
    ask = state.get("ask_consent", False)
    searches, empty, evidence = state.get("searches", 0), state.get("empty", 0), state.get("evidence", False)
    escalate_reason, last_query = None, ""
    results = []
    for call in state.get("pending", []):
        args = call["arguments"]
        if call["name"] == "search_kb":
            result, found = await _search_kb(args)
            searches += 1
            evidence = evidence or found
            if not found:
                empty += 1
                last_query = str(args.get("query") or "")
        elif call["name"] == "escalate_to_human":
            escalate_reason = str(args.get("reason") or "")
            result = "Escalated. The visitor has been told."
        elif call["name"] == "save_contact":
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
    rounds = state.get("rounds", 0) + 1
    update: State = {"messages": state["messages"] + results, "contact": contact, "saved": saved, "ask_consent": ask,
                     "searches": searches, "empty": empty, "evidence": evidence, "rounds": rounds, "pending": []}
    after = {**state, **update}
    if escalate_reason is not None:
        return {**update, **_escalate(after, escalate_reason)}
    if empty and not evidence and (empty >= MAX_EMPTY_SEARCHES or rounds >= MAX_TOOL_ROUNDS):
        return {**update, **_escalate(after, f"not in the guide: {last_query}")}
    return update


def exists_action(state: State) -> str:
    return "take_action" if state.get("pending") else END


def after_action(state: State) -> str:
    return END if state.get("final") else "call_llm"


_builder = StateGraph(State)
_builder.add_node("call_llm", call_llm)
_builder.add_node("take_action", take_action)
_builder.add_edge(START, "call_llm")
_builder.add_conditional_edges("call_llm", exists_action, ["take_action", END])
_builder.add_conditional_edges("take_action", after_action, ["call_llm", END])
graph = _builder.compile()


def _other_language(text: str) -> bool:
    """Mostly letters outside the Latin alphabets (such as Hindi or Urdu script): not something to answer."""
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(ord(c) > 0x24F for c in letters) * 2 >= len(letters)


def _done(final: State) -> dict[str, Any]:
    return {"type": "done", "saved": final.get("saved", {}), "ask_consent": final.get("ask_consent", False),
            "escalate": final.get("escalate")}


async def answer(message: str, spoken: bool, history: list[dict[str, str]], contact: dict[str, str],
                 consent: str, messages_so_far: int = 0, escalated: bool = False) -> AsyncIterator[dict[str, Any]]:
    """Run one visitor message, yielding {"type": "delta", "text"} as it is written, then "done"."""
    if spoken and _other_language(message):
        # Background talk the microphone picked up: answered without a model call, so it costs no tokens.
        logger.info("answer skipped: spoken message not in English")
        yield {"type": "delta", "text": NOT_CAUGHT}
        yield _done({})
        return
    if not kb.ready():
        # No whole-guide fallback: without search there is nothing safe to answer from.
        logger.error("answer refused: knowledge base search is unavailable")
        yield {"type": "delta", "text": SEARCH_DOWN}
        yield _done({})
        return
    long_chat = (not escalated and consent != "given"
                 and messages_so_far + 1 >= settings.PUBLIC_AGENT_ESCALATE_AFTER)
    turns = [{"role": t["role"], "content": t["text"]} for t in history]
    current = f"(spoken) {message}" if spoken else message
    messages = [{"role": "system", "content": system_prompt()}, *turns,
                {"role": "system", "content": state_note(contact, consent, spoken, long_chat)},
                {"role": "user", "content": current}]
    visitor_text = "\n".join([t["text"] for t in history if t["role"] == "user"] + [message])
    started, first, final = time.monotonic(), None, {}
    async for mode, chunk in graph.astream(
        {"messages": messages, "visitor_text": visitor_text, "contact": dict(contact), "consent": consent,
         "saved": {}, "ask_consent": False, "rounds": 0, "calls": 0, "searches": 0, "empty": 0,
         "evidence": False, "said": False, "final": False,
         "escalate": {"reason": "long conversation without permission to contact"} if long_chat else None},
        {"recursion_limit": 2 * MAX_TOOL_ROUNDS + 4}, stream_mode=["custom", "values"],
    ):
        if mode == "custom":
            if first is None:
                first = time.monotonic() - started
            yield chunk
        else:
            final = chunk
    if first is None:  # the model wrote nothing: never leave the visitor without a reply, and flag it
        yield {"type": "delta", "text": ESCALATED}
        final = {**final, "escalate": final.get("escalate") or {"reason": "the assistant had no answer"}}
    # Timings and counts only: never what the visitor wrote.
    logger.info("answer first_text_ms=%s total_ms=%d model_calls=%d searches=%d empty_searches=%d escalated=%s spoken=%s",
                None if first is None else int(first * 1000), int((time.monotonic() - started) * 1000),
                final.get("calls", 0), final.get("searches", 0), final.get("empty", 0),
                bool(final.get("escalate")), spoken)
    yield _done(final)
