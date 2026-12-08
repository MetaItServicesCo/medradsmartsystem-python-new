"""Sales and rental invoice links, attacked the way an outsider or a user would.

Nothing here is overridden or mocked except Square and email: a real uvicorn
server, real sign-in and JWTs, real Postgres locks and a real Redis rate
limiter, reached over real HTTP.

    1. Sending: who may, to whom, and which invoices.
    2. The link: guessing, the wrong kind, expiry, and what it reveals.
    3. Paying by card: exactly once, the exact amount, through Billing's own path.
    4. Reporting a cheque or ACH payment, and Billing checking it.
    5. One payment at a time, on every way a sales or rental invoice is paid.
    6. Secrets.

    TEST_POSTGRES_URL=postgresql://... TEST_REDIS_URL=redis://... \
        python backend/tests/test_customer_invoice_links.py
"""
from __future__ import annotations

import hashlib
import logging
import os
import pathlib
import socket
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal as D

POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL")
REDIS_URL = os.environ.get("TEST_REDIS_URL")
if not POSTGRES_URL or not REDIS_URL:
    print("SKIPPED: this needs TEST_POSTGRES_URL and TEST_REDIS_URL (a throwaway Postgres and Redis)")
    sys.exit(0)

os.environ["DATABASE_URL"] = POSTGRES_URL
os.environ["REDIS_URL"] = REDIS_URL
os.environ["SECRET_KEY"] = "security-test-secret-key-that-is-long-enough-000000"
os.environ["PUBLIC_APP_URL"] = "https://app.test"
os.environ["SQUARE_APPLICATION_ID"] = "sandbox-app-id"
os.environ["SQUARE_ACCESS_TOKEN"] = "token"
os.environ["SQUARE_LOCATION_ID"] = "loc"
os.environ["SQUARE_ENVIRONMENT"] = "sandbox"
os.environ["PAYMENT_DATA_ENCRYPTION_KEYS"] = "H3b0Q2iV8oYk3v7mC1tqk3m1sU0fQ2n7rZ5xW9yA4dE="
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="customer-invoice-links-")
os.environ["API_RATE_LIMIT"] = "100000"
os.environ["AUTH_LOGIN_IP_LIMIT"] = "100000"
os.environ["READ_CACHE_ENABLED"] = "false"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

if os.name == "nt":
    sys.modules["magic"] = None

import httpx  # noqa: E402
import redis as redis_lib  # noqa: E402
import uvicorn  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

import app.models  # noqa: E402,F401
from app.api.v1.endpoints import billing, customer_invoice_portal as portal, rental_portal, sales_portal  # noqa: E402
from app.core.security import get_password_hash  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.main import app  # noqa: E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.facility import Facility  # noqa: E402
from app.models.invoice import Invoice, InvoiceStatus, InvoiceType, PaymentProof  # noqa: E402
from app.models.notification import Notification  # noqa: E402
from app.models.rental import Rental, RentalAgreementAcceptance  # noqa: E402
from app.models.sales import SalesQuotation, SalesQuotationAcceptance, SalesQuotationRecipient  # noqa: E402
from app.models.user import User, UserRole, UserType  # noqa: E402
from app.utils.card_fee import card_charge  # noqa: E402
from app.utils.square_payments import SquareRequestError  # noqa: E402

failures: list[str] = []
checks = {"count": 0}


def ok(label: str, condition: bool, detail="") -> None:
    checks["count"] += 1
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, "  " + str(detail)[:170] if detail != "" else ""))
    if not condition:
        failures.append(label)


def section(title: str) -> None:
    print()
    print(title)


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:
            pass


capture = Capture()
logging.getLogger().addHandler(capture)
logging.getLogger().setLevel(logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

# ── database ─────────────────────────────────────────────────────────────────
engine = create_engine(POSTGRES_URL)
with engine.begin() as connection:
    connection.execute(text("DROP SCHEMA public CASCADE"))
    connection.execute(text("CREATE SCHEMA public"))
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine)
redis_lib.Redis.from_url(REDIS_URL).flushdb()

PASSWORD = "Correct-Horse-9-Battery"
HASH = get_password_hash(PASSWORD)
seed = Session()
clinic = Facility(name="Clinic A", phone="555-0101", email="a@clinic.test", address="1 A St", city="Plano", state="TX",
                  zip_code="75024", country="US", contact_person="Ann Lee")
