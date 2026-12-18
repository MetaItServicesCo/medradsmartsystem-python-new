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

from app import anam, contact, knowledge  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402
from app.prompts import FALLBACK, UNAVAILABLE  # noqa: E402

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

    def events():
        yield _chunk({"role": "assistant", "content": ""})
        for word in (reply.get("content") or "").split(" ") if reply.get("content") else []:
            yield _chunk({"content": word + " "})
        for i, (name, args) in enumerate(reply.get("tools", [])):
            yield _chunk({"tool_calls": [{"index": i, "id": f"call_{i}", "type": "function", "function": {"name": name, "arguments": ""}}]})
            text = json.dumps(args)
            for part in (text[: len(text) // 2], text[len(text) // 2:]):  # arguments arrive in pieces
                yield _chunk({"tool_calls": [{"index": i, "function": {"arguments": part}}]})
        yield _chunk({}, "tool_calls" if reply.get("tools") else "stop")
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


# ------------------------------------------------------------------ knowledge base and name
ok("guide text loaded", len(knowledge.TEXT.split()) > 3000)
ok("AI Assistant line fixed", "AI assistant for signed-in users" in knowledge.TEXT and "for Super Admins" not in knowledge.TEXT)
ok("named Crystal by default", settings.PUBLIC_AGENT_NAME == "Crystal" and api.get("/health").json()["name"] == "Crystal")
ok("lead capture off by default", settings.PUBLIC_AGENT_LEADS is False)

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
r = ask("What is MedRad?", [{"content": "MedRad is **service software** for biomedical teams."}])
ok("answer streams in several pieces", len(r["deltas"]) > 3, r["deltas"])
ok("pieces join into the answer, markdown removed", r["answer"] == "MedRad is service software for biomedical teams.", r["answer"])
ok("stream ends with done", r["types"][-1] == "done" and r["done"]["ask_consent"] is False)
ok("sent as one JSON object per line", r["content_type"].startswith("application/x-ndjson"))
req = seen[0]
ok("one model call per answer", len(seen) == 1)
ok("model, streaming and reasoning effort sent", req["model"] == "openai/gpt-oss-120b" and req["stream"] is True and req.get("reasoning_effort") == "low")
ok("rules and whole guide come first (cacheable)", req["messages"][0]["role"] == "system" and knowledge.TEXT[:200] in req["messages"][0]["content"])
ok("no citation rule any more", "[Section" not in req["messages"][0]["content"])
ok("leads off: no tools offered", "tools" not in req)
ok("leads off: points to Request a demo", "Request a demo button" in req["messages"][0]["content"] and "save_contact" not in req["messages"][0]["content"])
ok("introduces itself as Crystal", req["messages"][0]["content"].startswith("You are Crystal"))
ok("visitor's message last", req["messages"][-1] == {"role": "user", "content": "What is MedRad?"})

r = ask("hi", [{"content": ""}])
ok("empty reply gives the fallback", r["answer"] == FALLBACK, r)

r = ask("hello", [{"fail": True}, {"fail": True}])
ok("model outage gives a polite reply", r["answer"] == UNAVAILABLE and r["done"].get("failed") is True, r)

r = ask("Can it bill rentals?", [{"content": "Yes, rentals bill on dates."}], spoken=True,
        history=[{"role": "user", "text": "hi"}, {"role": "assistant", "text": "Hello!"}])
ok("spoken message marked for the model", seen[0]["messages"][-1]["content"] == "(spoken) Can it bill rentals?")
ok("history passed in order", [m["role"] for m in seen[0]["messages"][1:3]] == ["user", "assistant"])
ok("state note says it was spoken", "The latest message was spoken" in seen[0]["messages"][-2]["content"])

# ------------------------------------------------------------------ lead capture, when switched on
settings.PUBLIC_AGENT_LEADS = True
r = ask("I'd like a demo. I'm Sara Khan, sara@acme.com", [
    {"content": None, "tools": [("save_contact", {"name": "Sara Khan", "email": "sara@acme.com", "interest": "a demo"})]},
    {"content": None, "tools": [("ask_permission", {})]},
    {"content": "Thanks Sara. Please tap Yes or No below."},
])
ok("leads on: tools offered", {t["function"]["name"] for t in seen[0]["tools"]} == {"save_contact", "ask_permission"})
ok("leads on: streamed tool calls are read", r["done"]["saved"] == {"name": "Sara Khan", "email": "sara@acme.com", "interest": "a demo"}, r["done"])
ok("leads on: buttons requested", r["done"]["ask_consent"] is True)
ok("leads on: answer streamed after the tools", r["answer"] == "Thanks Sara. Please tap Yes or No below.", r["answer"])
r = ask("I want a call", [
    {"content": None, "tools": [("save_contact", {"name": "Bob Stone", "phone": "555 000 1111"})]},
    {"content": None, "tools": [("ask_permission", {})]},
    {"content": "May I have your name?"},
])
ok("leads on: invented contact refused, no buttons", r["done"]["saved"] == {} and r["done"]["ask_consent"] is False, r["done"])
loop = [{"content": None, "tools": [("save_contact", {})]}] * 3 + [{"content": "Let me help."}]
r = ask("hi", list(loop))
ok("leads on: tool loop stops after three rounds", r["answer"] == "Let me help." and "tools" not in seen[-1], len(seen))
settings.PUBLIC_AGENT_LEADS = False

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

server.should_exit = True
print(f"\n{len(failures)} failed" if failures else "\nall passed")
sys.exit(1 if failures else 0)
