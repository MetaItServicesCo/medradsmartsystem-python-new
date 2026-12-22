"""Quotations for service and inspection work, sent to the customer by link.

Made by staff before there is any request: a facility or an outside customer,
lines typed as on a service request's quotation (part, labor or other, or a
type staff name such as "PM" or "Test"), taxed the same way - 8.25% on every
line but labor, none at all for a tax exempt facility or when staff tick No tax. Who may list, add, edit, delete and send them is the
"service-requests" or "inspections" row of the permission matrix, for staff
only (a Super Admin, or an Admin not bound to a facility).

Whoever holds a quotation's link can view that one quotation, save it as a
PDF, and accept it or ask for changes, giving a name and an email; staff who
can edit that kind of quotation are told. A quotation past its Valid until
date can no longer be accepted, only changes asked for. Once accepted it takes
no other answer. When staff change anything the customer sees, the answer is
cleared, so an acceptance is always of the quotation as it now reads.
Deleting a quotation ends its link.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import secrets
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.api.v1.endpoints.service_invoice_portal import EMAIL_PATTERN, LINK_LIFETIME, _facility_users
from app.core.config import settings
from app.core.deps import get_current_user
from app.db.base import get_db
from app.models.customer_quotation import QUOTATION_PREFIXES, CustomerQuotation
from app.models.facility import Facility
from app.models.user import User, UserRole
from app.utils.email import send_html_email
from app.utils.list_search import contains_ci, normalize_list_search
from app.utils.logging import log_activity
from app.utils.notifications import create_notifications
from app.utils.numbering import assign_unique_number
from app.utils.permissions import has_module_permission
from app.utils.rate_limit import enforce_rate_limit, public_payment_identity
from app.utils.service_access import is_internal_service_user
from app.utils.service_tax import SERVICE_TAX_RATE, quotation_tax

router = APIRouter()

Kind = Literal["service", "inspection"]
MODULES = {"service": "service-requests", "inspection": "inspections"}
LABELS = {"service": "Service", "inspection": "Inspection"}
# Where staff open each kind's quotations, and the bell's type for them.
PAGES = {"service": "/service-requests", "inspection": "/inspections"}
NOTICE_TYPES = {"service": "service_request", "inspection": "inspection"}
ACCEPTED, CHANGES_REQUESTED = "accepted", "changes_requested"
CENT = Decimal("0.01")


# ---------------------------------------------------------------- payloads


# The usual line types; any other is named by staff ("PM", "Test") and taxed as "other" is.
LINE_TYPES = ("part", "labor", "other")


class LineIn(BaseModel):
    item_type: str = Field(default="part", min_length=1, max_length=40)
    # A paragraph or a list, pasted as written: its line breaks are kept.
    description: str = Field(min_length=1, max_length=5000)
    quantity: Decimal = Field(gt=0, le=100000, decimal_places=2)
    unit_price: Decimal = Field(ge=0, le=10000000, decimal_places=2)
    # Staff took the tax off this line; labor is never taxed whatever this says.
    no_tax: bool = False


class QuotationIn(BaseModel):
    kind: Kind
    facility_id: Optional[int] = None
    customer_name: str = Field(min_length=1, max_length=200)
    customer_email: Optional[str] = Field(default=None, max_length=320)
    customer_phone: Optional[str] = Field(default=None, max_length=40)
    customer_address: Optional[str] = Field(default=None, max_length=2000)
    notes: Optional[str] = Field(default=None, max_length=5000)
    valid_until: Optional[date] = None
    no_tax: bool = False
    line_items: list[LineIn] = Field(min_length=1, max_length=200)


class ResponseIn(BaseModel):
    """The customer's answer through the link."""
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    # Asked for with changes; not taken with an acceptance.
    message: Optional[str] = Field(default=None, max_length=5000)


class ShareIn(BaseModel):
    channel: Literal["email", "link"]
    recipient_user_id: Optional[int] = None
    email: Optional[str] = Field(default=None, max_length=320)


# ---------------------------------------------------------------- helpers


def _money(value: Any) -> Decimal:
    return Decimal(str(value if value not in (None, "") else 0))