other = Facility(name="Clinic B", phone="555-0202", email="b@clinic.test", address="2 B St", city="Waco", state="TX",
                 zip_code="76701", country="US")
seed.add_all([clinic, other])
seed.flush()


def person(username, role, user_type=UserType.EMPLOYEE, facility=None):
    user = User(username=username, email=username + "@medrad.test", full_name=username.title(), hashed_password=HASH,
                user_type=user_type, role=role, is_active=True, facility_id=facility.id if facility else None)
    seed.add(user)
    seed.flush()
    return user


PEOPLE = {
    "boss": person("boss", UserRole.SUPERADMIN),
    "admin": person("admin", UserRole.ADMIN),
    "tech": person("tech", UserRole.TECHNICIAN),
    "employee": person("employee", UserRole.EMPLOYEE),
    "fac_a": person("fac_a", UserRole.FACILITY_ADMIN, facility=clinic),
    "client_a": person("client_a", UserRole.CLIENT, UserType.CLIENT, facility=clinic),
    "fac_b": person("fac_b", UserRole.FACILITY_ADMIN, facility=other),
}
FAC_A, FAC_B = clinic.id, other.id
BOSS = PEOPLE["boss"].id
FAC_A_USER = PEOPLE["fac_a"].id
FAC_B_USER = PEOPLE["fac_b"].id
seed.commit()
seed.close()

counter = {"n": 0}


def _number(prefix):
    counter["n"] += 1
    return f"{prefix}-{counter['n']:05d}"


def _invoice(db, kind, total, number=None, **fields):
    row = Invoice(
        invoice_number=number or _number("INV-SALES" if kind == InvoiceType.SALES else "INV-RENTAL"),
        invoice_type=kind, customer_name="Ann Lee", customer_email="ann@customer.test", facility_id=FAC_A,
        subtotal=D(total), tax_amount=D("0"), total_amount=D(total), amount_paid=D("0"), balance_due=D(total),
        status=InvoiceStatus.PENDING, issue_date=date.today(), due_date=date.today() + timedelta(days=30),
        notes="INTERNAL-BILLING-NOTE", **fields,
    )
    db.add(row)
    db.flush()
    return row


def sales_invoice(total="1000.00", *, direct=False, signed=True, portal_token=None):
    """A sales invoice and its quotation: converted, or a direct invoice signed or not."""
    db = Session()
    quotation = SalesQuotation(
        quotation_number=_number("SQ"), work_order=_number("WO"), created_by_id=BOSS, customer_name="Ann Lee",
        customer_email="quote-contact@customer.test", facility_id=FAC_A,
        document_kind="direct_invoice" if direct else "quotation",
        status="accepted" if signed else "sent", paid_status="unpaid", history=[],
    )
    db.add(quotation)
    db.flush()
    invoice = _invoice(db, InvoiceType.SALES, total, sales_quotation_id=quotation.id)
    quotation.converted_invoice_id = invoice.id
    if signed:
        db.add(SalesQuotationAcceptance(
            quotation_id=quotation.id, accepted_by_name="Ann Lee", signature_name="Ann Lee", quotation_revision=1,
            selection_snapshot=[], pricing_snapshot={},
        ))
    if portal_token:
        db.add(SalesQuotationRecipient(
            quotation_id=quotation.id, name="Ann Lee", email="quote-contact@customer.test", recipient_type="primary",
            access_token_hash=hashlib.sha256(portal_token.encode()).hexdigest(),
            token_expires_at=datetime.utcnow() + timedelta(days=5),
        ))
    db.commit()
    invoice_id, quotation_id = invoice.id, quotation.id
    db.close()
    return invoice_id, quotation_id


