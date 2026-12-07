"""Single source of truth for issuing refunds against an invoice.

Both Sales and Rentals refund through here so the behaviour is identical everywhere:
a real Square refund is executed when the invoice was card-paid online (see
``is_square_transaction``), otherwise the
refund is recorded as an offline/manual bookkeeping entry. Either way the invoice's
``refunded_amount`` / ``refund_status`` are updated and a ``refund`` ledger transaction is
written. Square-executed refunds tie the ledger transaction to the Square refund id so the
webhook (`_sync_completed_refund`) de-duplicates the later refund event.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.invoice import Invoice, InvoiceTransaction
from app.models.payment_operation import PaymentOperation
from app.models.user import User
from app.utils.invoice_ledger import add_invoice_transaction, is_square_transaction
from app.utils.payment_idempotency import mark_operation_failed
from app.utils.square_payments import (
    SquareRequestError,
    amount_to_minor_units,
    create_square_refund,
    get_square_payment,
    minor_units_to_amount,
    square_is_configured,
)


def _money(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value))


def set_refunded_amount(invoice: Invoice, refunded: Decimal) -> None:
    invoice.refunded_amount = max(refunded, Decimal("0"))
    if invoice.refunded_amount <= 0:
        invoice.refund_status = "none"
    elif invoice.refunded_amount >= _money(invoice.amount_paid):
        invoice.refund_status = "refunded"
    else:
        invoice.refund_status = "partially_refunded"
    invoice.updated_at = datetime.utcnow()


def mark_refund_failed(operation: PaymentOperation, exc: SquareRequestError) -> None:
    """Record a refund Square did not make. One Square may still have made is left
    "unconfirmed": it can be retried, and Square's webhook can still complete it."""
    mark_operation_failed(operation, str(exc))
    if exc.indeterminate:
        operation.status = "unconfirmed"


def _transactions(db: Session, invoice: Invoice, *types: str) -> list[InvoiceTransaction]:
    return (
        db.query(InvoiceTransaction)
        .filter(InvoiceTransaction.invoice_id == invoice.id, InvoiceTransaction.transaction_type.in_(types))
        .order_by(InvoiceTransaction.id.desc())
        .all()
    )


def _total(transactions: list[InvoiceTransaction]) -> Decimal:
    return sum((_money(item.amount) for item in transactions), Decimal("0"))


def _square_payment_to_refund(
    db: Session, invoice: Invoice, amount: Decimal, payment_method: Optional[str]
) -> Optional[str]:
    """The Square payment `amount` goes back to, or None when it is an offline refund.

    A refund goes back to one payment, so it either happens in full or not at all. Where
    the invoice was paid both by card and offline, an offline refund method picks the
    offline part; otherwise the card is refunded.
    """
    cards = [item for item in _transactions(db, invoice, "payment") if is_square_transaction(item)]
    if not cards or not square_is_configured():
        return None
    refunds = [item for item in _transactions(db, invoice, "refund") if is_square_transaction(item)]
    offline_left = (
        _money(invoice.amount_paid) - _total(cards) - (_money(invoice.refunded_amount) - _total(refunds))
    )

    left: dict[str, Decimal] = {}
    refunded_in_square = Decimal("0")
    for card in cards:
        try:
            payment = get_square_payment(card.reference_number)
        except SquareRequestError as exc:
            exc.indeterminate = True  # says nothing about an earlier, unconfirmed attempt
            raise
        refunded = minor_units_to_amount((payment.get("refunded_money") or {}).get("amount"))
        refunded_in_square += refunded
        # Square's total can leave out a refund it is still processing; the ledger has it.
        recorded = _total([item for item in refunds if card.reference_number in item.description])
        paid = minor_units_to_amount((payment.get("amount_money") or {}).get("amount"))
        left[card.reference_number] = paid - max(refunded, recorded)
    if refunded_in_square > _total(refunds):
        raise SquareRequestError(
            "Square already shows a refund for this invoice that is not recorded here yet. Wait a few minutes "
            "and reload. If it still does not appear, use the Square Dashboard for this invoice.",
            status_code=409,
            indeterminate=True,
        )

    card_left = max(left.values())
    by_card = not payment_method or "card" in payment_method.lower()
    if amount <= offline_left and (card_left <= 0 or not by_card):
        return None
    for payment_id, available in left.items():
        if amount <= available:
            return payment_id
    options = [f"up to ${card_left:.2f} to the card"] if card_left > 0 else []
    if offline_left > 0:
        options.append(f"up to ${offline_left:.2f} of the offline payment, with an offline refund method")
    raise SquareRequestError(
        "This invoice has more than one payment; refund them one at a time: " + ", or ".join(options) + "."
        if options else "Nothing is left to refund on this card payment in Square.",
        status_code=400,
    )


