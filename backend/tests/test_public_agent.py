"""The website assistant's backend: chats, limits, consent to leads, video minutes.

    cd backend
    DATABASE_URL=sqlite:// venv312/Scripts/python.exe tests/test_public_agent.py

The agent service is faked here; public-agent-service/tests covers the agent itself.
"""
from __future__ import annotations

import json
import logging
import os
import pathlib
import sys
import time

os.environ.setdefault("DATABASE_URL", "sqlite://")
# Nothing listens here, so the shared rate limiter uses its in-process fallback.
os.environ["REDIS_URL"] = "redis://127.0.0.1:6399/0"
os.environ["ASSISTANT_INTERNAL_KEY"] = "k" * 40
os.environ["PUBLIC_APP_URL"] = "https://medcodesolution.com"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
logging.disable(logging.CRITICAL)

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.models  # noqa: E402,F401
from app.api.v1.endpoints import public_agent  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.base import Base, get_db  # noqa: E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.lead import Lead  # noqa: E402

failures: list[str] = []


def ok(label: str, condition: bool, detail: object = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, f"  {detail}" if not condition else ""))
    if not condition:
        failures.append(label)


# ------------------------------------------------------------------ fakes
class FakeRedis:
    data: dict[str, str] = {}
    ttl: dict[str, int] = {}

    def ping(self):
        return True

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex=None):
        self.data[key] = value
        self.ttl[key] = ex

    def incrby(self, key, amount):
        self.data[key] = str(int(self.data.get(key, 0)) + amount)
        return int(self.data[key])

    def decrby(self, key, amount):
        return self.incrby(key, -amount)

    def expire(self, key, seconds):
        self.ttl[key] = seconds


public_agent._redis = lambda: FakeRedis()  # type: ignore[assignment]

health = {"status": "ok", "chat": True, "video": True, "name": "Crystal", "daily_video_minutes": 30, "max_video_seconds": 300}
agent_replies: list[dict] = []
agent_calls: list[tuple[str, dict]] = []
service_down = {"value": False}


def fake_get(url, timeout):
    if service_down["value"]:
        raise httpx.ConnectError("down")
    return httpx.Response(200, json=health)


def fake_post(url, json, timeout, headers):
    if service_down["value"]:
        raise httpx.ConnectError("down")
    agent_calls.append((url, json))
    ok_key = headers.get("X-Internal-Key") == "k" * 40
    if not ok_key:
        return httpx.Response(401)
    if url.endswith("/avatar-token"):
        return httpx.Response(200, json={"session_token": "anam-token"})
    return httpx.Response(404)


def fake_stream(request: httpx.Request) -> httpx.Response:
    """The service's chat: NDJSON lines, the answer in two pieces, then done."""
    if service_down["value"]:
        raise httpx.ConnectError("down")
    agent_calls.append((str(request.url), json.loads(request.content)))
    if request.headers.get("X-Internal-Key") != "k" * 40:
        return httpx.Response(401)
    reply = agent_replies.pop(0) if agent_replies else {"answer": "Hello.", "saved": {}, "ask_consent": False}
    half = len(reply["answer"]) // 2
    pieces = [reply["answer"][:half], reply["answer"][half:]]
    lines = [{"type": "delta", "text": p} for p in pieces if p]
    lines.append({"type": "done", "saved": reply.get("saved") or {}, "ask_consent": reply.get("ask_consent", False)})
    return httpx.Response(200, content="".join(json.dumps(x) + "\n" for x in lines).encode(),
                          headers={"content-type": "application/x-ndjson"})


public_agent.httpx.get = fake_get  # type: ignore[assignment]
public_agent.httpx.post = fake_post  # type: ignore[assignment]
public_agent._stream_client = httpx.Client(transport=httpx.MockTransport(fake_stream))


def fresh_health():
    public_agent._health.update(at=0.0, value=None)


engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine)
db = Session()

app = FastAPI()
app.include_router(public_agent.router, prefix="/api/v1/public-agent")
app.dependency_overrides[get_db] = lambda: Session()
api = TestClient(app)
P = "/api/v1/public-agent"


def new_chat() -> str:
    response = api.post(f"{P}/session")
    assert response.status_code == 200, response.text
    return response.json()["session_id"]


def say(session_id: str, message: str, reply: dict | None = None, **extra):
    if reply is not None:
        agent_replies[:] = [{"saved": {}, "ask_consent": False, **reply}]
    return api.post(f"{P}/chat", json={"session_id": session_id, "message": message, **extra})


