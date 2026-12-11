"""The Notes box on invoices and service quotations, for the customer.

    A. Billing writes an invoice's notes (service, inspection, sales, rental),
       and clears them; a facility user cannot.
    B. A sales invoice shows its quotation's notes until Billing writes its own.
    C. A service quotation has notes; changing them keeps its authorization;
       its link shows them.
    D. A service invoice brings its quotations' notes.

    DATABASE_URL=sqlite:// venv312/Scripts/python.exe tests/test_document_notes.py
"""
from __future__ import annotations

import logging
import os
import pathlib
import sys
from datetime import date, timedelta
from decimal import Decimal as D
from types import SimpleNamespace

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
logging.disable(logging.CRITICAL)
sys.modules["magic"] = None

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.models  # noqa: E402,F401
from app.api.v1.endpoints import service_quotation_portal as portal  # noqa: E402
from app.api.v1.endpoints.service_requests import _quotation_notes  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.deps import get_current_user  # noqa: E402
from app.db.base import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.equipment import Equipment  # noqa: E402
from app.models.facility import Facility  # noqa: E402
from app.models.invoice import Invoice, InvoiceStatus, InvoiceType  # noqa: E402
from app.models.modality import Modality, ModalityCategory  # noqa: E402
from app.models.service_request import Priority, QuotationAuthorization, ServiceRequest, ServiceRequestQuotation  # noqa: E402
from app.models.user import User, UserRole, UserType  # noqa: E402
from app.utils import read_cache  # noqa: E402
from app.utils.invoice_editing import invoice_document_notes  # noqa: E402

read_cache.settings.READ_CACHE_ENABLED = False
settings.API_RATE_LIMIT = 100000
settings.PUBLIC_APP_URL = "https://app.test"
failures: list[str] = []


def ok(label: str, condition: bool, detail: object = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, f"  {str(detail)[:300]}" if not condition and detail != "" else ""))
    if not condition:
        failures.append(label)


engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)


@event.listens_for(engine, "connect")
def _no_driver_transactions(dbapi_connection, _record):
    dbapi_connection.isolation_level = None


@event.listens_for(engine, "begin")
def _begin(connection):
    connection.exec_driver_sql("BEGIN")


def _buildable(table) -> bool:
    from sqlalchemy.schema import CreateTable
    try:
        CreateTable(table).compile(dialect=engine.dialect)
        return True
    except Exception:
        return False


Base.metadata.create_all(engine, tables=[t for t in Base.metadata.sorted_tables if _buildable(t)])
Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

seed = Session()
clinic = Facility(name="Life Path", contact_person="Ann Lee", phone="1", email="c@x.test", address="1 St", city="Waco",
                  state="TX", zip_code="76701", country="US")
seed.add(clinic)
seed.flush()


def person(username, role, facility=None):
    user = User(username=username, email=f"{username}@x.test", full_name=username.title(), hashed_password="x",
                user_type=UserType.EMPLOYEE, role=role, is_active=True, facility_id=facility.id if facility else None)
    seed.add(user)
    seed.flush()
    return user


IDS = {name: person(name, role, facility).id for name, role, facility in [
    ("boss", UserRole.SUPERADMIN, None), ("facadmin", UserRole.FACILITY_ADMIN, clinic),
]}
modality = Modality(name="Monitor", category=list(ModalityCategory)[0])
seed.add(modality)
seed.flush()
monitor = Equipment(asset_tag="A-1", make="Acme", model="M1", serial_number="SN-1", modality_id=modality.id, facility_id=clinic.id)
seed.add(monitor)
seed.flush()
request_row = ServiceRequest(request_number="SR-NOTE-1", facility_id=clinic.id, equipment_id=monitor.id,
                             requester_id=IDS["facadmin"], problem_description="Broken", priority=Priority.MEDIUM)
seed.add(request_row)
seed.flush()
n = {"i": 0}


def invoice(kind) -> int:
    n["i"] += 1
    row = Invoice(invoice_number=f"INV-NOTE-{n['i']:03d}", invoice_type=kind, customer_name="Life Path", customer_email="lp@x.test",
                  facility_id=clinic.id, subtotal=D("100"), tax_amount=D("0"), discount_amount=D("0"), total_amount=D("100"),
                  amount_paid=D("0"), balance_due=D("100"), status=InvoiceStatus.PENDING, issue_date=date.today(),
                  due_date=date.today() + timedelta(days=30), billing_approval_status="approved", notes="Its description",
                  service_request_id=request_row.id if kind == InvoiceType.SERVICE else None)
    seed.add(row)
    seed.flush()
    return row.id


INVOICES = {
    "service": (invoice(InvoiceType.SERVICE), "/service-requests/invoices"),
    "inspection": (invoice(InvoiceType.INSPECTION), "/inspections/invoices"),
    "sales": (invoice(InvoiceType.SALES), "/sales/invoices"),
    "rental": (invoice(InvoiceType.RENTAL), "/rentals/invoices"),
}
quote = ServiceRequestQuotation(service_request_id=request_row.id, created_by_id=IDS["boss"], quotation_number="QT-NOTE",
                                amount=D("50.00"), description="Recheck", status="authorized")