def rental_invoice(total="500.00", *, auto_charge=False, number=None, portal_token=None):
    db = Session()
    rental = Rental(
        rental_number=_number("RNT"), customer_name="Ann Lee", customer_email="renter@customer.test",
        customer_phone="555-0101", customer_address="1 A St", billing_frequency="monthly", security_deposit=D("0"),
        facility_id=FAC_A, auto_charge=auto_charge, history=[],
        access_token_hash=hashlib.sha256(portal_token.encode()).hexdigest() if portal_token else None,
        token_expires_at=datetime.utcnow() + timedelta(days=5) if portal_token else None,
    )
    db.add(rental)
    db.flush()
    if portal_token:
        db.add(RentalAgreementAcceptance(
            rental_id=rental.id, accepted_by_name="Ann Lee", signature_name="Ann Lee", agreement_snapshot={},
            pricing_snapshot={}, agreement_revision=rental.revision or 1,
        ))
    invoice = _invoice(db, InvoiceType.RENTAL, total, number=number, rental_id=rental.id)
    db.commit()
    invoice_id, rental_id = invoice.id, rental.id
    db.close()
    return invoice_id, rental_id


def set_row(model, row_id, **fields):
    db = Session()
    row = db.get(model, row_id)
    for field, value in fields.items():
        setattr(row, field, value)
    db.commit()
    db.close()


def row_of(model, row_id):
    db = Session()
    row = db.get(model, row_id)
    db.expunge(row)
    db.close()
    return row


# ── Square and email stand-ins: the only things not real ─────────────────────
square_lock = threading.Lock()
charges: list[dict] = []
square = {"delay": 0.0, "fail": None, "ids": 0}
emails: list[dict] = []


def fake_square(source_id, idempotency_key, amount, invoice_number, customer_email, **_):
    with square_lock:
        charges.append({"amount": amount, "key": idempotency_key, "invoice": invoice_number})
        square["ids"] += 1
        number = square["ids"]
    if square["delay"]:
        time.sleep(square["delay"])
    if square["fail"]:
        raise SquareRequestError(square["fail"], status_code=402)
    return {"id": f"sq-pay-{number}", "status": "COMPLETED",
            "amount_money": {"amount": int(amount * 100), "currency": "USD"},
            "card_details": {"card": {"card_brand": "VISA", "last_4": "1111"}}}


for module in (billing, rental_portal, sales_portal):
    module.create_square_payment = fake_square
    module.deliver_payment_receipt = lambda db, delivery_id: None
portal.send_html_email = lambda recipients, subject, html_body, text_body: emails.append(
    {"to": list(recipients), "subject": subject, "html": html_body, "text": text_body}
)

