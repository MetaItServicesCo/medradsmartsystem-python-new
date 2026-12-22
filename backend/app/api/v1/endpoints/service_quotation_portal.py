"""Service quotations: sending them, and paying them through a link.

As for an invoice: an administrator with Billing edit permission emails the
quotation to one of the facility's users (any address when it has none), or
copies its link to send any other way. Whoever holds the link can view that one
quotation and pay its balance, or part of it, by card, or report an ACH, MBMTS
ACH or cheque payment for Billing to check, and nothing else.

Only once it is authorized, in the app or by phone: it is sent only then, and
paid only while its authorization stands. One payment at a time, whichever way
it is paid. A link payment is the quotation's own, recorded as a signed-in one
is, with the payer's name in place of an account.

A link is made from the quotation and a stored nonce with its own key, and
found by its hash only.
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
from sqlalchemy.orm import Session, joinedload, object_session, selectinload
from sqlalchemy.orm.attributes import flag_modified

from app.api.v1.endpoints.service_invoice_portal import EMAIL_PATTERN, LINK_LIFETIME, PublicSquarePaymentIn, _facility_users
from app.api.v1.endpoints.service_requests import (
    LinkPayer,
    _append_quotation_ledger,
    _quotation_remaining,
    take_quotation_card_payment,
)
from app.core.config import settings
from app.core.deps import get_current_user
from app.db.base import get_db
from app.models.invoice import PaymentProof
from app.models.payment_operation import PaymentOperation
from app.models.service_request import ServiceRequestQuotation
from app.models.user import User
from app.utils.card_fee import card_charge, requested_card_charge
from app.utils.email import send_html_email
from app.utils.facility_access import require_facility_access
from app.utils.invoice_link_payments import LINK_METHODS, METHOD_LABELS, report_link_payment
from app.utils.notifications import create_notifications, notify_admins
from app.utils.payment_proofs import (
    PAYMENT_LINK,
    SERVICE_CARD_IN_PROGRESS,
    SERVICE_PAYMENT_IN_REVIEW,
    delete_payment_proof_file,
    store_encrypted_payment_proof,
)
from app.utils.permissions import has_module_permission
from app.utils.rate_limit import enforce_rate_limit, public_payment_identity
from app.utils.service_access import is_internal_service_user
from app.utils.square_payments import square_public_config

router = APIRouter()

PAYABLE = {"authorized", "partially_paid"}
CARD_OPERATION = "square_quotation_payment"


def _money(value: Any) -> Decimal:
    return Decimal(str(value if value not in (None, "") else 0)).quantize(Decimal("0.01"))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _link_token(quotation_id: int, nonce: str) -> str:
    digest = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"service-quotation-link:{quotation_id}:{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _issue_link(quotation: ServiceRequestQuotation) -> str:
    """The quotation's link: the one already sent while it is still valid, else a new one."""
    now = datetime.utcnow()
    if not quotation.public_link_nonce or not quotation.public_link_expires_at or quotation.public_link_expires_at <= now:
        quotation.public_link_nonce = secrets.token_urlsafe(32)
        quotation.public_link_hash = _token_hash(_link_token(quotation.id, quotation.public_link_nonce))
    quotation.public_link_expires_at = now + LINK_LIFETIME
    quotation.public_link_sent_at = now
    token = _link_token(quotation.id, quotation.public_link_nonce)
    return f"{settings.PUBLIC_APP_URL.rstrip('/')}/service-quotation/{token}"


def _authorized(quotation: ServiceRequestQuotation) -> bool:
    """Authorized, and the authorization still covers the quotation as it is now."""
    if quotation.status not in PAYABLE:
        return False
    authorization = next((item for item in quotation.authorizations or [] if item.status == "authorized"), None)
    return authorization is not None and _money(authorization.authorized_amount) == _money(quotation.amount)


