"""Sales and rental invoices: sending them, and paying them through a link.

As for a service or inspection invoice: an administrator with Billing edit
permission emails the invoice, or copies its link to send any other way.
Whoever holds the link can view that one invoice and pay its balance by card,
or report an ACH, MBMTS ACH or cheque payment for Billing to check, and
nothing else.

It is a second way to pay beside the quotation or agreement page, which stays
as it is. Not offered for an invoice paid another way: a lease-to-own invoice
(through its lease), a rental on automatic card charge (by its saved card),
or a direct sales invoice the customer has not signed yet (signed and paid on
its own page). One payment at a time on the invoice, whichever way it is paid.

A card payment is Billing's own, so a sales invoice's stock and a rental's
receipt are handled as for any payment. A link is made from the invoice and a
stored nonce with its own key, and found by its hash only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import secrets
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, object_session

from app.api.v1.endpoints.billing import charge_invoice_by_card
from app.api.v1.endpoints.service_invoice_portal import (
    EMAIL_PATTERN,
    LINK_LIFETIME,
    PublicSquarePaymentIn,
    _facility_users,
    _pending_reports,
    in_bulk_response,
)
from app.core.config import settings
from app.core.deps import get_current_user
from app.db.base import get_db
from app.models.invoice import Invoice, InvoiceStatus, InvoiceType
from app.models.user import User
from app.utils.bulk_invoice_lock import ensure_not_in_bulk
from app.utils.bulk_invoices import _generic_document, is_auto_charge_rental, is_lease_invoice
from app.utils.card_fee import card_charge
from app.utils.email import send_html_email
from app.utils.facility_access import require_facility_access
from app.utils.invoice_link_payments import link_payment_options, report_link_payment
from app.utils.logging import log_activity
from app.utils.notifications import create_notifications
from app.utils.payment_proofs import require_no_other_service_payment
from app.utils.permissions import has_module_permission
from app.utils.rate_limit import enforce_rate_limit, public_payment_identity
from app.utils.service_access import is_internal_service_user
from app.utils.square_payments import square_public_config

router = APIRouter()

Kind = Literal["sales", "rental"]
INVOICE_TYPE = {"sales": InvoiceType.SALES, "rental": InvoiceType.RENTAL}
LABEL = {"sales": "Sales", "rental": "Rental"}


def _money(value: Any) -> Decimal:
    return Decimal(str(value if value not in (None, "") else 0))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _link_token(kind: Kind, invoice_id: int, nonce: str) -> str:
    digest = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"{kind}-invoice-link:{invoice_id}:{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _issue_link(kind: Kind, invoice: Invoice) -> str:
    """The invoice's link: the one already sent while it is still valid, else a new one."""
    now = datetime.utcnow()
    if not invoice.public_link_nonce or not invoice.public_link_expires_at or invoice.public_link_expires_at <= now:
        invoice.public_link_nonce = secrets.token_urlsafe(32)
        invoice.public_link_hash = _token_hash(_link_token(kind, invoice.id, invoice.public_link_nonce))
    invoice.public_link_expires_at = now + LINK_LIFETIME
    invoice.public_link_sent_at = now
    token = _link_token(kind, invoice.id, invoice.public_link_nonce)
    return f"{settings.PUBLIC_APP_URL.rstrip('/')}/invoice/{kind}/{token}"


def link_blocked(invoice: Invoice) -> Optional[str]:
    """Why this invoice is paid another way, not through its own link; or None."""
    if is_lease_invoice(invoice):
        return "This lease-to-own invoice is paid through its lease."
    if is_auto_charge_rental(invoice):
        return "This invoice is paid automatically by the saved card on its rental agreement."
    quotation = invoice.sales_quotation
    if quotation is not None and (quotation.document_kind or "quotation") == "direct_invoice" and quotation.acceptance is None:
        return "The customer has not signed this invoice yet. It is signed and paid through the link sent from Sales."
    return None


def _customer_email(invoice: Invoice) -> Optional[str]:
    """The address on the agreement or quotation, else the invoice's own."""
    source = invoice.rental or invoice.sales_quotation
    return (getattr(source, "customer_email", None) if source is not None else None) or invoice.customer_email