# ── a real server ────────────────────────────────────────────────────────────
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
PORT = sock.getsockname()[1]
sock.close()
server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", access_log=False))
threading.Thread(target=server.run, daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"
for _ in range(100):
    try:
        httpx.get(f"{BASE}/health", timeout=1)
        break
    except httpx.HTTPError:
        time.sleep(0.1)
API = f"{BASE}/api/v1"
http = httpx.Client(timeout=30)


def login(username):
    r = http.post(f"{API}/auth/login", data={"username": username, "password": PASSWORD})
    assert r.status_code == 200, (username, r.status_code, r.text[:200])
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


AUTH = {name: login(name) for name in PEOPLE}


def get(path, who=None, **kwargs):
    return http.get(f"{API}{path}", headers=AUTH[who] if who else None, **kwargs)


def post(path, who=None, **kwargs):
    return http.post(f"{API}{path}", headers=AUTH[who] if who else None, **kwargs)


def emailed(count):
    """The emails sent so far, once there are `count`: they go out after the response."""
    for _ in range(50):
        if len(emails) >= count:
            break
        time.sleep(0.05)
    return list(emails)


def share(kind, invoice_id, who="boss", **body):
    return post(f"/{kind}-invoices/{invoice_id}/share", who, json={"channel": "link", **body})


def link_for(kind, invoice_id):
    r = share(kind, invoice_id)
    assert r.status_code == 200, r.text[:300]
    return r.json()["share_url"].rsplit("/", 1)[-1]


def key_of(label):
    return (label + "-" + "k" * 24)[:30]


def pay(kind, token, key, charge_amount="auto", **extra):
    body = {"source_id": "cnon:card-ok", "idempotency_key": key, "payer_name": "Ann Lee", **extra}
    if charge_amount == "auto":
        body["charge_amount"] = get(f"/public/{kind}-invoices/{token}").json().get("charge_amount")
    elif charge_amount is not None:
        body["charge_amount"] = charge_amount
    return post(f"/public/{kind}-invoices/{token}/square-payment", json=body)


def report(kind, token, amount, method="cheque", reference="CHQ-1001"):
    return post(f"/public/{kind}-invoices/{token}/payment-proof",
                data={"payment_method": method, "amount": amount, "payer_name": "Ann Lee", "reference_number": reference})


def approve_proof(invoice_id):
    db = Session()
    proof = db.query(PaymentProof).filter(PaymentProof.invoice_id == invoice_id, PaymentProof.status == "pending_verification").one()
    proof.extraction_status = "completed"  # reviewable, as after the background read
    proof_id = proof.id
    db.commit()
    db.close()
    return post(f"/billing/payment-proofs/{proof_id}/approve", "boss", json={})


def reject_proof(invoice_id):
    db = Session()
    proof = db.query(PaymentProof).filter(PaymentProof.invoice_id == invoice_id, PaymentProof.status == "pending_verification").one()
    proof.extraction_status = "completed"
    proof_id = proof.id
    db.commit()
    db.close()
    return post(f"/billing/payment-proofs/{proof_id}/reject", "boss", json={"notes": "Not received"})


print("Target:", BASE, "(real server, Postgres, Redis)")

# ── 1 ────────────────────────────────────────────────────────────────────────
section("1. Sending")
sale, sale_q = sales_invoice()
rent, rent_r = rental_invoice()
for who in ("tech", "employee", "fac_a", "client_a", "fac_b"):
    r = share("sales", sale, who)
    ok(f"{who} cannot send a sales invoice", r.status_code == 403, r.status_code)
    r = get(f"/rental-invoices/{rent}/share-options", who)
    ok(f"{who} cannot see who a rental invoice would go to", r.status_code == 403, r.status_code)
r = post(f"/sales-invoices/{sale}/share", json={"channel": "link"})
ok("signed out: refused", r.status_code == 401, r.status_code)

r = get(f"/sales-invoices/{sale}/share-options", "boss")
body = r.json()
ok("sales: it goes to the customer on the quotation to start with", r.status_code == 200
   and body["suggested_email"] == "quote-contact@customer.test" and body["blocked"] is None, body)
ok("  or one of the facility's users", {p["user_id"] for p in body["recipients"]} >= {FAC_A_USER}
   and FAC_B_USER not in {p["user_id"] for p in body["recipients"]}, body["recipients"])
r = get(f"/rental-invoices/{rent}/share-options", "boss")
ok("rental: to the customer on the agreement to start with", r.json()["suggested_email"] == "renter@customer.test", r.json())

r = share("sales", sale)
url = r.json().get("share_url", "")
ok("copy link: a sales invoice link", r.status_code == 200 and url.startswith("https://app.test/invoice/sales/"), r.text[:150])
ok("  and nobody was emailed", emails == [])
again = share("sales", sale).json()["share_url"]
ok("sending again keeps the link the customer already has", again == url)
r = share("rental", rent)
ok("copy link: a rental invoice link", r.status_code == 200 and r.json()["share_url"].startswith("https://app.test/invoice/rental/"))

r = share("sales", sale, channel="email", email="ann@customer.test")
sent = emailed(1)
ok("email to the customer's address", r.status_code == 200 and len(sent) == 1 and sent[-1]["to"] == ["ann@customer.test"]
   and url in sent[-1]["html"] and "Sales invoice" in sent[-1]["html"], r.text[:150])
r = share("rental", rent, channel="email", recipient_user_id=FAC_A_USER)
sent = emailed(2)
ok("email to one of the facility's users", r.status_code == 200 and len(sent) == 2 and sent[-1]["to"] == ["fac_a@medrad.test"], r.text[:150])
db = Session()
told = db.query(Notification).filter(Notification.user_id == FAC_A_USER).order_by(Notification.id.desc()).first()
db.close()
ok("  who is told in the app too, without the secret link", told is not None and "/invoice/" not in (told.link_url or ""), told and told.link_url)
r = share("rental", rent, channel="email", recipient_user_id=FAC_B_USER)
ok("not to another facility's user", r.status_code == 400, r.status_code)
for bad in ("not-an-email", "a@b.test, c@d.test", "a@b.test\r\nBcc: x@y.test", "<a@b.test>"):
    r = share("sales", sale, channel="email", email=bad)
    ok(f"not to a bad address: {bad!r}", r.status_code == 400, r.status_code)

r = share("rental", sale)
ok("a sales invoice is not a rental invoice", r.status_code == 404, r.status_code)
cancelled, _ = sales_invoice()
set_row(Invoice, cancelled, status=InvoiceStatus.CANCELLED)
ok("a cancelled invoice is not sent", share("sales", cancelled).status_code == 409)
paid_off, _ = sales_invoice()
set_row(Invoice, paid_off, amount_paid=D("1000.00"), balance_due=D("0"), status=InvoiceStatus.PAID)
ok("nor one with nothing to pay", share("sales", paid_off).status_code == 409)

auto, _ = rental_invoice(auto_charge=True)
r = share("rental", auto)
ok("a rental on automatic card charge: paid by its saved card, not a link", r.status_code == 409 and "saved card" in r.text, r.text[:120])
ok("  and Billing is told why", "saved card" in (get(f"/rental-invoices/{auto}/share-options", "boss").json()["blocked"] or ""))
lease, _ = rental_invoice(number=_number("INV-LEASE"))
r = share("rental", lease)
ok("a lease-to-own invoice: paid through its lease", r.status_code == 409 and "lease" in r.text, r.text[:120])
unsigned, unsigned_q = sales_invoice(direct=True, signed=False)
r = share("sales", unsigned)
ok("a direct sales invoice created by staff, not signed: sent like any other", r.status_code == 200, r.text[:120])
charges.clear()
r = pay("sales", r.json()["share_url"].rsplit("/", 1)[-1], key_of("unsigned"))
ok("  and paid through its link, once", r.status_code == 200 and len(charges) == 1
   and row_of(Invoice, unsigned).status == InvoiceStatus.PAID and row_of(SalesQuotation, unsigned_q).paid_status == "paid", r.text[:150])
signed_direct, _ = sales_invoice(direct=True, signed=True)
ok("a signed one too", share("sales", signed_direct).status_code == 200)

# ── 2 ────────────────────────────────────────────────────────────────────────
section("2. The link")
token = link_for("sales", sale)
r = get(f"/public/sales-invoices/{token}")
body = r.json()
ok("opens without signing in, payable", r.status_code == 200 and body["state"] == "payable" and body["balance_due"] == "1000.00", r.text[:150])
ok("the card charges the balance plus the card fee, as set", body["charge_amount"] == f"{card_charge(D('1000.00')).total:.2f}", body.get("charge_amount"))
ok("ACH, MBMTS ACH and cheque are offered too", [m["value"] for m in body["other_methods"]] == ["ach", "mbmts_ach", "cheque"]
   and body["can_report_payment"] is True and body["can_pay"] is True)
ok("the page returns only what the customer needs", set(body) == {
    "state", "invoice_number", "balance_due", "payer_name", "payer_email", "document", "pending_reports", "can_pay",
    "square_payment", "card_fee_amount", "base_amount", "card_fee", "card_fee_percent", "card_fee_label", "charge_amount",
    "other_methods", "can_report_payment"}, sorted(body))
ok("the invoice is the one a bulk invoice's link already shows: nothing internal",
   "INTERNAL-BILLING-NOTE" not in r.text and "notes" not in body["document"] and "access_token" not in r.text, sorted(body["document"]))
ok("the square settings are the public ones only", "token" not in str(body["square_payment"]).lower(), body["square_payment"])
ok("a sales link is not a rental link", get(f"/public/rental-invoices/{token}").status_code == 404)
ok("a made-up link finds nothing", get("/public/sales-invoices/" + "A" * 43).status_code == 404)
ok("an altered link finds nothing", get(f"/public/sales-invoices/{token[:-2]}xx").status_code == 404)
expired, _ = sales_invoice()
expired_token = link_for("sales", expired)
set_row(Invoice, expired, public_link_expires_at=datetime.utcnow() - timedelta(minutes=1))
ok("an expired link says so", get(f"/public/sales-invoices/{expired_token}").status_code == 410)
gone, _ = sales_invoice()
gone_token = link_for("sales", gone)
set_row(Invoice, gone, status=InvoiceStatus.CANCELLED)
ok("so does a cancelled invoice's", get(f"/public/sales-invoices/{gone_token}").status_code == 410)

turned, turned_rental = rental_invoice()
turned_token = link_for("rental", turned)
set_row(Rental, turned_rental, auto_charge=True)
r = get(f"/public/rental-invoices/{turned_token}")
ok("a rental put on automatic charge after its link was sent: the link says so", r.status_code == 409 and "saved card" in r.text, r.text[:120])
charges.clear()
ok("  and takes no card", pay("rental", turned_token, key_of("turned"), charge_amount="525.00").status_code == 409 and charges == [])
ok("  nor a cheque", report("rental", turned_token, "100.00").status_code == 409)

# ── 3 ────────────────────────────────────────────────────────────────────────
section("3. Paying by card")
charges.clear()
before = get(f"/public/sales-invoices/{token}").json()
r = pay("sales", token, key_of("sale1"))
row = row_of(Invoice, sale)
expected = card_charge(D("1000.00"))
ok("a sales invoice is paid by card, once", r.status_code == 200 and r.json()["state"] == "paid" and len(charges) == 1
   and charges[0]["amount"] == expected.total, r.text[:150])
ok("  the balance plus the card fee, recorded as paid", row.status == InvoiceStatus.PAID and row.amount_paid == expected.total
   and row.card_fee_amount == expected.fee and row.balance_due == 0, (row.amount_paid, row.card_fee_amount, row.balance_due))
quotation = row_of(SalesQuotation, sale_q)
ok("  through Billing's own payment: the quotation shows it paid", quotation.paid_status == "paid"
   and any(entry.get("action") == "invoice_payment_recorded" for entry in quotation.history or []), quotation.paid_status)
db = Session()
told = db.query(Notification).filter(Notification.user_id == BOSS, Notification.title == "Card payment completed").count()
db.close()
ok("  and staff are told", told >= 1, told)
charges.clear()
r = pay("sales", token, key_of("sale1"), charge_amount=before["charge_amount"])
ok("the same payment sent again: paid, never charged twice", r.status_code == 200 and r.json()["state"] == "paid" and charges == [], r.status_code)
r = pay("sales", token, key_of("sale1-other"), charge_amount=before["charge_amount"])
ok("another attempt on a paid invoice: nothing charged", r.status_code == 200 and charges == [], r.status_code)

rent_token = link_for("rental", rent)
charges.clear()
r = pay("rental", rent_token, key_of("rent1"))
row = row_of(Invoice, rent)
ok("a rental invoice is paid by card, once", r.status_code == 200 and len(charges) == 1 and row.status == InvoiceStatus.PAID
   and row.amount_paid == card_charge(D("500.00")).total, r.text[:150])
rental_row = row_of(Rental, rent_r)
ok("  through Billing's own payment: the rental's history has it", any(entry.get("action") == "invoice_paid" for entry in rental_row.history or []))

changed, _ = sales_invoice()
changed_token = link_for("sales", changed)
charges.clear()
r = pay("sales", changed_token, key_of("chg"), charge_amount="1.00")
ok("a stale or made-up amount is refused, nothing charged", r.status_code == 409 and "has changed" in r.text and charges == [], r.text[:120])
r = pay("sales", changed_token, key_of("chg2"), charge_amount=None)
ok("no amount: refused, nothing charged", r.status_code == 409 and charges == [], r.status_code)
r = pay("sales", changed_token, key_of("chg3"), total_amount="1.00", balance_due="1.00")
ok("extra fields change nothing", r.status_code == 200 and len(charges) == 1 and charges[0]["amount"] == card_charge(D("1000.00")).total, r.text[:120])

part, _ = sales_invoice()
part_token = link_for("sales", part)
charges.clear()
for amount, code in (("1000.01", 409), ("0.99", 400), ("10.005", 400)):
    r = pay("sales", part_token, key_of(f"bad{amount}"), charge_amount=str(card_charge(D(amount)).total), amount=amount)
    ok(f"  a card payment of ${amount} is refused, nothing charged", r.status_code == code and charges == [], (r.status_code, r.text[:120]))
r = pay("sales", part_token, key_of("part-stale"), amount="400.00")
ok("  part of it with the full balance's total is refused, nothing charged", r.status_code == 409 and charges == [], r.text[:120])
r = pay("sales", part_token, key_of("part"), charge_amount=str(card_charge(D("400.00")).total), amount="400.00")
row = row_of(Invoice, part)
ok("the customer pays $400 of $1000 by card: $400 + fee charged, partially paid, $600 left",
   r.status_code == 200 and [c["amount"] for c in charges] == [card_charge(D("400.00")).total]
   and row.status == InvoiceStatus.PARTIALLY_PAID and row.balance_due == D("600.00") and r.json()["balance_due"] == "600.00", r.text[:160])
r = pay("sales", part_token, key_of("part-rest"))
ok("  then the rest: paid", r.status_code == 200 and row_of(Invoice, part).status == InvoiceStatus.PAID
   and charges[-1]["amount"] == card_charge(D("600.00")).total, r.text[:160])

declined, _ = sales_invoice()
declined_token = link_for("sales", declined)
square["fail"] = "Card declined"
charges.clear()
r = pay("sales", declined_token, key_of("dec"))
square["fail"] = None
ok("a declined card: nothing recorded", r.status_code == 402 and row_of(Invoice, declined).amount_paid == 0, r.status_code)
r = pay("sales", declined_token, key_of("dec2"))
ok("  another card then pays it", r.status_code == 200 and row_of(Invoice, declined).status == InvoiceStatus.PAID, r.status_code)

for label, same_key in (("different keys", False), ("the same key", True)):
    racing, _ = sales_invoice()
    racing_token = link_for("sales", racing)
    amount = get(f"/public/sales-invoices/{racing_token}").json()["charge_amount"]
    charges.clear()
    square["delay"] = 0.4
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda n: pay("sales", racing_token, key_of(f"race{label[0]}" + ("" if same_key else str(n))),
                                            charge_amount=amount).status_code, range(8)))
    square["delay"] = 0.0
    row = row_of(Invoice, racing)
    ok(f"8 simultaneous payments, {label}: one card charged", len(charges) == 1 and row.amount_paid == card_charge(D("1000.00")).total
       and 500 not in codes, (len(charges), codes))