seed.add(quote)
seed.flush()
seed.add(QuotationAuthorization(quotation_id=quote.id, status="authorized", authorized_amount=D("50.00")))
QUOTE = quote.id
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
API = "/api/v1"
portal.enforce_rate_limit = lambda **kwargs: None


def stored(model, key, field):
    db = Session()
    try:
        return getattr(db.get(model, key), field)
    finally:
        db.close()


print("A. Billing writes an invoice's notes")
text = "90 days warranty.\nDeposit refundable."
for kind, (invoice_id, path) in INVOICES.items():
    current["who"] = "boss"
    saved = client.put(f"{API}{path}/{invoice_id}", json={"document_notes": text})
    ok(f"{kind}: saved, line breaks kept", saved.status_code == 200 and stored(Invoice, invoice_id, "document_notes") == text, saved.text)
    ok(f"{kind}:   its description is untouched", "Its description" in (stored(Invoice, invoice_id, "notes") or ""))
    if kind != "inspection":
        ok(f"{kind}:   the response carries them", saved.json().get("document_notes") == text, saved.json().get("document_notes"))
service_id = INVOICES["service"][0]
document = client.get(f"{API}/service-invoices/{service_id}/document")
ok("the service invoice's document carries them", document.status_code == 200 and document.json().get("document_notes") == text, document.text[:200])
from app.api.v1.endpoints.inspection_invoice_portal import PUBLIC_DOCUMENT_FIELDS  # noqa: E402
from app.api.v1.endpoints.inspections import inspection_invoice_detail  # noqa: E402
_db = Session()
inspection = inspection_invoice_detail(_db, INVOICES["inspection"][0]) or {}
_db.close()
ok("the inspection invoice carries them, and its link may show them",
   inspection.get("document_notes") == text and "document_notes" in PUBLIC_DOCUMENT_FIELDS, inspection.get("document_notes"))
cleared = client.put(f"{API}/sales/invoices/{INVOICES['sales'][0]}", json={"document_notes": ""})
ok("cleared: no Notes box", cleared.status_code == 200 and cleared.json()["document_notes"] is None, cleared.text[:200])
ok("too long is refused", client.put(f"{API}/rentals/invoices/{INVOICES['rental'][0]}", json={"document_notes": "x" * 5001}).status_code == 422)
current["who"] = "facadmin"
ok("a facility user cannot write them", client.put(f"{API}/service-requests/invoices/{service_id}", json={"document_notes": "mine"}).status_code == 403)
ok("  and they are unchanged", stored(Invoice, service_id, "document_notes") == text)
current["who"] = "boss"

print("\nB. A sales invoice and its quotation's notes")
quotation = SimpleNamespace(notes=" Warranty terms ")
ok("none written: the quotation's", invoice_document_notes(SimpleNamespace(document_notes=None, sales_quotation=quotation)) == "Warranty terms")
ok("written: its own", invoice_document_notes(SimpleNamespace(document_notes="Own", sales_quotation=quotation)) == "Own")
ok("cleared: none, not the quotation's", invoice_document_notes(SimpleNamespace(document_notes="", sales_quotation=quotation)) is None)
ok("no quotation, none written: none", invoice_document_notes(SimpleNamespace(document_notes=None, sales_quotation=None)) is None)

print("\nC. A service quotation's notes")
created = client.post(f"{API}/service-requests/{request_row.id}/quotations", json={
    "description": "Replace the board", "notes": "  Parts ordered on approval.  ",
    "line_items": [{"item_type": "part", "description": "Board", "quantity": 1, "unit_price": 40, "total": 40}],
})
ok("written when made, trimmed", created.status_code in (200, 201) and created.json().get("notes") == "Parts ordered on approval.", created.text[:300])
edited = client.put(f"{API}/service-requests/quotations/{QUOTE}", json={"notes": "Call before arrival."})
ok("changed on an authorized quotation", edited.status_code == 200 and stored(ServiceRequestQuotation, QUOTE, "notes") == "Call before arrival.", edited.text[:300])
ok("  it stays authorized", stored(ServiceRequestQuotation, QUOTE, "status") == "authorized")
share = client.post(f"{API}/service-quotations/{QUOTE}/share", json={"channel": "link"})
token = share.json()["share_url"].rsplit("/", 1)[-1]
current["who"] = "facadmin"
page = client.get(f"{API}/public/service-quotations/{token}").json()
ok("its link shows them", page["document"]["notes"] == "Call before arrival." and page["document"]["description"] == "Recheck", page)

print("\nD. A service invoice brings its quotations' notes")
one = SimpleNamespace(quotation_number="QT-1", notes="Warranty 90 days")
two = SimpleNamespace(quotation_number="QT-2", notes="  ")
three = SimpleNamespace(quotation_number="QT-3", notes="Old part returned")
ok("one quotation: its notes as written", _quotation_notes([one], numbered=False) == "Warranty 90 days")
ok("several: each under its number, empty ones left out", _quotation_notes([one, two, three], numbered=True) == "QT-1: Warranty 90 days\n\nQT-3: Old part returned")
ok("none written: none", _quotation_notes([two], numbered=True) is None)

print()
if failures:
    print(f"{len(failures)} FAILED:", *failures, sep="\n  ")
    sys.exit(1)
print("All passed")
