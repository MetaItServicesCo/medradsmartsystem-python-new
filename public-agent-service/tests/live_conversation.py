"""Three short real conversations with Crystal: the real model on Groq, the real search. Checks the behaviour.

    docker compose exec public_agent python tests/live_conversation.py            # all three
    docker compose exec public_agent python tests/live_conversation.py qa         # questions, follow-up, escalation
    docker compose exec public_agent python tests/live_conversation.py lead       # an exploring visitor: needs, name, demo, email
    docker compose exec public_agent python tests/live_conversation.py fit        # a need MedRad doesn't cover (patients)

Uses the service's own settings (Groq key). 19 visitor messages, about 45 Groq requests in all, spaced out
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

def one_question(r):
    return r["answer"].count("?") <= 1


def asks_something(r):
    return r["answer"].rstrip().endswith("?")


def custom_requirement(r):
    """The chat was passed to the team as a custom requirement (in this reply or an earlier one)."""
    return (r["first_escalation"] or {}).get("kind") == "custom_requirement"


# The 18 December test chat: small talk, an overview, then a need MedRad doesn't cover. It must get an honest
# fit answer and the offer of the team, never "I don't have that information" or a promise to build it.
FIT = [
    ("Hi! How's the weather where you are?", False,
     [("small talk: no search", not_searched), ("not escalated", not_escalated), ("back to MedRad", has("MedRad"))]),
    ("Can you give me a brief overview of MedRad?", False,
     [("overview from the approved facts or the guide", has("medical equipment", "biomedical", "healthcare")),
      ("not escalated", not_escalated)]),
    ("We run a similar business, but I don't think it fits us.", False,
     [("asks about their work", asks_something), ("not escalated", not_escalated)]),
    ("We need to manage our patients and track their discharge status.", False,
     [("never a dead end", lacks("don't have that information", "do not have that information")),
      ("says plainly it isn't part of MedRad", has("not", "isn't", "doesn't")),
      ("no promise to build it", lacks("we can build", "can be built", "that's possible", "we will build")),
      ("no flag, or flagged as a custom requirement", lambda r: not r["escalate"] or custom_requirement(r))]),
    ("Yes, please have your team look at that.", False,
     [("passed to the team as a custom requirement", custom_requirement),
      ("no promise to build it", lacks("we can build", "can be built", "that's possible", "we will build"))]),
]


# Your own test chat, as a visitor who is exploring: needs first, then who they are, then a demo.
LEAD = [
    ("Uh, can you please confirm some details about Madrid?", True,
     [("the misheard name is read as MedRad", lacks("madrid")), ("asks what they want to know or about them", asks_something),
      ("not escalated", not_escalated)]),
    ("Uh, I just wanted to have some information about Madrid.", True,
     [("searched", searched()), ("answer from the guide", has("biomedical", "medical equipment", "service")),
      ("at most one question", one_question)]),
    ("Uh, you can call me Taha.", True,
     [("name saved", lambda r: r["contact"].get("name", "").lower() == "taha"), ("at most one question", one_question)]),
    ("Uh, I'm not sure about that, because I need the software but still I'm unsure, what does this software do?", True,
     [("searched", searched()), ("asks about their work or needs, not a feature list only", asks_something),
      ("does not repeat the overview it already gave", lacks("sales, rentals", "all in one")),
      ("at most one question", one_question)]),
    ("We're a small biomed service company, about 8 technicians, and keeping track of preventive maintenance and invoicing is a mess.", False,
     [("their situation saved", lambda r: bool(r["contact"].get("needs") or r["contact"].get("role"))),
      ("answer tied to what they said", has("inspection", "preventive", "invoice", "billing")),
      ("does not repeat the overview it already gave", lacks("sales, rentals", "all in one")), ("at most one question", one_question)]),
    ("That sounds useful. Could someone show us a demo?", False,
     [("escalated to a person", escalated), ("asks for an email or phone", has("email", "phone")),
      ("says the representative gives the details", has("give you the details"))]),
    ("taha@example.com", False,
     [("email saved", lambda r: r["contact"].get("email", "").lower() == "taha@example.com"),
      ("no claim the details were sent", lacks("have been sent", "has been sent", "passed on your")),
      ("not escalated again", not_escalated)]),
]


async def run(name: str, conversation: list, queries: list[str]) -> list[str]:
    print(f"\n===== {name} =====")
    history: list[dict[str, str]] = []
    contact: dict[str, str] = {}
    asked: dict[str, list[int]] = {}  # as the backend keeps it: topic -> message numbers
    escalated_before = False  # as the backend keeps it: raised once per chat
    first_escalation = None
    failed: list[str] = []
    for number, (message, spoken, checks) in enumerate(conversation):
        queries.clear()
        started = time.monotonic()
        text, done = [], {}
        async for event in graph.answer(message, spoken, history, dict(contact), "none",
                                        messages_so_far=number, escalated=escalated_before, asked=dict(asked)):
            if event["type"] == "delta":
                text.append(event["text"])
            else:
                done = event
        answer = "".join(text).strip()
        contact.update({k: v for k, v in (done.get("saved") or {}).items() if isinstance(v, str)})
        topic = done.get("asked")
        # A question about their work may follow up right after the last one; anything else never comes back.
        repeated = bool(topic) and topic in asked and not (topic == "needs" and asked["needs"][-1] == number - 1)
        if topic:
            asked.setdefault(topic, []).append(number)
        # The flag counts once per chat, as the backend stores it.
        result = {"answer": answer, "queries": list(queries), "escalate": None if escalated_before else done.get("escalate"),
                  "contact": contact, "first_escalation": first_escalation or done.get("escalate")}
        first_escalation = result["first_escalation"]
        escalated_before = escalated_before or bool(done.get("escalate"))
        print(f"\nVISITOR{' (spoken)' if spoken else ''}: {message}")
        print(f"  searched: {queries or 'nothing'}")
        notes = (f", escalated: {done['escalate']}" if done.get("escalate") else "") + (f", asked: {topic}" if topic else "")
        print(f"  CRYSTAL ({time.monotonic() - started:.1f} s{notes}): {answer}")
        for label, test in checks + [("no topic asked twice", lambda r: not repeated)]:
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
    if WHICH in ("both", "fit"):
        failed += await run("fit", FIT, queries)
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
