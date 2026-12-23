"""Changing an invoice that already has a payment.

    A. Who and how: only an Admin or Super Admin, always with a reason, never
       together with a payment, never in a bulk invoice, never while a payment
       is waiting. Wording-only edits need no reason and keep no version.
    B. More than was paid: the rest is due, partly paid, card fee kept, the paid
       version kept whole, the ledger says so, Billing approval asked again.
    C. Less than was paid: stays paid, refund due = excess + the card fee on it;
       raising it back gives the fee back (it never ratchets down).
    D. The refund: Billing's Record Refund for service and inspection invoices,
       by card through Square or recorded; capped; then nothing is due back.
    E. Sales, rental and inspection invoices follow the same rules.
    F. The paid versions: listed newest first, each the invoice as it was;
       internal staff only.

    Square is a stand-in: nothing is charged or refunded.

    DATABASE_URL=sqlite:// venv312/Scripts/python.exe tests/test_paid_invoice_edit.py
    PAID_EDIT_TEST_DB=postgresql://... runs the same checks on a throwaway Postgres (its tables are dropped).
"""
from __future__ import annotations

import logging
import os
import pathlib
import sys
from datetime import date, datetime
from decimal import Decimal as D

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
logging.disable(logging.NOTSET if os.environ.get("RAISE") else logging.CRITICAL)
sys.modules["magic"] = None

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.models  # noqa: E402,F401
from app.core.config import settings  # noqa: E402
from app.core.deps import get_current_user  # noqa: E402
from app.db.base import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.bulk_invoice import BulkInvoice  # noqa: E402
from app.models.equipment import Equipment  # noqa: E402
from app.models.facility import Facility  # noqa: E402
from app.models.invoice import Invoice, InvoiceRevision, InvoiceStatus, InvoiceTransaction, InvoiceType, PaymentProof  # noqa: E402
from app.models.modality import Modality, ModalityCategory  # noqa: E402
from app.models.rental import BillingFrequency, Rental  # noqa: E402
from app.models.sales import SalesQuotation  # noqa: E402
from app.models.service_request import Priority, ServiceRequest, ServiceRequestStatus  # noqa: E402
from app.models.user import User, UserRole, UserType  # noqa: E402
from app.utils import invoice_refunds, read_cache  # noqa: E402

read_cache.settings.READ_CACHE_ENABLED = False
settings.API_RATE_LIMIT = 100000
settings.SQUARE_APPLICATION_ID = "app-id"
settings.SQUARE_ACCESS_TOKEN = "token"
settings.SQUARE_LOCATION_ID = "loc"
failures: list[str] = []


def ok(label: str, condition: bool, detail: object = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, f"  {str(detail)[:400]}" if not condition and detail != "" else ""))
    if not condition:
        failures.append(label)


def section(title: str) -> None:
    print(f"\n{title}")


if os.environ.get("PAID_EDIT_TEST_DB"):
    engine = create_engine(os.environ["PAID_EDIT_TEST_DB"])
    Base.metadata.drop_all(engine)
else:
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

# ---------------------------------------------------------------- the records

seed = Session()
clinic = Facility(name="Alpha Clinic", phone="1", email="a@clinic.test", address="1 A St", city="Plano", state="TX",
                  zip_code="75024", country="US", billing_name="Alpha Billing", billing_email="ap@alpha.test")
modality = Modality(name="Bed", category=ModalityCategory.PATIENT_MONITORING)
seed.add_all([clinic, modality])
seed.flush()


def person(username, role, facility=None):
    user = User(username=username, email=f"{username}@x.test", full_name=username.title(), hashed_password="x",
                user_type=UserType.EMPLOYEE, role=role, is_active=True, facility_id=facility.id if facility else None)
    seed.add(user)
    seed.flush()
    return user


PEOPLE = {
    "boss": person("boss", UserRole.SUPERADMIN),
    "admin": person("admin", UserRole.ADMIN),
    "tech": person("tech", UserRole.TECHNICIAN),
    "facadmin": person("facadmin", UserRole.FACILITY_ADMIN, clinic),
}
IDS = {name: user.id for name, user in PEOPLE.items()}

equipment = Equipment(asset_tag="A-1", make="GE", model="Aespire 7900", serial_number="S1",
                      description="Anesthesia Machine", modality_id=modality.id, facility_id=clinic.id)
seed.add(equipment)
seed.flush()


