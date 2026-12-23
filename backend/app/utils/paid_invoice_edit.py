"""Changing an invoice that already has a payment.

An Admin or Super Admin may change it, with a reason (checked in
``ensure_financial_edit_allowed``). Before the change the invoice as it stood is
kept whole as an ``InvoiceRevision``; afterwards the payments stay as they were
and what is owed is worked out again:

- more than was paid: the rest is due and the invoice is partly paid;
- less than was paid: it stays paid and the excess is due back as a refund,
  with the card fee charged on that excess (the card fee comes down by it).

The card fee is never charged again on an edit: a new card payment adds its own.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.invoice import Invoice, InvoiceRevision, InvoiceStatus, InvoiceTransaction
from app.models.payment_operation import PaymentOperation
from app.models.user import User
from app.utils.invoice_approval import has_financial_edits, invoice_has_payment
from app.utils.invoice_ledger import add_invoice_transaction

ZERO = Decimal("0")
CENT = Decimal("0.01")
UNSETTLED = ("processing", "unknown", "unconfirmed")


def _money(value: Any) -> Decimal:
    if value in (None, ""):
        return ZERO
    return Decimal(str(value))


def refund_due(invoice: Invoice) -> Decimal:
    """What was paid, less refunds, beyond what the invoice now charges."""
    kept = _money(invoice.amount_paid) - _money(invoice.refunded_amount)
    return max(kept - _money(invoice.total_amount), ZERO)


def _ensure_nothing_unsettled(db: Session, invoice: Invoice) -> None:
    """A payment or refund still being settled was made against the old amounts."""
    from app.models.sales import SalesPaymentAuthorization
    from app.utils.invoice_link_payments import pending_payment

    waiting = pending_payment(db, invoice)
    if waiting:
        raise HTTPException(status_code=409, detail=waiting)
    if (
        db.query(PaymentOperation.id)
        .filter(PaymentOperation.invoice_id == invoice.id, PaymentOperation.status.in_(UNSETTLED))
        .first()
    ):
        raise HTTPException(
            status_code=409,
            detail="A payment or refund on this invoice is still being processed. Try again once it has finished.",
        )
    if (
        db.query(SalesPaymentAuthorization.id)
        .filter(SalesPaymentAuthorization.invoice_id == invoice.id, SalesPaymentAuthorization.status == "submitted")
        .first()
    ):
        raise HTTPException(
            status_code=409,
            detail="The customer has sent a card authorization for this invoice. Charge or decline it first.",
        )


def start_paid_edit(
    db: Session,
    invoice: Invoice,
    update_data: dict[str, Any],
    user: User,
    snapshot: Callable[[], Any],
) -> Optional[InvoiceRevision]:
    """Keep the paid invoice as it stands, before the edit changes it.

    Call after ``ensure_financial_edit_allowed`` and before the invoice is
    changed. Returns None when the edit is not a change of a paid invoice's amounts.
    """
    if not (has_financial_edits(invoice, update_data) and invoice_has_payment(invoice)):
        return None
    _ensure_nothing_unsettled(db, invoice)
    last = (
        db.query(func.max(InvoiceRevision.revision_number))
        .filter(InvoiceRevision.invoice_id == invoice.id)
        .scalar()
    )
    revision = InvoiceRevision(
        invoice_id=invoice.id,
        revision_number=(last or 0) + 1,
        reason=str(update_data.get("edit_reason") or "").strip(),
        status=getattr(invoice.status, "value", invoice.status) or "",
        total_amount=_money(invoice.total_amount),
        amount_paid=_money(invoice.amount_paid),
        refunded_amount=_money(invoice.refunded_amount),
        card_fee_amount=_money(invoice.card_fee_amount),
        snapshot=jsonable_encoder(snapshot()),
        created_by_id=user.id,
    )
    db.add(revision)
    db.flush()
    return revision


def _card_fee_charged(db: Session, invoice: Invoice, fee_before: Decimal) -> Decimal:
    """Every card fee the payments added; an earlier edit may have lowered the invoice's own."""
    charged = (
        db.query(func.coalesce(func.sum(InvoiceTransaction.amount), 0))
        .filter(InvoiceTransaction.invoice_id == invoice.id, InvoiceTransaction.transaction_type == "card_processing_fee")
        .scalar()
    )
    return max(_money(charged), fee_before)


def finish_paid_edit(db: Session, invoice: Invoice, revision: Optional[InvoiceRevision], user: User) -> None:
    """Work out the card fee, total, balance and status after the edit.

    The edit's total includes the card fee the invoice had; what it charges is
    that total less the fee. Call after the endpoint has set its own status.
    """
    if revision is None:
        return
    fee_before = _money(revision.card_fee_amount)
    fee_charged = _card_fee_charged(db, invoice, fee_before)
    charges = max(_money(invoice.total_amount) - fee_before, ZERO)
    paid = _money(invoice.amount_paid)
    toward_charges = paid - fee_charged
    excess = max(toward_charges - charges, ZERO)
    # shortcut: the fee comes back in proportion to the excess; exact when the card paid it all,
    # a share when cash and card both paid. Track fee per payment if that ever needs to be exact.
    fee_back = (
        min((fee_charged * excess / toward_charges).quantize(CENT, rounding=ROUND_HALF_UP), fee_charged)
        if toward_charges > 0 else ZERO
    )
    invoice.card_fee_amount = fee_charged - fee_back
    invoice.total_amount = charges + invoice.card_fee_amount
    kept = paid - _money(invoice.refunded_amount)
    invoice.balance_due = max(invoice.total_amount - kept, ZERO)
    if invoice.balance_due <= 0:
        invoice.status = InvoiceStatus.PAID
    elif kept > 0:
        invoice.status = InvoiceStatus.PARTIALLY_PAID
    else:
        invoice.status = InvoiceStatus.PENDING

    due_back = refund_due(invoice)
    outcome = (
        f"Refund due ${due_back:.2f}" + (f", with ${fee_back:.2f} of card fee" if fee_back > 0 else "") + "."
        if due_back > 0
        else f"Balance due ${invoice.balance_due:.2f}." if invoice.balance_due > 0
        else "Paid in full."
    )
    add_invoice_transaction(
        db,
        invoice,
        "edited_after_payment",
        invoice.total_amount,
        description=(
            f"Changed after payment; paid version {revision.revision_number} kept. "
            f"Total ${_money(revision.total_amount):.2f} → ${invoice.total_amount:.2f}. {outcome} "
            f"Reason: {revision.reason}"
        ),
        user=user,
        reference_prefix="REV",
    )


def revision_response(revision: InvoiceRevision) -> dict[str, Any]:
    by = revision.created_by
    return {
        "id": revision.id,
        "invoice_id": revision.invoice_id,
        "revision_number": revision.revision_number,
        "reason": revision.reason,
        "status": revision.status,
        "total_amount": str(_money(revision.total_amount)),
        "amount_paid": str(_money(revision.amount_paid)),
        "refunded_amount": str(_money(revision.refunded_amount)),
        "card_fee_amount": str(_money(revision.card_fee_amount)),
        "created_by_name": (getattr(by, "full_name", None) or getattr(by, "email", None)) if by else None,
        "created_at": revision.created_at,
        "snapshot": revision.snapshot,
    }
