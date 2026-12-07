"""Refunds through the API, against a stand-in for Square.

Card payments go back to the card; cheque, cash and imported payments are only recorded.
A declined refund is never reported as done, an unconfirmed one is never paid twice, and
one Square fails later is taken back off the invoice.

    DATABASE_URL=sqlite:// venv312/Scripts/python.exe -m pytest tests/test_invoice_refunds.py
    (REFUND_TEST_DB=postgresql://... runs it on a throwaway Postgres, which it wipes.)
"""
from __future__ import annotations

import os
import threading
from datetime import date
from decimal import Decimal as D

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

import app.models  # noqa: F401
from app.api.v1.endpoints import rentals, square_webhooks
from app.core.deps import get_current_user
from app.db.base import Base, get_db
from app.main import app as api
from app.models.invoice import Invoice, InvoiceStatus, InvoiceTransaction, InvoiceType
from app.models.notification import Notification
from app.models.rental import BillingFrequency, Rental
from app.models.sales import SalesQuotation
from app.models.user import User, UserRole, UserType
from app.utils import square_payments
from app.utils.invoice_ledger import add_invoice_transaction


POSTGRES = os.environ.get("REFUND_TEST_DB")


class Square:
    """Payments, refunds and idempotency keys, as Square keeps them."""

    def __init__(self):
        self.paid: dict[str, int] = {}
        self.refunds: dict[str, dict] = {}  # by idempotency key
        self.bodies: dict[str, dict] = {}
        self.count = 0
        self.decline = self.lose_answer = self.pending_hidden = False

    def refunded(self, payment_id):
        return sum(r["amount_money"]["amount"] for r in self.refunds.values() if r["payment_id"] == payment_id)

    def get(self, url, **_):
        payment_id = url.rsplit("/", 1)[1]
        if payment_id not in self.paid:
            return httpx.Response(404, json={"errors": [{"detail": "Could not find payment"}]})
        refunded = 0 if self.pending_hidden else self.refunded(payment_id)
        return httpx.Response(200, json={"payment": {
            "id": payment_id, "amount_money": {"amount": self.paid[payment_id]}, "refunded_money": {"amount": refunded}}})

    def post(self, url, json, **_):
        assert url.endswith("/refunds")
        key, payment_id, amount = json["idempotency_key"], json["payment_id"], json["amount_money"]["amount"]
        assert len(key) <= 45
        assert self.bodies.setdefault(key, json) == json, "key reused for a different request"
        if self.decline:
            return httpx.Response(400, json={"errors": [{"detail": "Refund declined"}]})
        if key not in self.refunds:
            if self.refunded(payment_id) + amount > self.paid[payment_id]:
                return httpx.Response(400, json={"errors": [{"detail": "Too much"}]})
            self.count += 1
            self.refunds[key] = {"id": f"RF{self.count}", "payment_id": payment_id, "status": "PENDING",
                                 "amount_money": {"amount": amount, "currency": "USD"}}
        if self.lose_answer:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(200, json={"refund": self.refunds[key]})


@pytest.fixture()
def ctx(monkeypatch):
    if POSTGRES:
        engine = create_engine(POSTGRES)
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public; CREATE EXTENSION IF NOT EXISTS vector")
    else:
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        # pysqlite would otherwise commit at each savepoint.
        event.listen(engine, "connect", lambda connection, _: setattr(connection, "isolation_level", None))
        event.listen(engine, "begin", lambda connection: connection.exec_driver_sql("BEGIN"))

    def buildable(table):
        try:
            CreateTable(table).compile(dialect=engine.dialect)
            return True
        except Exception:
            return False

    Base.metadata.create_all(engine, tables=[t for t in Base.metadata.sorted_tables if buildable(t)])
    db = sessionmaker(bind=engine, autoflush=False)()
    boss = User(username="boss", email="b@x.example.com", full_name="Boss", hashed_password="x",
                role=UserRole.SUPERADMIN, is_active=True, user_type=UserType.EMPLOYEE)
    db.add(boss)
    db.commit()
    square = Square()
    for name in ("SQUARE_APPLICATION_ID", "SQUARE_ACCESS_TOKEN", "SQUARE_LOCATION_ID"):
        monkeypatch.setattr(square_payments.settings, name, "test")
    monkeypatch.setattr(square_payments.httpx, "get", square.get)
    monkeypatch.setattr(square_payments.httpx, "post", square.post)
    monkeypatch.setattr(square_webhooks, "verify_square_webhook_signature", lambda *_: True)

    def session():
        try:
            yield db
        finally:
            db.rollback()  # what a request leaves uncommitted is lost, as in production

    api.dependency_overrides[get_db] = session
    api.dependency_overrides[get_current_user] = lambda: boss
    yield Ctx(db, square, TestClient(api), boss)
    api.dependency_overrides.clear()
    db.close()
    engine.dispose()