def service_request(number):
    row = ServiceRequest(request_number=number, facility_id=clinic.id, equipment_id=equipment.id,
                         requester_id=PEOPLE["boss"].id, assigned_technician_id=PEOPLE["boss"].id,
                         problem_description="Board", priority=Priority.MEDIUM, status=ServiceRequestStatus.COMPLETED,
                         time_spent_hours=D("3"), total_cost=D("450"), history=[], completed_at=datetime(2026, 12, 1))
    seed.add(row)
    seed.flush()
    return row.id


quotation = SalesQuotation(quotation_number="SQ-000050", work_order="WO-000050", created_by_id=PEOPLE["boss"].id,
                           customer_name="Alpha Clinic", status="completed", facility_id=clinic.id)
rental = Rental(rental_number="RNT-000500", customer_name="Alpha Clinic", customer_email="a@clinic.test",
                customer_phone="1", customer_address="1 A St", billing_frequency=BillingFrequency.MONTHLY,
                security_deposit=D("0"), auto_charge=False, facility_id=clinic.id, start_date=date(2026, 11, 1))
seed.add_all([quotation, rental])
seed.flush()


def paid_invoice(number, kind, lines, *, fee="0", card=False, **links):
    """An invoice for `lines`, paid in full: by card with `fee` on top, or by cheque."""
    lines, fee = D(lines), D(fee)
    total = lines + fee
    row = Invoice(invoice_number=number, invoice_type=kind, facility_id=clinic.id, customer_name=clinic.name,
                  customer_email=clinic.email, subtotal=lines, tax_amount=D("0"), discount_amount=D("0"),
                  total_amount=total, amount_paid=total, balance_due=D("0"), card_fee_amount=fee,
                  status=InvoiceStatus.PAID, issue_date=date(2026, 12, 1), due_date=date(2026, 12, 31),
                  payment_method="square_card" if card else "cheque", billing_approval_status="approved",
                  approved_total_amount=total, **links)
    seed.add(row)
    seed.flush()
    if fee > 0:
        seed.add(InvoiceTransaction(invoice_id=row.id, facility_id=clinic.id, transaction_type="card_processing_fee",
                                    amount=fee, payment_method="square_card", reference_number=f"FEE-{row.id}",
                                    description="Card processing fee on $%s added for payment by card" % lines))
    reference = f"sq-pay-{row.id}" if card else f"CHQ-{row.id}"
    seed.add(InvoiceTransaction(invoice_id=row.id, facility_id=clinic.id, transaction_type="payment", amount=total,
                                payment_method="square_card" if card else "cheque", reference_number=reference,
                                description=f"Card payment ({reference})" if card else "Cheque payment"))
    seed.flush()
    return row.id


SERVICE = paid_invoice("INV-SERVICE-000100", InvoiceType.SERVICE, "450.00", fee="13.50", card=True,
                       service_request_id=service_request("SR-000100"))
SERVICE_BULK = paid_invoice("INV-SERVICE-000101", InvoiceType.SERVICE, "200.00",
                            service_request_id=service_request("SR-000101"))
SERVICE_PROOF = paid_invoice("INV-SERVICE-000102", InvoiceType.SERVICE, "300.00",
                             service_request_id=service_request("SR-000102"))
SALES = paid_invoice("INV-SALES-000100", InvoiceType.SALES, "1000.00", sales_quotation_id=quotation.id)
RENTAL = paid_invoice("INV-RENTAL-000100", InvoiceType.RENTAL, "300.00", rental_id=rental.id)
INSPECTION = paid_invoice("INV-INSP-000100", InvoiceType.INSPECTION, "500.00", fee="15.00", card=True)

bulk = BulkInvoice(bulk_number="INV-BULK-000050", status="paid", bill_to_name="Alpha Billing", total_amount=D("200"),
                   amount_paid=D("200"), created_by_id=PEOPLE["boss"].id)
seed.add(bulk)
seed.flush()
seed.get(Invoice, SERVICE_BULK).bulk_invoice_id = bulk.id
seed.add(PaymentProof(invoice_id=SERVICE_PROOF, submitted_by_id=PEOPLE["facadmin"].id, payment_method="cheque",
                      claimed_amount=D("10"), status="pending_verification", extraction_status="not_applicable",
                      storage_backend="none", extracted_data={}, mismatch_flags=[], requires_manual_review=True))
seed.commit()
seed.close()

# ---------------------------------------------------------------- the client and stand-ins

current = {"who": "admin"}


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
API = "/api/v1"

square_refunds: list = []


# What Square took for each card payment (one database connection: the stand-in cannot read it there).
CARD_PAID = {f"sq-pay-{SERVICE}": D("463.50"), f"sq-pay-{INSPECTION}": D("515.00")}


