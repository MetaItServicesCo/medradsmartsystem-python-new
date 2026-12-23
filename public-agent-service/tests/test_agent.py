"""Website agent checks, with a fake Groq server that streams (no key, no network).

    cd public-agent-service
    python tests/test_agent.py
"""
from __future__ import annotations

import json
import os
import pathlib
import socket
import sys
import threading
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
os.environ.update({"PUBLIC_AGENT_ENABLED": "true", "INTERNAL_KEY": "k" * 40, "PUBLIC_AGENT_GROQ_API_KEY": "fake",
                   "ANAM_API_KEY": "anam-fake", "ANAM_AVATAR_ID": "avatar-1", "ANAM_VOICE_ID": "voice-1"})

import uvicorn  # noqa: E402
from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import StreamingResponse  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import anam, contact, graph, kb, knowledge  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.prompts import (ASK_CONTACT, ASK_REACH, CUSTOM, DEMO_BUTTON, ESCALATED, NO_ANSWER, PERSON,  # noqa: E402
                         POSITIONING, SEARCH_DOWN, UNAVAILABLE)

failures: list[str] = []


def ok(label: str, condition: bool, detail: object = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, f"  {detail}" if not condition else ""))
    if not condition:
        failures.append(label)


# ------------------------------------------------------------------ a fake Groq that streams
script: list[dict] = []   # replies to give, in order
seen: list[dict] = []     # requests received
fake = FastAPI()


def _chunk(delta: dict, finish=None) -> str:
    return "data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m",
                                  "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}) + "\n\n"


@fake.post("/v1/chat/completions")
async def completions(request: Request):
    body = await request.json()
    seen.append(body)
    reply = script.pop(0) if script else {"content": "Hello there."}
    if reply.get("fail"):
        raise HTTPException(500, "boom")
    if reply.get("rate_limited") is not None:  # Groq over its per-minute limit, asking for this wait
        raise HTTPException(429, "rate limit", headers={"retry-after": str(reply["rate_limited"])})

    def events():
        yield _chunk({"role": "assistant", "content": ""})
        for word in (reply.get("content") or "").split(" ") if reply.get("content") else []:
            yield _chunk({"content": word + " "})
        for i, (name, args) in enumerate(reply.get("tools", [])):
            yield _chunk({"tool_calls": [{"index": i, "id": f"call_{i}", "type": "function", "function": {"name": name, "arguments": ""}}]})
            text = json.dumps(args)
            for part in (text[: len(text) // 2], text[len(text) // 2:]):  # arguments arrive in pieces
                yield _chunk({"tool_calls": [{"index": i, "function": {"arguments": part}}]})
        last = json.loads(_chunk({}, "tool_calls" if reply.get("tools") else "stop")[6:])
        usage = reply.get("usage")
        if usage and usage[0] == "both":  # x_groq on the last chunk and an OpenAI usage chunk after it
            last["x_groq"] = {"usage": usage[1]}
            usage = ("usage", usage[1])
        if usage and usage[0] == "x_groq":  # Groq's own place for the counts, on the last chunk
            last["x_groq"] = {"usage": usage[1]}
        yield "data: " + json.dumps(last) + "\n\n"
        if usage and usage[0] == "usage":  # the OpenAI form: a closing chunk with no choices
            yield "data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m",
                                         "choices": [], "usage": usage[1]}) + "\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