class Ctx:
    def __init__(self, db, square, client, boss):
        self.db, self.square, self.client, self.boss = db, square, client, boss
        self.events = 0

    def invoice(self, *payments, kind=InvoiceType.SALES, **extra):
        """Each payment is (method, amount, Square id or None)."""
        total = sum(amount for _, amount, _ in payments)
        row = Invoice(invoice_number=f"T-{kind.value}", customer_name="C", customer_email="c@x.example.com",
                      customer_phone="1", customer_address="1 St", invoice_type=kind, subtotal=total, total_amount=total,
                      amount_paid=total, balance_due=0, status=InvoiceStatus.PAID, payment_method=payments[-1][0],
                      billing_approval_status="approved", approved_total_amount=total,
                      issue_date=date.today(), due_date=date.today(), **extra)
        self.db.add(row)
        self.db.flush()
        for method, amount, square_id in payments:
            item = add_invoice_transaction(self.db, row, "payment", amount, method,
                                           f"Paid online ({square_id})" if square_id else "Payment recorded", None, "PAY")
            if square_id:
                item.reference_number = square_id
                self.square.paid[square_id] = amount * 100
            self.db.flush()
        self.db.commit()
        return row

    def rental(self):
        row = Rental(rental_number="RNT-1", customer_name="C", customer_email="c@x.example.com", customer_phone="1",
                     customer_address="1 St", billing_frequency=BillingFrequency.MONTHLY, security_deposit=100,
                     start_date=date.today(), end_date=date.today())
        self.db.add(row)
        self.db.commit()
        return row

    def refund(self, invoice, amount, method=None, key="click-1", notes=None):
        area = "rentals" if invoice.invoice_type == InvoiceType.RENTAL else "sales"
        return self.client.post(f"/api/v1/{area}/invoices/{invoice.id}/refunds",
                                json={"amount": amount, "payment_method": method, "idempotency_key": key, "notes": notes})

    def webhook(self, refund, status):
        self.events += 1
        answer = self.client.post("/api/v1/webhooks/square", json={
            "event_id": f"e{self.events}", "type": "refund.updated", "data": {"object": {"refund": {**refund, "status": status}}}})
        assert answer.status_code == 200, answer.text
        return answer.json()["status"]

    def refunded(self, invoice):
        self.db.refresh(invoice)
        return D(str(invoice.refunded_amount)), invoice.refund_status


def test_every_invoice_view_shows_the_refund(ctx):
    """Total and balance stay as billed; paid, refunded and kept are shown apart, with nothing internal."""
    from app.api.v1.endpoints import inspection_invoice_portal, inspections, rental_portal, sales, service_requests
    from app.utils.lease_presenter import _invoice_brief
    from app.utils.service_invoice_document import build_service_invoice_document

    invoice = ctx.invoice(("square_card", 60, "PAYA"), ("bank_transfer", 40, None))
    assert ctx.refund(invoice, 25, "credit_card", key="a", notes="internal note").status_code == 200
    assert ctx.refund(invoice, 40, "bank_transfer", key="b").status_code == 200
    ctx.db.refresh(invoice)
    views = {
        "sales": sales._invoice_response(invoice),
        "rentals": rentals._invoice_response(invoice),
        "rental link": rental_portal._invoice_view(invoice),
        "service": service_requests._service_invoice_response(invoice),
        "service document": build_service_invoice_document(invoice, []),
        "inspection": inspections._invoice_response(invoice),
    }
    for name, view in views.items():
        assert (D(str(view["total_amount"])), D(str(view["amount_paid"])), D(str(view["balance_due"]))) == (100, 100, 0), name
        assert (view["refunded_amount"], view["refund_status"]) == (65, "partially_refunded"), name
        assert [(r["amount"], r["method"]) for r in view["refunds"]] == [(25, "card"), (40, "bank transfer")], name
        assert set(view["refunds"][0]) == {"refunded_at", "amount", "method"}, name
    assert {"refunded_amount", "refund_status", "refunds"} <= set(inspection_invoice_portal.PUBLIC_DOCUMENT_FIELDS)
    assert _invoice_brief(invoice)["refunded_amount"] == "65.00"