def events(response) -> tuple[list[str], dict | None]:
    """The SSE reply as (delta texts, done data)."""
    deltas, done = [], None
    for block in response.text.split("\n\n"):
        if not block.strip():
            continue
        name = block.split("\n")[0].removeprefix("event: ")
        data = json.loads(block.split("\n")[1].removeprefix("data: "))
        if name == "delta":
            deltas.append(data["text"])
        else:
            done = data
    return deltas, done


# ------------------------------------------------------------------ status and sessions
status_body = api.get(f"{P}/status").json()
ok("status: on, with video and name", status_body == {"enabled": True, "video": True, "name": "Crystal"}, status_body)
sid = new_chat()
ok("session id is long and random", len(sid) >= 30 and sid != new_chat())
stored_key = public_agent._key(sid)
ok("session stored under a hash, not the id", stored_key in FakeRedis.data and sid not in stored_key)
ok("session expires after 30 minutes idle", FakeRedis.ttl[stored_key] == 1800)
ok("unknown session refused", say("x" * 32, "hi").status_code == 404)

# ------------------------------------------------------------------ chatting
r = say(sid, "  What   is MedRad? ", {"answer": "Service software. "})
deltas, done = events(r)
ok("answer streamed as events", r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
   and deltas == ["Service s", "oftware. "] and done == {"consent": None}, r.text)
ok("stream not buffered by proxies", r.headers.get("x-accel-buffering") == "no" and r.headers.get("cache-control") == "no-cache")
url, sent = agent_calls[-1]
ok("agent called with internal key path", url == "http://public_agent:8300/internal/v1/chat")
ok("message tidied before sending", sent["message"] == "What is MedRad?")
r = say(sid, "Tell me about rentals", {"answer": "Rentals bill on dates."}, spoken=True)
_, sent = agent_calls[-1]
ok("history sent with the next message", [t["role"] for t in sent["history"]] == ["user", "assistant"] and sent["spoken"] is True, sent)
chat_state = json.loads(FakeRedis.data[stored_key])
ok("spoken turn kept as spoken", chat_state["history"][-2]["text"] == "(spoken) Tell me about rentals")
ok("whole answer kept after the stream", chat_state["history"][-1]["text"] == "Rentals bill on dates." and chat_state["messages"] == 2)

before = len(agent_calls)
r = say(sid, "my card is 4111 1111 1111 1111")
ok("card number never sent to the agent", len(agent_calls) == before and "card numbers" in "".join(events(r)[0]))
ok("card number never stored", "4111" not in FakeRedis.data[stored_key])
r = say(sid, "call me on 0300 1234567 or 555-123-4567", {"answer": "Thanks."})
ok("phone numbers are not mistaken for cards", len(agent_calls) == before + 1)
ok("blank message refused", say(sid, "   ").status_code == 422)
ok("over-long message refused", say(sid, "x" * 1001).status_code == 422)

# ------------------------------------------------------------------ consent and the lead
ok("consent before it was asked is refused", api.post(f"{P}/consent", json={"session_id": sid, "answer": "yes"}).status_code == 409)
r = say(sid, "I'm Sara Khan, sara@acme.com, Acme Imaging. I want a demo.", {
    "answer": "Please tap Yes or No below.", "ask_consent": True,
    "saved": {"name": "Sara Khan", "email": "sara@acme.com", "company": "Acme Imaging", "interest": "a demo", "wants_person": True}})
ok("consent buttons sent with their wording", events(r)[1]["consent"] == {"wording": public_agent.CONSENT_WORDING}, r.text)
ok("no lead before Yes", db.query(Lead).count() == 0)
r = api.post(f"{P}/consent", json={"session_id": sid, "answer": "yes"})
ok("Yes thanks the visitor by name", r.status_code == 200 and r.json()["answer"].startswith("Thank you, Sara."), r.text)
db.expire_all()
leads = db.query(Lead).all()
ok("one lead created", len(leads) == 1)
lead = leads[0]
ok("lead holds the contact", (lead.name, lead.email, lead.company, lead.phone) == ("Sara Khan", "sara@acme.com", "Acme Imaging", None))
ok("lead source is website with the site address", lead.source == "website" and lead.source_url == "https://medcodesolution.com", lead.source_url)
ok("lead is new and has no creator", lead.status == "new" and lead.created_by_id is None)
ok("notes record consent wording and time", public_agent.CONSENT_WORDING in lead.notes and "UTC" in lead.notes)
ok("notes say they asked for a person and what for", "Asked to speak to a person." in lead.notes and "Interested in: a demo" in lead.notes)
ok("notes list what they asked", "- What is MedRad?" in lead.notes and "- Tell me about rentals" in lead.notes)
ok("notes keep no card number", "4111" not in lead.notes)
ok("creation is in the audit log", db.query(AuditLog).filter(AuditLog.table_name == "leads", AuditLog.record_id == lead.id).count() == 1)
ok("second Yes refused", api.post(f"{P}/consent", json={"session_id": sid, "answer": "yes"}).status_code == 409)
_, sent = agent_calls[-1]
say(sid, "thanks", {"answer": "You're welcome."})
_, sent = agent_calls[-1]
ok("agent told permission was given", sent["consent"] == "given" and sent["contact"]["name"] == "Sara Khan")
r = say(sid, "contact me again", {"answer": "Tap Yes.", "ask_consent": True})
ok("no second set of buttons once given", events(r)[1]["consent"] is None)
db.expire_all()
ok("still one lead", db.query(Lead).count() == 1)