def _require(user: User, kind: str, action: str) -> None:
    if not is_internal_service_user(user) or not has_module_permission(user, MODULES[kind], action):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You do not have permission to {action} {LABELS[kind].lower()} quotations",
        )


def _get(db: Session, quotation_id: int, user: User, action: str) -> CustomerQuotation:
    quotation = (
        db.query(CustomerQuotation)
        .options(joinedload(CustomerQuotation.facility), joinedload(CustomerQuotation.created_by))
        .filter(CustomerQuotation.id == quotation_id)
        .first()
    )
    if not quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    _require(user, quotation.kind, action)
    return quotation


def _clean(value: Optional[str]) -> Optional[str]:
    return (value or "").strip() or None


def _apply(db: Session, quotation: CustomerQuotation, payload: QuotationIn) -> None:
    """Take the form's fields, then price the lines and tax them as saved."""
    facility = db.get(Facility, payload.facility_id) if payload.facility_id is not None else None
    if payload.facility_id is not None and facility is None:
        raise HTTPException(status_code=404, detail="Facility not found")
    email = _clean(payload.customer_email)
    if email and not EMAIL_PATTERN.match(email):
        raise HTTPException(status_code=400, detail="Enter a valid customer email address")
    name = _clean(payload.customer_name)
    if not name:
        raise HTTPException(status_code=400, detail="Enter the customer name")
    lines = []
    for line in payload.line_items:
        description = line.description.strip()
        if not description:
            raise HTTPException(status_code=400, detail="Every line needs a description")
        item_type = " ".join(line.item_type.split())
        if not item_type:
            raise HTTPException(status_code=400, detail="Every line needs a type")
        # "Labor" in any case is labor, so it is never taxed by a spelling.
        if item_type.lower() in LINE_TYPES:
            item_type = item_type.lower()
        quantity = line.quantity.quantize(CENT)
        unit_price = line.unit_price.quantize(CENT)
        lines.append({
            "item_type": item_type,
            "description": description,
            "quantity": str(quantity),
            "unit_price": str(unit_price),
            "total": str((quantity * unit_price).quantize(CENT, rounding=ROUND_HALF_UP)),
            # Kept only where it matters, so labor never carries it.
            **({"no_tax": True} if line.no_tax and item_type.lower() != "labor" else {}),
        })
    quotation.facility_id = payload.facility_id
    quotation.customer_name = name
    quotation.customer_email = email
    quotation.customer_phone = _clean(payload.customer_phone)
    quotation.customer_address = _clean(payload.customer_address)
    quotation.notes = _clean(payload.notes)
    quotation.valid_until = payload.valid_until
    quotation.line_items = lines
    quotation.no_tax = payload.no_tax
    # Read here, not through the quotation: a new one is not in the session yet.
    exempt = payload.no_tax or bool(facility and facility.tax_exemption)
    subtotal, _taxable, tax = quotation_tax(lines, tax_exempt=exempt)
    quotation.subtotal = subtotal
    quotation.tax_rate = Decimal("0") if exempt else SERVICE_TAX_RATE
    quotation.tax_amount = tax
    quotation.total_amount = subtotal + tax


def _document(quotation: CustomerQuotation) -> dict[str, Any]:
    """What the customer sees: the quotation itself, nothing internal."""
    return {
        "quotation_number": quotation.quotation_number,
        "kind": quotation.kind,
        "facility_name": quotation.facility.name if quotation.facility else None,
        "customer_name": quotation.customer_name,
        "customer_email": quotation.customer_email,
        "customer_phone": quotation.customer_phone,
        "customer_address": quotation.customer_address,
        "notes": quotation.notes,
        "valid_until": quotation.valid_until,
        "issue_date": quotation.created_at,
        "line_items": quotation.line_items or [],
        "subtotal": f"{_money(quotation.subtotal):.2f}",
        "tax_rate": f"{_money(quotation.tax_rate):.2f}",
        "tax_exempt": quotation.facility is not None and bool(quotation.facility.tax_exemption),
        "no_tax": bool(quotation.no_tax),
        "tax_amount": f"{_money(quotation.tax_amount):.2f}",
        "total_amount": f"{_money(quotation.total_amount):.2f}",
        # Past its Valid until date: it can no longer be accepted.
        "expired": bool(quotation.valid_until and quotation.valid_until < date.today()),
        "response_status": quotation.response_status,
        "response_name": quotation.response_name,
        "response_message": quotation.response_message,
        "responded_at": quotation.responded_at,
    }