# ── 4 ────────────────────────────────────────────────────────────────────────
section("4. Reporting a cheque or ACH payment")
cheque, cheque_q = sales_invoice()
cheque_token = link_for("sales", cheque)
r = report("sales", cheque_token, "400.00")
body = r.json()
ok("a cheque reported through the link waits for Billing; nothing is paid yet", r.status_code == 200
   and body["pending_reports"] == 1 and body["can_pay"] is False and body["can_report_payment"] is False
   and row_of(Invoice, cheque).amount_paid == 0, r.text[:150])
ok("more than the balance is refused", report("rental", link_for("rental", rental_invoice()[0]), "999.00").status_code == 400)
r = approve_proof(cheque)
row = row_of(Invoice, cheque)
ok("Billing approves it: recorded, the rest still owed", r.status_code == 200 and row.amount_paid == D("400.00")
   and row.status == InvoiceStatus.PARTIALLY_PAID and row.balance_due == D("600.00"), r.text[:150])
charges.clear()
r = pay("sales", cheque_token, key_of("rest"))
ok("  and the card pays the rest", r.status_code == 200 and charges and charges[0]["amount"] == card_charge(D("600.00")).total
   and row_of(Invoice, cheque).status == InvoiceStatus.PAID, r.text[:150])

# ── 5 ────────────────────────────────────────────────────────────────────────
section("5. One payment at a time, every way")
QUOTE_TOKEN = "quote-portal-token-" + "q" * 24
RENT_TOKEN = "rental-portal-token-" + "r" * 24
waiting, waiting_q = sales_invoice(portal_token=QUOTE_TOKEN)
waiting_token = link_for("sales", waiting)
ok("a cheque is reported through the sales invoice's link", report("sales", waiting_token, "100.00").status_code == 200)
charges.clear()
answers = {
    "the link's card": pay("sales", waiting_token, key_of("w1"), charge_amount=card_charge(D("1000.00")).total.__str__()).status_code,
    "a second report": report("sales", waiting_token, "50.00", reference="CHQ-2").status_code,
    "the quotation page's card": post(f"/public/quotations/{QUOTE_TOKEN}/square-payment", json={
        "source_id": "cnon:card-ok", "idempotency_key": key_of("w2"), "payer_name": "Ann Lee"}).status_code,
    "Billing's card": post(f"/billing/invoices/{waiting}/square-payment", "boss", json={
        "source_id": "cnon:card-ok", "idempotency_key": key_of("w3"), "charge_amount": str(card_charge(D("1000.00")).total)}).status_code,
    "Billing's Record Payment": post(f"/billing/invoices/{waiting}/payments", "boss", json={
        "amount": "100.00", "payment_method": "cash", "idempotency_key": key_of("w4")}).status_code,
    "Billing's Mark Paid": post(f"/billing/invoices/{waiting}/mark-paid", "boss", json={"payment_method": "cash"}).status_code,
}
ok("while it waits, every other way to pay the sales invoice is refused", all(code == 409 for code in answers.values())
   and charges == [] and row_of(Invoice, waiting).amount_paid == 0, answers)