def fake_get_payment(payment_id):
    paid = int(CARD_PAID[payment_id] * 100)
    refunded = sum(int(D(a) * 100) for pid, a in square_refunds if pid == payment_id)
    return {"id": payment_id, "amount_money": {"amount": paid}, "refunded_money": {"amount": refunded}}


def fake_refund(payment_id, idempotency_key, amount, reason):
    square_refunds.append((payment_id, amount))
    return {"id": f"sq-ref-{len(square_refunds)}", "status": "PENDING"}


invoice_refunds.get_square_payment = fake_get_payment
invoice_refunds.create_square_refund = fake_refund


def _rows(model):
    db = Session()
    try:
        return db.query(model).all()
    finally:
        db.close()


def as_user(name):
    current["who"] = name
    return client


def row(invoice_id):
    db = Session()
    try:
        return db.get(Invoice, invoice_id)
    finally:
        db.close()


def ledger(invoice_id, kind):
    return [t for t in _rows(InvoiceTransaction) if t.invoice_id == invoice_id and t.transaction_type == kind]


def revisions(invoice_id):
    return sorted((r for r in _rows(InvoiceRevision) if r.invoice_id == invoice_id), key=lambda r: r.revision_number)


def refund_due(inv):
    return max(D(inv.amount_paid) - D(inv.refunded_amount) - D(inv.total_amount), D("0"))


def lines_edit(lines, *, fee="0", reason="Extra part fitted", **extra):
    """What Billing's editor sends: one line for `lines`, the total with the card fee it had."""
    lines = D(lines)
    body = {
        "subtotal": str(lines),
        "tax_amount": "0",
        "discount_amount": "0",
        "total_amount": str(lines + D(fee)),
        "line_items": [{"item_number": "L1", "description": "Work", "quantity": 1, "unit_price": float(lines),
                        "shipping_fee": 0, "setup_fee": 0, "total_amount": float(lines)}],
        **extra,
    }
    if reason is not None:
        body["edit_reason"] = reason
    return body


SVC = f"{API}/service-requests/invoices"

# ---------------------------------------------------------------- A. who and how

section("A. Who and how")
r = as_user("admin").put(f"{SVC}/{SERVICE}", json=lines_edit("600", fee="13.50", reason=None))
ok("no reason: refused", r.status_code == 400 and "reason" in r.text, r.text)
r = as_user("admin").put(f"{SVC}/{SERVICE}", json=lines_edit("600", fee="13.50", reason="   "))
ok("a blank reason: refused", r.status_code == 400, r.text)
r = as_user("tech").put(f"{SVC}/{SERVICE}", json=lines_edit("600", fee="13.50"))
ok("a technician: refused", r.status_code == 403, r.text)
r = as_user("facadmin").put(f"{SVC}/{SERVICE}", json=lines_edit("600", fee="13.50"))
ok("a facility admin: refused", r.status_code == 403, r.text)
r = as_user("admin").put(f"{SVC}/{SERVICE}", json=lines_edit("600", fee="13.50", amount_paid="500.00"))
ok("with a payment in the same save: refused", r.status_code == 409 and "record the payment" in r.text, r.text)
r = as_user("admin").put(f"{SVC}/{SERVICE_BULK}", json=lines_edit("250"))
ok("in a paid bulk invoice: refused", r.status_code == 409 and "INV-BULK-000050" in r.text, r.text)
r = as_user("admin").put(f"{SVC}/{SERVICE_PROOF}", json=lines_edit("350"))
ok("a payment waiting for review: refused", r.status_code == 409, r.text)
ok("  none of these kept a version or changed anything",
   not _rows(InvoiceRevision) and D(row(SERVICE).total_amount) == D("463.50"))
r = as_user("admin").put(f"{SVC}/{SERVICE_BULK}", json={"customer_phone": "555-0100", "document_notes": "Thanks"})
ok("wording only on a paid invoice: allowed, no reason", r.status_code == 200, r.text)
ok("  keeps no version and stays paid", not revisions(SERVICE_BULK) and row(SERVICE_BULK).status == InvoiceStatus.PAID)

# ---------------------------------------------------------------- B. more than was paid