def _pending(db: Session, quotation: ServiceRequestQuotation, *, except_key: Optional[str] = None) -> Optional[str]:
    """Why no other payment can be made now, or None."""
    if (
        db.query(PaymentProof.id)
        .filter(PaymentProof.service_quotation_id == quotation.id, PaymentProof.status == "pending_verification")
        .first()
    ):
        return SERVICE_PAYMENT_IN_REVIEW
    card = db.query(PaymentOperation.id).filter(
        PaymentOperation.quotation_id == quotation.id,
        PaymentOperation.operation_type == CARD_OPERATION,
        PaymentOperation.status.in_(["processing", "unknown"]),
    )
    if except_key:
        card = card.filter(PaymentOperation.idempotency_key != except_key)
    return SERVICE_CARD_IN_PROGRESS if card.first() else None


def _options():
    return (
        joinedload(ServiceRequestQuotation.service_request),
        selectinload(ServiceRequestQuotation.authorizations),
        selectinload(ServiceRequestQuotation.payments),
    )


def _staff_quotation(db: Session, quotation_id: int, user: User, for_update: bool = False) -> ServiceRequestQuotation:
    if not is_internal_service_user(user) or not has_module_permission(user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Only an administrator with Billing edit permission can send quotations")
    query = db.query(ServiceRequestQuotation).options(*_options()).filter(ServiceRequestQuotation.id == quotation_id)
    if for_update:
        query = query.populate_existing().with_for_update(of=ServiceRequestQuotation)
    quotation = query.first()
    if not quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    require_facility_access(db, user, quotation.service_request.facility_id)
    return quotation


# ---------------------------------------------------------------- signed in


@router.get("/service-quotations/{quotation_id}/share-options")
def read_share_options(
    quotation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Who an emailed quotation would go to: the facility's users to confirm, the
    requester first; or none, in which case the sender is asked for an address."""
    quotation = _staff_quotation(db, quotation_id, current_user)
    sr = quotation.service_request
    users = _facility_users(db, sr.facility_id)
    users.sort(key=lambda user: user.id != sr.requester_id)
    return {
        "approved": _authorized(quotation),
        "blocked": None if _authorized(quotation) else "Authorize this quotation before sending it",
        "recipients": [{"user_id": user.id, "name": user.full_name, "email": user.email} for user in users],
        "suggested_email": sr.facility.email if sr.facility else None,
        "link_sent_at": quotation.public_link_sent_at,
    }


class ShareQuotationIn(BaseModel):
    channel: Literal["email", "link"]
    recipient_user_id: Optional[int] = None
    email: Optional[str] = Field(default=None, max_length=320)


@router.post("/service-quotations/{quotation_id}/share")
def share_service_quotation(
    quotation_id: int,
    payload: ShareQuotationIn,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    quotation = _staff_quotation(db, quotation_id, current_user, for_update=True)
    if not _authorized(quotation):
        raise HTTPException(status_code=409, detail="Authorize this quotation before sending it")
    if _quotation_remaining(quotation) <= 0:
        raise HTTPException(status_code=409, detail="This quotation has no balance to pay")

    sr = quotation.service_request
    recipient_user: Optional[User] = None
    recipient_email: Optional[str] = None
    if payload.channel == "email":
        users = _facility_users(db, sr.facility_id)
        if users:
            # The facility has users: it goes to one of them, as confirmed.
            recipient_user = next((user for user in users if user.id == payload.recipient_user_id), None)
            if not recipient_user:
                raise HTTPException(status_code=400, detail="Choose one of this facility's users to send the quotation to")
            recipient_email = recipient_user.email
        else:
            recipient_email = (payload.email or "").strip()
            if not EMAIL_PATTERN.match(recipient_email):
                raise HTTPException(status_code=400, detail="Enter a valid email address to send the quotation to")

    link = _issue_link(quotation)
    if recipient_email:
        quotation.public_link_email = recipient_email
    number = quotation.quotation_number or f"Q-{quotation.id}"
    history = list(sr.history or [])
    history.append({
        "timestamp": datetime.utcnow().isoformat(),
        "action": "service_quotation_shared",
        "user_id": current_user.id,
        "user": current_user.full_name or current_user.username,
        "changes": {"quotation_number": number, "channel": payload.channel, "email": recipient_email},
    })
    sr.history = history
    flag_modified(sr, "history")
    if recipient_user:
        create_notifications(
            db,
            user_ids=[recipient_user.id],
            title="Service quotation received",
            message=f"Quotation {number} is ready to view and pay.",
            notification_type="billing",
            # Signed in, they open it in Billing; the secret link is not stored here.
            link_url=f"/billing?search={number}",
            actor_id=current_user.id,
        )
    expires = quotation.public_link_expires_at.strftime("%B %d, %Y")
    db.commit()
    if recipient_email:
        name = recipient_user.full_name if recipient_user else (sr.facility.name if sr.facility else None) or "there"
        background_tasks.add_task(
            send_html_email,
            [recipient_email],
            f"Quotation {number}",
            (
                f"<p>Hello {html.escape(name)},</p><p>Service quotation <strong>{html.escape(number)}</strong> is ready to view and pay.</p>"
                f"<p><a href=\"{html.escape(link)}\">View and pay quotation</a></p>"
                f"<p>You can pay by card, ACH, MBMTS ACH or cheque.</p>"
                f"<p>This secure link expires on {expires}.</p>"
            ),
            (
                f"Hello {name},\n\n"
                f"Service quotation {number} is ready to view and pay.\n{link}\n\n"
                f"You can pay by card, ACH, MBMTS ACH or cheque.\n\n"
                f"This link expires on {expires}."
            ),
        )
    return {"share_url": link, "channel": payload.channel, "email": recipient_email, "expires_at": quotation.public_link_expires_at}


# ---------------------------------------------------------------- through the link


def _quotation_by_token(db: Session, token: str, for_update: bool = False) -> ServiceRequestQuotation:
    query = db.query(ServiceRequestQuotation).options(*_options()).filter(
        ServiceRequestQuotation.public_link_hash == _token_hash(token),
    )
    if for_update:
        query = query.populate_existing().with_for_update(of=ServiceRequestQuotation)
    quotation = query.first()
    if not quotation:
        raise HTTPException(status_code=404, detail="This quotation link is not valid")
    if not quotation.public_link_expires_at or quotation.public_link_expires_at <= datetime.utcnow():
        raise HTTPException(status_code=410, detail="This quotation link has expired. Please ask for a new one.")
    if quotation.status == "included_in_invoice":
        raise HTTPException(status_code=410, detail="This quotation is now part of an invoice. Please pay it through the invoice.")
    if quotation.status in {"cancelled", "rejected"}:
        raise HTTPException(status_code=410, detail=f"This quotation has been {quotation.status}")
    return quotation


def _document(quotation: ServiceRequestQuotation) -> dict[str, Any]:
    """The quotation with the fields Billing prints it from."""
    sr = quotation.service_request
    completed = [payment for payment in quotation.payments or [] if payment.status == "completed"]
    paid = sum((_money(payment.amount) for payment in completed), Decimal("0"))
    # Card fees were charged on top, so they show as on an invoice: in the total and in what was paid.
    card_fee = sum((_money(payment.card_fee_amount) for payment in completed), Decimal("0"))
    return {
        "quotation_number": quotation.quotation_number or f"Q-{quotation.id}",
        "request_number": sr.request_number if sr else None,
        "facility_name": sr.facility.name if sr and sr.facility else None,
        "description": quotation.description,
        "notes": (quotation.notes or "").strip() or None,
        "subtotal": f"{_money(quotation.subtotal):.2f}",
        "tax_amount": f"{_money(quotation.tax_amount):.2f}",
        "card_fee_amount": f"{card_fee:.2f}",
        "total_amount": f"{_money(quotation.amount) + card_fee:.2f}",
        "amount_paid": f"{paid + card_fee:.2f}",
        "balance_due": f"{_quotation_remaining(quotation):.2f}",
        "status": quotation.status,
        "created_at": quotation.created_at,
        "line_items": [
            {
                "item_type": item.item_type,
                "description": item.description,
                "quantity": f"{_money(item.quantity)}",
                "unit_price": f"{_money(item.unit_price):.2f}",
                "total": f"{_money(item.total):.2f}",
                "no_tax": bool(item.no_tax),
            }
            for item in quotation.line_items or []
        ],
    }


def _public_response(quotation: ServiceRequestQuotation) -> dict[str, Any]:
    db = object_session(quotation)
    balance = _quotation_remaining(quotation)
    number = quotation.quotation_number or f"Q-{quotation.id}"
    sr = quotation.service_request
    payer_email = quotation.public_link_email or (sr.facility.email if sr and sr.facility else None)
    if balance > 0 and not _authorized(quotation):
        # Its authorization was withdrawn or the quotation changed: nothing is paid until it is authorized again.
        return {
            "state": "under_review", "invoice_number": number, "document": None, "can_pay": False,
            "square_payment": None, "can_report_payment": False, "other_methods": [],
        }
    square = square_public_config()
    pending = (
        db.query(PaymentProof)
        .filter(PaymentProof.service_quotation_id == quotation.id, PaymentProof.status == "pending_verification")
        .count()
    )
    return {
        "state": "paid" if balance <= 0 else "payable",
        "invoice_number": number,
        "balance_due": f"{balance:.2f}",
        "payer_name": sr.facility.contact_person if sr and sr.facility else None,
        "payer_email": payer_email,
        "document": _document(quotation),
        "pending_reports": pending,
        "can_pay": balance > 0 and bool(square.get("enabled")) and not pending,
        "square_payment": square,
        "card_fee_amount": "0.00",
        **card_charge(balance).as_dict(),
        "other_methods": [{"value": method, "label": METHOD_LABELS[method]} for method in LINK_METHODS],
        "can_report_payment": balance > 0 and _pending(db, quotation) is None,
    }


@router.get("/public/service-quotations/{token}")
def read_public_service_quotation(token: str, db: Session = Depends(get_db)) -> Any:
    return _public_response(_quotation_by_token(db, token))


@router.post("/public/service-quotations/{token}/square-payment")
def pay_public_service_quotation(
    token: str, payload: PublicSquarePaymentIn, request: Request, db: Session = Depends(get_db),
) -> Any:
    enforce_rate_limit(
        bucket="public-service-quotation-card-payment",
        identity=public_payment_identity(request, token),
        limit=8,
        window_seconds=600,
    )
    quotation = _quotation_by_token(db, token)
    if _quotation_remaining(quotation) <= 0:
        # Paid already: a retry after a dropped connection sees it paid.
        return _public_response(quotation)
    blocked = _pending(db, quotation, except_key=payload.idempotency_key)
    if blocked:
        raise HTTPException(status_code=409, detail=blocked)
    quotation_id = quotation.id
    customer_email = quotation.public_link_email

    def load(for_update: bool) -> ServiceRequestQuotation:
        found = _quotation_by_token(db, token, for_update=for_update)
        if for_update and _pending(db, found, except_key=payload.idempotency_key) == SERVICE_PAYMENT_IN_REVIEW:
            raise HTTPException(status_code=409, detail=SERVICE_PAYMENT_IN_REVIEW)
        return found

    def price(remaining: Decimal):
        charge = requested_card_charge(remaining, payload.amount, payload.charge_amount)
        if payload.charge_amount is None:
            raise HTTPException(status_code=409, detail=f"The amount due has changed to ${charge.total:.2f}. Review it and pay again.")
        return charge

    return take_quotation_card_payment(
        db, quotation_id,
        source_id=payload.source_id,
        idempotency_key=payload.idempotency_key,
        payer=LinkPayer(full_name=payload.payer_name.strip()),
        load=load,
        price=price,
        customer_email=customer_email,
        respond=_public_response,
    )


def _record_proof(
    db: Session,
    *,
    load_invoice,
    respond,
    method: str,
    amount: Decimal,
    name: str,
    email: Optional[str],
    reference: Optional[str],
    note: Optional[str],
    data: Optional[bytes],
    mime_type: Optional[str],
    original_name: Optional[str],
    sha256: Optional[str],
) -> dict[str, Any]:
    """A reported payment of the quotation, waiting for Billing's review: as a signed-in one is."""
    quotation: ServiceRequestQuotation = load_invoice()
    if not _authorized(quotation):
        raise HTTPException(status_code=409, detail="This quotation is being updated and cannot be paid right now")
    balance = _quotation_remaining(quotation)
    if balance <= 0:
        raise HTTPException(status_code=409, detail="This quotation has no payable balance")
    if amount > balance:
        raise HTTPException(status_code=400, detail=f"The payment cannot be more than the balance, ${balance:.2f}")
    if sha256 and (
        db.query(PaymentProof.id)
        .filter(
            PaymentProof.service_quotation_id == quotation.id,
            PaymentProof.sha256 == sha256,
            PaymentProof.claimed_amount == amount,
            PaymentProof.status.in_(["pending_verification", "approved"]),
        )
        .first()
    ):
        # The same file and amount sent again (a double click, a retry): already received.
        return respond(quotation)
    blocked = _pending(db, quotation)
    if blocked:
        raise HTTPException(status_code=409, detail=blocked)

    number = quotation.quotation_number or f"Q-{quotation.id}"
    label = METHOD_LABELS[method]
    summary = "; ".join(part for part in [
        f"Sent through the quotation link by {name}" + (f" <{email}>" if email else ""),
        f"Reference {reference}" if reference else None,
        note,
    ] if part)
    stored_name = storage_backend = None
    if data is not None:
        stored_name, storage_backend = store_encrypted_payment_proof(data)
    proof = PaymentProof(
        service_quotation_id=quotation.id,
        submitted_by_id=None,
        submitted_via=PAYMENT_LINK,
        payer_name=name,
        payer_email=email,
        payer_reference=reference,
        payment_method=method,
        claimed_amount=amount,
        notes=summary,
        original_filename=original_name,
        stored_filename=stored_name,
        storage_backend=storage_backend or "none",
        mime_type=mime_type,
        file_size=len(data) if data is not None else None,
        sha256=sha256,
        status="pending_verification",
        # A document is read in the background; a reference number alone has nothing to read.
        extraction_status="queued" if data is not None else "not_applicable",
        extraction_next_attempt_at=datetime.utcnow() if data is not None else None,
        extracted_data={},
        mismatch_flags=[],
        requires_manual_review=True,
    )
    try:
        db.add(proof)
        db.flush()
        _append_quotation_ledger(
            db,
            quotation,
            "payment_proof_submitted",
            LinkPayer(full_name=name),
            channel="payment_link",
            amount=amount,
            reference_number=f"PROOF-{proof.id}",
            details={"proof_id": proof.id, "payment_method": method, "status": proof.status, "payer_email": email},
        )
        notify_admins(
            db,
            title="Payment proof awaiting review",
            message=f"{number}: {label} for ${amount} sent through the quotation link by {name}",
            notification_type="billing",
            link_url=f"/billing?search={number}",
        )
        db.commit()
    except Exception:
        db.rollback()
        if stored_name:
            delete_payment_proof_file(stored_name, storage_backend)
        raise
    db.refresh(quotation)
    return respond(quotation)


@router.post("/public/service-quotations/{token}/payment-proof")
async def report_public_service_quotation_payment(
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
    enforce_rate_limit(
        bucket="public-invoice-payment-proof",
        identity=public_payment_identity(request, token),
        limit=10,
        window_seconds=600,
    )
    return await report_link_payment(
        db,
        load_invoice=lambda: _quotation_by_token(db, token, for_update=True),
        respond=_public_response,
        payment_method=payment_method,
        amount=amount,
        payer_name=payer_name,
        payer_email=payer_email,
        reference=reference_number,
        notes=notes,
        proof_file=proof_file,
        record=_record_proof,
    )
