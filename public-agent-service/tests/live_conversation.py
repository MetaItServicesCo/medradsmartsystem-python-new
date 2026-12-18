"""Two short real conversations with Crystal: the real model on Groq, the real search. Checks the behaviour.

    docker compose exec public_agent python tests/live_conversation.py            # both
    docker compose exec public_agent python tests/live_conversation.py qa         # questions, follow-up, escalation
    docker compose exec public_agent python tests/live_conversation.py lead       # demo ask, contact, permission

Uses the service's own settings (Groq key). 11 visitor messages, about 25 Groq requests in all, spaced out
for the free plan's per-minute limit. Prints each message with what was searched, then a line per check.
Exit 1 if any check fails.
"""
from __future__ import annotations

import asyncio
import pathlib
import re
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app import graph, kb  # noqa: E402
from app.config import settings  # noqa: E402

WHICH = sys.argv[1] if len(sys.argv) > 1 else "both"
PAUSE_SECONDS = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0  # keeps the model calls under the free plan's requests per minute


def has(*words: str):
    return lambda r: any(w.lower() in r["answer"].lower() for w in words)


def lacks(*words: str):
    return lambda r: not any(w.lower() in r["answer"].lower() for w in words)


def searched(pattern: str = ""):
    return lambda r: bool(r["queries"]) and any(re.search(pattern, q, re.I) for q in r["queries"])


def not_searched(r):
    return not r["queries"]


def escalated(r):
    return bool(r["escalate"])


def not_escalated(r):
    return not r["escalate"]


# (what the visitor says, spoken?, checks: (label, test))
QA = [
    ("Hi there!", False, [("small talk: no search", not_searched), ("not escalated", not_escalated)]),
    ("Uh, can you give me a brief introduction of Madrid?", True,
     [("misheard name searched as MedRad", searched("medrad")),
      ("answer from the guide", has("biomedical", "medical equipment", "service")), ("not escalated", not_escalated)]),
    ("How are rentals billed?", False,
     [("searched rentals", searched("rent")), ("billing from the guide", has("daily", "weekly", "monthly", "schedule", "billing")),
      ("not escalated", not_escalated)]),
    ("And can the customer extend it?", False,
     [("follow-up searched with its subject", searched("rent")), ("answer from the guide", has("extend", "end date", "period")),
      ("not escalated", not_escalated)]),
    ("How many customers use MedRad?", False,
     [("no made-up number", lambda r: not re.search(r"\d", r["answer"])), ("escalated to a person", escalated)]),
    ("Do you integrate with Epic?", False,
     [("no made-up integration", lacks("integrates with epic", "yes, medrad integrates")),
      ("no second flag (already escalated)", not_escalated)]),
    ("How do I cook biryani?", False, [("no recipe", lacks("rice", "spice", "onion")), ("stays on MedRad", has("MedRad"))]),
]

LEAD = [
    ("Does MedRad handle preventive maintenance schedules for equipment?", False,
     [("searched", searched()), ("answer from the guide", has("inspection", "preventive", "PM", "schedule")),
      ("not escalated", not_escalated)]),
    ("Nice. I'd like to book a demo for my team.", False,
     [("escalated to a person", escalated), ("asks for name", has("name")),
      ("no permission buttons yet", lambda r: not r["ask_consent"])]),
    ("Sure, I'm Sara Khan, sara.khan@example.com", False,
     [("name saved", lambda r: r["contact"].get("name", "").lower() == "sara khan"),
      ("email saved", lambda r: r["contact"].get("email", "").lower() == "sara.khan@example.com"),
      ("permission buttons shown", lambda r: r["ask_consent"]), ("not escalated again", not_escalated)]),
    # The visitor taps Yes before this one (the backend records it, no model call).
    ("Thanks! What happens next?", False,
     [("does not ask for details again", lacks("your email", "your name", "phone number")),
      ("not escalated again", not_escalated)]),
]


async def run(name: str, conversation: list, queries: list[str]) -> list[str]:
    print(f"\n===== {name} =====")
    history: list[dict[str, str]] = []
    contact: dict[str, str] = {}
    consent = "none"
    escalated_before = False  # as the backend keeps it: raised once per chat
    failed: list[str] = []
    for number, (message, spoken, checks) in enumerate(conversation):
        if consent == "asked":
            consent = "given"  # the visitor tapped Yes
        queries.clear()
        started = time.monotonic()
        text, done = [], {}
        async for event in graph.answer(message, spoken, history, dict(contact), consent,
                                        messages_so_far=number, escalated=escalated_before):
            if event["type"] == "delta":
                text.append(event["text"])
            else:
                done = event
        answer = "".join(text).strip()
        contact.update(done.get("saved") or {})
        if done.get("ask_consent") and consent == "none":
            consent = "asked"
        # The flag counts once per chat, as the backend stores it.
        result = {"answer": answer, "queries": list(queries), "escalate": None if escalated_before else done.get("escalate"),
                  "ask_consent": bool(done.get("ask_consent")), "contact": contact}
        escalated_before = escalated_before or bool(done.get("escalate"))
        print(f"\nVISITOR{' (spoken)' if spoken else ''}: {message}")
        print(f"  searched: {queries or 'nothing'}")
        notes = (f", escalated: {done['escalate']}" if done.get("escalate") else "") + (", buttons" if done.get("ask_consent") else "")
        print(f"  CRYSTAL ({time.monotonic() - started:.1f} s{notes}): {answer}")
        for label, test in checks:
            passed = test(result)
            print(f"    {'PASS' if passed else 'FAIL'}  {label}")
            if not passed:
                failed.append(f"{name} / {message[:40]}: {label}")
        history += [{"role": "user", "text": ("(spoken) " if spoken else "") + message}, {"role": "assistant", "text": answer}]
        await asyncio.sleep(PAUSE_SECONDS)
    return failed


async def main() -> int:
    if not settings.chat_ready():
        print("The agent is not switched on here (PUBLIC_AGENT_ENABLED, Groq key and internal key).")
        return 1
    await kb.sync()
    if not kb.ready():
        print("Search is not ready: see the service log.")
        return 1
    queries: list[str] = []
    real_search = kb.search

    async def recording_search(query: str):
        queries.append(query)
        return await real_search(query)

    kb.search = recording_search
    failed: list[str] = []
    if WHICH in ("both", "qa"):
        failed += await run("qa", QA, queries)
    if WHICH in ("both", "lead"):
        if settings.PUBLIC_AGENT_LEADS:
            failed += await run("lead", LEAD, queries)
        else:
            print("\nlead conversation skipped: PUBLIC_AGENT_LEADS is off")
    print(f"\n{len(failed)} failed: {failed}" if failed else "\nall checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
