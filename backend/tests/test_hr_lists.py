"""Every HR list answers once it holds a record.

Thirteen lists returned database rows inside a plain dict, which cannot be
turned into JSON: each one failed with a server error as soon as it held a
single record (candidates, awards, promotions, resignations, terminations,
payroll runs, meetings, documents, contracts, acknowledgments, timesheets,
an employee's own timesheets, employee submissions). This keeps them working,
and checks the timesheet list's month totals and its "waiting for HR" filter.

    DATABASE_URL=sqlite:// venv312/Scripts/python.exe tests/test_hr_lists.py
"""
from __future__ import annotations

import logging
import os
import pathlib
import sys
from datetime import date, datetime

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
logging.disable(logging.CRITICAL)

import sqlalchemy as sa  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.models  # noqa: E402,F401
from app.api.v1.endpoints import hr  # noqa: E402
from app.core.deps import get_current_user  # noqa: E402
from app.db.base import Base, get_db  # noqa: E402
from app.models.hr import (  # noqa: E402
    Candidate, DayStatus, EmployeeAcknowledgment, EmployeeAward, EmployeeContract, EmployeeDocument,
    EmployeePromotion, EmployeeResignation, EmployeeTermination, JobOpening, Meeting, MeetingAttendee,
    PayrollRun, Timesheet, TimesheetStatus,
)
from app.models.user import User, UserRole, UserType  # noqa: E402
from app.utils import read_cache  # noqa: E402

failures: list[str] = []


def ok(label: str, condition: bool, detail: object = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, f"  {str(detail)[:240]}" if not condition and detail != "" else ""))
    if not condition:
        failures.append(label)


read_cache.settings.READ_CACHE_ENABLED = False
engine = sa.create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine)
db = Session()
boss = User(username="hrboss", email="hrboss@medrad.test", full_name="HR Boss", hashed_password="x",
            user_type=UserType.EMPLOYEE, role=UserRole.HR_MANAGER, is_active=True)
emp = User(username="worker", email="worker@medrad.test", full_name="Worker One", hashed_password="x",
           user_type=UserType.EMPLOYEE, role=UserRole.EMPLOYEE, is_active=True)
db.add_all([boss, emp])
db.commit()
opening = JobOpening(title="Technician", created_by_id=boss.id)
db.add(opening)
db.commit()
meeting = Meeting(title="Stand-up", scheduled_at=datetime(2026, 11, 2, 15), organizer_id=boss.id)
document = EmployeeDocument(user_id=emp.id, title="Handbook", uploaded_by_id=boss.id)
db.add_all([meeting, document])
db.commit()
db.add_all([
    Candidate(job_opening_id=opening.id, first_name="Ana", last_name="Lee", email="ana@mail.test"),
    EmployeeAward(user_id=emp.id, title="Safety first", award_date=date(2026, 10, 1)),
    EmployeePromotion(user_id=emp.id, new_title="Technician II", effective_date=date(2026, 11, 1)),
    EmployeeResignation(user_id=emp.id, reason="Moving"),
    EmployeeTermination(user_id=emp.id, termination_date=date(2026, 11, 13)),
    PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 15)),
    MeetingAttendee(meeting_id=meeting.id, user_id=emp.id),
    EmployeeContract(user_id=emp.id, title="Employment"),
    EmployeeAcknowledgment(user_id=emp.id, document_id=document.id),
    Timesheet(user_id=emp.id, work_date=date(2026, 11, 2), hours=8, hours_worked=8, day_status=DayStatus.FULL_DAY,
              daily_wage_earned=200, source="attendance", status=TimesheetStatus.DRAFT),
    Timesheet(user_id=emp.id, work_date=date(2026, 11, 3), hours=8, hours_worked=8, day_status=DayStatus.FULL_DAY,
              daily_wage_earned=200, source="attendance", status=TimesheetStatus.REJECTED),
    Timesheet(user_id=emp.id, work_date=date(2026, 11, 7), hours=6, hours_worked=6, day_status=DayStatus.FULL_DAY,
              daily_wage_earned=200, source="attendance", status=TimesheetStatus.SUBMITTED, needs_approval=True),
    Timesheet(user_id=emp.id, work_date=date(2026, 11, 4), hours=2, source="manual", task_title="Report",
              status=TimesheetStatus.SUBMITTED),
])
db.commit()
BOSS, EMP = boss.id, emp.id
db.close()

who = {"id": BOSS}


def override_db():
    session = Session()
    try:
        yield session
    finally:
        session.close()


def override_user():
    session = Session()
    try:
        yield session.get(User, who["id"])
    finally:
        session.close()


api = FastAPI()
api.include_router(hr.router, prefix="/hr")
api.dependency_overrides[get_db] = override_db
api.dependency_overrides[get_current_user] = override_user
api.dependency_overrides[hr.require_hr] = override_user
http = TestClient(api)

