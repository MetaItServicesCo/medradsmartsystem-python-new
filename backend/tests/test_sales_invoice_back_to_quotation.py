"""A sales invoice sent back to its quotation, to change and invoice again.

Only an unpaid invoice made from a quotation, with nothing reported, authorized
or being charged, not changed in Billing: it is cancelled and kept, its stock is
released, and the quotation becomes the next revision, a draft with the same
details, the customer's acceptance kept in its history.

    DATABASE_URL=sqlite:// venv312/Scripts/python.exe -m pytest tests/test_sales_invoice_back_to_quotation.py
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.v1.endpoints import sales
from app.core.deps import get_current_user
from app.db.base import Base, get_db
from app.models.facility import Facility
from app.models.inventory import InventoryPart
from app.models.invoice import Invoice, InvoiceStatus, PaymentProof
from app.models.sales import (
    SalesInventoryReservation, SalesPaymentAuthorization, SalesQuotation, SalesQuotationAcceptance,
    SalesQuotationRecipient,
)
from app.models.user import User, UserRole, UserType
from app.utils import read_cache

read_cache.settings.READ_CACHE_ENABLED = False


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setattr(sales, "send_html_email", lambda *a, **k: True)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    clinic = Facility(name="North Clinic", phone="555-0100", email="n@medrad.test", address="1 North St",
                      city="Plano", state="TX", zip_code="75024", country="US")
    db.add(clinic)
    db.flush()
    people = {
        "boss": User(username="boss", email="boss@medrad.test", full_name="Boss", hashed_password="x",
                     user_type=UserType.EMPLOYEE, role=UserRole.SUPERADMIN, is_active=True),
        "clinic": User(username="clinicadmin", email="admin@clinic.example.com", full_name="Clinic Admin", hashed_password="x",
                       user_type=UserType.CLIENT, role=UserRole.FACILITY_ADMIN, is_active=True, facility_id=clinic.id),
    }
    monitor = InventoryPart(part_number="MON-1", part_type="sales", description="Patient monitor", unit_price=1000,
                            condition="new", quantity_on_hand=3, reorder_level=0, status="active")
    cable = InventoryPart(part_number="CBL-1", part_type="sales", description="Lead cable", unit_price=40,
                          condition="new", quantity_on_hand=10, reorder_level=0, status="active")
    db.add_all([*people.values(), monitor, cable])
    db.commit()
    ids = {"boss": people["boss"].id, "clinic": people["clinic"].id, "monitor": monitor.id, "cable": cable.id}
    db.close()
    who = {"user": ids["boss"]}

    def session():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    def user():
        s = Session()
        try:
            yield s.query(User).filter(User.id == who["user"]).one()
        finally:
            s.close()

    api = FastAPI()
    api.include_router(sales.router, prefix="/sales")
    api.dependency_overrides[get_db] = session
    api.dependency_overrides[get_current_user] = user
    yield Session, ids, who, TestClient(api)
    engine.dispose()


QUOTE = {
    "customer_name": "Walk-in Clinic", "customer_email": "walkin@clinic.example.com", "customer_phone": "2145550111",
    "customer_address": "1 North St, Plano, TX 75024", "quotation_type": "standard",
}
FEES = {"worked_hours": "50", "setup_fee": "25", "service_fee": "0", "shipping_fee": "0", "application_fee": "0"}


def invoiced(client, ids, quantity=1):
    quotation = client.post("/sales/quotations", json={**QUOTE, "items": [{"part_id": ids["monitor"], "quantity": quantity}]})
    assert quotation.status_code == 201, quotation.text
    invoice = client.post(f"/sales/quotations/{quotation.json()['id']}/convert-to-invoice",
                          json={**FEES, "action": "convert_to_invoice", "discount_amount": "10"})
    assert invoice.status_code == 200, invoice.text
    return quotation.json()["id"], invoice.json()["id"]


def back(client, invoice_id):
    return client.post(f"/sales/invoices/{invoice_id}/return-to-quotation")


def test_an_unpaid_invoice_goes_back_with_its_details_and_can_be_invoiced_again(env):
    Session, ids, who, client = env
    quotation_id, invoice_id = invoiced(client, ids)
    db = Session()
    first = db.get(Invoice, invoice_id)
    number, total = first.invoice_number, first.total_amount
    # The customer signed it, and a card authorization was asked for (not given).
    db.add(SalesQuotationAcceptance(quotation_id=quotation_id, accepted_by_name="Dr. Jones", signature_name="Jones",
                                    terms_accepted=True, quotation_revision=1, selection_snapshot=[], pricing_snapshot={}))
    db.add(SalesPaymentAuthorization(quotation_id=quotation_id, invoice_id=invoice_id, amount=total,
                                     access_token_hash="hash-1", token_expires_at=datetime.utcnow() + timedelta(days=1)))
    db.add(SalesQuotationRecipient(quotation_id=quotation_id, name="Dr. Jones", email="j@clinic.example.com",
                                   status="sent", access_token_hash="link-1"))
    db.commit()
    db.close()

    answer = back(client, invoice_id)
    assert answer.status_code == 200, answer.text
    quotation = answer.json()
    assert (quotation["status"], quotation["revision"], quotation["converted_invoice_id"]) == ("draft", 2, None)
    assert quotation["acceptance"] is None
    assert [line["quantity"] for line in quotation["line_items"]] == [1], "the same lines"
    assert float(quotation["discount_amount"]) == 10.0, "the same discount"
    assert float(quotation["worked_hours"]) == 0 and float(quotation["setup_fee"]) == 0, "a quotation has no invoice fees"
    assert float(quotation["total_amount"]) == float(quotation["subtotal"]) + float(quotation["tax_amount"]) - 10
    entry = quotation["history"][-1]
    assert entry["action"] == "invoice_returned_to_quotation"
    assert entry["details"]["invoice_number"] == number and entry["details"]["released_units"] == 1
    assert entry["details"]["invoice_fees"]["worked_hours"] == "50.00", "the fees are kept to offer again"
    assert entry["details"]["previous_acceptance"]["signature_name"] == "Jones", "the signature is kept in the history"

    db = Session()
    assert db.get(Invoice, invoice_id).status == InvoiceStatus.CANCELLED, "the invoice is kept, cancelled"
    assert db.query(SalesInventoryReservation).filter_by(invoice_id=invoice_id, status="active").count() == 0, "stock released"
    assert db.query(SalesPaymentAuthorization).one().status == "invalidated"
    assert db.query(SalesQuotationAcceptance).count() == 0
    assert db.query(SalesQuotationRecipient).one().access_token_hash is None, "the old quotation link stops"
    db.close()

    # Edited - another unit - and invoiced again: a new invoice, the old one stays cancelled.
    edited = client.put(f"/sales/quotations/{quotation_id}", json={"items": [{"part_id": ids["monitor"], "quantity": 2}]})
    assert edited.status_code == 200, edited.text
    again = client.post(f"/sales/quotations/{quotation_id}/convert-to-invoice", json={**FEES, "action": "convert_to_invoice"})
    assert again.status_code == 200, again.text
    assert again.json()["invoice_number"] != number
    db = Session()
    assert db.query(SalesInventoryReservation).filter_by(invoice_id=again.json()["id"], status="active").one().quantity == 2
    assert db.get(Invoice, invoice_id).status == InvoiceStatus.CANCELLED
    db.close()
    assert back(client, invoice_id).status_code == 409, "the old invoice no longer goes back"
    assert back(client, again.json()["id"]).status_code == 200, "the new one can, again"


def test_what_does_not_go_back(env):
    Session, ids, who, client = env
    quotation_id, invoice_id = invoiced(client, ids)

    who["user"] = ids["clinic"]
    assert back(client, invoice_id).status_code == 403, "staff only"
    who["user"] = ids["boss"]

    db = Session()
    invoice = db.get(Invoice, invoice_id)
    checks = [
        ("a payment taken", lambda i: setattr(i, "amount_paid", 1), lambda i: setattr(i, "amount_paid", 0)),
        ("changed in Billing", lambda i: setattr(i, "total_amount", i.total_amount + 5), lambda i: setattr(i, "total_amount", i.total_amount - 5)),
    ]
    for label, change, undo in checks:
        change(invoice)
        db.commit()
        assert back(client, invoice_id).status_code == 409, label
        undo(invoice)
        db.commit()

    proof = PaymentProof(invoice_id=invoice_id, payment_method="ach", claimed_amount=10)
    db.add(proof)
    db.commit()
    assert "waiting to be checked" in back(client, invoice_id).json()["detail"]
    db.delete(proof)
    authorization = SalesPaymentAuthorization(quotation_id=quotation_id, invoice_id=invoice_id, amount=10, status="submitted",
                                              access_token_hash="hash-2", token_expires_at=datetime.utcnow() + timedelta(days=1))
    db.add(authorization)
    db.commit()
    assert "card authorization" in back(client, invoice_id).json()["detail"]
    db.delete(authorization)
    db.commit()
    db.close()

    # Put back as it was, it goes.
    assert back(client, invoice_id).status_code == 200

    direct = client.post("/sales/direct-invoices", json={**QUOTE, "items": [{"part_id": ids["cable"], "quantity": 1}]})
    assert direct.status_code == 201, direct.text
    db = Session()
    direct_invoice = db.query(Invoice).filter(Invoice.id != invoice_id).order_by(Invoice.id.desc()).first()
    assert direct_invoice is not None and direct_invoice.sales_quotation.document_kind == "direct_invoice"
    db.close()
    assert back(client, direct_invoice.id).status_code == 409, "a direct invoice has no quotation to go back to"