section("B. More than was paid ($450 + $13.50 card fee paid; lines become $600)")
r = as_user("admin").put(f"{SVC}/{SERVICE}", json=lines_edit("600", fee="13.50"))
inv = row(SERVICE)
ok("saved", r.status_code == 200, r.text)
ok("  total $613.50 = $600 + the $13.50 card fee kept", D(inv.total_amount) == D("613.50") and D(inv.card_fee_amount) == D("13.50"), (inv.total_amount, inv.card_fee_amount))
ok("  paid stays $463.50", D(inv.amount_paid) == D("463.50"))
ok("  balance $150, partly paid", D(inv.balance_due) == D("150.00") and inv.status == InvoiceStatus.PARTIALLY_PAID, (inv.balance_due, inv.status))
ok("  Billing approval asked again", inv.billing_approval_status == "pending")
revs = revisions(SERVICE)
ok("  paid version 1 kept", len(revs) == 1 and revs[0].revision_number == 1, revs)
ok("  it is the invoice as it was: $463.50, paid", D(revs[0].total_amount) == D("463.50") and revs[0].status == "paid"
   and D(str(revs[0].snapshot.get("total_amount"))) == D("463.50") and revs[0].snapshot.get("invoice_number") == "INV-SERVICE-000100", revs[0].snapshot)
ok("  with the reason and who", revs[0].reason == "Extra part fitted" and revs[0].created_by_id == IDS["admin"])
entry = ledger(SERVICE, "edited_after_payment")
ok("  the ledger says so", len(entry) == 1 and "Balance due $150.00" in entry[0].description and "Extra part fitted" in entry[0].description, entry and entry[0].description)
r = as_user("admin").put(f"{SVC}/{SERVICE}", json=lines_edit("600", fee="13.50"))
ok("saving the same again changes nothing and keeps no version", r.status_code == 200 and len(revisions(SERVICE)) == 1, r.text)

# ---------------------------------------------------------------- C. less than was paid

section("C. Less than was paid (lines become $400)")
r = as_user("admin").put(f"{SVC}/{SERVICE}", json=lines_edit("400", fee="13.50", reason="Discount agreed"))
inv = row(SERVICE)
ok("saved", r.status_code == 200, r.text)
ok("  card fee comes down by the fee on the $50 excess: $12.00", D(inv.card_fee_amount) == D("12.00"), inv.card_fee_amount)
ok("  total $412.00, stays paid, nothing owed", D(inv.total_amount) == D("412.00") and inv.status == InvoiceStatus.PAID and D(inv.balance_due) == 0, (inv.total_amount, inv.status, inv.balance_due))
ok("  refund due $51.50 = $50 + $1.50 card fee", refund_due(inv) == D("51.50"), refund_due(inv))
ok("  the ledger says the refund is due", "Refund due $51.50, with $1.50 of card fee" in ledger(SERVICE, "edited_after_payment")[-1].description)
ok("  paid version 2 is the $613.50 one", revisions(SERVICE)[-1].revision_number == 2 and D(revisions(SERVICE)[-1].total_amount) == D("613.50"))
r = as_user("admin").put(f"{SVC}/{SERVICE}", json=lines_edit("450", fee="12.00", reason="Discount withdrawn"))
inv = row(SERVICE)
ok("raised back to $450: the full $13.50 fee is back, total $463.50", r.status_code == 200 and D(inv.card_fee_amount) == D("13.50") and D(inv.total_amount) == D("463.50"), (r.text[:200], inv.card_fee_amount, inv.total_amount))
ok("  nothing due either way", refund_due(inv) == 0 and D(inv.balance_due) == 0 and inv.status == InvoiceStatus.PAID)
r = as_user("admin").put(f"{SVC}/{SERVICE}", json=lines_edit("400", fee="13.50", reason="Discount agreed again"))
ok("lowered to $400 again: refund due $51.50", r.status_code == 200 and refund_due(row(SERVICE)) == D("51.50"), refund_due(row(SERVICE)))

# ---------------------------------------------------------------- D. the refund

section("D. The refund")
REFUND = f"{API}/billing/invoices/{SERVICE}/refund"
r = as_user("tech").post(REFUND, json={"amount": "51.50"})
ok("a technician cannot refund", r.status_code == 403, r.text)
r = as_user("admin").post(REFUND, json={"amount": "0"})
ok("nothing to refund: refused", r.status_code == 400, r.text)
r = as_user("admin").post(REFUND, json={"amount": "500.00"})
ok("more than was kept: refused", r.status_code == 400, r.text)
r = as_user("admin").post(f"{API}/billing/invoices/{SALES}/refund", json={"amount": "1.00"})
ok("a sales invoice is refunded from Sales, not here", r.status_code == 404, r.text)
r = as_user("admin").post(REFUND, json={"amount": "51.50", "payment_method": "card", "idempotency_key": "refund-svc-1"})
inv = row(SERVICE)
ok("$51.50 refunded to the card through Square", r.status_code == 200 and square_refunds == [(f"sq-pay-{SERVICE}", D("51.50"))], (r.text, square_refunds))
ok("  nothing is due back now; partly refunded", refund_due(inv) == 0 and D(inv.refunded_amount) == D("51.50") and inv.refund_status == "partially_refunded", (inv.refunded_amount, inv.refund_status))
ok("  the answer lists the refund", r.json().get("refunds") and D(str(r.json()["refunded_amount"])) == D("51.50"), r.json())
r = as_user("admin").post(REFUND, json={"amount": "51.50", "payment_method": "card", "idempotency_key": "refund-svc-1"})
ok("  the same request again refunds nothing more", r.status_code == 200 and len(square_refunds) == 1 and D(row(SERVICE).refunded_amount) == D("51.50"), r.text)
r = as_user("admin").put(f"{SVC}/{SERVICE}", json=lines_edit("500", fee="12.00", reason="One more hour"))
inv = row(SERVICE)
ok("raised after the refund: owes what it charges less what was kept", r.status_code == 200 and D(inv.total_amount) == D("513.50")
   and D(inv.balance_due) == D("101.50") and inv.status == InvoiceStatus.PARTIALLY_PAID, (inv.total_amount, inv.balance_due, inv.status))