def _apply_refund_to_invoice(
    db: Session,
    invoice: Invoice,
    amount: Decimal,
    method: str,
    description: str,
    user: Optional[User],
    reference: Optional[str] = None,
) -> InvoiceTransaction:
    set_refunded_amount(invoice, _money(invoice.refunded_amount) + _money(amount))
    transaction = add_invoice_transaction(db, invoice, "refund", amount, method, description, user, "REF")
    if reference:
        transaction.reference_number = reference
    return transaction


def execute_square_invoice_refund(
    db: Session,
    invoice: Invoice,
    amount: Decimal,
    *,
    user: Optional[User] = None,
    description: Optional[str] = None,
    payment_method: Optional[str] = None,
) -> Optional[str]:
    """Refund `amount` to the Square card that paid this invoice.

    Returns the Square refund id when a real refund was executed (ledger + invoice updated),
    or None when the refund is an offline one (nothing is recorded — the caller
    decides whether to fall back to a manual entry). Raises ``SquareRequestError`` if the
    refund is declined or not confirmed; commit after it, so a decline stays on the ledger.
    """
    amount = _money(amount)
    if amount <= 0:
        return None
    payment_id = _square_payment_to_refund(db, invoice, amount, payment_method)
    if payment_id is None:
        return None
    # Square makes one refund per key. The key changes only when a refund, or a decline, is
    # recorded: retrying an unconfirmed refund repeats it exactly, so it cannot pay out twice.
    # Nothing staff type may reach Square here, since a changed request is refused.
    step = len(_transactions(db, invoice, "refund", "refund_failed"))
    key = f"invoice-refund:{invoice.id}:{payment_id}:{step}:{amount_to_minor_units(amount)}"
    try:
        refund = create_square_refund(
            payment_id=payment_id,
            idempotency_key=hashlib.sha256(key.encode()).hexdigest()[:45],  # Square's limit
            amount=amount,
            reason=f"Refund for {invoice.invoice_number}",
        )
    except SquareRequestError as exc:
        if not exc.indeterminate:
            add_invoice_transaction(
                db, invoice, "refund_failed", amount, "square_card", f"Square declined the refund: {exc}", user, "REF",
            )
        raise
    refund_id = refund.get("id")
    base_description = description or f"Refund issued for {invoice.invoice_number}"
    _apply_refund_to_invoice(
        db,
        invoice,
        amount,
        "square_card",
        f"{base_description} ({refund_id}) to card payment {payment_id}",
        user,
        reference=refund_id,
    )
    return refund_id


def record_manual_invoice_refund(
    db: Session,
    invoice: Invoice,
    amount: Decimal,
    *,
    payment_method: Optional[str] = None,
    user: Optional[User] = None,
    description: Optional[str] = None,
) -> InvoiceTransaction:
    """Record an offline/manual refund of `amount` (no Square call): the money was returned
    outside the system (cash, cheque, or a manual card refund), and this is the bookkeeping."""
    amount = _money(amount)
    return _apply_refund_to_invoice(
        db,
        invoice,
        amount,
        payment_method or invoice.payment_method or "manual",
        description or f"Refund issued for {invoice.invoice_number}",
        user,
    )


def issue_invoice_refund(
    db: Session,
    invoice: Invoice,
    amount: Decimal,
    *,
    payment_method: Optional[str] = None,
    notes: Optional[str] = None,
    user: Optional[User] = None,
) -> dict[str, Any]:
    """Explicit staff refund used by the Sales and Rentals "Record Refund" actions.

    Executes a real Square refund when the invoice was card-paid online, otherwise records a
    manual/offline refund. Raises ``SquareRequestError`` if a Square refund is declined (the
    endpoint surfaces it so the user knows the money did not move). The caller is responsible
    for validating `amount` against the refundable balance and for locking the invoice row.
    """
    amount = _money(amount)
    refund_id = execute_square_invoice_refund(
        db,
        invoice,
        amount,
        user=user,
        description=notes,
        payment_method=payment_method,
    )
    if refund_id:
        return {"method": "square_card", "square_refund_id": refund_id, "amount": str(amount)}
    transaction = record_manual_invoice_refund(
        db,
        invoice,
        amount,
        payment_method=payment_method,
        user=user,
        description=notes,
    )
    return {
        "method": transaction.payment_method or "manual",
        "square_refund_id": None,
        "amount": str(amount),
    }
