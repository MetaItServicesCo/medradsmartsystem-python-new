from datetime import datetime
from decimal import Decimal
import json
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Query, Session

from app.models.invoice import Invoice, InvoiceStatus, InvoiceType
from app.models.user import User, UserRole
from app.utils.bulk_invoice_lock import bulk_lock_message, locking_bulk
from app.utils.invoice_editing import parse_invoice_edit_metadata
from app.utils.invoice_ledger import add_invoice_transaction
from app.utils.tax_exemption import invoice_is_tax_exempt


BILLING_APPROVAL_PENDING = "pending"
BILLING_APPROVAL_APPROVED = "approved"
BILLING_APPROVAL_REQUIRED_TYPES = {
    InvoiceType.SERVICE,
    InvoiceType.INSPECTION,
}

FACILITY_BILLING_ROLES = {
    UserRole.FACILITY_ADMIN,
    UserRole.FACILITY_MANAGER,
    UserRole.CLIENT,
}
INVOICE_PAYER_ROLES = {
    UserRole.SUPERADMIN,
    UserRole.FACILITY_ADMIN,
    UserRole.FACILITY_MANAGER,
    UserRole.CLIENT,
}
SCALAR_FINANCIAL_EDIT_FIELDS = {
    "subtotal",
    "tax_amount",
    "discount_amount",
    "total_amount",
}
STRUCTURED_FINANCIAL_EDIT_FIELDS = {
    "line_items",
    "summary_rows",
}
SOURCE_FINANCIAL_EDIT_FIELDS = {
    "travel_charges",
    "service_charges",
}


def _money(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value))


def is_invoice_approver(user: User) -> bool:
    return user.role == UserRole.SUPERADMIN or (
        user.role == UserRole.ADMIN and user.facility_id is None
    )


def is_invoice_payer(user: User) -> bool:
    return user.role in INVOICE_PAYER_ROLES or (
        user.role == UserRole.ADMIN and user.facility_id is not None
    )


def is_facility_billing_user(user: User) -> bool:
    return user.role in FACILITY_BILLING_ROLES or (
        user.role == UserRole.ADMIN and user.facility_id is not None
    )


def invoice_requires_billing_approval(invoice: Invoice) -> bool:
    invoice_type = invoice.invoice_type
    if isinstance(invoice_type, str):
        try:
            invoice_type = InvoiceType(invoice_type)
        except ValueError:
            return True
    return invoice_type in BILLING_APPROVAL_REQUIRED_TYPES


def scope_invoice_approval_visibility(query: Query, user: User) -> Query:
    """Hide only unapproved Service/Inspection invoices from facility accounts."""
    if is_facility_billing_user(user):
        return query.filter(
            or_(
                Invoice.invoice_type.notin_(BILLING_APPROVAL_REQUIRED_TYPES),
                Invoice.billing_approval_status == BILLING_APPROVAL_APPROVED,
            )
        )
    return query


def approval_response(invoice: Invoice) -> dict[str, Any]:
    approver = getattr(invoice, "approved_for_billing_by", None)
    approval_required = invoice_requires_billing_approval(invoice)
    return {
        "billing_approval_required": approval_required,
        "billing_approval_status": (
            invoice.billing_approval_status or BILLING_APPROVAL_PENDING
            if approval_required
            else BILLING_APPROVAL_APPROVED
        ),
        "approved_for_billing_by_id": invoice.approved_for_billing_by_id,
        "approved_for_billing_by_name": approver.full_name if approver else None,
        "approved_for_billing_at": invoice.approved_for_billing_at,
        "approved_total_amount": invoice.approved_total_amount,
        "approval_invalidated_at": invoice.approval_invalidated_at,
    }


def require_invoice_approved(invoice: Invoice) -> None:
    if not invoice_requires_billing_approval(invoice):
        return
    if invoice.billing_approval_status != BILLING_APPROVAL_APPROVED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Invoice must be approved for billing before payment can be recorded",
        )