# What the customer agrees to: the document, less the answer itself and what is
# read through the facility (its id stands for those).
_NOT_TERMS = {"expired", "response_status", "response_name", "response_message", "responded_at", "facility_name", "tax_exempt"}


def _terms(quotation: CustomerQuotation) -> dict[str, Any]:
    terms = {key: value for key, value in _document(quotation).items() if key not in _NOT_TERMS}
    terms["facility_id"] = quotation.facility_id
    return terms


def _clear_response(quotation: CustomerQuotation) -> None:
    quotation.response_status = None
    quotation.response_name = None
    quotation.response_email = None
    quotation.response_message = None
    quotation.responded_at = None


def _response(quotation: CustomerQuotation) -> dict[str, Any]:
    return {
        **_document(quotation),
        "id": quotation.id,
        "facility_id": quotation.facility_id,
        "created_by_name": quotation.created_by.full_name if quotation.created_by else None,
        "created_at": quotation.created_at,
        "updated_at": quotation.updated_at,
        "link_sent_at": quotation.public_link_sent_at,
        "link_email": quotation.public_link_email,
        "response_email": quotation.response_email,
    }


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _link_token(quotation_id: int, nonce: str) -> str:
    digest = hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        f"customer-quotation-link:{quotation_id}:{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _issue_link(quotation: CustomerQuotation) -> str:
    """The quotation's link: the one already sent while it is still valid, else a new one."""
    now = datetime.utcnow()
    if not quotation.public_link_nonce or not quotation.public_link_expires_at or quotation.public_link_expires_at <= now:
        quotation.public_link_nonce = secrets.token_urlsafe(32)
        quotation.public_link_hash = _token_hash(_link_token(quotation.id, quotation.public_link_nonce))
    quotation.public_link_expires_at = now + LINK_LIFETIME
    quotation.public_link_sent_at = now
    token = _link_token(quotation.id, quotation.public_link_nonce)
    return f"{settings.PUBLIC_APP_URL.rstrip('/')}/quote/{token}"


# ---------------------------------------------------------------- signed in


