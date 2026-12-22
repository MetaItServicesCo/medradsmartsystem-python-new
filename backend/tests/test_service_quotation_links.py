"""Service quotations sent to the customer and paid through their own link.

    A. Sent only once authorized, only by an administrator with Billing edit:
       by email to a confirmed facility user, or by link.
    B. The link opens without signing in and shows that one quotation.
    C. Card through the link: the whole balance or part of it, recorded as the
       quotation's own payment with the payer's name in place of an account.
    D. ACH, MBMTS ACH or cheque through the link: waits for Billing's review,
       one at a time; approving it pays the quotation.
    E. An uncertain link card payment is settled by Square's webhook.
    F. Authorization withdrawn: not payable. Included in an invoice: link closed.

    Square, email and file storage are stand-ins: nothing is charged, sent or written.

    DATABASE_URL=sqlite:// venv312/Scripts/python.exe tests/test_service_quotation_links.py
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import pathlib
import sys
from decimal import Decimal as D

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
from app.api.v1.endpoints import service_requests  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.deps import get_current_user  # noqa: E402
from app.db.base import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.equipment import Equipment  # noqa: E402
from app.models.facility import Facility  # noqa: E402
from app.models.invoice import PaymentProof  # noqa: E402
from app.models.modality import Modality, ModalityCategory  # noqa: E402
from app.models.payment_operation import PaymentOperation  # noqa: E402
from app.models.service_request import (  # noqa: E402
    Priority, QuotationAuthorization, QuotationLedgerEntry, QuotationLineItem, QuotationPayment,
    ServiceRequest, ServiceRequestQuotation,
)
from app.models.user import User, UserRole, UserType  # noqa: E402
from app.utils import read_cache  # noqa: E402
from app.utils.square_payments import SquareRequestError  # noqa: E402

read_cache.settings.READ_CACHE_ENABLED = False
settings.API_RATE_LIMIT = 100000
settings.PUBLIC_APP_URL = "https://app.test"
settings.SQUARE_ENVIRONMENT, settings.SQUARE_APPLICATION_ID = "sandbox", "sandbox-app"
settings.SQUARE_ACCESS_TOKEN, settings.SQUARE_LOCATION_ID, settings.SQUARE_CURRENCY = "server-token", "LOC", "USD"
settings.SQUARE_WEBHOOK_SIGNATURE_KEY = "webhook-signing-key"
settings.SQUARE_WEBHOOK_NOTIFICATION_URL = "https://example.test/api/v1/webhooks/square"
settings.CARD_PROCESSING_FEE_PERCENT = "3.5"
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


people = {
    "boss": person("boss", UserRole.SUPERADMIN),
    "tech": person("tech", UserRole.TECHNICIAN),
    "facadmin": person("facadmin", UserRole.FACILITY_ADMIN, clinic),
}
IDS = {name: user.id for name, user in people.items()}
modality = Modality(name="Monitor", category=list(ModalityCategory)[0])
seed.add(modality)
seed.flush()
monitor = Equipment(asset_tag="A-1", make="Acme", model="M1", serial_number="SN-1", modality_id=modality.id, facility_id=clinic.id)
seed.add(monitor)
seed.flush()
request_row = ServiceRequest(request_number="SR-QL-1", facility_id=clinic.id, equipment_id=monitor.id,
                             requester_id=IDS["facadmin"], problem_description="Broken", priority=Priority.MEDIUM)
seed.add(request_row)
seed.flush()


def quotation(number: str, amount="300.00", status="authorized") -> int:
    row = ServiceRequestQuotation(service_request_id=request_row.id, created_by_id=IDS["boss"], quotation_number=number,
                                  amount=D(amount), description="Replace the board", status=status,
                                  revision_history=[{"internal": "staff only"}])
    seed.add(row)
    seed.flush()
    seed.add(QuotationLineItem(quotation_id=row.id, item_type="part", description="Main board", quantity=D("1"),
                               unit_price=D(amount), total=D(amount)))
    if status == "authorized":
        seed.add(QuotationAuthorization(quotation_id=row.id, status="authorized", authorized_amount=D(amount)))
    return row.id


CARD = quotation("QT-CARD")
PROOF = quotation("QT-PROOF", amount="120.00")
UNCERTAIN = quotation("QT-UNSURE", amount="100.00")
DRAFT = quotation("QT-DRAFT", status="draft")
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
    if current["who"] is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=401, detail="Not signed in")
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

emails: list[tuple] = []
portal.send_html_email = lambda recipients, subject, html_body, text_body: emails.append((list(recipients), subject))
portal.enforce_rate_limit = lambda **kwargs: None
portal.store_encrypted_payment_proof = lambda data: ("proof.bin", "local")
portal.delete_payment_proof_file = lambda name, backend="local": None
square = {"fail": False, "n": 0}


def fake_square(source_id, idempotency_key, amount, invoice_number, customer_email):
    if square["fail"]:
        raise SquareRequestError("timed out", indeterminate=True)
    square["n"] += 1
    return {"id": f"sq-{square['n']}", "status": "COMPLETED", "amount_money": {"amount": int(amount * 100), "currency": "USD"},
            "card_details": {"card": {"card_brand": "VISA", "last_4": "1111"}}}


service_requests.create_square_payment = fake_square


def as_user(who):
    current["who"] = who
    return client


def get(model, key):
    db = Session()
    try:
        item = db.get(model, key)
        db.expunge(item)
        return item
    finally:
        db.close()


def rows(model, **where):
    db = Session()
    try:
        query = db.query(model)
        for key, value in where.items():
            query = query.filter(getattr(model, key) == value)
        return query.order_by(model.id).all()
    finally:
        db.close()


def link(quotation_id):
    response = as_user("boss").post(f"{API}/service-quotations/{quotation_id}/share", json={"channel": "link"})
    assert response.status_code == 200, response.text
    return response.json()["share_url"].rsplit("/", 1)[-1]


def public(token):
    return as_user(None).get(f"{API}/public/service-quotations/{token}")


def pay(token, key, charge, amount=None, name="Ann Lee"):
    body = {"source_id": "cnon:card-ok", "idempotency_key": key, "payer_name": name}
    if charge is not None:
        body["charge_amount"] = charge
    if amount is not None:
        body["amount"] = amount
    return as_user(None).post(f"{API}/public/service-quotations/{token}/square-payment", json=body)


def report(token, amount="120.00", reference="ACH-778"):
    return as_user(None).post(f"{API}/public/service-quotations/{token}/payment-proof", data={
        "payment_method": "ach", "amount": amount, "payer_name": "Ann Lee", "reference_number": reference,
    })


print("A. Sending")
share = lambda who, qid, **body: as_user(who).post(f"{API}/service-quotations/{qid}/share", json=body)  # noqa: E731
ok("a technician cannot send it", share("tech", CARD, channel="link").status_code == 403)
ok("not before it is authorized", share("boss", DRAFT, channel="link").status_code == 409)
options = as_user("boss").get(f"{API}/service-quotations/{CARD}/share-options").json()
ok("the facility's users are offered, the requester first", [r["user_id"] for r in options["recipients"]] == [IDS["facadmin"]] and options["approved"], options)
ok("a draft is not sendable", as_user("boss").get(f"{API}/service-quotations/{DRAFT}/share-options").json()["blocked"])
ok("email must go to one of the facility's users", share("boss", CARD, channel="email", email="x@y.test").status_code == 400)
sent = share("boss", CARD, channel="email", recipient_user_id=IDS["facadmin"])
ok("emailed to the confirmed user", sent.status_code == 200 and emails[-1] == (["facadmin@x.test"], "Quotation QT-CARD"), sent.text)
ok("the link is its own page", sent.json()["share_url"].startswith("https://app.test/service-quotation/"))
ok("the request's history records it", get(ServiceRequest, request_row.id).history[-1]["action"] == "service_quotation_shared")
token = link(CARD)
ok("the same link while valid", sent.json()["share_url"].endswith(token))
stored = get(ServiceRequestQuotation, CARD)
ok("only the hash is stored", stored.public_link_hash == hashlib.sha256(token.encode()).hexdigest() and token not in str(stored.public_link_nonce))

print("\nB. Viewing")
view = public(token)
body = view.json()
ok("opens without signing in", view.status_code == 200 and body["state"] == "payable" and body["balance_due"] == "300.00", view.text)
ok("shows the quotation and its lines", body["invoice_number"] == "QT-CARD" and body["document"]["line_items"][0]["description"] == "Main board")
ok("each line says whether it is taxed", body["document"]["line_items"][0]["no_tax"] is False)
ok("nothing internal", "revision_history" not in json.dumps(body) and "staff only" not in json.dumps(body))
ok("a wrong token is not found", public("x" * 43).status_code == 404)

print("\nC. Card through the link")
ok("refused without the amount shown", pay(token, "link-card-0001-aaaa", None).status_code == 409)
part = pay(token, "link-card-0002-bbbb", "103.50", amount="100.00")
ok("part of it: $100 + 3.5% fee charged", part.status_code == 200 and part.json()["balance_due"] == "200.00", part.text)
payment = rows(QuotationPayment, quotation_id=CARD)[-1]
ok("recorded as the quotation's own payment, by the link", payment.amount == D("100.00") and payment.payment_channel == "payment_link"
   and payment.created_by_id is None and payment.card_fee_amount == D("3.50"), vars(payment))
ok("quotation partly paid", get(ServiceRequestQuotation, CARD).status == "partially_paid")
names = {entry.actor_name for entry in rows(QuotationLedgerEntry, quotation_id=CARD) if entry.event_type == "card_charged"}
ok("its ledger names the payer", names == {"Ann Lee"}, names)
ok("the same payment sent again is not charged twice", pay(token, "link-card-0002-bbbb", "103.50", amount="100.00").status_code == 200 and square["n"] == 1)
rest = pay(token, "link-card-0003-cccc", "207.00")
ok("the rest: paid", rest.status_code == 200 and rest.json()["state"] == "paid" and get(ServiceRequestQuotation, CARD).status == "paid", rest.text)
ok("a paid quotation cannot be sent again", share("boss", CARD, channel="link").status_code == 409)

print("\nD. ACH, MBMTS ACH or cheque through the link")
ptoken = link(PROOF)
reported = report(ptoken)
proof = rows(PaymentProof, service_quotation_id=PROOF)
ok("waits for review", reported.status_code == 200 and len(proof) == 1 and proof[0].status == "pending_verification"
   and proof[0].submitted_by_id is None and proof[0].submitted_via == "payment_link", reported.text)
ok("the page says so; no other payment meanwhile", reported.json()["pending_reports"] == 1 and not reported.json()["can_report_payment"])
ok("a second report is refused", report(ptoken, reference="ACH-779").status_code == 409)
ok("a card payment is refused", pay(ptoken, "link-card-0004-dddd", "124.20").status_code == 409)
ok("nothing paid yet", get(ServiceRequestQuotation, PROOF).status == "authorized")
approved = as_user("boss").post(f"{API}/service-requests/payment-proofs/{proof[0].id}/approve", json={})
ok("Billing approves it: paid", approved.status_code == 200 and get(ServiceRequestQuotation, PROOF).status == "paid", approved.text)

print("\nE. Square's webhook settles an uncertain link payment")
utoken = link(UNCERTAIN)
square["fail"] = True
lost = pay(utoken, "link-card-0005-eeee", "103.50")
square["fail"] = False
operation = rows(PaymentOperation, quotation_id=UNCERTAIN)[-1]
ok("the charge is uncertain, kept for the webhook", lost.status_code >= 400 and operation.status == "unknown" and operation.created_by_id is None, (lost.text, operation.status))


def signed(body: bytes) -> str:
    message = (settings.SQUARE_WEBHOOK_NOTIFICATION_URL.encode() + body)
    return base64.b64encode(hmac.new(settings.SQUARE_WEBHOOK_SIGNATURE_KEY.encode(), message, hashlib.sha256).digest()).decode()


event_body = json.dumps({"event_id": "ev-ql-1", "type": "payment.updated", "data": {"object": {"payment": {
    "id": "SQ-QL-LOST", "status": "COMPLETED", "reference_id": "QT-UNSURE", "amount_money": {"amount": 10350, "currency": "USD"},
    "card_details": {"card": {"card_brand": "VISA", "last_4": "4242"}}}}}}).encode()
hook = client.post(f"{API}/webhooks/square", content=event_body,
                   headers={"content-type": "application/json", "x-square-hmacsha256-signature": signed(event_body)})
settled = rows(QuotationPayment, quotation_id=UNCERTAIN)
ok("the webhook records it, by the link's payer", hook.status_code == 200 and get(ServiceRequestQuotation, UNCERTAIN).status == "paid"
   and len(settled) == 1 and settled[0].payment_channel == "payment_link" and settled[0].amount == D("100.00"), hook.text)

print("\nF. Authorization withdrawn; included in an invoice")
db = Session()
withdrawn = quotation_id = None
row = ServiceRequestQuotation(service_request_id=request_row.id, created_by_id=IDS["boss"], quotation_number="QT-BACK",
                              amount=D("50.00"), description="Recheck", status="authorized")
db.add(row)
db.flush()
auth = QuotationAuthorization(quotation_id=row.id, status="authorized", authorized_amount=D("50.00"))
db.add(auth)
db.commit()
withdrawn = row.id
db.close()
wtoken = link(withdrawn)
db = Session()
db.query(QuotationAuthorization).filter(QuotationAuthorization.quotation_id == withdrawn).update({"status": "revoked"})
db.query(ServiceRequestQuotation).filter(ServiceRequestQuotation.id == withdrawn).update({"status": "draft"})
db.commit()
db.close()
state = public(wtoken).json()
ok("no longer authorized: shown as being updated, nothing payable", state["state"] == "under_review" and not state["can_pay"] and state["document"] is None, state)
ok("  a card payment is refused", pay(wtoken, "link-card-0006-ffff", "51.75").status_code == 409)
db = Session()
db.query(ServiceRequestQuotation).filter(ServiceRequestQuotation.id == withdrawn).update({"status": "included_in_invoice"})
db.commit()
db.close()
ok("included in an invoice: the link is closed", public(wtoken).status_code == 410)

print()
if failures:
    print(f"{len(failures)} FAILED:", *failures, sep="\n  ")
    sys.exit(1)
print("All passed")