port = _port()
server = uvicorn.Server(uvicorn.Config(fake, host="127.0.0.1", port=port, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
while not server.started:
    time.sleep(0.05)
settings.PUBLIC_AGENT_BASE_URL = f"http://127.0.0.1:{port}/v1"



async def _no_index() -> None:  # the real index and models are checked by tests/kb_golden.py
    return None


kb.sync = _no_index
# One event loop for the whole run, as under uvicorn: the Groq client keeps its connections.
api = TestClient(app).__enter__()
KEY = {"X-Internal-Key": "k" * 40}


def ask(message: str, replies: list[dict], **body) -> dict:
    """The streamed lines, gathered: the text deltas joined, and the final 'done'."""
    script[:] = replies
    seen.clear()
    response = api.post("/internal/v1/chat", json={"message": message, **body}, headers=KEY)
    assert response.status_code == 200, response.text
    events = [json.loads(line) for line in response.text.splitlines() if line]
    deltas = [e["text"] for e in events if e["type"] == "delta"]
    return {"answer": "".join(deltas).strip(), "deltas": deltas, "done": events[-1],
            "types": [e["type"] for e in events], "content_type": response.headers["content-type"]}


# ------------------------------------------------------------------ a stand-in for search (the real one is in kb_golden.py)
searched: list[str] = []
INTRO = [{"section": "2. MedRad in brief", "content": "MedRad is service software for biomedical teams.", "score": 7.1}]
passages = {"value": INTRO}


async def fake_search(query):
    searched.append(query)
    return passages["value"]


kb.search = fake_search
kb._ready = True


def names(request: dict) -> list[str]:
    return [t["function"]["name"] for t in request.get("tools", [])]


# ------------------------------------------------------------------ knowledge base and name
ok("guide text loaded", len(knowledge.TEXT.split()) > 3000)
ok("AI Assistant line fixed", "AI assistant for signed-in users" in knowledge.TEXT and "for Super Admins" not in knowledge.TEXT)
ok("named Crystal by default", settings.PUBLIC_AGENT_NAME == "Crystal" and api.get("/health").json()["name"] == "Crystal")
ok("lead capture on by default", settings.PUBLIC_AGENT_LEADS is True)
settings.PUBLIC_AGENT_LEADS = False  # the checks below up to "lead capture" are for leads off

# ------------------------------------------------------------------ contact rules (kept for when leads return)
said = "Hi, I'm Sara Khan from Acme Imaging. my email is sara.khan at acme dot com and phone +1 (555) 123-4567"
ok("name the visitor gave is kept", contact.check("name", "Sara Khan", said) == "Sara Khan")
ok("name never given is refused", contact.check("name", "John Smith", said) is None)
ok("spoken email is read as an address", contact.check("email", "sara.khan@acme.com", said) == "sara.khan@acme.com")
ok("email never given is refused", contact.check("email", "sara@other.com", said) is None)
ok("phone matched by its digits", contact.check("phone", "555-123-4567", said) == "555-123-4567")
ok("company the visitor gave is kept", contact.check("company", "Acme Imaging", said) == "Acme Imaging")
ok("part of a word is not a name", contact.check("name", "Kha", said) is None)

# ------------------------------------------------------------------ streamed answers
r = ask("Hello!", [{"content": "Hi, I'm **Crystal**. What would you like to know about MedRad?"}])
ok("answer streams in several pieces", len(r["deltas"]) > 3, r["deltas"])
ok("pieces join into the answer, markdown removed", r["answer"] == "Hi, I'm Crystal. What would you like to know about MedRad?", r["answer"])
ok("stream ends with done, nothing escalated", r["types"][-1] == "done" and r["done"]["ask_consent"] is False and r["done"]["escalate"] is None, r["done"])
ok("sent as one JSON object per line", r["content_type"].startswith("application/x-ndjson"))
req = seen[0]
ok("small talk: one model call, no search", len(seen) == 1 and searched == [])
ok("model, streaming and reasoning effort sent", req["model"] == "openai/gpt-oss-120b" and req["stream"] is True and req.get("reasoning_effort") == "medium")
ok("reply reserve kept close to what a reply needs", req["max_tokens"] == 270, req.get("max_tokens"))
ok("prompt comes first (cacheable), the guide is never sent whole, its rules section no longer appended",
   req["messages"][0]["role"] == "system" and knowledge.RULES[:200] not in req["messages"][0]["content"]
   # the guide's "MedRad in brief" is built from positioning.md, which the prompt carries on purpose
   and all(body.removeprefix(POSITIONING).strip()[:150] not in req["messages"][0]["content"] for _h, body in knowledge.SECTIONS),
   len(req["messages"][0]["content"]))
# The consultant prompt is about 10,500 characters (~2,000 tokens); half the guide still catches the guide being sent whole.
ok("prompt is far smaller than the guide", len(req["messages"][0]["content"]) < len(knowledge.TEXT) / 2, len(req["messages"][0]["content"]))
ok("leads off: search, escalate and ask (needs only) offered, model chooses",
   names(req) == ["search_kb", "escalate_to_human", "ask_visitor"] and req["tool_choice"] == "auto"
   and req["tools"][2]["function"]["parameters"]["properties"]["topic"]["enum"] == ["needs"], req.get("tools"))
ok("no citation rule any more", "[Section" not in req["messages"][0]["content"])

# ------------------------------------------------------------------ strict rules in the prompt
system = " ".join(req["messages"][0]["content"].split())  # the prompt wraps its lines
ok("prompt: knows nothing about MedRad; every product claim comes from search_kb",
   "You have no independent knowledge of MedRad." in system and "ALL factual statements about the product must be supported by passages returned by search_kb." in system
   and "Never invent, infer or exaggerate product capabilities." in system)
ok("prompt: the guide's rules merged in (privacy, no account access, no medical advice, no certifications)",
   "Never ask for passwords, payment card numbers, bank details, patient information" in system
   and "The agent cannot access individual customer accounts, invoices, payments or service requests." in system
   and "Do not provide medical advice" in system and "including HIPAA, SOC 2 or FDA approval" in system)
ok("approved positioning in the prompt, read from positioning.md, and still in the guide for search",
   " ".join(POSITIONING.split()) in system and "## ABOUT MedRad" in req["messages"][0]["content"]
   and "built for companies that service, inspect, sell and rent medical equipment" in system
   and "Approved facts about MedRad: state them without searching." in system
   and any(body.startswith(POSITIONING) for _h, body in knowledge.SECTIONS))
ok("positioning comes before the rules and the state note (fixed part, cacheable)",
   req["messages"][0]["content"].index("## ABOUT MedRad") < req["messages"][0]["content"].index("## 1. MISSION"))
ok("prompt: the consultant: explores a need MedRad doesn't cover, never promises it, hands it to the team",
   system.startswith("You are Crystal, the AI business consultant") and "be transparent that you are an AI assistant." in system
   and "Never promise feasibility" in system and "Call escalate_to_human with kind custom_requirement" in system
   and "Only the MedRad team can scope and confirm custom work." in system)
ok("prompt: no comparisons, no stretched fit", "Compare MedRad with competitors." in system and "Never stretch a fit to win a lead." in system)
ok("escalation tool: kind and reason required", graph.ESCALATE_TOOL["function"]["parameters"]["required"] == ["kind", "reason"]
   and graph.ESCALATE_TOOL["function"]["parameters"]["properties"]["kind"]["enum"] == list(graph.REPLIES))
ok("prompt: answer only what the passages support", "Answer only what the retrieved passages support:" in system)
ok("prompt: escalate when the guide has nothing", "Still no evidence: say you cannot confirm and escalate using no_answer." in system
   and "no_answer: The question remains unanswered after two searches." in system)
ok("prompt: no list of misheard words, the model reads what was meant", "Madrid" not in system and "account for transcription errors" in system)
ok("prompt: learns the visitor's needs, answers first, no feature recital",
   "Understand the visitor's organisation" in system and "Do not force business discovery before answering." in system
   and "Do not list features without understanding the context." in system)
ok("prompt: questions about the visitor go through ask_visitor, one per reply",
   "Required before asking the visitor about themselves." in system
   and "Ask one question at most per response." in system)
ok("prompt: no canned questions", "By the way" not in system and "what should I call you" not in system)
ok("prompt: unclear or side talk is not answered", "clearly intended for someone else, reply only:" in system and "Could you say it again?" in system
   and "Do not search or escalate unclear messages." in system)
ok("prompt: the visitor's language when supported, else English",
   "Respond in the visitor's language when supported; otherwise use clear English." in system)
ok("prompt: spoken replies kept short; overviews summarised, not every module listed",
   "Normally respond in 2–3 short sentences (30–50 words)." in system
   and "without listing every module or capability" in system)
ok("leads off: no contact details collected", "LEADS DISABLED:" in system and "LEADS ENABLED:" not in system
   and "Do not proactively collect personal or contact details." in system)
ok("introduces itself as Crystal", system.lstrip().startswith("You are Crystal"))
ok("visitor's message last", req["messages"][-1] == {"role": "user", "content": "Hello!"})

r = ask("उसमें वो करवा दें? है ना?", [{"content": "should not be used"}], spoken=True)
ok("spoken Hindi script: no model call", len(seen) == 0, seen)
ok("spoken Hindi script: asked to repeat", r["answer"] == "Sorry, I didn't catch that. Could you say it again?" and r["types"][-1] == "done", r)
r = ask("Ten minutes में", [{"content": "should not be used"}], spoken=True)
ok("mostly English with one Hindi word still answered", len(seen) == 1)
r = ask("नमस्ते", [{"content": "Hello! How can I help with MedRad?"}])
ok("typed text in another script still goes to the model", len(seen) == 1)

r = ask("hi", [{"content": ""}])
ok("empty reply: passed to a person, never silence", r["answer"] == ESCALATED + DEMO_BUTTON and r["done"]["escalate"] == {"kind": "no_answer", "reason": "the assistant had no answer"}, r)
r = ask("hello", [{"fail": True}, {"fail": True}])
ok("model outage gives a polite reply", r["answer"] == UNAVAILABLE and r["done"].get("failed") is True, r)
started = time.monotonic()
r = ask("What is MedRad?", [{"rate_limited": 0}, {"rate_limited": 0}, {"content": "Service software."}])
ok("over the per-minute limit with a short wait: waited and answered", r["answer"] == "Service software." and len(seen) >= 3, (len(seen), r))
r = ask("What is MedRad?", [{"rate_limited": 30}] * 4)
ok("over the limit with a long wait: polite reply, no long hold", r["answer"] == UNAVAILABLE and time.monotonic() - started < 15, r)

r = ask("Can it bill rentals?", [{"content": "Yes, rentals bill on dates."}], spoken=True,
        history=[{"role": "user", "text": "hi"}, {"role": "assistant", "text": "Hello!"}])
ok("spoken message marked for the model", seen[0]["messages"][-1]["content"] == "(spoken) Can it bill rentals?")
ok("history passed in order", [m["role"] for m in seen[0]["messages"][1:3]] == ["user", "assistant"])
ok("state note says it was spoken", "The latest message was spoken" in seen[0]["messages"][-2]["content"])

# ------------------------------------------------------------------ search_kb: answers only from evidence
searched.clear()
r = ask("Uh, can you give me a brief introduction of Madrid?", [
    {"content": None, "tools": [("search_kb", {"query": "MedRad introduction overview"})]},
    {"content": "MedRad is service software for biomedical teams."},
], spoken=True)
first, second = seen
ok("spoken name that sounds like the product reaches the model as the product",
   first["messages"][-1]["content"] == "(spoken) Uh, can you give me a brief introduction of MedRad?", first["messages"][-1])
ok("the model's own query is searched", searched == ["MedRad introduction overview"], searched)
heard = graph._product_heard
ok("sounds like the product: Madrid, Med Rad, Mad Rad, Metrad, Madrid's",
   [heard(t) for t in ("tell me about Madrid", "is Med Rad good", "mad rad pricing", "Metrad?", "Madrid's billing")]
   == ["tell me about MedRad", "is MedRad good", "MedRad pricing", "MedRad?", "MedRad's billing"])
ok("other words left alone", [heard(t) for t in ("made it", "my dread", "medical radar", "I need the software", "mad at it")]
   == ["made it", "my dread", "medical radar", "I need the software", "mad at it"])
tool_msg = second["messages"][-1]
ok("passages go back to the model with their section", tool_msg["role"] == "tool" and tool_msg["content"].startswith("[2. MedRad in brief]\nMedRad is service software"), tool_msg)
ok("with evidence the model answers freely", second["tool_choice"] == "auto")
ok("answer streamed after the search", r["answer"] == "MedRad is service software for biomedical teams." and len(r["deltas"]) > 3, r)
ok("two model calls for a question, not escalated", len(seen) == 2 and r["done"]["escalate"] is None)

passages["value"] = []
searched.clear()
r = ask("Do you integrate with Epic?", [
    {"content": None, "tools": [("search_kb", {"query": "Epic EHR integration"})]},
    {"content": None, "tools": [("search_kb", {"query": "hospital system integration"})]},
    {"content": "should never be called"},
])
ok("no evidence: the model is told not to answer", seen[1]["messages"][-1]["content"] == graph.NO_EVIDENCE)
ok("no evidence: next call must be a tool (search again or escalate)", seen[1]["tool_choice"] == "required" and names(seen[1]) == ["search_kb", "escalate_to_human"], seen[1].get("tool_choice"))
ok("two empty searches: escalated by code, no third call", len(seen) == 2 and searched == ["Epic EHR integration", "hospital system integration"], (len(seen), searched))
ok("escalation reply is fixed text", r["answer"] == NO_ANSWER + ESCALATED + DEMO_BUTTON, r["answer"])
ok("escalation flag raised with the reason", r["done"]["escalate"] == {"kind": "no_answer", "reason": "not in the guide: hospital system integration"}, r["done"])

r = ask("Is there an SLA?", [
    {"content": None, "tools": [("search_kb", {"query": "MedRad uptime SLA"})]},
    {"content": None, "tools": [("escalate_to_human", {"reason": "asks about an uptime SLA"})]},
])
ok("model may escalate itself after no evidence", r["answer"] == NO_ANSWER + ESCALATED + DEMO_BUTTON and r["done"]["escalate"] == {"kind": "no_answer", "reason": "asks about an uptime SLA"}, r)

r = ask("Do you work with Cerner?", [
    {"content": None, "tools": [("search_kb", {"query": "Cerner integration"})]},
    {"content": "Yes, MedRad integrates with Cerner and Epic out of the box."},
])
ok("a made-up answer after no evidence is never shown", "Cerner" not in r["answer"] and r["answer"] == NO_ANSWER + ESCALATED + DEMO_BUTTON, r["answer"])
ok("and the chat is escalated", r["done"]["escalate"] == {"kind": "no_answer", "reason": "not in the guide"}, r["done"])

passages["value"] = INTRO
r = ask("Can I talk to a real person?", [{"content": None, "tools": [("escalate_to_human", {"kind": "person", "reason": "asked for a person"})]}])
ok("asked for a person: one call, fixed reply, flag raised", len(seen) == 1 and r["answer"] == PERSON + DEMO_BUTTON
   and r["done"]["escalate"] == {"kind": "person", "reason": "asked for a person"}, r)
r = ask("What does it cost?", [{"content": "Pricing is something our team handles.", "tools": [("escalate_to_human", {"kind": "demo_pricing", "reason": "pricing"})]}])
ok("the model's own words then the fixed escalation", r["answer"] == "Pricing is something our team handles. " + ESCALATED + DEMO_BUTTON
   and r["done"]["escalate"]["kind"] == "demo_pricing", r["answer"])

passages["value"] = []
r = ask("We manage patients and their discharge status", [
    {"content": None, "tools": [("search_kb", {"query": "patient management discharge status"})]},
    {"content": None, "tools": [("escalate_to_human", {"kind": "custom_requirement", "reason": "patient status tracking"})]},
])
ok("a need not covered: the team looks at it, never 'I don't have that information'",
   r["answer"] == CUSTOM + DEMO_BUTTON and NO_ANSWER not in r["answer"] and "MedRad" in CUSTOM, r["answer"])
ok("and the requirement is flagged as such", r["done"]["escalate"] == {"kind": "custom_requirement", "reason": "patient status tracking"}, r["done"])
r = ask("Is there an SLA?", [
    {"content": None, "tools": [("search_kb", {"query": "uptime SLA"})]},
    {"content": None, "tools": [("escalate_to_human", {"kind": "made_up", "reason": "SLA"})]},
])
ok("an unknown kind is treated as no answer", r["answer"] == NO_ANSWER + ESCALATED + DEMO_BUTTON and r["done"]["escalate"]["kind"] == "no_answer", r)
ok("no evidence: the model is told which kind fits a need", "custom_requirement" in graph.NO_EVIDENCE)
passages["value"] = INTRO
r = ask("We also run patient intake", [{"content": "MedRad doesn't handle patient intake, but it covers your equipment and service work.",
                                         "tools": [("escalate_to_human", {"kind": "custom_requirement", "reason": "patient intake"})]}])
ok("the model's fit answer, then the custom-requirement hand-off",
   r["answer"] == "MedRad doesn't handle patient intake, but it covers your equipment and service work. " + CUSTOM + DEMO_BUTTON, r["answer"])

r = ask("One more thing about rentals", [{"content": "Sure, what would you like to know?"}], messages=9)
ok("long chat: flag raised once, model told to mention a representative",
   r["done"]["escalate"] == {"kind": "person", "reason": "long conversation without contact details"} and "representatives can help" in seen[0]["messages"][-2]["content"], r["done"])
r = ask("And another", [{"content": "Go ahead."}], messages=12, escalated=True)
ok("long chat already escalated: no second flag", r["done"]["escalate"] is None and "representative" not in seen[0]["messages"][-2]["content"], r["done"])
r = ask("Short chat", [{"content": "Hi."}], messages=3)
ok("short chat: no flag", r["done"]["escalate"] is None)

searched.clear()
r = ask("tell me more", [{"content": None, "tools": [("search_kb", {"query": "x"})]}] * 5 + [{"content": "Here is what I found."}])
ok("search loop stops after four rounds", len(searched) == 4 and len(seen) == 5 and "tools" not in seen[-1], (len(searched), len(seen)))
r = ask("what?", [{"content": None, "tools": [("save_contact", {"name": "x"})]}])
ok("a tool not offered is never run: escalated instead", r["answer"] == ESCALATED + DEMO_BUTTON and len(seen) == 1 and r["done"]["saved"] == {}, (len(seen), r))
ok("health says search is on", api.get("/health").json()["search"] is True and api.get("/health").json()["chat"] is True)

kb._ready = False
kb._last_try = time.monotonic()  # no background retry during the test
r = ask("What is MedRad?", [{"content": "should not be used"}])
ok("search unavailable: no model call, no whole guide, fixed reply", len(seen) == 0 and r["answer"] == SEARCH_DOWN, r)
ok("search unavailable: health hides the assistant", api.get("/health").json()["chat"] is False)
kb._ready = True

# ------------------------------------------------------------------ lead capture, when switched on
settings.PUBLIC_AGENT_LEADS = True
r = ask("Tell me about MedRad", [
    {"content": None, "tools": [("search_kb", {"query": "MedRad overview"}), ("ask_visitor", {"topic": "needs"})]},
    {"content": "MedRad is service software. What kind of team do you run?"},
])
ok("leads on: tools offered, no permission buttons",
   names(seen[0]) == ["search_kb", "escalate_to_human", "ask_visitor", "save_contact"], names(seen[0]))
ok("leads on: every topic can be asked about",
   seen[0]["tools"][2]["function"]["parameters"]["properties"]["topic"]["enum"] == ["needs", "name", "company_or_role", "email_or_phone", "follow_up"])
ok("ask in the same step as the search: no extra model call", len(seen) == 2)
ok("ask allowed: the model is told to ask that one thing", "Go ahead" in seen[1]["messages"][-1]["content"], seen[1]["messages"][-1])
ok("the topic asked goes back to the backend", r["done"]["asked"] == "needs", r["done"])
system = " ".join(seen[0]["messages"][0]["content"].split())
ok("leads on: needs before who they are; demo or pricing escalates at once; the hand-off message is not repeated",
   "LEADS ENABLED:" in system and "LEADS DISABLED:" not in system
   and "Understand business needs before collecting contact details." in system
   and "respect the request and escalate immediately" in system and "do not duplicate that message" in system)
ok("prompt: never repeats what was already said", "repeat explanations unnecessarily" in system)
ok("leads on: no promise the details were sent", "claim details were forwarded or submitted." in system)
note = seen[0]["messages"][-2]["content"]
ok("leads on: state says nothing known yet", "Known about the visitor: nothing yet" in note and "Already asked" not in note, note)
ok("leads on: every turn the note reminds to save what the visitor shares", "call save_contact with it in this step" in note, note)
ok("leads on: nothing known: no relate-to-their-work line", "Relate your answer" not in note)


def ask_result(topic: str, **body) -> tuple[str, str | None]:
    r = ask("ok", [{"content": None, "tools": [("ask_visitor", {"topic": topic})]}, {"content": "Sure."}], **body)
    return seen[1]["messages"][-1]["content"], r["done"]["asked"]


said, asked = ask_result("name", messages=4, asked={"needs": [3]})
ok("pacing: not right after another question", said.startswith("Not now") and "recently" in said and asked is None, said)
said, asked = ask_result("name", messages=6, asked={"needs": [3]})
ok("pacing: allowed after the gap", said.startswith("Go ahead") and asked == "name", said)
said, asked = ask_result("name", messages=9, asked={"name": [3]})
ok("pacing: a topic asked once is never asked again", said.startswith("Not now") and "never ask about it again" in said.lower(), said)
said, asked = ask_result("name", messages=9, contact={"name": "Taha"})
ok("pacing: a known detail is not asked", said.startswith("Not now") and "Already known" in said, said)
said, asked = ask_result("company_or_role", messages=9, contact={"role": "biomed service company"})
ok("pacing: company or role known from the role", said.startswith("Not now") and "Already known" in said, said)
said, asked = ask_result("needs", messages=5, asked={"needs": [4]})
ok("discovery: a follow-up about their work while they answer", said.startswith("Go ahead") and asked == "needs", said)
said, asked = ask_result("needs", messages=6, asked={"needs": [3, 4, 5]})
ok("discovery: at most PUBLIC_AGENT_DISCOVERY_MAX questions about their work", said.startswith("Not now"), said)
said, asked = ask_result("needs", messages=7, asked={"needs": [4]})
ok("discovery: no going back to it once the visitor moved on", said.startswith("Not now") and "asked about their work already" in said, said)
said, asked = ask_result("name", messages=5, asked={"needs": [4]})
ok("discovery follow-up doesn't open the gap for other topics", said.startswith("Not now") and "recently" in said, said)
said, asked = ask_result("hobbies", messages=9)
ok("pacing: unknown topics refused", said.startswith("Not now") and asked is None, said)
r = ask("ok", [{"content": None, "tools": [("ask_visitor", {"topic": "needs"}), ("ask_visitor", {"topic": "name"})]},
               {"content": "Sure."}])
ok("pacing: one question per reply", seen[1]["messages"][-2]["content"].startswith("Go ahead")
   and "already has its question" in seen[1]["messages"][-1]["content"] and r["done"]["asked"] == "needs")
r = ask("thanks", [{"content": "You're welcome."}], asked={"name": [1], "needs": [2]}, messages=3, contact={"name": "Taha"})
note = seen[0]["messages"][-2]["content"]
ok("state note: what is known and what was asked", "name: Taha" in note and "Already asked about: name, needs" in note, note)
ok("state note: last reply's question named, so its answer gets saved", "Your last reply asked about what their organisation does" in note, note)
r = ask("thanks", [{"content": "You're welcome."}], asked={"needs": [1]}, messages=5, contact={"needs": "faster invoicing"})
note = seen[0]["messages"][-2]["content"]
ok("state note: an older question is not named as just asked", "Your last reply asked" not in note, note)
ok("state note: needs known: relate the answer to them", "Relate your answer to what they told you" in note, note)
r = ask("We are a biomed service company of 12 techs, invoices take forever", [
    {"content": None, "tools": [("save_contact", {"role": "biomed service company", "team_size": "12 technicians",
                                                  "needs": "faster invoicing"})]},
    {"content": "That helps."},
])
ok("profile saved in the model's own words", r["done"]["saved"] == {"role": "biomed service company", "team_size": "12 technicians",
                                                                    "needs": "faster invoicing"}, r["done"])
r = ask("I'm Sara Khan", [
    {"content": None, "tools": [("save_contact", {"name": "Sara Khan"})]},
    {"content": "Nice to meet you, Sara."},
])
ok("leads on: name saved on its own", r["done"]["saved"] == {"name": "Sara Khan"} and r["done"]["ask_consent"] is False, r["done"])
r = ask("and the email is sara@acme.com", [
    {"content": None, "tools": [("save_contact", {"email": "sara@acme.com", "interest": "a demo"})]},
    {"content": "Thanks, Sara."},
], contact={"name": "Sara Khan"})
ok("leads on: email added later", r["done"]["saved"] == {"email": "sara@acme.com", "interest": "a demo"}, r["done"])
r = ask("I want a call", [
    {"content": None, "tools": [("save_contact", {"name": "Bob Stone", "phone": "555 000 1111"})]},
    {"content": "May I have your name?"},
])
ok("leads on: invented contact refused", r["done"]["saved"] == {}, r["done"])
loop = [{"content": None, "tools": [("save_contact", {})]}] * 4 + [{"content": "Let me help."}]
r = ask("hi", list(loop))
ok("leads on: tool loop stops after four rounds", r["answer"] == "Let me help." and len(seen) == 5 and "tools" not in seen[-1], len(seen))
r = ask("Can I talk to someone about rentals?", [{"content": None, "tools": [("escalate_to_human", {"reason": "rental questions"})]}])
ok("leads on: escalation asks for contact details", r["answer"] == ESCALATED + ASK_CONTACT and r["done"]["escalate"] == {"kind": "no_answer", "reason": "rental questions"}
   and r["done"]["asked"] == "email_or_phone", r)
r = ask("Can I talk to someone?", [{"content": None, "tools": [("escalate_to_human", {"reason": "a call"})]}], contact={"name": "Taha"})
ok("leads on: name known: escalation asks only for a way to reach them", r["answer"] == ESCALATED + ASK_REACH, r["answer"])
r = ask("Can I talk to someone?", [{"content": None, "tools": [("escalate_to_human", {"reason": "a call"})]}],
        asked={"email_or_phone": [2]}, messages=4)
ok("leads on: a demo or pricing hand-off asks for a way to reach them even if asked before",
   r["answer"] == ESCALATED + ASK_CONTACT and r["done"]["asked"] == "email_or_phone", r["answer"])
ok("escalation says a representative gives the details and asks for contact", "give you the details" in ESCALATED and "so they can reach you" in ASK_CONTACT)
r = ask("Talk to someone", [{"content": None, "tools": [("escalate_to_human", {"reason": "wants a call"})]}],
        contact={"name": "Sara Khan", "email": "sara@acme.com"})
ok("leads on: no contact question once name and email are known", r["answer"] == ESCALATED + DEMO_BUTTON, r["answer"])
r = ask("This looks useful", [{"content": "Glad it helps."}], messages=9)
ok("leads on: long chat without contact: flagged, representative mentioned",
   "representatives can help" in seen[0]["messages"][-2]["content"] and r["done"]["escalate"] is not None)
r = ask("This looks useful", [{"content": "Glad it helps."}], messages=9, contact={"name": "Sara Khan", "phone": "555 000 1111"})
ok("leads on: long chat with contact given: not flagged", r["done"]["escalate"] is None, r["done"])
settings.PUBLIC_AGENT_LEADS = False

# ------------------------------------------------------------------ the guide as pieces (small-to-big)
every = kb.pieces()
ok("every guide section is indexed", {p.section for p in every} == set(range(len(knowledge.SECTIONS))), len(every))
ok("the answering rules are not indexed (they are in the prompt)", all(knowledge.RULES[:60] not in p.text for p in every))
ok("pieces keep every sentence of the guide",
   all(sentence in "\n".join(p.text for p in every if p.section == s)
       for s, (_h, body) in enumerate(knowledge.SECTIONS) for line in body.splitlines() if line.strip()
       for sentence in kb._SENTENCE.split(line.strip())))
ok("a question is kept with its answer", all("\nA:" in p.text for p in every if p.text.startswith("Q:")))
card = [p.text for p in every if "Card | Paid on the invoice page" in p.text and p.text.count("\n") == 1]
ok("a table row carries the table's header", card and card[0].startswith("Way to pay | How it works"), card)
bill = [p.text for p in every if p.text.endswith("- Bill daily, weekly, every two weeks, monthly, quarterly or on a custom schedule.")]
ok("a bullet carries the line that introduces it", bill and bill[0].startswith("What you can do in Rentals:"), bill)
ok("tables and lists are also searchable whole", any(p.text.count("\n") > 15 and "Dashboard |" in p.text for p in every))
windows = kb._pieces_of(("text", "", ["One a. Two b. Three c. Four d. Five e."]))
ok("paragraphs split into sentence windows that overlap", windows == ["One a. Two b. Three c.", "Three c. Four d. Five e."], windows)
ok("pieces are small", sorted(len(p.text) for p in every)[len(every) // 2] < 200)
rentals = next(s for s in range(len(knowledge.SECTIONS)) if kb.title(s) == "Rentals")
ok("a short section is returned whole", kb.context(rentals, {3}) == knowledge.SECTIONS[rentals][1])
general = next(s for s in range(len(knowledge.SECTIONS)) if kb.title(s) == "General questions")
hipaa = next(b for b, blk in enumerate(kb._BLOCKS[general]) if "HIPAA" in blk[2][0])
text = kb.context(general, {hipaa})
ok("a long section returns its opening and the matched block whole",
   text.startswith("Q: What is MedRad?") and "Is MedRad HIPAA compliant?\nA: I can't confirm" in text and "Do I need to install" not in text, text)
ok("version is stable for the same guide", kb.version() == kb.version())

# ------------------------------------------------------------------ access and switches
ok("no key refused", api.post("/internal/v1/chat", json={"message": "hi"}).status_code == 401)
ok("wrong key refused", api.post("/internal/v1/chat", json={"message": "hi"}, headers={"X-Internal-Key": "x" * 40}).status_code == 401)
ok("over-long message refused", api.post("/internal/v1/chat", json={"message": "x" * 1001}, headers=KEY).status_code == 422)
settings.PUBLIC_AGENT_ENABLED = False
ok("switched off answers 503", api.post("/internal/v1/chat", json={"message": "hi"}, headers=KEY).status_code == 503)
ok("switched off: health says so", api.get("/health").json()["chat"] is False)
settings.PUBLIC_AGENT_ENABLED = True

# ------------------------------------------------------------------ Anam token
body = anam.token_request()
ok("Anam's own AI switched off", body["personaConfig"]["llmId"] == "CUSTOMER_CLIENT_V1")
ok("Anam persona named Crystal", body["personaConfig"]["name"] == "Crystal")
ok("Anam listens in English only", body["personaConfig"]["languageCode"] == "en")
ok("session length capped", body["personaConfig"]["maxSessionLengthSeconds"] == 300)
ok("token single use, two minutes", body["maxSessions"] == 1 and body["expiresInSeconds"] == 120)


class FakeAnam:
    status = 200
    payload: dict = {"sessionToken": "tok-123"}
    calls: list = []

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json, headers):
        FakeAnam.calls.append((url, json, headers))
        import httpx
        return httpx.Response(FakeAnam.status, json=FakeAnam.payload)


anam.httpx.AsyncClient = FakeAnam  # type: ignore[assignment]
response = api.post("/internal/v1/avatar-token", headers=KEY)
ok("avatar token returned", response.status_code == 200 and response.json() == {"session_token": "tok-123"}, response.text)
url, sent, headers = FakeAnam.calls[-1]
ok("Anam called with our key on the server", url == "https://api.anam.ai/v1/auth/session-token" and headers["Authorization"] == "Bearer anam-fake")
FakeAnam.status, FakeAnam.payload = 401, {"error": "bad key"}
response = api.post("/internal/v1/avatar-token", headers=KEY)
ok("Anam refusal is a 502 without details", response.status_code == 502 and "anam-fake" not in response.text)
settings.ANAM_API_KEY = ""
ok("no Anam key: video off, chat on", api.get("/health").json()["video"] is False and api.get("/health").json()["chat"] is True)

# ------------------------------------------------------------------ token counts, to see prompt caching
import logging  # noqa: E402

logged: list[str] = []


class _Keep(logging.Handler):
    def emit(self, record):
        logged.append(record.getMessage())


logging.getLogger("public_agent.llm").addHandler(_Keep())
logging.getLogger("public_agent.llm").setLevel(logging.INFO)
counts = {"prompt_tokens": 3100, "completion_tokens": 40, "total_tokens": 3140, "prompt_tokens_details": {"cached_tokens": 2944}}
for form in ("usage", "x_groq", "both"):
    logged.clear()
    result = ask("What is MedRad?", [{"content": "MedRad is service software.", "usage": (form, counts)}])
    ok(f"usage asked for in the stream ({form})", seen[0].get("stream_options") == {"include_usage": True}, seen[0].get("stream_options"))
    ok(f"prompt and cached tokens logged once ({form})",
       logged.count("Groq usage prompt_tokens=3100 cached_tokens=2944 completion_tokens=40") == 1
       and sum("Groq usage" in m for m in logged) == 1, logged)
    ok(f"answer unchanged by the counts ({form})", result["answer"] == "MedRad is service software.", result["answer"])
logged.clear()
ask("What is MedRad?", [{"content": "MedRad is service software.",
                         "usage": ("usage", {"prompt_tokens": 3100, "completion_tokens": 40, "total_tokens": 3140})}])
ok("no cache report counts as 0 cached", "Groq usage prompt_tokens=3100 cached_tokens=0 completion_tokens=40" in logged, logged)
logged.clear()
ask("What is MedRad?", [{"content": "MedRad is service software."}])
ok("no counts sent: nothing logged, nothing breaks", not any("Groq usage" in m for m in logged), logged)

server.should_exit = True
print(f"\n{len(failures)} failed" if failures else "\nall passed")
sys.exit(1 if failures else 0)