@router.get("/customer-quotations/")
def list_quotations(
    kind: Kind,
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    _require(current_user, kind, "view")
    query = (
        db.query(CustomerQuotation)
        .outerjoin(Facility, Facility.id == CustomerQuotation.facility_id)
        .filter(CustomerQuotation.kind == kind)
    )
    term = normalize_list_search(search)
    if term:
        query = query.filter(or_(
            contains_ci(CustomerQuotation.quotation_number, term),
            contains_ci(CustomerQuotation.customer_name, term),
            contains_ci(CustomerQuotation.customer_email, term),
            contains_ci(Facility.name, term),
        ))
    total = query.count()
    items = (
        query.options(joinedload(CustomerQuotation.facility), joinedload(CustomerQuotation.created_by))
        .order_by(CustomerQuotation.created_at.desc(), CustomerQuotation.id.desc())
        .offset(skip).limit(limit).all()
    )
    return {"items": [_response(item) for item in items], "total": total}


@router.post("/customer-quotations/", status_code=status.HTTP_201_CREATED)
def create_quotation(
    payload: QuotationIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    _require(current_user, payload.kind, "add")
    quotation = CustomerQuotation(kind=payload.kind, created_by_id=current_user.id)
    _apply(db, quotation, payload)
    assign_unique_number(db, quotation, "quotation_number", prefix=QUOTATION_PREFIXES[payload.kind])
    log_activity(db, "customer_quotations", quotation.id, "CREATE", current_user, {
        "quotation_number": quotation.quotation_number, "total_amount": str(quotation.total_amount),
    })
    db.commit()
    return _response(_get(db, quotation.id, current_user, "add"))


@router.put("/customer-quotations/{quotation_id}")
def update_quotation(
    quotation_id: int,
    payload: QuotationIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    quotation = _get(db, quotation_id, current_user, "edit")
    if payload.kind != quotation.kind:
        raise HTTPException(status_code=400, detail="A quotation's kind cannot be changed")
    before = _terms(quotation)
    _apply(db, quotation, payload)
    quotation.updated_at = datetime.utcnow()
    # The customer answered the quotation as it read; changed, it waits for a new answer.
    cleared = quotation.response_status if quotation.response_status and _terms(quotation) != before else None
    if cleared:
        _clear_response(quotation)
    log_activity(db, "customer_quotations", quotation.id, "UPDATE", current_user, {
        "quotation_number": quotation.quotation_number, "total_amount": str(quotation.total_amount),
        **({"response_cleared": cleared} if cleared else {}),
    })
    db.commit()
    return _response(_get(db, quotation.id, current_user, "edit"))


@router.delete("/customer-quotations/{quotation_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_quotation(
    quotation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    quotation = _get(db, quotation_id, current_user, "delete")
    log_activity(db, "customer_quotations", quotation.id, "DELETE", current_user, {
        "quotation_number": quotation.quotation_number,
    })
    db.delete(quotation)
    db.commit()


@router.get("/customer-quotations/{quotation_id}/share-options")
def read_share_options(
    quotation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Who an emailed quotation can go to: the customer's own address, or one of the facility's users."""
    quotation = _get(db, quotation_id, current_user, "edit")
    return {
        "approved": True,
        "recipients": [
            {"user_id": user.id, "name": user.full_name, "email": user.email}
            for user in _facility_users(db, quotation.facility_id)
        ],
        "suggested_email": quotation.customer_email,
        "link_sent_at": quotation.public_link_sent_at,
    }


@router.post("/customer-quotations/{quotation_id}/share")
def share_quotation(
    quotation_id: int,
    payload: ShareIn,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    quotation = _get(db, quotation_id, current_user, "edit")
    recipient_user: Optional[User] = None
    recipient_email: Optional[str] = None
    if payload.channel == "email":
        if payload.recipient_user_id is not None:
            recipient_user = next(
                (user for user in _facility_users(db, quotation.facility_id) if user.id == payload.recipient_user_id),
                None,
            )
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
    log_activity(db, "customer_quotations", quotation.id, "SHARED", current_user, {
        "quotation_number": quotation.quotation_number, "channel": payload.channel, "email": recipient_email,
    })
    expires = quotation.public_link_expires_at.strftime("%B %d, %Y")
    db.commit()
    if recipient_email:
        name = recipient_user.full_name if recipient_user else quotation.customer_name or "there"
        number = quotation.quotation_number
        label = LABELS[quotation.kind].lower()
        background_tasks.add_task(
            send_html_email,
            [recipient_email],
            f"Quotation {number}",
            (
                f"<p>Hello {html.escape(name)},</p><p>Your {label} quotation <strong>{html.escape(number)}</strong> is ready to view.</p>"
                f"<p><a href=\"{html.escape(link)}\">View quotation</a></p>"
                f"<p>From that page you can accept it, ask for changes, or save it as a PDF.</p>"
                f"<p>This secure link expires on {expires}.</p>"
            ),
            (
                f"Hello {name},\n\n"
                f"Your {label} quotation {number} is ready to view.\n{link}\n\n"
                f"From that page you can accept it, ask for changes, or save it as a PDF.\n\n"
                f"This link expires on {expires}."
            ),
        )
    return {"share_url": link, "channel": payload.channel, "email": recipient_email, "expires_at": quotation.public_link_expires_at}


# ---------------------------------------------------------------- through the link


def _by_token(db: Session, token: str, *, for_update: bool = False) -> CustomerQuotation:
    query = db.query(CustomerQuotation).filter(CustomerQuotation.public_link_hash == _token_hash(token))
    if for_update:
        # One answer at a time: a second click waits, then sees the first.
        query = query.with_for_update()
    quotation = query.first()
    if not quotation:
        raise HTTPException(status_code=404, detail="This quotation link is not valid")
    if not quotation.public_link_expires_at or quotation.public_link_expires_at <= datetime.utcnow():
        raise HTTPException(status_code=410, detail="This quotation link has expired. Please ask for a new one.")
    return quotation


def _staff_to_tell(db: Session, quotation: CustomerQuotation) -> list[int]:
    """Staff who can edit this kind of quotation: they are the ones to act on an answer."""
    candidates = (
        db.query(User)
        .filter(User.is_active.is_(True), User.role.in_([UserRole.SUPERADMIN, UserRole.ADMIN]))
        .all()
    )
    return [
        user.id for user in candidates
        if is_internal_service_user(user) and has_module_permission(user, MODULES[quotation.kind], "edit")
    ]


def _answer(db: Session, request: Request, token: str, payload: ResponseIn, answer: str) -> dict[str, Any]:
    enforce_rate_limit(
        bucket="public-quotation-response",
        identity=public_payment_identity(request, token),
        limit=10,
        window_seconds=600,
        message="Too many attempts. Please wait a few minutes and try again.",
    )
    name = " ".join(payload.name.split())
    email = payload.email.strip()
    message = (payload.message or "").strip() or None
    if not name:
        raise HTTPException(status_code=400, detail="Enter your name")
    if not EMAIL_PATTERN.match(email):
        raise HTTPException(status_code=400, detail="Enter a valid email address")
    if answer == CHANGES_REQUESTED and not message:
        raise HTTPException(status_code=400, detail="Tell us what you would like changed")

    quotation = _by_token(db, token, for_update=True)
    if quotation.response_status == ACCEPTED:
        raise HTTPException(status_code=409, detail="This quotation has already been accepted. Please contact us to change it.")
    if answer == ACCEPTED and quotation.valid_until and quotation.valid_until < date.today():
        raise HTTPException(status_code=400, detail="This quotation has expired and can no longer be accepted. You can ask for changes instead.")

    quotation.response_status = answer
    quotation.response_name = name
    quotation.response_email = email
    quotation.response_message = message if answer == CHANGES_REQUESTED else None
    quotation.responded_at = datetime.utcnow()
    number = quotation.quotation_number
    log_activity(db, "customer_quotations", quotation.id, answer.upper(), None, {
        "quotation_number": number, "name": name, "email": email,
        "total_amount": str(quotation.total_amount), **({"message": message} if answer == CHANGES_REQUESTED else {}),
    })
    create_notifications(
        db,
        user_ids=_staff_to_tell(db, quotation),
        title=f"Quotation {number} accepted" if answer == ACCEPTED else f"Changes requested on quotation {number}",
        message=(
            f"{name} ({email}) accepted {LABELS[quotation.kind].lower()} quotation {number} for ${_money(quotation.total_amount):,.2f}."
            if answer == ACCEPTED else
            # The bell shows the start; the whole message is on the quotation.
            f"{name} ({email}) asked for changes to {LABELS[quotation.kind].lower()} quotation {number}: "
            + (message if len(message) <= 300 else message[:300].rstrip() + "...")
        ),
        notification_type=NOTICE_TYPES[quotation.kind],
        link_url=PAGES[quotation.kind],
    )
    db.commit()
    return _document(_by_token(db, token))


@router.get("/public/customer-quotations/{token}")
def read_public_quotation(token: str, db: Session = Depends(get_db)) -> Any:
    return _document(_by_token(db, token))


@router.post("/public/customer-quotations/{token}/accept")
def accept_public_quotation(token: str, payload: ResponseIn, request: Request, db: Session = Depends(get_db)) -> Any:
    return _answer(db, request, token, payload, ACCEPTED)


@router.post("/public/customer-quotations/{token}/request-changes")
def request_public_quotation_changes(token: str, payload: ResponseIn, request: Request, db: Session = Depends(get_db)) -> Any:
    return _answer(db, request, token, payload, CHANGES_REQUESTED)