sid2 = new_chat()
say(sid2, "I'm Bob, bob@x.com", {"answer": "Tap one.", "ask_consent": True, "saved": {"name": "Bob", "email": "bob@x.com"}})
r = api.post(f"{P}/consent", json={"session_id": sid2, "answer": "no"})
db.expire_all()
ok("No creates no lead", r.status_code == 200 and db.query(Lead).count() == 1 and "won't pass" in r.json()["answer"])
ok("agent told it was declined", json.loads(FakeRedis.data[public_agent._key(sid2)])["consent"] == "declined")

sid3 = new_chat()
say(sid3, "I'm Ann", {"answer": "Tap one.", "ask_consent": True, "saved": {"name": "Ann"}})
r = api.post(f"{P}/consent", json={"session_id": sid3, "answer": "yes"})
db.expire_all()
ok("Yes without email or phone creates nothing", r.status_code == 422 and db.query(Lead).count() == 1, r.text)

# ------------------------------------------------------------------ limits
sid4 = new_chat()
state4 = json.loads(FakeRedis.data[public_agent._key(sid4)])
state4["messages"] = public_agent.MAX_MESSAGES
FakeRedis.data[public_agent._key(sid4)] = json.dumps(state4)
ok("chat message cap", say(sid4, "hi").status_code == 429)
statuses = [say(sid, "hi", {"answer": "ok"}).status_code for _ in range(25)]
ok("per-visitor message rate limit", 429 in statuses, statuses)

# ------------------------------------------------------------------ video minutes
public_agent.enforce_rate_limit = lambda **k: None  # type: ignore[assignment]  # limits checked above
vid = new_chat()
r = api.post(f"{P}/avatar/start", json={"session_id": vid})
ok("video token returned", r.status_code == 200 and r.json() == {"session_token": "anam-token", "max_seconds": 300}, r.text)
day = public_agent._video_key()
ok("five minutes reserved", FakeRedis.data[day] == "300")
r = api.post(f"{P}/avatar/end", json={"session_id": vid})
ok("unused minutes given back", r.status_code == 200 and 0 < int(FakeRedis.data[day]) <= 15, FakeRedis.data[day])
used_before = int(FakeRedis.data[day])
starts = [api.post(f"{P}/avatar/start", json={"session_id": new_chat()}).status_code for _ in range(7)]
ok("daily 30-minute cap stops new video", starts.count(200) == (1800 - used_before) // 300 and starts[-1] == 429, starts)
ok("refused start reserves nothing", int(FakeRedis.data[day]) <= 1800)
FakeRedis.data[day] = "0"
per_chat = new_chat()
codes = [api.post(f"{P}/avatar/start", json={"session_id": per_chat}).status_code for _ in range(4)]
ok("at most three video starts per chat", codes == [200, 200, 200, 429], codes)
ok("restart ends the previous video first", int(FakeRedis.data[day]) <= 300 + 30, FakeRedis.data[day])

# ------------------------------------------------------------------ switched off or down
health["video"] = False
fresh_health()
ok("video off: start refused, chat still on", api.post(f"{P}/avatar/start", json={"session_id": new_chat()}).status_code == 503)
service_down["value"] = True
fresh_health()
ok("service down: widget hidden", api.get(f"{P}/status").json()["enabled"] is False)
ok("service down: no new chats", api.post(f"{P}/session").status_code == 503)
ok("service down: message gets a clear error", say(sid2, "hi").status_code == 503)
service_down["value"] = False
agent_replies[:] = [{"answer": "", "saved": {}, "ask_consent": False}]
deltas, done = events(say(sid2, "hi"))
ok("empty answer still says something", deltas == [public_agent.UNAVAILABLE] and done == {"consent": None}, deltas)
service_down["value"] = False
settings.ASSISTANT_INTERNAL_KEY = ""
fresh_health()
ok("no internal key: off", api.get(f"{P}/status").json()["enabled"] is False)

print(f"\n{len(failures)} failed" if failures else "\nall passed")
sys.exit(1 if failures else 0)