for path in ["candidates", "awards", "promotions", "resignations", "terminations", "payroll-runs", "meetings",
             "employee-documents", "employee-contracts", "acknowledgments", "timesheets", "employee-submissions"]:
    r = http.get(f"/hr/{path}")
    ok(f"/hr/{path} lists its record", r.status_code == 200 and len(r.json().get("items", [])) >= 1, f"{r.status_code} {r.text[:160]}")
who["id"] = EMP
r = http.get("/hr/my-timesheets")
ok("an employee's own timesheets list", r.status_code == 200 and len(r.json()["items"]) == 4, f"{r.status_code} {r.text[:160]}")
who["id"] = BOSS

r = http.get("/hr/timesheets", params={"date_from": "2026-11-01", "date_to": "2026-11-30", "limit": 1})
summary = r.json().get("summary", {})
ok("the timesheet list totals the whole range, not the page", r.status_code == 200 and len(r.json()["items"]) == 1
   and summary.get("full_days") == 3 and summary.get("awaiting_approval") == 1, summary)
ok("  'earned' is what payroll pays: not the rejected day, not the work still waiting", summary.get("paid_wages") == 200, summary)
r = http.get("/hr/timesheets", params={"date_from": "2026-11-01", "date_to": "2026-11-30", "awaiting_approval": "true"})
ok("the 'waiting for HR' filter shows just that day", r.status_code == 200 and [t["work_date"] for t in r.json()["items"]] == ["2026-11-07"]
   and r.json()["items"][0]["needs_approval"] is True, r.text[:200])
ok("  and keeps the month's totals", r.json()["summary"]["full_days"] == 3)

print("\nForms that save")
r = http.post("/hr/attendance-policies", json={"name": "Night crew", "shift_start_time": "9:00 PM"})
ok("an attendance policy with a time that is not HH:MM is refused, not a server error",
   r.status_code == 422 and "24-hour HH:MM" in r.text, f"{r.status_code} {r.text[:160]}")
r = http.post("/hr/attendance-policies", json={"name": "Night crew", "shift_start_time": "21:00", "shift_end_time": "05:30:00",
                                                "timezone": "America/Chicago", "overtime_rate_per_hour": ""})
ok("  and one with proper times saves", r.status_code == 201 and r.json()["shift_end_time"] == "05:30", f"{r.status_code} {r.text[:160]}")
ok("an unknown time zone is refused", http.post("/hr/attendance-policies", json={"name": "X", "timezone": "Mars/Base"}).status_code == 422)

r = http.post("/hr/employee-documents", json={"title": "Code of conduct", "doc_type": "policy", "status": "published",
                                               "requires_acknowledgment": True, "content": "Be kind."})
ok("a company policy document needs no employee", r.status_code == 201, f"{r.status_code} {r.text[:160]}")
policy_id = r.json().get("id")
draft = http.post("/hr/employee-documents", json={"title": "Draft policy", "doc_type": "policy", "status": "draft"}).json()
ok("an employee's own document still needs the employee",
   http.post("/hr/employee-documents", json={"title": "W-4"}).status_code == 422)

r = http.post("/hr/acknowledgments", json={"document_id": policy_id, "user_id": EMP})
ok("HR records an acknowledgment for the employee, not for HR", r.status_code == 201 and r.json()["user_id"] == EMP, r.text[:160])
ok("  only once", http.post("/hr/acknowledgments", json={"document_id": policy_id, "user_id": EMP}).status_code == 409)

# The real permission check: an employee has only the view right on Policies & Notices.
other = Session()
reader = User(username="reader", email="reader@medrad.test", full_name="Reader", hashed_password="x",
              user_type=UserType.EMPLOYEE, role=UserRole.EMPLOYEE, is_active=True)
other.add(reader)
other.commit()
who["id"] = reader.id
other.close()
r = http.get("/hr/company/policies")
docs = r.json().get("documents", []) if r.status_code == 200 else []
ok("an employee sees published company policies only", r.status_code == 200 and [d["title"] for d in docs] == ["Code of conduct"]
   and docs[0]["requires_acknowledgment"] and docs[0]["acknowledged_at"] is None, r.text[:200])
ok("  with the attendance policies, leave types and holidays", {"attendance_policies", "leave_types", "holidays"} <= set(r.json()))
ok("  and the attendance policy that applies to them marked", sum(1 for p in r.json()["attendance_policies"] if p["is_mine"]) <= 1)
r = http.post(f"/hr/company/policies/{policy_id}/acknowledge")
ok("the employee says they have read it", r.status_code == 200 and bool(r.json().get("acknowledged_at")), r.text[:160])
again = http.post(f"/hr/company/policies/{policy_id}/acknowledge")
ok("  saying it twice keeps the first time", again.status_code == 200 and again.json()["acknowledged_at"] == r.json()["acknowledged_at"])
ok("  and the page now shows it read", http.get("/hr/company/policies").json()["documents"][0]["acknowledged_at"] is not None)
ok("a draft cannot be acknowledged", http.post(f"/hr/company/policies/{draft['id']}/acknowledge").status_code == 404)
who["id"] = BOSS

print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED: " + "; ".join(failures)))
sys.exit(1 if failures else 0)
