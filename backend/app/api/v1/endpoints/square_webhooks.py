from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.config import settings
from app.db.base import get_db
from app.models.invoice import Invoice, InvoiceStatus, InvoiceTransaction, InvoiceType
from app.models.payment_operation import PaymentOperation, PaymentWebhookEvent
from sqlalchemy.exc import IntegrityError
from app.utils.invoice_ledger import (
    add_invoice_transaction,
    record_payment_delta,
    record_status_change,
)
from app.utils.invoice_refunds import set_refunded_amount
from app.utils.notifications import notify_admins
from app.utils.payment_receipts import queue_rental_payment_receipt, queue_sales_payment_receipt
from app.utils.square_payments import minor_units_to_amount, verify_square_webhook_signature
from app.utils.card_fee import apply_card_fee, remembered_card_fee, succeeded_response
from app.utils.sales_inventory import fulfill_sales_invoice_inventory
from app.utils.payment_idempotency import (
    get_or_create_operation,
    mark_operation_succeeded,
    payment_fingerprint,
)


router = APIRouter()


def _money(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value))


def _sync_source_after_payment(invoice: Invoice, amount: Decimal, payment_id: str) -> None:
    at = datetime.utcnow().isoformat()
    if invoice.sales_quotation:
        quotation = invoice.sales_quotation
        history = list(quotation.history or [])
        history.append({
            "action": "square_payment_webhook",
            "by": "Square",
            "at": at,
            "details": {
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "amount": str(amount),
                "square_payment_id": payment_id,
            },
        })
        quotation.history = history
        quotation.payment_method = "square_card"
        quotation.paid_status = "paid" if invoice.status == InvoiceStatus.PAID else "unpaid"
        if invoice.status == InvoiceStatus.PAID:
            quotation.status = "completed"
        quotation.updated_at = datetime.utcnow()
        flag_modified(quotation, "history")
    if invoice.rental:
        rental = invoice.rental
        history = list(rental.history or [])
        history.append({
            "action": "square_payment_webhook",
            "by": "Square",
            "at": at,
            "details": {
                "invoice_id": invoice.id,
                "invoice_number": invoice.invoice_number,
                "amount": str(amount),
                "square_payment_id": payment_id,
            },
        })
        rental.history = history
        flag_modified(rental, "history")