ok("  rejected, the quotation page takes the card again", reject_proof(waiting).status_code == 200
   and post(f"/public/quotations/{QUOTE_TOKEN}/square-payment", json={
       "source_id": "cnon:card-ok", "idempotency_key": key_of("w5"), "payer_name": "Ann Lee"}).status_code == 200
   and len(charges) == 1 and row_of(Invoice, waiting).status == InvoiceStatus.PAID)

r_waiting, r_waiting_rental = rental_invoice(portal_token=RENT_TOKEN)
r_waiting_token = link_for("rental", r_waiting)
ok("a cheque is reported through the rental invoice's link", report("rental", r_waiting_token, "100.00").status_code == 200)
charges.clear()
r = post(f"/rentals/public/{RENT_TOKEN}/pay-invoice", json={
    "invoice_id": r_waiting, "source_id": "cnon:card-ok", "idempotency_key": key_of("rw1")})
ok("while it waits, the rental agreement page takes no card", r.status_code == 409 and charges == [], r.text[:150])
r = post(f"/billing/invoices/{r_waiting}/payments", "boss", json={"amount": "100.00", "payment_method": "cash", "idempotency_key": key_of("rw2")})
ok("  nor does Billing's Record Payment", r.status_code == 409, r.status_code)
ok("  rejected, the agreement page pays it", reject_proof(r_waiting).status_code == 200
   and post(f"/rentals/public/{RENT_TOKEN}/pay-invoice", json={
       "invoice_id": r_waiting, "source_id": "cnon:card-ok", "idempotency_key": key_of("rw3")}).status_code == 200
   and len(charges) == 1 and row_of(Invoice, r_waiting).status == InvoiceStatus.PAID)

