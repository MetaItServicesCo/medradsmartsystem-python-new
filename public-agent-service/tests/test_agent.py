"""Website agent checks, with a fake Groq server (no key, no network).

    cd public-agent-service
    python tests/test_agent.py
"""
from __future__ import annotations

import asyncio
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
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import anam, contact, knowledge  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.prompts import FALLBACK, UNAVAILABLE  # noqa: E402

failures: list[str] = []


def ok(label: str, condition: bool, detail: object = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, f"  {detail}" if not condition else ""))
    if not condition:
        failures.append(label)


# ------------------------------------------------------------------ a fake Groq
script: list[dict] = []   # replies to give, in order
seen: list[dict] = []     # requests received
fake = FastAPI()


@fake.post("/v1/chat/completions")
async def completions(request: Request) -> dict:
    body = await request.json()
    seen.append(body)
    reply = script.pop(0) if script else {"content": "Hello. [Section: Conversation]"}
    message = {"role": "assistant", "content": reply.get("content")}
    if reply.get("tools"):
        message["tool_calls"] = [{"id": f"call_{i}", "type": "function",
                                  "function": {"name": name, "arguments": json.dumps(args)}}
                                 for i, (name, args) in enumerate(reply["tools"])]
    if reply.get("fail"):
        from fastapi import HTTPException
        raise HTTPException(500, "boom")
    return {"id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if reply.get("tools") else "stop"}]}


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

# One event loop for the whole run, as under uvicorn: the Groq client keeps its connections.
api = TestClient(app).__enter__()
KEY = {"X-Internal-Key": "k" * 40}


def ask(message: str, replies: list[dict], **body) -> dict:
    script[:] = replies
    seen.clear()
    response = api.post("/internal/v1/chat", json={"message": message, **body}, headers=KEY)
    assert response.status_code == 200, response.text
    return response.json()


# ------------------------------------------------------------------ knowledge base
ok("guide text loaded", len(knowledge.TEXT.split()) > 3000)
ok("module section citable", knowledge.section("Service Requests") == "Service Requests")
ok("numbered section citable without its number", knowledge.section("general questions") == "9. General questions")
ok("made-up section refused", knowledge.section("Pricing plans") is None)
ok("AI Assistant line fixed", "AI assistant for signed-in users" in knowledge.TEXT and "for Super Admins" not in knowledge.TEXT)

# ------------------------------------------------------------------ contact rules
said = "Hi, I'm Sara Khan from Acme Imaging. my email is sara.khan at acme dot com and phone +1 (555) 123-4567"
ok("name the visitor gave is kept", contact.check("name", "Sara Khan", said) == "Sara Khan")
ok("name never given is refused", contact.check("name", "John Smith", said) is None)
ok("spoken email is read as an address", contact.check("email", "sara.khan@acme.com", said) == "sara.khan@acme.com")
ok("email never given is refused", contact.check("email", "sara@other.com", said) is None)
ok("malformed email refused", contact.check("email", "sara.khan", said) is None)
ok("phone matched by its digits", contact.check("phone", "555-123-4567", said) == "555-123-4567")
ok("phone never given is refused", contact.check("phone", "555 999 0000", said) is None)
ok("company the visitor gave is kept", contact.check("company", "Acme Imaging", said) == "Acme Imaging")
ok("part of a word is not a name", contact.check("name", "Kha", said) is None)
ok("non-text value refused", contact.check("name", 42, said) is None)

# ------------------------------------------------------------------ answers and citations
r = ask("What is MedRad?", [{"content": "MedRad is **service software** for biomedical teams. [Section: 2. MedRad in brief]"}])
ok("answer returned without its tag or markdown", r["answer"] == "MedRad is service software for biomedical teams.", r)
ok("section returned as the guide names it", r["section"] == "2. MedRad in brief", r)
req = seen[0]
ok("model and reasoning effort sent", req["model"] == "openai/gpt-oss-120b" and req.get("reasoning_effort") == "low", req.get("model"))
ok("rules and whole guide come first (cacheable)", req["messages"][0]["role"] == "system" and knowledge.TEXT[:200] in req["messages"][0]["content"])
ok("tools offered", {t["function"]["name"] for t in req["tools"]} == {"save_contact", "ask_permission"})
ok("visitor's message last", req["messages"][-1] == {"role": "user", "content": "What is MedRad?"})

r = ask("Do you integrate with Epic?", [{"content": "Yes, it connects to Epic."}, {"content": "I don't have details on that. [Section: 9. General questions]"}])
ok("answer without a section is retried", r["answer"].startswith("I don't have details") and len(seen) == 2, r)
ok("retry is told why", "must end with the guide section" in seen[1]["messages"][-1]["content"])

r = ask("Is it HIPAA certified?", [{"content": "Yes. [Section: Certifications]"}, {"content": "Yes, fully. [Section: Made Up]"}])
ok("uncited twice gives the safe fallback", r["answer"] == FALLBACK and r["section"] == "Conversation", r)

r = ask("hello", [{"fail": True}, {"fail": True}])
ok("model outage gives a polite reply, not an error", r["answer"] == UNAVAILABLE and r.get("failed") is True, r)

r = ask("Can it bill rentals?", [{"content": "Yes, rentals bill on dates. [Section: rentals]"}], spoken=True,
        history=[{"role": "user", "text": "hi"}, {"role": "assistant", "text": "Hello!"}])
ok("spoken message marked for the model", seen[0]["messages"][-1]["content"] == "(spoken) Can it bill rentals?")
ok("history passed in order", [m["role"] for m in seen[0]["messages"][1:3]] == ["user", "assistant"])
ok("state note before the message", "The latest message was spoken" in seen[0]["messages"][-2]["content"])

# ------------------------------------------------------------------ lead capture
r = ask("I'd like a demo. I'm Sara Khan, sara@acme.com", [
    {"content": None, "tools": [("save_contact", {"name": "Sara Khan", "email": "sara@acme.com", "interest": "a demo", "wants_person": True})]},
    {"content": None, "tools": [("ask_permission", {})]},
    {"content": "Thanks Sara. Please tap Yes or No below. [Section: Conversation]"},
])
ok("contact saved through the tool", r["saved"] == {"name": "Sara Khan", "email": "sara@acme.com", "interest": "a demo", "wants_person": True}, r)
ok("permission buttons requested", r["ask_consent"] is True, r)
ok("tool results go back to the model", any(m.get("role") == "tool" and m["content"].startswith("Saved: name, email") for m in seen[1]["messages"]))

r = ask("I want a call", [
    {"content": None, "tools": [("save_contact", {"name": "Bob Stone", "phone": "555 000 1111"})]},
    {"content": None, "tools": [("ask_permission", {})]},
    {"content": "May I have your name? [Section: Conversation]"},
])
ok("invented contact refused", r["saved"] == {}, r)
ok("no buttons without a name and email or phone", r["ask_consent"] is False, r)
ok("model told what was refused", "Not saved" in seen[1]["messages"][-1]["content"])

r = ask("yes 555 222 3333", [
    {"content": None, "tools": [("save_contact", {"phone": "555 222 3333"})]},
    {"content": None, "tools": [("ask_permission", {})]},
    {"content": "Please tap Yes below. [Section: Conversation]"},
], contact={"name": "Ann Lee"}, history=[{"role": "user", "text": "I'm Ann Lee"}])
ok("details from earlier turns count", r["saved"].get("phone") == "555 222 3333" and r["ask_consent"] is True, r)

r = ask("call me", [{"content": None, "tools": [("ask_permission", {})]}, {"content": "Done. [Section: Conversation]"}],
        contact={"name": "Ann Lee", "email": "ann@x.com"}, consent="given")
ok("no second permission once given", r["ask_consent"] is False, r)

loop = [{"content": None, "tools": [("save_contact", {})]}] * 3 + [{"content": "Let me help. [Section: Conversation]"}]
r = ask("hi", list(loop))
ok("tool loop stops after three rounds", r["answer"] == "Let me help." and "tools" not in seen[-1], (r, len(seen)))

# ------------------------------------------------------------------ access and switches
ok("health reports ready", api.get("/health").json()["chat"] is True)
ok("no key refused", api.post("/internal/v1/chat", json={"message": "hi"}).status_code == 401)
ok("wrong key refused", api.post("/internal/v1/chat", json={"message": "hi"}, headers={"X-Internal-Key": "x" * 40}).status_code == 401)
ok("over-long message refused", api.post("/internal/v1/chat", json={"message": "x" * 1001}, headers=KEY).status_code == 422)
settings.PUBLIC_AGENT_ENABLED = False
ok("switched off answers 503", api.post("/internal/v1/chat", json={"message": "hi"}, headers=KEY).status_code == 503)
ok("switched off: health says so", api.get("/health").json() == {**api.get("/health").json(), "chat": False, "video": False})
settings.PUBLIC_AGENT_ENABLED = True

# ------------------------------------------------------------------ Anam token
body = anam.token_request()
ok("Anam's own AI switched off", body["personaConfig"]["llmId"] == "CUSTOMER_CLIENT_V1")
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
ok("avatar token needs the internal key", api.post("/internal/v1/avatar-token").status_code == 401)
settings.ANAM_API_KEY = ""
ok("no Anam key: video off, chat on", api.get("/health").json()["video"] is False and api.get("/health").json()["chat"] is True)
ok("no Anam key: token refused", api.post("/internal/v1/avatar-token", headers=KEY).status_code == 503)

server.should_exit = True
print(f"\n{len(failures)} failed" if failures else "\nall passed")
sys.exit(1 if failures else 0)