def require_invoice_payer(user: User) -> None:
    if not is_invoice_payer(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This role cannot record an invoice payment",
        )


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def has_financial_edits(invoice: Invoice, update_data: dict[str, Any]) -> bool:
    """Return true only when submitted financial content actually changes."""
    for field in SCALAR_FINANCIAL_EDIT_FIELDS.intersection(update_data):
        if _money(update_data[field]) != _money(getattr(invoice, field, None)):
            return True

    metadata = parse_invoice_edit_metadata(getattr(invoice, "notes", None))
    for field in STRUCTURED_FINANCIAL_EDIT_FIELDS.intersection(update_data):
        submitted = update_data[field] or []
        existing = metadata.get(field)
        if not isinstance(existing, list):
            existing = []
        if _canonical_json(submitted) != _canonical_json(existing):
            return True

    # These source-specific fees are not first-class invoice columns. When
    # supplied, the source endpoint is intentionally recalculating pricing.
    return bool(SOURCE_FINANCIAL_EDIT_FIELDS.intersection(update_data))


def _ensure_bulk_edit_allowed(invoice: Invoice, update_data: dict[str, Any]) -> None:
    """An invoice in a bulk invoice is paid through it: an edit cannot record a
    payment on it, mark it paid or cancel it; and once the bulk invoice has a
    payment, its amounts stay as they were."""
    bulk = locking_bulk(invoice)
    if bulk is None:
        return
    requested_status = update_data.get("status")
    if hasattr(requested_status, "value"):
        requested_status = requested_status.value
    current_status = invoice.status.value if hasattr(invoice.status, "value") else invoice.status
    paid_changes = update_data.get("amount_paid") is not None and _money(update_data["amount_paid"]) != _money(invoice.amount_paid)
    status_changes = requested_status in {
        InvoiceStatus.PAID.value, InvoiceStatus.PARTIALLY_PAID.value, InvoiceStatus.CANCELLED.value,
    } and requested_status != current_status
    if paid_changes or status_changes:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=bulk_lock_message(invoice, bulk))
    if has_financial_edits(invoice, update_data) and _money(bulk.amount_paid) > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Invoice {invoice.invoice_number} is part of bulk invoice {bulk.bulk_number}, which has a payment "
                "recorded; its amounts cannot be changed."
            ),
        )


def invoice_has_payment(invoice: Invoice) -> bool:
    return _money(invoice.amount_paid) > 0 or invoice.status == InvoiceStatus.PAID


def _ensure_paid_edit_allowed(invoice: Invoice, update_data: dict[str, Any], editor: User | None) -> None:
    """An invoice with a payment changes only by an Admin or Super Admin, with a
    reason, outside any bulk invoice, and not together with a payment."""
    if editor is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Financial details cannot be changed after a payment has been recorded",
        )
    if not is_invoice_approver(editor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an Admin or Super Admin can change an invoice that has a payment",
        )
    bulk = getattr(invoice, "bulk_invoice", None) if invoice.bulk_invoice_id else None
    if bulk is not None and getattr(bulk.status, "value", bulk.status) != "cancelled":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invoice {invoice.invoice_number} was billed in bulk invoice {bulk.bulk_number}, so its amounts cannot be changed",
        )
    if not str(update_data.get("edit_reason") or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Give the reason for changing an invoice that has a payment",
        )
    if update_data.get("amount_paid") is not None and _money(update_data["amount_paid"]) != _money(invoice.amount_paid):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Save the change to the invoice first, then record the payment",
        )


def ensure_financial_edit_allowed(invoice: Invoice, update_data: dict[str, Any], editor: User | None = None) -> None:
    """`editor` is the person editing in Billing; without one (an invoice rebuilt
    from its source) an invoice with a payment keeps its amounts."""
    _ensure_bulk_edit_allowed(invoice, update_data)
    if has_financial_edits(invoice, update_data) and invoice_has_payment(invoice):
        _ensure_paid_edit_allowed(invoice, update_data, editor)
    # An invoice from before the exemption keeps its tax, or has it lowered.
    if _money(update_data.get("tax_amount")) > _money(invoice.tax_amount) and invoice_is_tax_exempt(invoice):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This facility is tax exempt, so tax cannot be added to its invoice",
        )