def _staff_invoice(db: Session, kind: Kind, invoice_id: int, user: User, for_update: bool = False) -> Invoice:
    if not is_internal_service_user(user) or not has_module_permission(user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Only an administrator with Billing edit permission can send invoices")
    query = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.invoice_type == INVOICE_TYPE[kind])
    if for_update:
        query = query.with_for_update(of=Invoice)
    invoice = query.first()
    if not invoice:
        raise HTTPException(status_code=404, detail=f"{LABEL[kind]} invoice not found")
    if invoice.facility_id is not None:
        require_facility_access(db, user, invoice.facility_id)
    return invoice


# ---------------------------------------------------------------- signed in


def _share_options(db: Session, kind: Kind, invoice_id: int, user: User) -> dict[str, Any]:
    """Who an emailed invoice can go to: the customer's address, or one of the facility's users."""
    invoice = _staff_invoice(db, kind, invoice_id, user)
    return {
        "approved": True,
        "blocked": link_blocked(invoice),
        "recipients": [
            {"user_id": person.id, "name": person.full_name, "email": person.email}
            for person in _facility_users(db, invoice.facility_id)
        ],
        "suggested_email": _customer_email(invoice),
        "link_sent_at": invoice.public_link_sent_at,
    }


class ShareInvoiceIn(BaseModel):
    channel: Literal["email", "link"]
    recipient_user_id: Optional[int] = None
    email: Optional[str] = Field(default=None, max_length=320)


def _share(
    db: Session, kind: Kind, invoice_id: int, payload: ShareInvoiceIn, background_tasks: BackgroundTasks, user: User,
) -> dict[str, Any]:
    invoice = _staff_invoice(db, kind, invoice_id, user, for_update=True)
    # In a bulk invoice it is sent, and paid, as part of it.
    ensure_not_in_bulk(invoice)
    if invoice.status == InvoiceStatus.CANCELLED:
        raise HTTPException(status_code=409, detail="A cancelled invoice cannot be sent")
    if _money(invoice.balance_due) <= 0:
        raise HTTPException(status_code=409, detail="This invoice has no balance to pay")
    blocked = link_blocked(invoice)
    if blocked:
        raise HTTPException(status_code=409, detail=blocked)

    recipient_user: Optional[User] = None
    recipient_email: Optional[str] = None
    if payload.channel == "email":
        if payload.recipient_user_id is not None:
            recipient_user = next(
                (person for person in _facility_users(db, invoice.facility_id) if person.id == payload.recipient_user_id),
                None,
            )
            if not recipient_user:
                raise HTTPException(status_code=400, detail="Choose one of this facility's users to send the invoice to")
            recipient_email = recipient_user.email
        else:
            recipient_email = (payload.email or "").strip()
            if not EMAIL_PATTERN.match(recipient_email):
                raise HTTPException(status_code=400, detail="Enter a valid email address to send the invoice to")

    link = _issue_link(kind, invoice)
    if recipient_email:
        invoice.public_link_email = recipient_email
    log_activity(db, "invoices", invoice.id, "SHARED", user, {
        "invoice_number": invoice.invoice_number,
        "channel": payload.channel,
        "email": recipient_email,
    })
    if recipient_user:
        create_notifications(
            db,
            user_ids=[recipient_user.id],
            title=f"{LABEL[kind]} invoice received",
            message=f"Invoice {invoice.invoice_number} is ready to view and pay.",
            notification_type="billing",
            # Signed in, they open it in Billing; the secret link is not stored here.
            link_url=f"/billing?search={invoice.invoice_number}",
            actor_id=user.id,
        )
    expires = invoice.public_link_expires_at.strftime("%B %d, %Y")
    db.commit()
    if recipient_email:
        name = recipient_user.full_name if recipient_user else invoice.customer_name or "there"
        number = invoice.invoice_number
        background_tasks.add_task(
            send_html_email,
            [recipient_email],
            f"Invoice {number}",
            (
                f"<p>Hello {html.escape(name)},</p><p>{LABEL[kind]} invoice <strong>{html.escape(number)}</strong> is ready to view and pay.</p>"
                f"<p><a href=\"{html.escape(link)}\">View and pay invoice</a></p>"
                f"<p>You can pay by card, ACH, MBMTS ACH or cheque.</p>"
                f"<p>This secure link expires on {expires}.</p>"
            ),
            (
                f"Hello {name},\n\n"
                f"{LABEL[kind]} invoice {number} is ready to view and pay.\n{link}\n\n"
                f"You can pay by card, ACH, MBMTS ACH or cheque.\n\n"
                f"This link expires on {expires}."
            ),
        )
    return {"share_url": link, "channel": payload.channel, "email": recipient_email, "expires_at": invoice.public_link_expires_at}


