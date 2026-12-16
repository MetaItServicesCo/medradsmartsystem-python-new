"""Phase 3: what HR and the super admin see, and live screen view.

    A. The overview and a person's day: super admin and HR only.
    B. The overview flags what needs attention: no consent, no device, a device
       silent while the person is checked in; totals and top app for the day;
       the last saved position stands in when there is no tracking Redis.
    C. A person's day: shifts, apps, timeline and route in their time zone;
       every look is in the audit log.
    D. Live screen view through a real Redis: only a consented, checked-in
       person's desktop may stream; only the super admin may watch; the agent
       captures only while someone watches; frames reach the viewer; every view
       is audited; switching it off or the agent leaving ends it.

    Needs a Redis for part D, at TEST_TRACKING_REDIS_URL
    (default redis://127.0.0.1:56379/15); part D is skipped without one.

    DATABASE_URL=sqlite:// python backend/tests/test_tracking_review.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import redis  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

import app.models  # noqa: E402,F401
from app.api.v1.endpoints import tracking_screen, websocket as realtime  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.deps import get_current_user  # noqa: E402
from app.core.security import create_access_token, get_password_hash, password_token_version  # noqa: E402
from app.db.base import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.attendance import (  # noqa: E402
    AttendanceEvent, AttendanceEventType, AttendanceSource, AttendanceVerificationStatus,
)
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.facility import Facility  # noqa: E402
from app.models.tracking import (  # noqa: E402
    TRACKING_CONSENT_VERSION, TrackingActivityBlock, TrackingDevice, TrackingLocationSample, TrackingSetting,
)
from app.api.v1.endpoints.tracking import _hash_token  # noqa: E402
from app.models.user import User, UserRole, UserType  # noqa: E402
from app.utils import read_cache, tracking_live, tracking_summary  # noqa: E402
from app.models.tracking import TrackingDaySummary  # noqa: E402

read_cache.settings.READ_CACHE_ENABLED = False
settings.API_RATE_LIMIT = 100000
settings.TRACKING_REDIS_URL = None
tracking_live._client.cache_clear()
failures: list[str] = []


def ok(label: str, condition: bool, detail: str = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, "  " + str(detail) if detail else ""))
    if not condition:
        failures.append(label)


def section(title: str) -> None:
    print()
    print(title)


# A file, not one shared in-memory connection: the screen-view sockets check
# permissions from worker threads while the test reads, as Postgres would allow.
_db_file = os.path.join(tempfile.mkdtemp(prefix="tracking-review-"), "test.db")
engine = create_engine(f"sqlite:///{_db_file}", connect_args={"check_same_thread": False, "timeout": 30})


@event.listens_for(engine, "connect")
def _no_driver_transactions(dbapi_connection, _record):
    dbapi_connection.isolation_level = None


@event.listens_for(engine, "begin")
def _begin(connection):
    connection.exec_driver_sql("BEGIN")


def _sqlite_buildable(table) -> bool:
    from sqlalchemy.schema import CreateTable
    try:
        CreateTable(table).compile(dialect=engine.dialect)
        return True
    except Exception:
        return False


Base.metadata.create_all(engine, tables=[t for t in Base.metadata.sorted_tables if _sqlite_buildable(t)])
Session = sessionmaker(bind=engine)
# The sockets open their own sessions; point them at the test database.
tracking_screen.SessionLocal = Session
realtime.SessionLocal = Session

HASH = get_password_hash("Correct-Horse-9")
NOW = datetime.utcnow()
KARACHI = ZoneInfo("Asia/Karachi")
TODAY_LOCAL = NOW.replace(tzinfo=timezone.utc).astimezone(KARACHI).date()

seed = Session()
clinic = Facility(name="Clinic A", phone="555-0101", email="a@clinic.test", address="1 A St", city="Plano",
                  state="TX", zip_code="75024", country="US")
seed.add(clinic)
seed.flush()


def person(username, role, user_type=UserType.EMPLOYEE, facility=None):
    user = User(username=username, email=username + "@medrad.test", full_name=username.title(), hashed_password=HASH,
                user_type=user_type, role=role, is_active=True, facility_id=facility.id if facility else None)
    seed.add(user)
    seed.flush()
    return user


PEOPLE = {
    "boss": person("boss", UserRole.SUPERADMIN),
    "hr": person("hr", UserRole.HR_MANAGER),
    "admin": person("admin", UserRole.ADMIN),
    "tech": person("tech", UserRole.TECHNICIAN),      # everything on, agreed, checked in, devices reporting
    "staff": person("staff", UserRole.EMPLOYEE),      # desktop on, has not agreed
    "field": person("field", UserRole.TECHNICIAN),    # location on, agreed, checked in, phone silent
    "idle": person("idle", UserRole.EMPLOYEE),        # desktop on, agreed, no device at all
    "off": person("off", UserRole.EMPLOYEE),          # screen view on, agreed, not checked in
    "plain": person("plain", UserRole.EMPLOYEE),      # not tracked
    "client": person("client", UserRole.CLIENT, UserType.CLIENT, facility=clinic),
}
IDS = {name: user.id for name, user in PEOPLE.items()}


def track(who, consent=True, **features):
    enabled = [f for f, on in features.items() if on]
    seed.add(TrackingSetting(
        user_id=IDS[who], desktop_activity=features.get("desktop_activity", False),
        location=features.get("location", False), screen_view=features.get("screen_view", False),
        consent_version=TRACKING_CONSENT_VERSION if consent else None,
        consent_features=enabled if consent else None, consent_at=NOW if consent else None,
    ))


track("tech", desktop_activity=True, location=True, screen_view=True)
track("staff", consent=False, desktop_activity=True)
track("field", location=True)
track("idle", desktop_activity=True)
track("off", screen_view=True)

TOKENS = {}


def device(who, kind, seen_ago_minutes=0, name=None):
    raw = f"trk_test_{who}_{kind}"
    TOKENS[(who, kind)] = raw
    row = TrackingDevice(user_id=IDS[who], kind=kind, name=name or f"{who} {kind}", token_hash=_hash_token(raw),
                         password_version=password_token_version(HASH), created_at=NOW - timedelta(days=1),
                         last_seen_at=NOW - timedelta(minutes=seen_ago_minutes))
    seed.add(row)
    seed.flush()
    return row


tech_desktop = device("tech", "desktop")
device("tech", "phone")
device("staff", "desktop")
device("field", "phone", seen_ago_minutes=120)
device("off", "desktop")


def mark(who, event_type, minutes_ago, status=AttendanceVerificationStatus.VERIFIED, **where):
    seed.add(AttendanceEvent(user_id=IDS[who], event_type=event_type, event_time=NOW - timedelta(minutes=minutes_ago),
                             source=AttendanceSource.FACE, verification_status=status, **where))


# A check-in HR rejected, then the real one, made at the office.
mark("tech", AttendanceEventType.CHECK_IN, 125, AttendanceVerificationStatus.REJECTED,
     latitude=1.0, longitude=1.0, location_place="Somewhere wrong")
mark("tech", AttendanceEventType.CHECK_IN, 120, latitude=24.8607, longitude=67.0011, location_accuracy_m=9,
     location_place="Shahrah-e-Faisal, Karachi")
mark("field", AttendanceEventType.CHECK_IN, 180)
mark("idle", AttendanceEventType.CHECK_IN, 60)


def block(who, start_ago, end_ago, app_name, keys, active=5, samples=10):
    seed.add(TrackingActivityBlock(
        user_id=IDS[who], device_id=tech_desktop.id, local_day=TODAY_LOCAL,
        started_at=NOW - timedelta(minutes=start_ago), ended_at=NOW - timedelta(minutes=end_ago), app=app_name,
        titles=[f"{app_name} window"], minutes=start_ago - end_ago, tz="Asia/Karachi", keys=keys, clicks=2,
        scrolls=1, mouse_px=10, active_samples=active, samples=samples,
    ))


block("tech", 100, 70, "Excel", 300)
block("tech", 60, 50, "Chrome", 40)
block("tech", 40, 20, "Excel", 200)
seed.add(TrackingLocationSample(user_id=IDS["field"], lat=24.86, lon=67.01, recorded_at=NOW - timedelta(minutes=3),
                                received_at=NOW))
seed.add(TrackingLocationSample(user_id=IDS["field"], lat=24.80, lon=67.00, recorded_at=NOW - timedelta(minutes=40),
                                received_at=NOW))
seed.commit()
seed.close()

current = {"who": "boss"}


def db_override():
    db = Session()
    try:
        yield db
    finally:
        db.close()


def user_override():
    db = Session()
    try:
        user = db.get(User, IDS[current["who"]])
        db.expunge(user)
        return user
    finally:
        db.close()


app.dependency_overrides[get_db] = db_override
app.dependency_overrides[get_current_user] = user_override
client = TestClient(app, raise_server_exceptions=False, base_url="http://localhost")
API = "/api/v1/tracking"


def as_user(who):
    current["who"] = who
    return client


def overview(who="boss"):
    return as_user(who).get(f"{API}/overview", params={"date": TODAY_LOCAL.isoformat()})


def row_of(body, who):
    return next((p for p in body["people"] if p["user_id"] == IDS[who]), None)


# ── A ──────────────────────────────────────────────────────────────────────────
section("A. Who sees it")
for who in ("admin", "tech", "plain", "client"):
    ok(f"{who} cannot see the overview", overview(who).status_code == 403)
    ok(f"{who} cannot see a person's day",
       as_user(who).get(f"{API}/people/{IDS['tech']}/day", params={"date": TODAY_LOCAL.isoformat()}).status_code == 403)
ok("HR sees the overview", overview("hr").status_code == 200)
ok("the super admin sees the overview", overview("boss").status_code == 200)
ok("HR still cannot change the switches", as_user("hr").put(f"{API}/people/{IDS['plain']}", json={}).status_code == 403)

# ── B ──────────────────────────────────────────────────────────────────────────
section("B. The overview")
body = overview().json()
names = [p["username"] for p in body["people"]]
ok("only tracked people are listed, by name", names == ["field", "idle", "off", "staff", "tech"], names)
tech = row_of(body, "tech")
ok("tech: on shift, nothing to flag", tech["on_shift"] is True and tech["warnings"] == [], tech["warnings"])
ok("tech: today's active time and input totals", tech["activity"]["minutes"] == 60 and tech["activity"]["keys"] == 540,
   tech["activity"])
ok("tech: the app used most", tech["activity"]["top_app"] == "Excel")
ok("tech: where they checked in, as an address and a position",
   tech["check_in"] and tech["check_in"]["location_place"] == "Shahrah-e-Faisal, Karachi"
   and tech["check_in"]["latitude"] == 24.8607, tech["check_in"])
ok("field: checked in without a location, so none is shown", row_of(body, "field")["check_in"]["location_place"] is None)
ok("off: not checked in, no check-in place", row_of(body, "off")["check_in"] is None)
ok("tech: half the samples active", tech["activity"]["active_ratio"] == 0.5)
ok("staff: waiting for consent", row_of(body, "staff")["warnings"] == ["no_consent"], row_of(body, "staff")["warnings"])
ok("idle: tracked with no desktop app signed in", "no_desktop_device" in row_of(body, "idle")["warnings"])
field = row_of(body, "field")
ok("field: checked in for hours, phone silent", field["warnings"] == ["phone_silent"], field["warnings"])
ok("field: no tracking Redis, so the last saved point shows", field["position"] and field["position"]["source"] == "saved"
   and field["position"]["lat"] == 24.86, field["position"])
ok("the location switch is reported as a switch, not overwritten by the position",
   field["location"] is True and row_of(body, "staff")["location"] is False)
ok("someone with location off has no position", row_of(body, "staff")["position"] is None)
off = row_of(body, "off")
ok("off: not checked in, so a quiet device is not flagged", off["on_shift"] is False and off["warnings"] == [], off["warnings"])
ok("nobody's screen is live without the tracking Redis", not any(p["screen_live"] for p in body["people"]))

# ── C ──────────────────────────────────────────────────────────────────────────
section("C. A person's day")
response = as_user("hr").get(f"{API}/people/{IDS['tech']}/day", params={"date": TODAY_LOCAL.isoformat(), "tz": "Asia/Karachi"})
day = response.json()
ok("HR opens tech's day", response.status_code == 200, response.text[:200])
ok("apps, most used first", [a["app"] for a in day["apps"]] == ["Excel", "Chrome"] and day["apps"][0]["minutes"] == 50,
   day["apps"])
ok("the timeline in order, with titles", [b["app"] for b in day["blocks"]] == ["Excel", "Chrome", "Excel"]
   and day["blocks"][0]["titles"] == ["Excel window"])
# The check-in was two hours ago, which just after midnight in Karachi is yesterday.
check_in_day = (NOW - timedelta(minutes=120)).replace(tzinfo=timezone.utc).astimezone(KARACHI).date()
marks_day = as_user("hr").get(f"{API}/people/{IDS['tech']}/day", params={"date": check_in_day.isoformat(), "tz": "Asia/Karachi"}).json()
ok("the shift is shown on its check-in's day, still open",
   len(marks_day["shifts"]) == 1 and marks_day["shifts"][0]["open"] is True, marks_day["shifts"])
ok("the day's marks, with where each was made; the rejected one left out",
   [(m["event_type"], m["location_place"]) for m in marks_day["marks"]] == [("check_in", "Shahrah-e-Faisal, Karachi")], marks_day["marks"])
ok("the day's totals", day["totals"]["minutes"] == 60 and day["totals"]["keys"] == 540)
field_in_day = (NOW - timedelta(minutes=180)).replace(tzinfo=timezone.utc).astimezone(KARACHI).date()
field_day = as_user("boss").get(f"{API}/people/{IDS['field']}/day", params={"date": field_in_day.isoformat()}).json()
ok("field's route for the day, in order", [p["lat"] for p in field_day["points"]] == [24.80, 24.86], field_day["points"])
db = Session()
ok("each look is in the audit log", db.query(AuditLog).filter(AuditLog.action == "TRACKING_EVIDENCE_VIEWED").count() == 3)
db.close()
ok("an unknown time zone is refused",
   as_user("boss").get(f"{API}/people/{IDS['tech']}/day", params={"date": TODAY_LOCAL.isoformat(), "tz": "Mars/Base"}).status_code == 400)
ok("a customer's account has no day",
   as_user("boss").get(f"{API}/people/{IDS['client']}/day", params={"date": TODAY_LOCAL.isoformat()}).status_code == 404)

# ── C2 ─────────────────────────────────────────────────────────────────────────
section("C2. A night shift stays on the day it began")


def karachi(day, hhmm, plus_days=0):
    local = datetime.combine(day + timedelta(days=plus_days), datetime.strptime(hhmm, "%H:%M").time(), tzinfo=KARACHI)
    return local.astimezone(timezone.utc).replace(tzinfo=None)


D = TODAY_LOCAL - timedelta(days=3)
seed = Session()
night = User(username="night", email="night@medrad.test", full_name="Night", hashed_password=HASH,
             user_type=UserType.EMPLOYEE, role=UserRole.TECHNICIAN, is_active=True)
forgot = User(username="forgot", email="forgot@medrad.test", full_name="Forgot", hashed_password=HASH,
              user_type=UserType.EMPLOYEE, role=UserRole.TECHNICIAN, is_active=True)
seed.add_all([night, forgot])
seed.flush()
for kind, when in (
    (AttendanceEventType.CHECK_IN, karachi(D, "19:00")),
    (AttendanceEventType.BREAK_START, karachi(D, "23:30")),
    (AttendanceEventType.BREAK_END, karachi(D, "00:15", 1)),
    (AttendanceEventType.CHECK_OUT, karachi(D, "04:00", 1)),
    (AttendanceEventType.CHECK_IN, karachi(D, "19:01", 1)),
    (AttendanceEventType.CHECK_OUT, karachi(D, "23:00", 1)),
):
    seed.add(AttendanceEvent(user_id=night.id, event_type=kind, event_time=when, source=AttendanceSource.FACE,
                             verification_status=AttendanceVerificationStatus.VERIFIED))
for hhmm, plus, lat in (("02:00", 1, 1.0), ("20:00", 1, 2.0)):
    seed.add(TrackingLocationSample(user_id=night.id, lat=lat, lon=lat, recorded_at=karachi(D, hhmm, plus), received_at=NOW))
# Forgot to check out at night; checked in again 14 hours later.
for kind, when in ((AttendanceEventType.CHECK_IN, karachi(D, "18:00")), (AttendanceEventType.CHECK_IN, karachi(D, "08:00", 1))):
    seed.add(AttendanceEvent(user_id=forgot.id, event_type=kind, event_time=when, source=AttendanceSource.FACE,
                             verification_status=AttendanceVerificationStatus.VERIFIED))
seed.commit()
NIGHT, FORGOT = night.id, forgot.id
seed.close()


def day_of(user_id, day):
    return as_user("hr").get(f"{API}/people/{user_id}/day", params={"date": day.isoformat(), "tz": "Asia/Karachi"}).json()


def spans(body):
    return [(s["start"][:16], s["end"][:16]) for s in body["shifts"]]


iso = lambda moment: moment.isoformat()[:16]  # noqa: E731
first, second = day_of(NIGHT, D), day_of(NIGHT, D + timedelta(days=1))
ok("the night shift shows whole on its own day, past midnight, split only by the break",
   spans(first) == [(iso(karachi(D, "19:00")), iso(karachi(D, "23:30"))), (iso(karachi(D, "00:15", 1)), iso(karachi(D, "04:00", 1)))],
   spans(first))
ok("...with its check-in, break and 4 AM check-out",
   [m["event_type"] for m in first["marks"]] == ["check_in", "break_start", "break_end", "check_out"], first["marks"])
ok("...and the point from 2 AM", [p["lat"] for p in first["points"]] == [1.0], first["points"])
ok("the next day shows only its own evening shift, not last night's tail",
   spans(second) == [(iso(karachi(D, "19:01", 1)), iso(karachi(D, "23:00", 1)))], spans(second))
ok("...and only its own check-in and check-out", [m["event_type"] for m in second["marks"]] == ["check_in", "check_out"],
   second["marks"])
ok("...and its own point", [p["lat"] for p in second["points"]] == [2.0], second["points"])
missed = day_of(FORGOT, D + timedelta(days=1))
ok("a missed check-out does not swallow the next morning's shift",
   [s[0] for s in spans(missed)] == [iso(karachi(D, "08:00", 1))] and [m["event_type"] for m in missed["marks"]] == ["check_in"],
   spans(missed))

# ── C3 ─────────────────────────────────────────────────────────────────────────
section("C3. The AI summary of a day")
summary_url = f"{API}/people/{IDS['tech']}/day/summary"
params = {"date": TODAY_LOCAL.isoformat(), "tz": "Asia/Karachi"}
ok("switched off: the day says so and has no summary",
   day_of(IDS["tech"], TODAY_LOCAL)["summary_enabled"] is False and day_of(IDS["tech"], TODAY_LOCAL)["summary"] is None)
ok("switched off: writing one is refused, plainly", as_user("hr").post(summary_url, params=params).status_code == 503)

settings.AI_EXTRACTION_ENABLED, settings.ANTHROPIC_API_KEY = True, "test-key"
seen = {}


def fake_write(payload, day_text):
    seen["payload"], seen["day"] = payload, day_text
    return {"summary": "Worked in Excel and Chrome.", "entries": [
        {"start": "10:00", "end": "10:30", "minutes": 30, "category": "documentation",
         "description": "Excel, sheet not named", "confidence": "low"}], "not_captured": ["Phone calls"],
        "productivity": "productive", "productivity_note": "50 of 60 minutes in Excel."}


real_write = tracking_summary.write_summary
tracking_summary.write_summary = fake_write
ok("only HR and the super admin can have one written",
   as_user("tech").post(summary_url, params=params).status_code == 403
   and as_user("admin").post(summary_url, params=params).status_code == 403)
ok("a day with no desktop activity has nothing to summarise",
   as_user("hr").post(f"{API}/people/{IDS['field']}/day/summary", params=params).status_code == 400)
response = as_user("hr").post(summary_url, params=params)
ok("HR has it written", response.status_code == 200 and response.json()["summary"] == "Worked in Excel and Chrome.", response.text[:300])
ok("...from what it covers", response.json()["block_count"] == 3 and response.json()["minutes"] == 60, response.json())
ok("...with its verdict and why", response.json()["productivity"] == "productive"
   and response.json()["productivity_note"] == "50 of 60 minutes in Excel.", response.json())
ok("the overview shows the day's verdict, and none where there is no summary",
   row_of(overview().json(), "tech")["productivity"] == "productive" and row_of(overview().json(), "field")["productivity"] is None)
ok("Claude is shown the blocks in local time with input counts, nothing typed",
   [b["app"] for b in seen["payload"]["blocks"]] == ["Excel", "Chrome", "Excel"]
   and set(seen["payload"]["blocks"][0]) == {"start", "end", "app", "minutes", "titles", "keys", "clicks", "active_ratio"}
   and len(seen["payload"]["blocks"][0]["start"]) == 5 and seen["day"] == TODAY_LOCAL.isoformat(), seen)
body = day_of(IDS["tech"], TODAY_LOCAL)
ok("the day now carries it", body["summary_enabled"] is True and body["summary"]["entries"][0]["category"] == "documentation"
   and body["summary"]["not_captured"] == ["Phone calls"], body["summary"])


def failing_write(payload, day_text):
    raise RuntimeError("Claude is down")


tracking_summary.write_summary = failing_write
response = as_user("boss").post(summary_url, params=params)
ok("Claude failing: a plain error, and the last summary is kept",
   response.status_code == 502 and day_of(IDS["tech"], TODAY_LOCAL)["summary"]["summary"] == "Worked in Excel and Chrome.",
   response.text[:200])


def no_credit(payload, day_text):
    raise RuntimeError("Error code: 400 - {'message': 'Your credit balance is too low to access the Anthropic API.'}")


tracking_summary.write_summary = no_credit
response = as_user("boss").post(summary_url, params=params)
ok("no AI credit left: says so plainly, not 'try again'",
   response.status_code == 503 and "AI credit has run out" in response.json()["detail"], response.text[:200])
tracking_summary.write_summary = lambda payload, day_text: {**fake_write(payload, day_text), "summary": "Rewritten."}
as_user("boss").post(summary_url, params=params)
db = Session()
rows = db.query(TrackingDaySummary).filter(TrackingDaySummary.user_id == IDS["tech"]).all()
ok("regenerating replaces it, one per day", len(rows) == 1 and rows[0].summary == "Rewritten." and rows[0].generated_by_id == IDS["boss"])
ok("each one written is in the audit log", db.query(AuditLog).filter(AuditLog.action == "TRACKING_SUMMARY_WRITTEN").count() == 2)
db.close()
tracking_summary.write_summary = real_write


class _FakeMessages:
    def __init__(self, reply):
        self.reply, self.sent = reply, None

    def create(self, **kwargs):
        self.sent = kwargs
        return self.reply


def _fake_anthropic(reply):
    messages = _FakeMessages(reply)
    module = type(sys)("anthropic")
    module.Anthropic = lambda **kwargs: type("Client", (), {"messages": messages})()
    return module, messages


tool_reply = type("Reply", (), {"usage": None, "content": [type("Block", (), {
    "type": "tool_use", "name": "record_day_summary",
    "input": {"summary": " Used Excel. ", "entries": [
        {"start": "10:00:59", "end": "11:00", "minutes": 60, "category": "gaming", "description": "x", "confidence": "sure"}],
        "not_captured": ["Meetings"] * 12, "productivity": "great", "productivity_note": " Mostly Excel. "},
})()]})()
module, messages = _fake_anthropic(tool_reply)
sys.modules["anthropic"] = module
result = tracking_summary.write_summary({"shifts": [], "blocks": []}, "2026-12-16")
ok("Claude is made to answer through the summary tool, with the rules cached",
   messages.sent["tool_choice"] == {"type": "tool", "name": "record_day_summary"}
   and messages.sent["system"][0]["cache_control"] == {"type": "ephemeral"})
ok("whatever comes back is tidied: unknown category and confidence fall back, lists capped",
   result["summary"] == "Used Excel." and result["entries"][0]["category"] == "uncategorized"
   and result["entries"][0]["confidence"] == "low" and result["entries"][0]["start"] == "10:00"
   and len(result["not_captured"]) == 8 and result["productivity"] == "cant_tell"
   and result["productivity_note"] == "Mostly Excel.", result)
ok("the verdict is asked for in the tool", messages.sent["tools"][0]["input_schema"]["properties"]["productivity"]["enum"]
   == ["productive", "partly_productive", "not_productive", "cant_tell"])
module, messages = _fake_anthropic(type("Reply", (), {"usage": None, "content": []})())
sys.modules["anthropic"] = module
try:
    tracking_summary.write_summary({"shifts": [], "blocks": []}, "2026-12-16")
    no_answer = False
except RuntimeError:
    no_answer = True
ok("no answer from Claude is an error, never an empty summary", no_answer)
del sys.modules["anthropic"]

# ── C4 ─────────────────────────────────────────────────────────────────────────
section("C4. Finished days are summarised on their own")
from app.jobs.tracking_day_summaries import run_tracking_summaries  # noqa: E402

DONE = D + timedelta(days=1)
seed = Session()
some_device = seed.query(TrackingDevice).first().id
seed.add(TrackingActivityBlock(
    user_id=NIGHT, device_id=some_device, local_day=DONE, started_at=karachi(DONE, "19:30"),
    ended_at=karachi(DONE, "20:30"), app="Outlook", titles=["Inbox"], minutes=60, tz="Asia/Karachi",
    keys=100, clicks=20, scrolls=1, mouse_px=10, active_samples=8, samples=10,
))
# The tech's day is still open (checked in two hours ago): its summary is cleared to show it waits.
seed.query(TrackingDaySummary).filter(TrackingDaySummary.user_id == IDS["tech"]).delete()
seed.commit()
audits_before = seed.query(AuditLog).filter(AuditLog.action == "TRACKING_SUMMARY_WRITTEN").count()
seed.close()

settings.AI_EXTRACTION_ENABLED, settings.ANTHROPIC_API_KEY = True, "test-key"
tracking_summary.write_summary = fake_write
db = Session()
first_pass = run_tracking_summaries(db)
db.close()
db = Session()
night_row = db.query(TrackingDaySummary).filter(TrackingDaySummary.user_id == NIGHT, TrackingDaySummary.local_day == DONE).first()
ok("a finished day is written with its verdict, by no one", first_pass["written"] == 1 and night_row is not None
   and night_row.productivity == "productive" and night_row.generated_by_id is None, first_pass)
ok("a day whose shift is still open waits",
   db.query(TrackingDaySummary).filter(TrackingDaySummary.user_id == IDS["tech"]).count() == 0)
ok("the automatic one is not a look in the audit log",
   db.query(AuditLog).filter(AuditLog.action == "TRACKING_SUMMARY_WRITTEN").count() == audits_before)
night_row.productivity = None  # written before verdicts existed
db.commit()
db.close()
db = Session()
ok("a summary with no verdict is rewritten once, then nothing is due",
   run_tracking_summaries(db)["written"] == 1 and run_tracking_summaries(db)["written"] == 0)
db.close()
tracking_summary.write_summary = failing_write
db = Session()
db.query(TrackingDaySummary).filter(TrackingDaySummary.user_id == NIGHT).delete()
db.commit()
failed_pass = run_tracking_summaries(db)
db.close()
ok("Claude failing: counted, never raised", failed_pass == {"written": 0, "failed": 1}, failed_pass)
tracking_summary.write_summary = real_write
settings.AI_EXTRACTION_ENABLED, settings.ANTHROPIC_API_KEY = False, ""
db = Session()
ok("switched off: the pass does nothing", run_tracking_summaries(db).get("off") == 1)
db.close()

# ── D ──────────────────────────────────────────────────────────────────────────
section("D. Live screen view")


def closed_with(connect) -> int | None:
    try:
        with connect() as ws:
            ws.receive_text()
    except WebSocketDisconnect as exc:
        return exc.code
    return None


def agent(who="tech", kind="desktop", token=None):
    raw = token or TOKENS[(who, kind)]
    return client.websocket_connect("/api/v1/ws/tracking/agent", headers={"Authorization": f"Bearer {raw}"})


def jwt(who):
    return create_access_token({"sub": who, "ver": password_token_version(HASH)})


def viewer(who="boss", target="tech"):
    return client.websocket_connect(f"/api/v1/ws/tracking/view/{IDS[target]}/{jwt(who)}")


ok("without the tracking Redis there is no live view", closed_with(agent) == 4503)

redis_url = os.environ.get("TEST_TRACKING_REDIS_URL", "redis://127.0.0.1:56379/15")
try:
    redis.Redis.from_url(redis_url, socket_connect_timeout=1).ping()
    have_redis = True
except redis.RedisError:
    have_redis = False
    print("SKIP  part D: no Redis at", redis_url)

if have_redis:
    settings.TRACKING_REDIS_URL = redis_url
    tracking_live._client.cache_clear()
    redis.Redis.from_url(redis_url).flushdb()
    tracking_screen.RECHECK_SECONDS = 1

    ok("a made-up device token is refused", closed_with(lambda: agent(token="trk_nope")) == 4401)
    ok("a phone cannot stream a screen", closed_with(lambda: agent("tech", "phone")) == 4403)
    ok("screen view off: refused", closed_with(lambda: agent("staff")) == 4403)
    ok("not checked in: refused", closed_with(lambda: agent("off")) == 4403)
    ok("nobody to watch yet: the viewer is told", closed_with(viewer) == 4404)

    with agent() as tech_agent:
        time.sleep(0.3)
        ok("the agent connects; the overview shows the screen live", row_of(overview().json(), "tech")["screen_live"] is True)
        ok("HR cannot watch a screen", closed_with(lambda: viewer("hr")) == 4403)
        ok("an admin cannot either", closed_with(lambda: viewer("admin")) == 4403)
        ok("someone whose screen view is off cannot be watched", closed_with(lambda: viewer("boss", "staff")) == 4403)
        with viewer() as boss_view:
            ok("the super admin is watching", boss_view.receive_json() == {"status": "viewing"})
            ok("...and only now is the agent told to capture", tech_agent.receive_text() == '{"cmd":"start"}')
            ok("an agent that reports no screens: the viewer gets no choice",
               boss_view.receive_json() == {"screens": 0, "screen": 0})
            tech_agent.send_bytes(b"\xff\xd8frame-one")
            ok("a frame reaches the viewer as sent", boss_view.receive_bytes() == b"\xff\xd8frame-one")
            tech_agent.send_text('{"screens": 2}')
            ok("the agent has two screens: the viewer is told, main screen shown",
               boss_view.receive_json() == {"screens": 2, "screen": 0})
            boss_view.send_text('{"screen": 1}')
            ok("the viewer picks the second screen: the agent is told",
               tech_agent.receive_text() == '{"cmd": "screen", "index": 1}')
            ok("...and the viewer sees it is now shown", boss_view.receive_json() == {"screens": 2, "screen": 1})
            boss_view.send_text('{"screen": 99}')
            boss_view.send_text('not json')
            boss_view.send_text('{"screen": 0}')
            ok("nonsense is ignored; back to the main screen",
               tech_agent.receive_text() == '{"cmd": "screen", "index": 0}')
        ok("the viewer leaves: the agent is told to stop", tech_agent.receive_text() == '{"cmd":"stop"}')
        db = Session()
        actions = [row.action for row in db.query(AuditLog).filter(AuditLog.action.like("TRACKING_SCREEN_VIEW_%")).all()]
        db.close()
        ok("the view is in the audit log, start and end",
           actions == ["TRACKING_SCREEN_VIEW_STARTED", "TRACKING_SCREEN_VIEW_ENDED"], actions)

    time.sleep(0.3)
    ok("the agent left: nothing live", row_of(overview().json(), "tech")["screen_live"] is False)

    with agent() as tech_agent:
        with viewer() as boss_view:
            boss_view.receive_json()
            tech_agent.receive_text()
            tech_agent.close()
            try:
                while True:
                    boss_view.receive_text()  # the screens notes, then the close
                code = None
            except WebSocketDisconnect as exc:
                code = exc.code
            ok("the agent goes away mid-view: the viewer is told", code == 4410, code)

    with agent() as tech_agent:
        db = Session()
        db.query(TrackingSetting).filter(TrackingSetting.user_id == IDS["tech"]).update({"screen_view": False})
        db.commit()
        db.close()
        try:
            while True:
                tech_agent.receive_text()
        except WebSocketDisconnect as exc:
            ok("switching screen view off ends the stream", exc.code == 4403, exc.code)

    redis.Redis.from_url(redis_url).flushdb()

print()
if failures:
    print(f"{len(failures)} FAILED")
    for label in failures:
        print("  -", label)
    sys.exit(1)
print("ALL PASSED")