def _sync_completed_payment(db: Session, payment: dict[str, Any]) -> str:
    payment_id = str(payment.get("id") or "").strip()
    reference_id = str(payment.get("reference_id") or "").strip()
    if not payment_id or not reference_id:
        return "ignored"
    if (
        db.query(InvoiceTransaction.id)
        .filter(InvoiceTransaction.reference_number == payment_id)
        .first()
    ):
        return "duplicate"

    invoice = (
        db.query(Invoice)
        .filter(Invoice.invoice_number == reference_id)
        .with_for_update()
        .first()
    )
    if not invoice:
        # Not an invoice: perhaps a bulk invoice's card payment.
        from app.models.bulk_invoice import BulkInvoice
        from app.utils.bulk_invoices import sync_webhook_payment

        bulk = (
            db.query(BulkInvoice)
            .filter(BulkInvoice.bulk_number == reference_id)
            .with_for_update()
            .first()
        )
        if bulk is not None:
            return sync_webhook_payment(db, bulk, payment, payment_id)
        # Or a service quotation's card payment.
        return _sync_completed_quotation_payment(db, payment, reference_id, payment_id)
    if invoice.status == InvoiceStatus.CANCELLED:
        return "ignored"
    amount = minor_units_to_amount((payment.get("amount_money") or {}).get("amount"))
    currency = str((payment.get("amount_money") or {}).get("currency") or "").upper()
    expected_currency = settings.SQUARE_CURRENCY.strip().upper() or "USD"
    if amount <= 0 or currency != expected_currency:
        return "ignored"

    operation = (
        db.query(PaymentOperation)
        .filter(PaymentOperation.provider_reference == payment_id)
        .with_for_update()
        .first()
    )
    if not operation:
        operation = (
            db.query(PaymentOperation)
            .filter(
                PaymentOperation.invoice_id == invoice.id,
                PaymentOperation.status.in_(["processing", "unknown"]),
                PaymentOperation.amount == amount,
            )
            .with_for_update()
            .first()
        )
    if not operation:
        operation, _ = get_or_create_operation(
            db,
            idempotency_key=f"square-webhook-payment:{payment_id}",
            fingerprint=payment_fingerprint(
                "square_invoice_payment",
                invoice_id=invoice.id,
                amount=amount,
                currency=currency,
            ),
            operation_type="square_invoice_payment",
            invoice_id=invoice.id,
            amount=amount,
            currency=currency,
            provider="square",
        )

    # A card payment's processing fee, remembered when it was charged: added to
    # the invoice first, exactly as the payment request itself would have.
    card_fee = remembered_card_fee(operation)
    if card_fee and card_fee > 0 and amount > card_fee:
        apply_card_fee(db, invoice, card_fee, None, base=amount - card_fee)
    previous_paid = _money(invoice.amount_paid)
    previous_status = invoice.status
    remaining = max(_money(invoice.total_amount) - previous_paid, Decimal("0"))
    applied_amount = min(amount, remaining)
    if applied_amount <= 0:
        return "ignored"
    invoice.amount_paid = previous_paid + applied_amount
    invoice.balance_due = max(_money(invoice.total_amount) - _money(invoice.amount_paid), Decimal("0"))
    invoice.payment_method = "square_card"
    invoice.status = (
        InvoiceStatus.PAID
        if invoice.balance_due <= 0
        else InvoiceStatus.PARTIALLY_PAID
    )
    invoice.updated_at = datetime.utcnow()
    transaction = record_payment_delta(
        db,
        invoice,
        previous_paid,
        invoice.amount_paid,
        None,
        "square_card",
        f"Payment synchronized from Square webhook ({payment_id})",
    )
    if transaction:
        transaction.reference_number = payment_id
    if invoice.invoice_type == InvoiceType.RENTAL and invoice.rental:
        payment_card = (payment.get("card_details") or {}).get("card") or {}
        queue_rental_payment_receipt(
            db,
            invoice.rental,
            invoice,
            payment_reference=payment_id,
            amount=applied_amount,
            payment_method="square_card",
            card_brand=payment_card.get("card_brand"),
            card_last4=payment_card.get("last_4"),
        )
    elif invoice.invoice_type == InvoiceType.SALES and invoice.sales_quotation:
        payment_card = (payment.get("card_details") or {}).get("card") or {}
        queue_sales_payment_receipt(
            db,
            invoice.sales_quotation,
            invoice,
            payment_reference=payment_id,
            amount=applied_amount,
            payment_method="square_card",
            card_brand=payment_card.get("card_brand"),
            card_last4=payment_card.get("last_4"),
        )
    record_status_change(
        db,
        invoice,
        previous_status,
        None,
        "Invoice status synchronized from Square webhook",
    )
    fulfill_sales_invoice_inventory(db, invoice, None)
    _sync_source_after_payment(invoice, applied_amount, payment_id)
    mark_operation_succeeded(
        operation,
        provider_reference=payment_id,
        response_data=succeeded_response(operation, {"invoice_id": invoice.id, "payment_id": payment_id}),
    )
    db.commit()
    return "processed"


def _sync_completed_quotation_payment(db: Session, payment: dict[str, Any], reference_id: str, payment_id: str) -> str:
    """A service quotation's card payment whose result its request never saw.

    Recorded only when it matches a card charge of that quotation still
    awaiting its result, for the same amount; that charge says who made it and
    what fee was in it.
    """
    from app.api.v1.endpoints.service_requests import link_payer_of, record_quotation_card_payment
    from app.models.service_request import ServiceRequestQuotation

    quotation = (
        db.query(ServiceRequestQuotation)
        .filter(ServiceRequestQuotation.quotation_number == reference_id)
        # Only the quotation's own row: PostgreSQL cannot lock the outer joins
        # its line items and payments are loaded with.
        .with_for_update(of=ServiceRequestQuotation)
        .first()
    )
    if not quotation:
        return "ignored"
    amount = minor_units_to_amount((payment.get("amount_money") or {}).get("amount"))
    currency = str((payment.get("amount_money") or {}).get("currency") or "").upper()
    if amount <= 0 or currency != (settings.SQUARE_CURRENCY.strip().upper() or "USD"):
        return "ignored"
    operation = (
        db.query(PaymentOperation)
        .filter(PaymentOperation.provider_reference == payment_id)
        .with_for_update()
        .first()
    ) or (
        db.query(PaymentOperation)
        .filter(
            PaymentOperation.quotation_id == quotation.id,
            PaymentOperation.operation_type == "square_quotation_payment",
            PaymentOperation.status.in_(["processing", "unknown"]),
            PaymentOperation.amount == amount,
        )
        .with_for_update()
        .first()
    )
    if not operation or operation.status == "succeeded":
        return "ignored"
    # Signed in, or through the quotation's link: whoever paid it.
    payer = operation.created_by or link_payer_of(operation)
    if payer is None:
        return "ignored"
    recorded = record_quotation_card_payment(
        db, quotation,
        payment_id=payment_id,
        charged=amount,
        fee=remembered_card_fee(operation) or Decimal("0"),
        user=payer,
        card=(payment.get("card_details") or {}).get("card") or {},
    )
    mark_operation_succeeded(
        operation,
        provider_reference=payment_id,
        response_data=succeeded_response(operation, {"quotation_id": quotation.id, "payment_id": payment_id}),
    )
    db.commit()
    return "processed" if recorded else "duplicate"