@router.get("/sales-invoices/{invoice_id}/share-options")
def read_sales_share_options(invoice_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> Any:
    return _share_options(db, "sales", invoice_id, current_user)


@router.get("/rental-invoices/{invoice_id}/share-options")
def read_rental_share_options(invoice_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> Any:
    return _share_options(db, "rental", invoice_id, current_user)


@router.post("/sales-invoices/{invoice_id}/share")
def share_sales_invoice(
    invoice_id: int, payload: ShareInvoiceIn, background_tasks: BackgroundTasks,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
) -> Any:
    return _share(db, "sales", invoice_id, payload, background_tasks, current_user)


@router.post("/rental-invoices/{invoice_id}/share")
def share_rental_invoice(
    invoice_id: int, payload: ShareInvoiceIn, background_tasks: BackgroundTasks,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user),
) -> Any:
    return _share(db, "rental", invoice_id, payload, background_tasks, current_user)


# ---------------------------------------------------------------- through the link


def _invoice_by_token(db: Session, kind: Kind, token: str, for_update: bool = False) -> Invoice:
    query = db.query(Invoice).filter(
        Invoice.public_link_hash == _token_hash(token),
        Invoice.invoice_type == INVOICE_TYPE[kind],
    )
    if for_update:
        query = query.with_for_update(of=Invoice)
    invoice = query.first()
    if not invoice:
        raise HTTPException(status_code=404, detail="This invoice link is not valid")
    if not invoice.public_link_expires_at or invoice.public_link_expires_at <= datetime.utcnow():
        raise HTTPException(status_code=410, detail="This invoice link has expired. Please ask for a new one.")
    if invoice.status == InvoiceStatus.CANCELLED:
        raise HTTPException(status_code=410, detail="This invoice has been cancelled")
    return invoice


def _refuse_if_paid_another_way(invoice: Invoice) -> None:
    """An unpaid invoice that has come to be paid another way since its link was sent."""
    blocked = link_blocked(invoice)
    if blocked and _money(invoice.balance_due) > 0 and in_bulk_response(invoice) is None:
        raise HTTPException(status_code=409, detail=blocked)


def _public_response(invoice: Invoice) -> dict[str, Any]:
    in_bulk = in_bulk_response(invoice)
    if in_bulk is not None:
        return in_bulk
    db = object_session(invoice)
    square = square_public_config()
    balance = max(_money(invoice.balance_due), Decimal("0"))
    pending = _pending_reports(db, invoice)
    return {
        "state": "paid" if balance <= 0 else "payable",
        "invoice_number": invoice.invoice_number,
        "balance_due": f"{balance:.2f}",
        "payer_name": invoice.customer_name or (invoice.facility.contact_person if invoice.facility else None),
        "payer_email": invoice.public_link_email or _customer_email(invoice),
        # The invoice as Billing prints it, and as a bulk invoice's link already shows it.
        "document": _generic_document(invoice),
        "pending_reports": pending,
        "can_pay": balance > 0 and bool(square.get("enabled")) and not pending,
        "square_payment": square,
        "card_fee_amount": f"{_money(invoice.card_fee_amount):.2f}",
        **card_charge(balance).as_dict(),
        **link_payment_options(db, invoice),
    }


def _read(db: Session, kind: Kind, token: str) -> dict[str, Any]:
    invoice = _invoice_by_token(db, kind, token)
    _refuse_if_paid_another_way(invoice)
    return _public_response(invoice)


def _pay(db: Session, kind: Kind, token: str, payload: PublicSquarePaymentIn, request: Request) -> dict[str, Any]:
    enforce_rate_limit(
        bucket=f"public-{kind}-card-payment",
        identity=public_payment_identity(request, token),
        limit=8,
        window_seconds=600,
    )
    invoice = _invoice_by_token(db, kind, token, for_update=True)
    if invoice.status == InvoiceStatus.PAID or _money(invoice.balance_due) <= 0:
        # Paid already: a retry after a dropped connection sees it paid.
        return _public_response(invoice)
    _refuse_if_paid_another_way(invoice)
    ensure_not_in_bulk(invoice)
    require_no_other_service_payment(db, invoice)
    charge = card_charge(invoice.balance_due)
    if payload.charge_amount is None or _money(payload.charge_amount).quantize(Decimal("0.01")) != charge.total:
        raise HTTPException(
            status_code=409,
            detail=f"The amount due has changed to ${charge.total:.2f}. Review it and pay again.",
        )
    invoice = charge_invoice_by_card(
        db, invoice, charge,
        source_id=payload.source_id,
        idempotency_key=payload.idempotency_key,
        payer=payload.payer_name.strip(),
        actor=None,
        receipt_recipients=[address for address in {_customer_email(invoice), invoice.public_link_email} if address] or None,
    )
    return _public_response(invoice)


async def _report(
    db: Session, kind: Kind, token: str, request: Request, *, payment_method: str, amount: str, payer_name: str,
    payer_email: Optional[str], reference_number: Optional[str], notes: Optional[str], proof_file: Optional[UploadFile],
) -> dict[str, Any]:
    enforce_rate_limit(
        bucket="public-invoice-payment-proof",
        identity=public_payment_identity(request, token),
        limit=10,
        window_seconds=600,
    )

    def load() -> Invoice:
        invoice = _invoice_by_token(db, kind, token, for_update=True)
        _refuse_if_paid_another_way(invoice)
        return invoice

    return await report_link_payment(
        db,
        load_invoice=load,
        respond=_public_response,
        payment_method=payment_method,
        amount=amount,
        payer_name=payer_name,
        payer_email=payer_email,
        reference=reference_number,
        notes=notes,
        proof_file=proof_file,
    )


@router.get("/public/sales-invoices/{token}")
def read_public_sales_invoice(token: str, db: Session = Depends(get_db)) -> Any:
    return _read(db, "sales", token)


@router.get("/public/rental-invoices/{token}")
def read_public_rental_invoice(token: str, db: Session = Depends(get_db)) -> Any:
    return _read(db, "rental", token)


@router.post("/public/sales-invoices/{token}/square-payment")
def pay_public_sales_invoice(token: str, payload: PublicSquarePaymentIn, request: Request, db: Session = Depends(get_db)) -> Any:
    return _pay(db, "sales", token, payload, request)


@router.post("/public/rental-invoices/{token}/square-payment")
def pay_public_rental_invoice(token: str, payload: PublicSquarePaymentIn, request: Request, db: Session = Depends(get_db)) -> Any:
    return _pay(db, "rental", token, payload, request)


@router.post("/public/sales-invoices/{token}/payment-proof")
async def report_public_sales_invoice_payment(
    token: str,
    request: Request,
    payment_method: str = Form(...),
    amount: str = Form(...),
    payer_name: str = Form(...),
    payer_email: Optional[str] = Form(None),
    reference_number: Optional[str] = Form(None),
    notes: Optional[str] = Form(None),
    proof_file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
) -> Any:
    """An ACH, MBMTS ACH or cheque payment, for Billing to check before it counts."""
    return await _report(
        db, "sales", token, request, payment_method=payment_method, amount=amount, payer_name=payer_name,
        payer_email=payer_email, reference_number=reference_number, notes=notes, proof_file=proof_file,
    )


@router.post("/public/rental-invoices/{token}/payment-proof")
async def report_public_rental_invoice_payment(
    token: str,
    request: Request,
    payment_method: str = Form(...),
    amount: str = Form(...),
    payer_name: str = Form(...),
    payer_email: Optional[str] = Form(None),
    reference_number: Optional[str] = Form(None),
    notes: Optional[str] = Form(None),
    proof_file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
) -> Any:
    """An ACH, MBMTS ACH or cheque payment, for Billing to check before it counts."""
    return await _report(
        db, "rental", token, request, payment_method=payment_method, amount=amount, payer_name=payer_name,
        payer_email=payer_email, reference_number=reference_number, notes=notes, proof_file=proof_file,
    )
