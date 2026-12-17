"""The website agent as a LangGraph.

    think ──(tool calls)──> act ──> think
      └──(text)──> verify ──(no valid section, first time)──> think
                     └──> END

think   one model call with the rules, the whole guide and the chat so far.
act     runs save_contact / ask_permission. The model asks; code decides: a contact
        value is kept only if the visitor said it, and permission buttons only
        show once a name and an email or phone are saved.
verify  every answer must cite a real guide section. One retry, then a safe
        fallback, so an answer with no source is never shown or spoken.

The service holds no state and no database access: the backend sends the chat
and contact so far, and receives the answer plus what was saved.
"""
from __future__ import annotations

import json
import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app import contact as contact_rules
from app import knowledge, llm
from app.prompts import FALLBACK, TOOLS, state_note, system_prompt

MAX_TOOL_ROUNDS = 3
_TAG = re.compile(r"\[\s*section\s*:\s*([^\]]+?)\s*\]", re.I)


class State(TypedDict, total=False):
    messages: list[dict[str, Any]]
    visitor_text: str
    contact: dict[str, str]
    consent: str
    saved: dict[str, Any]
    ask_consent: bool
    draft: str
    pending: list[dict[str, Any]]
    rounds: int
    retried: bool
    answer: str
    section: str


async def think(state: State) -> State:
    rounds = state.get("rounds", 0)
    reply = await llm.complete(state["messages"], TOOLS if rounds < MAX_TOOL_ROUNDS else [])
    if reply.tool_calls and rounds < MAX_TOOL_ROUNDS:
        assistant = {"role": "assistant", "content": reply.text or None, "tool_calls": [
            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
            for c in reply.tool_calls
        ]}
        return {"messages": state["messages"] + [assistant], "draft": "", "pending": reply.tool_calls}
    return {"draft": reply.text, "pending": []}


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


def verify(state: State) -> State:
    draft = state.get("draft", "")
    tags = _TAG.findall(draft)
    cited = knowledge.section(tags[-1]) if tags else None
    text = _clean(_TAG.sub("", draft))
    if cited and text:
        return {"answer": text, "section": cited}
    if not state.get("retried"):
        note = (f"Your reply must end with the guide section it used, such as [Section: Billing], "
                f"or [Section: {knowledge.CONVERSATION}] if it states no facts about MedRad. "
                "Use a section name exactly as the guide names it. Write the reply again.")
        messages = state["messages"] + [{"role": "assistant", "content": draft or "(no reply)"}, {"role": "system", "content": note}]
        return {"messages": messages, "retried": True}
    return {"answer": FALLBACK, "section": knowledge.CONVERSATION}


def _clean(text: str) -> str:
    """Plain speech: markdown marks would be read aloud or shown as symbols."""
    text = re.sub(r"[*_`#]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    return " ".join(text.split())


def _after_think(state: State) -> str:
    return "act" if state.get("pending") else "verify"


def _after_verify(state: State) -> str:
    return END if state.get("answer") else "think"


_builder = StateGraph(State)
_builder.add_node("think", think)
_builder.add_node("act", act)
_builder.add_node("verify", verify)
_builder.add_edge(START, "think")
_builder.add_conditional_edges("think", _after_think, ["act", "verify"])
_builder.add_edge("act", "think")
_builder.add_conditional_edges("verify", _after_verify, ["think", END])
graph = _builder.compile()


async def answer(message: str, spoken: bool, history: list[dict[str, str]], contact: dict[str, str], consent: str) -> dict[str, Any]:
    """Run one visitor message through the graph."""
    turns = [{"role": t["role"], "content": t["text"]} for t in history]
    current = f"(spoken) {message}" if spoken else message
    messages = [{"role": "system", "content": system_prompt()}, *turns,
                {"role": "system", "content": state_note(contact, consent, spoken)},
                {"role": "user", "content": current}]
    visitor_text = "\n".join([t["text"] for t in history if t["role"] == "user"] + [message])
    result = await graph.ainvoke({"messages": messages, "visitor_text": visitor_text, "contact": dict(contact),
                                  "consent": consent, "saved": {}, "ask_consent": False, "rounds": 0},
                                 {"recursion_limit": 20})
    return {"answer": result["answer"], "section": result["section"], "saved": result.get("saved", {}),
            "ask_consent": result.get("ask_consent", False)}