plain, _ = sales_invoice()
r = post(f"/billing/invoices/{plain}/payments", "boss", json={"amount": "100.00", "payment_method": "cash", "idempotency_key": key_of("plain")})
ok("with nothing waiting, Billing records a cash payment on a sales invoice as before", r.status_code in (200, 201)
   and row_of(Invoice, plain).amount_paid == D("100.00"), r.text[:150])
plain_r, _ = rental_invoice()
r = post(f"/billing/invoices/{plain_r}/payments", "boss", json={"amount": "50.00", "payment_method": "cash", "idempotency_key": key_of("plainr")})
ok("  and on a rental invoice", r.status_code in (200, 201) and row_of(Invoice, plain_r).amount_paid == D("50.00"), r.text[:150])

# ── 6 ────────────────────────────────────────────────────────────────────────
section("6. Secrets")
db = Session()
stored = db.query(Invoice).filter(Invoice.id == sale).one()
logged = " ".join(str(row.changes_json or "") for row in db.query(AuditLog).all())
notes = " ".join(str(n.link_url or "") + str(n.message or "") for n in db.query(Notification).all())
db.close()
ok("the link itself is not stored, only its hash", token not in (stored.public_link_hash or "") and token != stored.public_link_nonce)
ok("nor in the audit log", token not in logged)
ok("nor in any notification", token not in notes)
ok("nor in the server's log", not any(token in line for line in capture.lines))

print()
print(f"{checks['count']} checks")
if failures:
    print(f"{len(failures)} FAILED")
    for label in failures:
        print("  -", label)
    sys.exit(1)
print("All sales and rental invoice link checks passed")
