"""Service and inspection quotations made before any request, and their customer link.

    DATABASE_URL=sqlite:// venv312/Scripts/python.exe -m pytest tests/test_customer_quotations.py
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

import app.models  # noqa: F401
from app.api.v1.endpoints import customer_quotations as module
from app.core.deps import get_current_user
from app.db.base import Base, get_db
from app.main import app as api
from app.models.customer_quotation import CustomerQuotation
from app.models.facility import Facility
from app.models.user import User, UserRole, UserType

URL = "/api/v1/customer-quotations/"
LINES = [
    {"item_type": "part", "description": "Pump", "quantity": 2, "unit_price": "100.00"},
    {"item_type": "labor", "description": "Labor", "quantity": 1, "unit_price": "50"},
]


@pytest.fixture()
def env(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    def buildable(table):
        try:
            CreateTable(table).compile(dialect=engine.dialect)
            return True
        except Exception:
            return False

    Base.metadata.create_all(engine, tables=[t for t in Base.metadata.sorted_tables if buildable(t)])
    db = sessionmaker(bind=engine, autoflush=False)()
    people = {role: User(username=role.value, email=f"{role.value}@x.example.com", full_name=role.value, hashed_password="x",
                         role=role, is_active=True, user_type=UserType.EMPLOYEE)
              for role in (UserRole.SUPERADMIN, UserRole.ADMIN, UserRole.TECHNICIAN)}
    db.add_all(people.values())
    facilities = [Facility(name=name, phone="1", email="f@x.example.com", address="1 Main", city="Dallas", state="TX",
                           zip_code="75001", country="US", tax_exemption=exempt)
                  for name, exempt in (("Acme Clinic", False), ("Exempt Hospital", True))]
    db.add_all(facilities)
    db.commit()
    who = {"user": people[UserRole.SUPERADMIN]}
    sent = []
    monkeypatch.setattr(module, "send_html_email", lambda to, subject, *_: sent.append((to, subject)))

    def session():
        try:
            yield db
        finally:
            db.rollback()

    api.dependency_overrides[get_db] = session
    api.dependency_overrides[get_current_user] = lambda: who["user"]
    yield db, people, who, facilities, sent, TestClient(api)
    api.dependency_overrides.clear()
    db.close()
    engine.dispose()


def body(kind="service", facility=None, **changes):
    return {"kind": kind, "facility_id": facility.id if facility else None, "customer_name": "Dr. Jones",
            "customer_email": "jones@x.example.com", "line_items": LINES, **changes}


def test_priced_taxed_and_numbered_like_a_service_quotation(env):
    db, people, who, (acme, exempt), sent, client = env
    first = client.post(URL, json=body(facility=acme))
    assert first.status_code == 201, first.text
    data = first.json()
    # Part $200 taxed at 8.25% ($16.50); labor $50 not taxed.
    assert (data["quotation_number"], data["subtotal"], data["tax_amount"], data["total_amount"]) == \
        ("QT-SVC-000001", "250.00", "16.50", "266.50")
    assert client.post(URL, json=body(facility=exempt)).json()["tax_amount"] == "0.00", "a tax exempt facility pays no tax"
    assert client.post(URL, json=body()).json()["quotation_number"] == "QT-SVC-000003"
    assert client.post(URL, json=body("inspection")).json()["quotation_number"] == "QT-INSP-000001"

    changed = client.put(f"{URL}{data['id']}", json=body(facility=acme, line_items=LINES[1:]))
    assert (changed.json()["total_amount"], changed.json()["quotation_number"]) == ("50.00", "QT-SVC-000001")
    assert client.put(f"{URL}{data['id']}", json=body("inspection")).status_code == 400, "its kind stays"

    listed = client.get(URL, params={"kind": "service", "search": "acme"}).json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == data["id"]
    assert client.get(URL, params={"kind": "inspection"}).json()["total"] == 1


def test_bad_input_is_refused(env):
    *_, client = env
    for wrong in (body(line_items=[]), body(customer_name=" "), body(customer_email="nope"),
                  body(line_items=[{**LINES[0], "quantity": 0}]), body(line_items=[{**LINES[0], "unit_price": "-1"}]),
                  body(line_items=[{**LINES[0], "description": "  "}]), body(facility_id=999)):
        assert client.post(URL, json=wrong).status_code in (400, 404, 422), wrong


def test_only_staff_with_the_module_permission(env):
    db, people, who, facilities, sent, client = env
    who["user"] = people[UserRole.TECHNICIAN]
    assert client.post(URL, json=body()).status_code == 403
    assert client.get(URL, params={"kind": "service"}).status_code == 403
    who["user"] = people[UserRole.ADMIN]
    assert client.post(URL, json=body()).status_code == 201
    who["user"] = people[UserRole.ADMIN]
    people[UserRole.ADMIN].permissions = {"inspections": {"view": True, "add": False}}
    assert client.post(URL, json=body("inspection")).status_code == 403, "the inspections row decides inspection quotations"


def test_link_shows_the_quotation_only_until_deleted(env):
    db, people, who, (acme, _), sent, client = env
    quotation = client.post(URL, json=body(facility=acme)).json()
    assert client.post(f"{URL}{quotation['id']}/share", json={"channel": "email", "email": "bad"}).status_code == 400
    shared = client.post(f"{URL}{quotation['id']}/share", json={"channel": "email", "email": "buyer@x.example.com"})
    assert shared.status_code == 200, shared.text
    assert sent == [(["buyer@x.example.com"], "Quotation QT-SVC-000001")]
    link = shared.json()["share_url"]
    assert client.post(f"{URL}{quotation['id']}/share", json={"channel": "link"}).json()["share_url"] == link, "the same link"

    token = link.rsplit("/", 1)[1]
    public = client.get(f"/api/v1/public/customer-quotations/{token}")
    assert public.status_code == 200 and public.json()["total_amount"] == "266.50"
    assert not {"id", "created_by_name", "link_email", "facility_id"} & set(public.json()), "nothing internal"
    assert client.get("/api/v1/public/customer-quotations/not-a-token").status_code == 404

    row = db.get(CustomerQuotation, quotation["id"])
    row.public_link_expires_at = datetime.utcnow() - timedelta(minutes=1)
    db.commit()
    assert client.get(f"/api/v1/public/customer-quotations/{token}").status_code == 410
    fresh = client.post(f"{URL}{quotation['id']}/share", json={"channel": "link"}).json()["share_url"]
    assert fresh != link, "an expired link is replaced"

    assert client.delete(f"{URL}{quotation['id']}").status_code == 204
    assert client.get(f"/api/v1/public/customer-quotations/{fresh.rsplit('/', 1)[1]}").status_code == 404


def test_a_type_of_its_own_is_kept_and_taxed_as_other(env):
    *_, client = env
    lines = [
        {"item_type": "  PM ", "description": "Preventive maintenance", "quantity": 1, "unit_price": "100"},
        {"item_type": "Test", "description": "Electrical safety test", "quantity": 1, "unit_price": "100"},
        {"item_type": " LABOR", "description": "Labor", "quantity": 1, "unit_price": "100"},
    ]
    data = client.post(URL, json=body(line_items=lines)).json()
    assert [line["item_type"] for line in data["line_items"]] == ["PM", "Test", "labor"]
    # PM and Test are taxed as "other" is ($200 x 8.25%); labor, in any case, is not.
    assert (data["subtotal"], data["tax_amount"], data["total_amount"]) == ("300.00", "16.50", "316.50")
    for blank in ("", "   "):
        answer = client.post(URL, json=body(line_items=[{**LINES[0], "item_type": blank}]))
        assert answer.status_code in (400, 422), blank


def test_no_tax_takes_the_tax_off_and_is_kept(env):
    db, people, who, (acme, exempt), sent, client = env
    made = client.post(URL, json=body(facility=acme, no_tax=True))
    assert made.status_code == 201, made.text
    data = made.json()
    assert (data["no_tax"], data["tax_rate"], data["tax_amount"], data["total_amount"]) == (True, "0.00", "0.00", "250.00")
    token = client.post(f"{URL}{data['id']}/share", json={"channel": "link"}).json()["share_url"].rsplit("/", 1)[1]
    assert client.get(f"/api/v1/public/customer-quotations/{token}").json()["no_tax"] is True, "the customer sees it too"
    # Saved again without it, the tax is back; a quotation made before stays taxed.
    back = client.put(f"{URL}{data['id']}", json=body(facility=acme)).json()
    assert (back["no_tax"], back["tax_amount"], back["total_amount"]) == (False, "16.50", "266.50")


def test_one_line_can_be_left_untaxed_labor_never_is(env):
    db, people, who, (acme, exempt), sent, client = env
    lines = [
        {"item_type": "part", "description": "Pump", "quantity": 1, "unit_price": "100"},
        {"item_type": "other", "description": "Service Fees", "quantity": 1, "unit_price": "100", "no_tax": True},
        {"item_type": "labor", "description": "Labor", "quantity": 1, "unit_price": "100", "no_tax": True},
    ]
    made = client.post(URL, json=body(facility=acme, line_items=lines))
    assert made.status_code == 201, made.text
    data = made.json()
    # Only the Pump is taxed: 8.25% of $100.
    assert (data["subtotal"], data["tax_amount"], data["total_amount"]) == ("300.00", "8.25", "308.25")
    assert [line.get("no_tax", False) for line in data["line_items"]] == [False, True, False], "labor never carries it"
    token = client.post(f"{URL}{data['id']}/share", json={"channel": "link"}).json()["share_url"].rsplit("/", 1)[1]
    shown = client.get(f"/api/v1/public/customer-quotations/{token}").json()["line_items"]
    assert [line.get("no_tax", False) for line in shown] == [False, True, False], "the customer sees which line"
    # Ticked again, the line is taxed again; a quotation made before (no flag) is taxed as it was.
    again = client.put(f"{URL}{data['id']}", json=body(facility=acme, line_items=[{**line, "no_tax": False} for line in lines])).json()
    assert (again["tax_amount"], again["total_amount"]) == ("16.50", "316.50")
    assert all("no_tax" not in line for line in again["line_items"])


def test_a_pasted_paragraph_keeps_its_line_breaks(env):
    *_, client = env
    pasted = "Scope of work:\n- Add two breakers, one for each nurse call system.\n- Make the holes in the second bathroom.\n\n" + "Details. " * 120
    made = client.post(URL, json=body(line_items=[{"item_type": "Description", "description": pasted, "quantity": 1, "unit_price": 0}]))
    assert made.status_code == 201, made.text
    assert made.json()["line_items"][0]["description"] == pasted.strip(), "kept as written, over 500 characters"
    assert client.post(URL, json=body(line_items=[{**LINES[0], "description": "x" * 5001}])).status_code == 422