def _lock_refunded_invoice(db: Session, payment_id: str) -> Invoice | None:
    """The invoice a Square payment paid, locked: a refund being recorded by the app finishes first."""
    source_payment = (
        db.query(InvoiceTransaction)
        .filter(
            InvoiceTransaction.reference_number == payment_id,
            InvoiceTransaction.transaction_type == "payment",
        )
        .first()
    )
    if not source_payment:
        return None
    return (
        db.query(Invoice)
        .filter(Invoice.id == source_payment.invoice_id)
        .with_for_update()
        .first()
    )


def _sync_failed_refund(db: Session, refund: dict[str, Any]) -> str:
    """Square accepted a refund, then could not complete it: the money never reached the customer."""
    refund_id = str(refund.get("id") or "").strip()
    invoice = _lock_refunded_invoice(db, str(refund.get("payment_id") or "").strip())
    if not refund_id or not invoice:
        return "ignored"
    transaction = (
        db.query(InvoiceTransaction)
        .filter(
            InvoiceTransaction.invoice_id == invoice.id,
            InvoiceTransaction.reference_number == refund_id,
            InvoiceTransaction.transaction_type == "refund",
        )
        .first()
    )
    if not transaction:
        return "ignored"
    transaction.transaction_type = "refund_failed"
    transaction.description = f"{transaction.description} - Square could not complete this refund"
    set_refunded_amount(invoice, _money(invoice.refunded_amount) - _money(transaction.amount))
    notify_admins(
        db,
        title="Refund failed",
        message=(
            f"Square could not complete the ${_money(transaction.amount):.2f} refund for {invoice.invoice_number}. "
            "The customer has not received the money."
        ),
        notification_type="billing",
        link_url=f"/billing?search={invoice.invoice_number}",
    )
    db.commit()
    return "processed"