def validate_requested_payment_status(
    invoice: Invoice,
    update_data: dict[str, Any],
    requested_paid: Decimal,
) -> None:
    requested_status = update_data.get("status")
    if hasattr(requested_status, "value"):
        requested_status = requested_status.value
    if requested_status == InvoiceStatus.PAID.value and requested_paid < _money(invoice.total_amount):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A paid invoice must have its full total recorded as paid",
        )
    if requested_status == InvoiceStatus.PARTIALLY_PAID.value and not (
        Decimal("0") < requested_paid < _money(invoice.total_amount)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A partially paid invoice must have a payment below its total",
        )
    if requested_status == InvoiceStatus.CANCELLED.value and _money(invoice.amount_paid) > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An invoice with recorded payments cannot be cancelled",
        )


def invalidate_invoice_approval(
    db: Session,
    invoice: Invoice,
    user: User,
    *,
    reason: str = "Invoice financial details changed",
) -> bool:
    if not invoice_requires_billing_approval(invoice):
        return False
    if invoice.billing_approval_status != BILLING_APPROVAL_APPROVED:
        return False
    invoice.billing_approval_status = BILLING_APPROVAL_PENDING
    invoice.approved_for_billing_by_id = None
    invoice.approved_for_billing_at = None
    invoice.approved_total_amount = None
    invoice.approval_invalidated_at = datetime.utcnow()

    # Keep the linked service request in step: an approved SR can no longer
    # claim approval once the invoice's approval is invalidated. An explicit
    # "not_approved" rejection is left untouched.
    service_request = getattr(invoice, "service_request", None)
    if service_request is not None and service_request.billing_status == "approved":
        service_request.billing_status = "pending"
    if getattr(invoice, "sales_quotation_id", None):
        # Authorization is consent for one exact approved balance. Financial
        # edits invalidate that consent so it can never drift to a new amount.
        from app.models.sales import SalesPaymentAuthorization

        (
            db.query(SalesPaymentAuthorization)
            .filter(
                SalesPaymentAuthorization.invoice_id == invoice.id,
                SalesPaymentAuthorization.status.in_(["requested", "submitted"]),
            )
            .update(
                {
                    SalesPaymentAuthorization.status: "invalidated",
                    SalesPaymentAuthorization.updated_at: datetime.utcnow(),
                },
                synchronize_session=False,
            )
        )
    add_invoice_transaction(
        db,
        invoice,
        "billing_approval_invalidated",
        invoice.total_amount,
        description=reason,
        user=user,
        reference_prefix="BIL",
    )
    return True


def approve_invoice_for_billing(db: Session, invoice: Invoice, user: User) -> None:
    if not invoice_requires_billing_approval(invoice):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Billing approval applies only to Service and Inspection invoices",
        )
    if not is_invoice_approver(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a super admin or admin can approve an invoice for billing",
        )
    if invoice.status == InvoiceStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A cancelled invoice cannot be approved for billing",
        )

    service_request = getattr(invoice, "service_request", None)
    # A reopened request's invoice waits to be updated. Approving it meant it
    # could be paid while the work was still changing: SR-000036 was reopened
    # unpaid on 23 Nov 2026, approved again in Billing and paid by card.
    if service_request is not None and getattr(service_request, "invoice_needs_revision", False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="{} was reopened. Complete it and update invoice {} before approving it.".format(
                service_request.request_number, invoice.invoice_number),
        )

    # Mirror the approval onto the linked service request so the Service Request
    # page and the Billing page always agree on the billing-approval state,
    # regardless of which screen the approval was made from. Runs even on the
    # already-approved fast path below, in case the two had drifted.
    if service_request is not None:
        service_request.billing_status = "approved"

    if (
        invoice.billing_approval_status == BILLING_APPROVAL_APPROVED
        and _money(invoice.approved_total_amount) == _money(invoice.total_amount)
    ):
        return

    invoice.billing_approval_status = BILLING_APPROVAL_APPROVED
    invoice.approved_for_billing_by_id = user.id
    invoice.approved_for_billing_at = datetime.utcnow()
    invoice.approved_total_amount = _money(invoice.total_amount)
    invoice.approval_invalidated_at = None
    invoice.updated_at = datetime.utcnow()
    add_invoice_transaction(
        db,
        invoice,
        "billing_approved",
        invoice.total_amount,
        description=f"Invoice {invoice.invoice_number} approved for billing",
        user=user,
        reference_prefix="BIL",
    )
