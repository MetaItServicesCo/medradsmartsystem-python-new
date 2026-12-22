"""Quotations for service and inspection work, sent to the customer by link.

Made by staff before there is any request: a facility or an outside customer,
lines typed as on a service request's quotation (part, labor or other, or a
type staff name such as "PM" or "Test"), taxed the same way - 8.25% on every
line but labor, none at all for a tax exempt facility or when staff tick No tax. Who may list, add, edit, delete and send them is the
"service-requests" or "inspections" row of the permission matrix, for staff
only (a Super Admin, or an Admin not bound to a facility).

Whoever holds a quotation's link can view that one quotation and save it as a
PDF, and nothing else. Deleting a quotation ends its link.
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

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.api.v1.endpoints.service_invoice_portal import EMAIL_PATTERN, LINK_LIFETIME, _facility_users
from app.core.config import settings
from app.core.deps import get_current_user
from app.db.base import get_db
from app.models.customer_quotation import QUOTATION_PREFIXES, CustomerQuotation
from app.models.facility import Facility
from app.models.user import User
from app.utils.email import send_html_email
from app.utils.list_search import contains_ci, normalize_list_search
from app.utils.logging import log_activity
from app.utils.numbering import assign_unique_number
from app.utils.permissions import has_module_permission
from app.utils.service_access import is_internal_service_user
from app.utils.service_tax import SERVICE_TAX_RATE, quotation_tax

router = APIRouter()

Kind = Literal["service", "inspection"]
MODULES = {"service": "service-requests", "inspection": "inspections"}
LABELS = {"service": "Service", "inspection": "Inspection"}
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
    }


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
    _apply(db, quotation, payload)
    quotation.updated_at = datetime.utcnow()
    log_activity(db, "customer_quotations", quotation.id, "UPDATE", current_user, {
        "quotation_number": quotation.quotation_number, "total_amount": str(quotation.total_amount),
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
                f"<p>You can save it as a PDF from that page.</p>"
                f"<p>This secure link expires on {expires}.</p>"
            ),
            (
                f"Hello {name},\n\n"
                f"Your {label} quotation {number} is ready to view.\n{link}\n\n"
                f"You can save it as a PDF from that page.\n\n"
                f"This link expires on {expires}."
            ),
        )
    return {"share_url": link, "channel": payload.channel, "email": recipient_email, "expires_at": quotation.public_link_expires_at}


# ---------------------------------------------------------------- through the link


@router.get("/public/customer-quotations/{token}")
def read_public_quotation(token: str, db: Session = Depends(get_db)) -> Any:
    quotation = (
        db.query(CustomerQuotation)
        .options(joinedload(CustomerQuotation.facility))
        .filter(CustomerQuotation.public_link_hash == _token_hash(token))
        .first()
    )
    if not quotation:
        raise HTTPException(status_code=404, detail="This quotation link is not valid")
    if not quotation.public_link_expires_at or quotation.public_link_expires_at <= datetime.utcnow():
        raise HTTPException(status_code=410, detail="This quotation link has expired. Please ask for a new one.")
    return _document(quotation)