def test_saving_an_invoice_after_a_refund_changes_no_money(ctx):
    quotation = SalesQuotation(quotation_number="SQ-1", work_order="WO-1", created_by_id=ctx.boss.id,
                               customer_name="C", status="completed", history=[])
    ctx.db.add(quotation)
    ctx.db.flush()
    invoice = ctx.invoice(("cheque", 100, None), sales_quotation_id=quotation.id)
    shown = ctx.refund(invoice, 30, "cheque").json()
    # What Billing's editor sends back: the recorded amount paid and status.
    answer = ctx.client.put(f"/api/v1/sales/invoices/{invoice.id}",
                            json={"amount_paid": shown["amount_paid"], "status": shown["status"], "notes": "Edited"})
    assert answer.status_code == 200, answer.text
    assert ctx.refunded(invoice) == (D(30), "partially_refunded")
    assert (invoice.amount_paid, invoice.balance_due, invoice.status) == (100, 0, InvoiceStatus.PAID)
    assert ctx.db.query(InvoiceTransaction).filter_by(invoice_id=invoice.id, transaction_type="refund").count() == 1


KINDS = pytest.mark.parametrize("kind", [InvoiceType.SALES, InvoiceType.RENTAL])


@KINDS
def test_cheque_refund_is_recorded_without_square(ctx, kind):
    invoice = ctx.invoice(("cheque", 100, None), kind=kind)
    answer = ctx.refund(invoice, 100, "cheque")
    assert answer.status_code == 200, answer.text
    assert not any(t["is_square"] for t in answer.json()["transactions"])
    assert ctx.refunded(invoice) == (D(100), "refunded")
    assert not ctx.square.refunds


def test_imported_payment_with_a_charge_id_is_not_sent_to_square(ctx):
    invoice = ctx.invoice(("credit_card", 100, None))
    ctx.db.query(InvoiceTransaction).update({"reference_number": "ch_legacy", "description": "Imported legacy payment balance"})
    ctx.db.commit()
    assert ctx.refund(invoice, 100).status_code == 200
    assert not ctx.square.refunds


@KINDS
def test_card_refund_partial_then_rest(ctx, kind):
    invoice = ctx.invoice(("square_card", 100, "PAYA"), kind=kind)
    assert ctx.refund(invoice, 40, key="a").status_code == 200
    assert ctx.refunded(invoice) == (D(40), "partially_refunded")
    assert ctx.refund(invoice, 40, key="a").status_code == 200  # the same click, sent twice
    assert ctx.refunded(invoice)[0] == 40
    assert ctx.refund(invoice, 70, key="b").status_code == 400
    assert ctx.refund(invoice, 60, key="c").status_code == 200
    assert ctx.refunded(invoice) == (D(100), "refunded")
    assert ctx.square.refunded("PAYA") == 10000
    assert all(ctx.webhook(r, "COMPLETED") == "duplicate" for r in ctx.square.refunds.values())


@KINDS
def test_declined_refund_never_looks_done_and_can_be_retried(ctx, kind):
    invoice = ctx.invoice(("square_card", 100, "PAYA"), kind=kind)
    ctx.square.decline = True
    for _ in range(2):
        assert ctx.refund(invoice, 100).status_code == 400
        assert ctx.refunded(invoice) == (D(0), "none")
    ctx.square.decline = False
    assert ctx.refund(invoice, 100, notes="second try").status_code == 200
    assert ctx.refunded(invoice) == (D(100), "refunded")
    assert len(ctx.square.bodies) == 3  # a new key after each decline


@pytest.mark.parametrize("key", ["click-1", "reopened"])
@pytest.mark.parametrize("pending_hidden", [True, False])
def test_unconfirmed_refund_is_never_paid_twice(ctx, key, pending_hidden):
    # Two equal card payments: the retry must not move on to the other one.
    invoice = ctx.invoice(("square_card", 50, "PAYA"), ("square_card", 50, "PAYB"))
    ctx.square.lose_answer, ctx.square.pending_hidden = True, pending_hidden
    assert ctx.refund(invoice, 50).status_code == 502
    ctx.square.lose_answer = False
    paid, ctx.square.paid = ctx.square.paid, {}  # the payment cannot be looked up for a moment
    assert ctx.refund(invoice, 50).status_code == 400
    ctx.square.paid = paid
    answer = ctx.refund(invoice, 50, key=key, notes="retry")
    assert answer.status_code == (200 if pending_hidden else 409), answer.text
    assert len(ctx.square.refunds) == 1
    ctx.webhook(next(iter(ctx.square.refunds.values())), "COMPLETED")
    assert ctx.refunded(invoice)[0] == 50
    if not pending_hidden and key == "click-1":  # the webhook finished that click
        assert ctx.refund(invoice, 50).status_code == 200
    assert len(ctx.square.refunds) == 1
    assert ctx.refunded(invoice)[0] == 50


