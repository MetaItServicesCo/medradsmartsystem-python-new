"""Operational alerts: overdue rental agreements.

The dashboard counts an agreement as overdue exactly when the Rentals list
marks it overdue (rentals._is_overdue): active, not open ended, past its end
date, with equipment still out. A facility user counts only their facilities'
agreements; a user without Rentals gets no such alert.

    DATABASE_URL=sqlite:// python backend/tests/test_dashboard_overdue_rentals.py
"""
from __future__ import annotations

import os
import pathlib
import sys
from datetime import date, timedelta
from decimal import Decimal

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.models  # noqa: E402,F401
from app.api.v1.endpoints import dashboard, rentals  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.models.facility import Facility  # noqa: E402
from app.models.rental import BillingFrequency, Rental, RentalItem, RentalStatus  # noqa: E402
from app.models.user import User, UserRole, UserType  # noqa: E402

failures: list[str] = []


def ok(label: str, condition: bool, detail: str = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, "  " + detail if detail else ""))
    if not condition:
        failures.append(label)


engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
Base.metadata.create_all(engine)
db = sessionmaker(bind=engine)()

today = date.today()
past, future = today - timedelta(days=5), today + timedelta(days=5)


def facility(name: str) -> Facility:
    row = Facility(name=name, phone="1", email=f"{name}@x.test", address="1 A St", city="Dallas",
                   state="TX", zip_code="75001", country="US")
    db.add(row)
    db.flush()
    return row


clinic_a, clinic_b = facility("Alpha"), facility("Bravo")
boss = User(username="boss", email="boss@x.test", full_name="Boss", hashed_password="x",
            user_type=UserType.EMPLOYEE, role=UserRole.SUPERADMIN, is_active=True)
alpha_admin = User(username="alpha", email="alpha@x.test", full_name="Alpha Admin", hashed_password="x",
                   user_type=UserType.CLIENT, role=UserRole.FACILITY_ADMIN, is_active=True,
                   facility_id=clinic_a.id, permissions={"rentals": {"index": True}})
no_rentals = User(username="norent", email="norent@x.test", full_name="No Rentals", hashed_password="x",
                  user_type=UserType.EMPLOYEE, role=UserRole.ADMIN, is_active=True,
                  permissions={"rentals": {"index": False}})
db.add_all([boss, alpha_admin, no_rentals])
db.flush()

made: dict[str, Rental] = {}


def rental(key: str, *, status=RentalStatus.ACTIVE, end=past, open_ended=False, items=("out",), at=clinic_a) -> None:
    row = Rental(rental_number=f"RNT-{key}", customer_name="C", customer_email="c@x.test", customer_phone="1",
                 customer_address="1 A St", billing_frequency=BillingFrequency.MONTHLY, security_deposit=Decimal("0"),
                 facility_id=at.id, start_date=today - timedelta(days=60), end_date=end, status=status,
                 open_ended=open_ended)
    db.add(row)
    db.flush()
    for state in items:
        db.add(RentalItem(rental_id=row.id, item_status=state))
    made[key] = row


rental("overdue")                                              # counted
rental("overdue-part-returned", items=("returned", "out"))     # counted: one item still out
rental("overdue-bravo", at=clinic_b)                           # counted, but not for Alpha's admin
rental("all-returned", items=("returned", "returned"))
rental("ends-today", end=today)
rental("ends-later", end=future)
rental("open-ended", open_ended=True)
rental("no-end", end=None)
rental("no-items", items=())
rental("completed", status=RentalStatus.COMPLETED)
rental("cancelled", status=RentalStatus.CANCELLED)
rental("draft", status=RentalStatus.DRAFT)
db.commit()


def overdue_alert(user: User):
    result = dashboard._build_dashboard_intelligence(db, user, date_from=None, date_to=None, comparison="previous_period")
    return next((a for a in result["alerts"] if a["key"] == "overdue-rentals"), None)


print("Overdue rental agreements alert")
print("=" * 72)
for row in made.values():
    db.refresh(row)
expected = {key for key, row in made.items() if rentals._is_overdue(row)}
ok("the Rentals list marks the three expected agreements overdue",
   expected == {"overdue", "overdue-part-returned", "overdue-bravo"}, str(sorted(expected)))

alert = overdue_alert(boss)
ok("a super admin gets the alert", alert is not None)
ok("  counting what the Rentals list marks overdue", alert and alert["count"] == len(expected), str(alert))
ok("  titled, a warning, under Rentals, opening Rentals",
   alert and alert["title"] == "Overdue rental agreements" and alert["severity"] == "warning"
   and alert["module"] == "rentals" and alert["route"] == "/rentals", str(alert))

alpha = overdue_alert(alpha_admin)
ok("a facility admin counts only their facility's agreements", alpha and alpha["count"] == 2, str(alpha))
ok("a user without Rentals gets no overdue rental alert", overdue_alert(no_rentals) is None)

made["overdue"].items[0].item_status = "returned"
made["overdue-part-returned"].items[1].item_status = "returned"
made["overdue-bravo"].status = RentalStatus.COMPLETED
db.commit()
ok("once the equipment is back or the agreement is closed, the alert goes", overdue_alert(boss) is None)

other_keys = {a["key"] for a in dashboard._build_dashboard_intelligence(
    db, boss, date_from=None, date_to=None, comparison="previous_period")["alerts"]}
ok("the other alerts are untouched", "overdue-rentals" not in other_keys)

print("=" * 72)
if failures:
    print("{} failing: {}".format(len(failures), ", ".join(failures)))
    sys.exit(1)
print("All overdue rental alert checks passed.")
