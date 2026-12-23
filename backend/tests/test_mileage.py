"""Mileage: miles asked at check-out, changed with HR's approval, paid in payroll.

Through the full application, with the face engine replaced by a stand-in:

    A. Check-out keeps the miles (self and HR's station); 0 to 1,000 a day.
    B. An employee's change waits for HR; HR approves, rejects or sets miles.
    C. Timesheet rows carry the day's miles, and follow HR's changes.
    D. Payroll pays miles at the rate in effect that day, taxed or not.
    E. Once payroll is processed, only HR can change the miles.

    DATABASE_URL=sqlite:// python backend/tests/test_mileage.py
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
from datetime import date, datetime, timedelta

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.models  # noqa: E402,F401
from app.api.v1.endpoints import attendance  # noqa: E402
from app.api.v1.endpoints.hr import generate_timesheets, process_payroll_run  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.deps import get_current_user  # noqa: E402
from app.db.base import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.attendance import (  # noqa: E402
    AttendanceEvent, AttendanceEventType, AttendanceFaceStatus, AttendanceProfile,
    AttendanceSource, AttendanceVerificationStatus,
)
from app.models.hr import (  # noqa: E402
    AttendancePolicy, PayrollConfig, PayrollRun, PayrollRunStatus, Payslip, Timesheet, TimesheetStatus,
)
from app.models.user import User, UserRole, UserType  # noqa: E402
from app.schemas.hr import GenerateTimesheetRequest  # noqa: E402
from app.utils import geocode, read_cache  # noqa: E402

read_cache.settings.READ_CACHE_ENABLED = False
failures: list[str] = []


def ok(label: str, condition: bool, detail: str = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, "  " + detail if detail else ""))
    if not condition:
        failures.append(label)


def section(title: str) -> None:
    print()
    print(title)


engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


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

seed = Session()


def person(username, role):
    user = User(username=username, email=username + "@medrad.test", full_name=username.title(), hashed_password="x",
                user_type=UserType.EMPLOYEE, role=role, is_active=True)
    seed.add(user)
    seed.flush()
    return user


PEOPLE = {"hr": person("hr", UserRole.HR_MANAGER), "tech": person("tech", UserRole.TECHNICIAN),
          "staff": person("staff", UserRole.EMPLOYEE)}
FACES = {"tech": [1.0, 0.0, 0.0], "staff": [0.0, 1.0, 0.0]}
for name, face in FACES.items():
    seed.add(AttendanceProfile(user_id=PEOPLE[name].id, employee_code=name, face_status=AttendanceFaceStatus.ENROLLED,
                               face_samples_count=3, face_embedding=face, created_at=datetime(2026, 1, 1)))
seed.add(AttendancePolicy(name="Karachi day", timezone="Asia/Karachi", work_hours_per_day=8.0,
                          shift_start_time="09:00", shift_end_time="17:00", late_arrival_grace_minutes=15,
                          early_departure_grace_minutes=15, grace_period_minutes=15, is_default=True, is_active=True))
seed.commit()
IDS = {name: user.id for name, user in PEOPLE.items()}
seed.close()

attendance.ATTENDANCE_UPLOAD_DIR = tempfile.mkdtemp(prefix="mileage-test-")
attendance._read_upload_image = lambda file: (file.file.read().decode(), b"stored-photo")
attendance._extract_embedding = lambda image: (
    (FACES[image.split(":")[1]], {"x": 0, "y": 0, "width": 9, "height": 9, "confidence": 0.99}, [], image)
    if image.startswith("face:") else (None, None, [], None))
attendance.face_engine.similarity = lambda a, b: float(sum(x * y for x, y in zip(a, b)))
attendance.face_engine.liveness = lambda image, face: 1.0
settings.FACE_LIVENESS_MODE = "advisory"
geocode._submit = lambda fn, *args: None

current = {"who": "tech"}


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
client = TestClient(app, raise_server_exceptions=bool(os.environ.get("RAISE")), base_url="http://localhost")


def as_user(who):
    current["who"] = who
    return client


def check(who, event_type, **form):
    data = {"event_type": event_type, **{k: str(v) for k, v in form.items()}}
    return as_user(who).post("/api/v1/attendance/me/check", data=data,
                             files={"file": ("p.jpg", ("face:" + who).encode(), "image/jpeg")})


def station(event_type, **form):
    data = {"event_type": event_type, **{k: str(v) for k, v in form.items()}}
    return as_user("hr").post("/api/v1/attendance/face/recognize", data=data,
                              files={"file": ("p.jpg", b"face:tech", "image/jpeg")})


def events_of(who):
    db = Session()
    try:
        return db.query(AttendanceEvent).filter(AttendanceEvent.user_id == IDS[who]).order_by(AttendanceEvent.id).all()
    finally:
        db.close()


def clear(who):
    db = Session()
    db.query(AttendanceEvent).filter(AttendanceEvent.user_id == IDS[who]).delete()
    db.commit()
    db.close()


def last(who):
    return events_of(who)[-1]


print("Mileage")
print("=" * 72)

# ── A. check-out ─────────────────────────────────────────────────────────────
section("A. Miles at check-out")
check("tech", "check_in", miles=40)
ok("a check-in never carries miles", last("tech").miles is None)
r = check("tech", "check_out", miles="42.36")
ok("self check-out keeps the miles, to one decimal", r.status_code == 200 and last("tech").miles == 42.4, r.text[:160])
ok("  and returns them", r.json()["event"]["miles"] == 42.4 and r.json()["event"]["miles_requested"] is None)
clear("tech")
check("tech", "check_in")
r = check("tech", "check_out", miles=0)
ok("0 miles is kept as 0", last("tech").miles == 0.0, r.text[:120])
clear("tech")
ok("over 1,000 is refused", check("tech", "check_out", miles=1000.1).status_code == 422)
ok("  a negative number is refused", check("tech", "check_out", miles=-1).status_code == 422)
ok("  and nothing is recorded", events_of("tech") == [])
# An earlier check-out today, two hours ago (marking again within a minute is a duplicate).
_db = Session()
_db.add(AttendanceEvent(user_id=IDS["tech"], event_type=AttendanceEventType.CHECK_OUT, miles=600,
                        event_time=datetime.utcnow() - timedelta(hours=2), timezone="Asia/Karachi",
                        source=AttendanceSource.FACE, verification_status=AttendanceVerificationStatus.VERIFIED))
_db.commit()
_db.close()
check("tech", "check_in")
r = check("tech", "check_out", miles=500)
ok("a second check-out that makes more than 1,000 in a day is refused", r.status_code == 422
   and "1,100" in r.text, r.text[:160])
r = station("check_out", miles=400)
ok("  one that makes exactly 1,000 is kept", r.status_code == 200 and last("tech").miles == 400, r.text[:120])
clear("tech")
check("tech", "check_in")
r = station("check_out", break_minutes=0, miles=18)
ok("HR's face station keeps the miles", r.status_code == 200 and last("tech").miles == 18, r.text[:200])
clear("tech")
r = station("check_in", miles=18)
ok("  a station check-in never carries miles", last("tech").miles is None)
ok("  over 1,000 at the station is refused", station("check_out", miles=5000).status_code == 422)

# ── B. changes ───────────────────────────────────────────────────────────────
section("B. Changing the miles")
clear("tech")
check("tech", "check_in")
check("tech", "check_out", miles=20)
out = last("tech")
check_in = events_of("tech")[0]
r = as_user("tech").post(f"/api/v1/attendance/me/events/{out.id}/miles", json={"miles": 35})
ok("the employee asks to change 20 to 35", r.status_code == 200 and r.json()["miles"] == 20
   and r.json()["miles_requested"] == 35, r.text[:160])
ok("  the paid miles stay 20 until HR approves", last("tech").miles == 20 and last("tech").miles_requested == 35)
ok("  someone else cannot ask on it", as_user("staff").post(f"/api/v1/attendance/me/events/{out.id}/miles",
                                                            json={"miles": 1}).status_code == 404)
ok("  a check-in has no miles to change", as_user("tech").post(f"/api/v1/attendance/me/events/{check_in.id}/miles",
                                                               json={"miles": 1}).status_code == 404)
ok("  over 1,000 is refused", as_user("tech").post(f"/api/v1/attendance/me/events/{out.id}/miles",
                                                   json={"miles": 1001}).status_code == 422)
ok("  an employee cannot decide on it", as_user("tech").patch(f"/api/v1/attendance/events/{out.id}/miles",
                                                              json={"action": "approve"}).status_code == 403)
r = as_user("hr").get("/api/v1/attendance/mileage-requests")
ok("HR sees it waiting", r.status_code == 200 and [i["id"] for i in r.json()["items"]] == [out.id]
   and r.json()["items"][0]["user"]["full_name"] == "Tech", r.text[:200])
ok("  and on the day's list of scans", any(e["id"] == out.id and e["miles_requested"] == 35
                                          for e in as_user("hr").get("/api/v1/attendance/events").json()["items"]))
r = as_user("hr").patch(f"/api/v1/attendance/events/{out.id}/miles", json={"action": "approve"})
ok("HR approves: 35 is paid, nothing left waiting", r.status_code == 200 and last("tech").miles == 35
   and last("tech").miles_requested is None, r.text[:160])
ok("  approving again has nothing to approve", as_user("hr").patch(f"/api/v1/attendance/events/{out.id}/miles",
                                                                   json={"action": "approve"}).status_code == 400)
as_user("tech").post(f"/api/v1/attendance/me/events/{out.id}/miles", json={"miles": 90})
r = as_user("hr").patch(f"/api/v1/attendance/events/{out.id}/miles", json={"action": "reject"})
ok("HR rejects: 35 stays", r.status_code == 200 and last("tech").miles == 35 and last("tech").miles_requested is None)
as_user("tech").post(f"/api/v1/attendance/me/events/{out.id}/miles", json={"miles": 50})
as_user("tech").post(f"/api/v1/attendance/me/events/{out.id}/miles", json={"miles": 35})
ok("asking for what is already recorded withdraws the change", last("tech").miles_requested is None)
as_user("tech").post(f"/api/v1/attendance/me/events/{out.id}/miles", json={"miles": 50})
r = as_user("hr").patch(f"/api/v1/attendance/events/{out.id}/miles", json={"action": "set", "miles": 44})
ok("HR sets the miles outright, which also settles a waiting change", r.status_code == 200
   and last("tech").miles == 44 and last("tech").miles_requested is None, r.text[:160])
ok("  HR setting more than 1,000 is refused", as_user("hr").patch(f"/api/v1/attendance/events/{out.id}/miles",
                                                                   json={"action": "set", "miles": 1200}).status_code == 422)
ok("  set needs the miles", as_user("hr").patch(f"/api/v1/attendance/events/{out.id}/miles",
                                                json={"action": "set"}).status_code == 422)
# A later check-out the same day (as in the emulator test: 960 on an earlier one was let through).
_db = Session()
_db.add(AttendanceEvent(user_id=IDS["tech"], event_type=AttendanceEventType.CHECK_OUT, miles=42.5,
                        event_time=datetime.utcnow() + timedelta(minutes=50), timezone="Asia/Karachi",
                        source=AttendanceSource.FACE, verification_status=AttendanceVerificationStatus.VERIFIED))
_db.commit()
_db.close()
r = as_user("tech").post(f"/api/v1/attendance/me/events/{out.id}/miles", json={"miles": 960})
ok("raising an earlier check-out counts the later one that day", r.status_code == 422 and "1,002.5" in r.text, r.text[:160])
ok("  HR setting it is refused the same way", as_user("hr").patch(f"/api/v1/attendance/events/{out.id}/miles",
                                                                  json={"action": "set", "miles": 960}).status_code == 422)
r = as_user("tech").post(f"/api/v1/attendance/me/events/{out.id}/miles", json={"miles": 957.5})
ok("  exactly 1,000 with the later one is allowed", r.status_code == 200 and r.json()["miles_requested"] == 957.5, r.text[:160])
_db = Session()
_db.get(AttendanceEvent, out.id).miles = 990  # a day already over, from before this check existed
_db.commit()
_db.close()
r = as_user("hr").patch(f"/api/v1/attendance/events/{out.id}/miles", json={"action": "set", "miles": 44})
ok("  lowering is allowed on a day already over 1,000", r.status_code == 200, r.text[:160])
_db = Session()
_db.query(AttendanceEvent).filter(AttendanceEvent.user_id == IDS["tech"], AttendanceEvent.miles == 42.5).delete()
_db.commit()
_db.close()
r = as_user("tech").get(f"/api/v1/attendance/me/register?date_from={date.today()}&date_to={date.today()}")
scans = [s for d in r.json()["items"][0]["days"] for s in d["scans"]]
ok("the employee's own register shows the miles", any(s["id"] == out.id and s["miles"] == 44 for s in scans), r.text[:200])

# ── C. timesheets ────────────────────────────────────────────────────────────
section("C. Timesheet rows")
clear("staff")
db = Session()
staff = db.get(User, IDS["staff"])
hr_user = db.get(User, IDS["hr"])


def scan(utc, kind, miles=None):
    db.add(AttendanceEvent(user_id=staff.id, event_type=kind, event_time=datetime.fromisoformat(utc),
                           timezone="Asia/Karachi", source=AttendanceSource.FACE, miles=miles,
                           verification_status=AttendanceVerificationStatus.VERIFIED))
    db.commit()


# Mon 5 Oct: a split shift, 12.5 + 7.5 miles. Tue 6 Oct: 30 miles. Wed 7 Oct: none answered.
scan("2026-10-05T04:00:00", AttendanceEventType.CHECK_IN)
scan("2026-10-05T07:00:00", AttendanceEventType.CHECK_OUT, 12.5)
scan("2026-10-05T08:00:00", AttendanceEventType.CHECK_IN)
scan("2026-10-05T13:00:00", AttendanceEventType.CHECK_OUT, 7.5)
scan("2026-10-06T04:00:00", AttendanceEventType.CHECK_IN)
scan("2026-10-06T12:00:00", AttendanceEventType.CHECK_OUT, 30)
scan("2026-10-07T04:00:00", AttendanceEventType.CHECK_IN)
scan("2026-10-07T12:00:00", AttendanceEventType.CHECK_OUT)
# The rate was 0.50 a mile until 6 Oct, then 0.70.
db.add(PayrollConfig(user_id=staff.id, currency="USD", base_salary=0, hourly_rate=10, tax_percentage=10,
                     mileage_rate=0.5, effective_from=date(2026, 1, 1), is_active=False))
new_wage = PayrollConfig(user_id=staff.id, currency="USD", base_salary=0, hourly_rate=10, tax_percentage=10,
                         mileage_rate=0.7, effective_from=date(2026, 10, 6), is_active=True)
db.add(new_wage)
db.commit()


def rows():
    db.expire_all()
    return {t.work_date.isoformat(): t for t in db.query(Timesheet).filter(Timesheet.user_id == staff.id).all()}


generate_timesheets(GenerateTimesheetRequest(year=2026, month=10, user_id=staff.id), db=db, current_user=hr_user)
r = rows()
ok("a day's miles are the sum of its check-outs", r["2026-10-05"].miles == 20.0, str(r["2026-10-05"].miles))
ok("  one check-out's miles", r["2026-10-06"].miles == 30.0)
ok("  no miles answered is 0", r["2026-10-07"].miles == 0 and r["2026-10-01"].miles == 0)
r["2026-10-05"].status = TimesheetStatus.APPROVED
db.commit()
first_out = db.query(AttendanceEvent).filter(AttendanceEvent.user_id == staff.id, AttendanceEvent.miles == 12.5).one().id
STAFF_ID = staff.id
db.commit()  # one connection: the request's session cannot start while this one holds a transaction
resp = as_user("hr").patch(f"/api/v1/attendance/events/{first_out}/miles", json={"action": "set", "miles": 22.5})
ok("HR's change reaches the day's row at once, even an approved one", resp.status_code == 200
   and rows()["2026-10-05"].miles == 30.0, str(rows()["2026-10-05"].miles) + " " + resp.text[:120])
ok("  and the approved row is otherwise untouched", rows()["2026-10-05"].status == TimesheetStatus.APPROVED)
db.commit()
api_row = next(t for t in as_user("hr").get("/api/v1/hr/timesheets?user_id={}&limit=100".format(STAFF_ID)).json()["items"]
               if t["work_date"] == "2026-10-05")
ok("  the timesheet list shows the miles", api_row["miles"] == 30.0)

# ── D. payroll ───────────────────────────────────────────────────────────────
section("D. Payroll")
run = PayrollRun(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31))
db.add(run)
db.commit()


def slip():
    process_payroll_run(run.id, db=db, current_user=hr_user)
    db.expire_all()
    return db.query(Payslip).filter(Payslip.payroll_run_id == run.id, Payslip.user_id == staff.id).one()


days = [t for t in rows().values() if not t.needs_approval]
wages = sum(float(t.daily_wage_earned or 0) for t in days)
deductions = sum(float(t.policy_deduction or 0) for t in days)
miles_pay = 30 * 0.5 + 30 * 0.7          # 5 Oct at the old rate, 6 Oct at the new
s = slip()
ok("miles are paid at the rate in effect each day", (s.mileage_miles, float(s.mileage_pay)) == (60.0, round(miles_pay, 2)),
   str((s.mileage_miles, s.mileage_pay)))
ok("  untaxed: not in gross pay, added to net pay after tax",
   not s.mileage_taxed and round(float(s.gross_pay), 2) == round(wages, 2)
   and round(float(s.net_pay), 2) == round((wages - deductions) * 0.9 + miles_pay, 2),
   str((s.gross_pay, s.tax_amount, s.net_pay, wages, deductions)))
new_wage.mileage_taxed = True
db.commit()
s = slip()
ok("  taxed: in gross pay, and taxed with it",
   s.mileage_taxed and round(float(s.gross_pay), 2) == round(wages + miles_pay, 2)
   and round(float(s.tax_amount), 2) == round((wages + miles_pay - deductions) * 0.1, 2)
   and round(float(s.net_pay), 2) == round((wages + miles_pay - deductions) * 0.9, 2),
   str((s.gross_pay, s.tax_amount, s.net_pay)))
new_wage.mileage_rate = None
db.query(PayrollConfig).filter(PayrollConfig.id != new_wage.id).update({"mileage_rate": None})
db.commit()
s = slip()
ok("no rate: the miles are shown, the pay is 0", s.mileage_miles == 60.0 and float(s.mileage_pay) == 0)
db.commit()
payslip_api = as_user("hr").get("/api/v1/hr/payroll-runs").json()["items"][0]["payslips"][0]
ok("  the payslip carries the miles", payslip_api["mileage_miles"] == 60.0 and "mileage_pay" in payslip_api)

# ── E. after payroll ─────────────────────────────────────────────────────────
section("E. Once payroll is processed")
db.expire_all()
ok("the run is processed", db.get(PayrollRun, run.id).status == PayrollRunStatus.PROCESSED)
oct_out = db.query(AttendanceEvent).filter(AttendanceEvent.user_id == staff.id, AttendanceEvent.miles == 30).one().id
db.commit()
r = as_user("staff").post(f"/api/v1/attendance/me/events/{oct_out}/miles", json={"miles": 31})
ok("the employee can no longer change the miles", r.status_code == 400 and "HR" in r.json()["detail"], r.text[:160])
r = as_user("hr").patch(f"/api/v1/attendance/events/{oct_out}/miles", json={"action": "set", "miles": 31})
ok("  HR still can", r.status_code == 200 and r.json()["miles"] == 31, r.text[:160])
db.close()

print()
if failures:
    print(f"{len(failures)} check(s) failed")
    for failure in failures:
        print("  - " + failure)
    sys.exit(1)
print("All mileage checks passed")