@pytest.mark.parametrize("pending_hidden", [True, False])
def test_two_card_payments_are_refunded_one_at_a_time(ctx, pending_hidden):
    invoice = ctx.invoice(("square_card", 60, "PAYA"), ("square_card", 40, "PAYB"))
    ctx.square.pending_hidden = pending_hidden
    answer = ctx.refund(invoice, 100)
    assert answer.status_code == 400 and "up to $60.00 to the card" in answer.json()["detail"]
    assert not ctx.square.refunds
    assert ctx.refund(invoice, 60, key="a").status_code == 200
    assert ctx.refund(invoice, 40, key="b").status_code == 200
    assert (ctx.square.refunded("PAYA"), ctx.square.refunded("PAYB")) == (6000, 4000)
    assert ctx.refunded(invoice) == (D(100), "refunded")


def test_card_and_cheque_on_one_invoice(ctx):
    invoice = ctx.invoice(("square_card", 60, "PAYA"), ("cheque", 40, None))
    detail = ctx.refund(invoice, 100, "cheque").json()["detail"]
    assert "$60.00 to the card" in detail and "$40.00 of the offline payment" in detail
    assert ctx.refund(invoice, 40, "cheque", key="a").status_code == 200
    assert not ctx.square.refunds
    assert ctx.refund(invoice, 60, key="b").status_code == 200
    assert ctx.square.refunded("PAYA") == 6000
    assert ctx.refunded(invoice) == (D(100), "refunded")


def test_refund_that_fails_later_is_taken_back(ctx):
    invoice = ctx.invoice(("square_card", 100, "PAYA"))
    assert ctx.refund(invoice, 100).status_code == 200
    key, refund = next(iter(ctx.square.refunds.items()))
    assert ctx.webhook(refund, "FAILED") == "processed"
    assert ctx.refunded(invoice) == (D(0), "none")
    assert ctx.webhook(refund, "FAILED") == "ignored"
    assert ctx.db.query(Notification).filter(Notification.title == "Refund failed").count() == 1
    del ctx.square.refunds[key]
    assert ctx.refund(invoice, 100, key="again").status_code == 200
    assert ctx.refunded(invoice) == (D(100), "refunded")


def test_refund_made_in_the_square_dashboard_still_syncs(ctx):
    invoice = ctx.invoice(("square_card", 100, "PAYA"), kind=InvoiceType.SERVICE)
    refund = {"id": "DASH", "payment_id": "PAYA", "amount_money": {"amount": 3000, "currency": "USD"}}
    assert ctx.webhook(refund, "COMPLETED") == "processed"
    assert ctx.webhook(refund, "COMPLETED") == "duplicate"
    assert ctx.refunded(invoice) == (D(30), "partially_refunded")


@pytest.mark.parametrize("square_id", ["PAYA", None])
def test_rental_deposit(ctx, square_id):
    rental = ctx.rental()
    invoice = ctx.invoice(("credit_card" if square_id else "cheque", 100, square_id), kind=InvoiceType.RENTAL, rental_id=rental.id)
    result = rentals._settle_deposit_refund(ctx.db, rental, D(25), ctx.boss)
    ctx.db.commit()
    assert result["error"] is None
    assert result["method"] == ("square_card" if square_id else "manual")
    assert ctx.refunded(invoice)[0] == (25 if square_id else 0)


@pytest.mark.skipif(not POSTGRES, reason="row locks need Postgres")
@pytest.mark.parametrize("by", ["staff", "deposit"])
@pytest.mark.parametrize("status,left", [("COMPLETED", 40), ("FAILED", 0)])
def test_square_confirms_before_the_app_has_saved(ctx, by, status, left):
    rental = ctx.rental()
    invoice = ctx.invoice(("square_card", 100, "PAYA"), kind=InvoiceType.RENTAL, rental_id=rental.id)
    results, threads = [], []
    real_post = ctx.square.post

    def post(url, json, **kwargs):
        answer = real_post(url, json, **kwargs)

        def webhook():
            other = sessionmaker(bind=ctx.db.get_bind(), autoflush=False)()
            sync = square_webhooks._sync_completed_refund if status == "COMPLETED" else square_webhooks._sync_failed_refund
            results.append(sync(other, dict(answer.json()["refund"])))
            other.close()

        threads.append(threading.Thread(target=webhook))
        threads[0].start()
        threads[0].join(1)
        assert threads[0].is_alive(), "the webhook must wait for the refund to be saved"
        return answer

    square_payments.httpx.post = post  # the fixture's monkeypatch restores it
    if by == "staff":
        assert ctx.refund(invoice, 40).status_code == 200
    else:
        rentals._settle_deposit_refund(ctx.db, rental, D(40), ctx.boss)
        ctx.db.commit()
    threads[0].join(20)
    assert results == ["duplicate" if status == "COMPLETED" else "processed"]
    assert ctx.refunded(invoice)[0] == left