# ---------------------------------------------------------------- E. the other invoice types

section("E. Sales, rental and inspection invoices")
r = as_user("admin").put(f"{API}/sales/invoices/{SALES}", json=lines_edit("1200", reason="Second unit"))
inv = row(SALES)
ok("sales $1,000 paid, raised to $1,200: $200 due, partly paid", r.status_code == 200 and D(inv.balance_due) == D("200.00") and inv.status == InvoiceStatus.PARTIALLY_PAID, (r.text[:300], inv.balance_due, inv.status))
ok("  its quotation shows it unpaid again", next(q for q in _rows(SalesQuotation) if q.id == quotation.id).paid_status == "unpaid")
ok("  paid version kept", len(revisions(SALES)) == 1)
r = as_user("admin").put(f"{API}/rentals/invoices/{RENTAL}", json=lines_edit("250", reason="Returned early", tax_overridden=True))
inv = row(RENTAL)
ok("rental $300 paid, lowered to $250: stays paid, $50 due back", r.status_code == 200 and inv.status == InvoiceStatus.PAID and refund_due(inv) == D("50.00"), (r.text[:300], inv.status, refund_due(inv)))
r = as_user("boss").put(f"{API}/inspections/invoices/{INSPECTION}", json=lines_edit("400", fee="15.00", reason="Two assets dropped"))
inv = row(INSPECTION)
ok("inspection $500 + $15 card fee paid, lowered to $400: fee $12, total $412", r.status_code == 200 and D(inv.card_fee_amount) == D("12.00") and D(inv.total_amount) == D("412.00"), (r.text[:300], inv.card_fee_amount, inv.total_amount))
ok("  refund due $103 = $100 + $3 card fee", refund_due(inv) == D("103.00"), refund_due(inv))
r = as_user("admin").post(f"{API}/billing/invoices/{INSPECTION}/refund", json={"amount": "103.00", "payment_method": "cheque"})
inv = row(INSPECTION)
ok("  paid all by card, so it goes back to the card whatever method is picked",
   r.status_code == 200 and square_refunds[-1] == (f"sq-pay-{INSPECTION}", D("103.00")) and refund_due(inv) == 0, (r.text, square_refunds))
r = as_user("admin").post(f"{API}/billing/invoices/{SERVICE_PROOF}/refund", json={"amount": "10.00", "payment_method": "cheque"})
inv = row(SERVICE_PROOF)
ok("a cheque-paid invoice is refunded by cheque, recorded without Square",
   r.status_code == 200 and len(square_refunds) == 2 and D(inv.refunded_amount) == D("10.00")
   and ledger(SERVICE_PROOF, "refund")[0].payment_method == "cheque", (r.text, square_refunds))

# ---------------------------------------------------------------- F. the paid versions

section("F. The paid versions")
r = as_user("admin").get(f"{API}/billing/invoices/{SERVICE}/revisions")
items = r.json().get("items", []) if r.status_code == 200 else []
ok("listed newest first", r.status_code == 200 and [i["revision_number"] for i in items] == [5, 4, 3, 2, 1], r.text[:300])
ok("  each with its reason, who, and the invoice as it was", items and items[-1]["reason"] == "Extra part fitted"
   and items[-1]["created_by_name"] == "Admin" and items[-1]["snapshot"]["invoice_number"] == "INV-SERVICE-000100", items and items[-1])
r = as_user("facadmin").get(f"{API}/billing/invoices/{SERVICE}/revisions")
ok("a facility user cannot see them", r.status_code == 403, r.text)

print()
if failures:
    print(f"{len(failures)} FAILED")
    for label in failures:
        print("  -", label)
    sys.exit(1)
print("ALL PASSED")