def _sync_completed_refund(db: Session, refund: dict[str, Any]) -> str:
    refund_id = str(refund.get("id") or "").strip()
    payment_id = str(refund.get("payment_id") or "").strip()
    if not refund_id or not payment_id:
        return "ignored"
    invoice = _lock_refunded_invoice(db, payment_id)
    if not invoice:
        return "ignored"
    if (
        db.query(InvoiceTransaction.id)
        .filter(InvoiceTransaction.reference_number == refund_id)
        .first()
    ):
        return "duplicate"
    amount = minor_units_to_amount((refund.get("amount_money") or {}).get("amount"))
    currency = str((refund.get("amount_money") or {}).get("currency") or "").upper()
    expected_currency = settings.SQUARE_CURRENCY.strip().upper() or "USD"
    if amount <= 0 or currency != expected_currency:
        return "ignored"

    operation = (
        db.query(PaymentOperation)
        .filter(PaymentOperation.provider_reference == refund_id)
        .with_for_update()
        .first()
    )
    if not operation:
        operation = (
            db.query(PaymentOperation)
            .filter(
                PaymentOperation.invoice_id == invoice.id,
                PaymentOperation.operation_type == "invoice_refund",
                PaymentOperation.status.in_(["processing", "unknown", "unconfirmed"]),
                PaymentOperation.amount == amount,
            )
            .order_by(PaymentOperation.id.desc())
            .with_for_update()
            .first()
        )
    if not operation:
        operation, _ = get_or_create_operation(
            db,
            idempotency_key=f"square-webhook-refund:{refund_id}",
            fingerprint=payment_fingerprint(
                "invoice_refund",
                invoice_id=invoice.id,
                amount=amount,
                currency=currency,
            ),
            operation_type="invoice_refund",
            invoice_id=invoice.id,
            amount=amount,
            currency=currency,
            provider="square",
        )

    set_refunded_amount(invoice, _money(invoice.refunded_amount) + amount)
    transaction = add_invoice_transaction(
        db,
        invoice,
        "refund",
        amount,
        "square_card",
        f"Refund synchronized from Square webhook ({refund_id})",
        None,
        "SQR",
    )
    transaction.reference_number = refund_id
    if invoice.sales_quotation:
        history = list(invoice.sales_quotation.history or [])
        history.append({
            "action": "square_refund_webhook",
            "by": "Square",
            "at": datetime.utcnow().isoformat(),
            "details": {
                "invoice_id": invoice.id,
                "amount": str(amount),
                "square_payment_id": payment_id,
                "square_refund_id": refund_id,
            },
        })
        invoice.sales_quotation.history = history
        flag_modified(invoice.sales_quotation, "history")
    mark_operation_succeeded(
        operation,
        provider_reference=refund_id,
        response_data={"invoice_id": invoice.id, "refund_id": refund_id},
    )
    db.commit()
    return "processed"


@router.post("/square")
async def receive_square_webhook(
    request: Request,
    x_square_hmacsha256_signature: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    raw_body = await request.body()
    if not verify_square_webhook_signature(raw_body, x_square_hmacsha256_signature):
        raise HTTPException(status_code=403, detail="Invalid Square webhook signature")
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid Square webhook payload") from exc

    event_type = str(payload.get("type") or "")
    event_id = str(payload.get("event_id") or payload.get("id") or "").strip()
    if not event_id:
        raise HTTPException(status_code=400, detail="Square webhook event id is required")
    event = db.query(PaymentWebhookEvent).filter(PaymentWebhookEvent.event_id == event_id).with_for_update().first()
    if event and event.status == "processed":
        return {"status": "duplicate"}
    if event and event.status == "processing":
        # Square retries deliveries. A recent processing marker means another
        # worker owns this event; an old marker means that worker terminated
        # before completing and the event is safe to reclaim.
        lease_started = event.updated_at or event.received_at
        if lease_started and lease_started >= datetime.utcnow() - timedelta(minutes=5):
            return {"status": "duplicate"}
    if not event:
        event = PaymentWebhookEvent(
            provider="square",
            event_id=event_id,
            event_type=event_type or "unknown",
            payload_hash=hashlib.sha256(raw_body).hexdigest(),
            status="processing",
        )
        try:
            with db.begin_nested():
                db.add(event)
                db.flush()
        except IntegrityError:
            return {"status": "duplicate"}
    else:
        event.status = "processing"
        event.error_message = None
    db.commit()

    try:
        event_object = ((payload.get("data") or {}).get("object") or {})
        result = "ignored"
        if event_type in {"payment.created", "payment.updated"}:
            payment = event_object.get("payment") or {}
            if str(payment.get("status") or "").upper() == "COMPLETED":
                result = _sync_completed_payment(db, payment)
        elif event_type in {"refund.created", "refund.updated"}:
            refund = event_object.get("refund") or {}
            refund_status = str(refund.get("status") or "").upper()
            if refund_status == "COMPLETED":
                result = _sync_completed_refund(db, refund)
            elif refund_status in {"FAILED", "REJECTED"}:
                result = _sync_failed_refund(db, refund)
    except Exception as exc:
        db.rollback()
        event = db.query(PaymentWebhookEvent).filter(PaymentWebhookEvent.event_id == event_id).with_for_update().first()
        event.status = "failed"
        event.error_message = str(exc)[:4000]
        db.commit()
        raise
    event = db.query(PaymentWebhookEvent).filter(PaymentWebhookEvent.event_id == event_id).with_for_update().first()
    event.status = "processed"
    event.processed_at = datetime.utcnow()
    db.commit()
    return {"status": result}
