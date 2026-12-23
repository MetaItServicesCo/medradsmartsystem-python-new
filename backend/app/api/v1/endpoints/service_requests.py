import copy
import mimetypes
import os
import re
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Optional, Union
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Session, aliased, joinedload, selectinload
from sqlalchemy.orm.attributes import flag_modified

from app import crud
from app.core.deps import get_current_user
from app.utils.permission_deps import require_module_access
from app.utils.permissions import (
    acts_as_technician, also_assigned, assigned_only, has_module_permission, is_additional_technician,
)
from app.db.base import get_db
from app.models.user import User, UserRole
from app.models.user_facility import UserFacility
from app.models.service_request import (
    ServiceRequest, ServiceRequestStatus, Priority,
    ServiceRequestQuotation, QuotationLineItem, QuotationPayment,
    QuotationAuthorization, QuotationLedgerEntry,
)
from app.models.facility import Facility
from app.models.equipment import Equipment
from app.models.test_equipment import TestEquipment
from app.models.inventory import InventoryPart, InventoryTransaction
from app.models.invoice import Invoice, InvoiceStatus, InvoiceTransaction, InvoiceType, PaymentProof
from app.schemas.service_request import (
    ServiceRequestCreate, ServiceRequestUpdate,
    ServiceRequestResponse, ServiceRequestListResponse,
    ServiceRequestQuotationCreate, ServiceRequestQuotationUpdate,
    ServiceRequestQuotationResponse, ServiceRequestQuotationListResponse,
    QuotationPaymentCreate, QuotationPaymentResponse,
    QuotationAuthorizationRequestCreate, QuotationAuthorizationDecisionCreate,
    QuotationAuthorizationResponse,
    LineItemCreate, ServiceRequestNoteCreate, ServiceRequestClockOutCreate,
    ServiceRequestWorkSessionCreate, ServiceRequestWorkOrderAdditionCreate,
    ServiceRequestHoursCorrectionCreate,
)
from app.utils.notifications import create_notification, create_notifications, notify_admins
from app.utils.facility_access import (
    get_user_facility_ids, require_assignable_technician, require_facility_access,
    scope_query_to_user_facilities,
)
from app.utils.service_invoice_document import service_work_entries
from app.utils.service_charges import labor_breakdown
from app.utils.tax_exemption import is_tax_exempt
from app.utils.service_tax import (
    SERVICE_TAX_RATE,
    quotation_amount_before_tax,
    quotation_tax,
    service_invoice_taxable_amount,
    tax_on,
)
from app.utils.invoice_editing import compose_invoice_edit_notes, editable_labels, editable_line_items, editable_summary_rows, invoice_document_notes, parse_invoice_edit_metadata, strip_invoice_edit_metadata
from app.utils.invoice_ledger import add_invoice_transaction, record_invoice_created, record_invoice_edit, record_payment_delta, record_status_change, refund_response, transaction_response
from app.utils.paid_invoice_edit import finish_paid_edit, start_paid_edit
from app.utils.invoice_approval import (
    approval_response,
    approve_invoice_for_billing,
    ensure_financial_edit_allowed,
    has_financial_edits,
    invalidate_invoice_approval,
    is_facility_billing_user,
    is_invoice_approver,
    require_invoice_approved,
    require_invoice_payer,
    scope_invoice_approval_visibility,
    validate_requested_payment_status,
)
from app.utils.list_search import (
    contains_ci,
    normalize_list_search,
    parsed_date_bounds,
    predicates_for_field,
    value_contains_ci,
)
from app.utils.upload_security import protected_upload_path
from app.utils.payment_proofs import (
    REVIEWABLE_EXTRACTION_STATUSES,
    require_no_other_service_payment,
    card_claim_details,
    delete_payment_proof_file,
    new_card_claim,
    normalize_non_card_method,
    payment_proof_response,
    payment_proof_sha256,
    read_and_validate_payment_proof,
    store_encrypted_payment_proof,
)
from app.utils.rate_limit import enforce_rate_limit
from app.core.config import settings
from app.models.payment_operation import PaymentOperation
from app.utils.card_fee import CardCharge, card_charge, card_fee_label, remember_card_charge, succeeded_response
from app.utils.bulk_invoice_lock import locking_bulk
from app.utils.payment_idempotency import (
    get_or_create_operation,
    mark_operation_failed,
    mark_operation_succeeded,
    payment_fingerprint,
    replay_or_raise,
)
from app.utils.square_payments import (
    SquareConfigurationError,
    SquareRequestError,
    create_square_payment,
    minor_units_to_amount,
    square_public_config,
)

router = APIRouter(dependencies=[Depends(require_module_access("service-requests"))])

SERVICE_REQUEST_UPLOAD_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..",
    "..",
    "..",
    "..",
    "uploads",
    "service_request_images",
)
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
MAX_IMAGE_SIZE = 8 * 1024 * 1024


class ServicePaymentProofReview(BaseModel):
    notes: Optional[str] = None

# Allowed ordered transitions  (+ cancelled from any state)
SERVICE_WORKFLOW_STATUSES = [
    ServiceRequestStatus.IN_PROGRESS,
    ServiceRequestStatus.WAITING_ON_PARTS,
    ServiceRequestStatus.WAITING_FOR_APPROVAL,
    ServiceRequestStatus.WAITING_FOR_DEPOT_REPAIR,
    ServiceRequestStatus.WAITING_FOR_VENDOR_REPAIR,
    ServiceRequestStatus.COMPLETED,
]

VALID_TRANSITIONS = {
    ServiceRequestStatus.NEW: [ServiceRequestStatus.ASSIGNED, ServiceRequestStatus.CANCELLED],
    ServiceRequestStatus.ASSIGNED: [*SERVICE_WORKFLOW_STATUSES, ServiceRequestStatus.CANCELLED],
    ServiceRequestStatus.IN_PROGRESS: [*SERVICE_WORKFLOW_STATUSES, ServiceRequestStatus.CANCELLED],
    ServiceRequestStatus.WAITING_ON_PARTS: [*SERVICE_WORKFLOW_STATUSES, ServiceRequestStatus.CANCELLED],
    ServiceRequestStatus.WAITING_FOR_APPROVAL: [*SERVICE_WORKFLOW_STATUSES, ServiceRequestStatus.CANCELLED],
    ServiceRequestStatus.WAITING_FOR_DEPOT_REPAIR: [*SERVICE_WORKFLOW_STATUSES, ServiceRequestStatus.CANCELLED],
    ServiceRequestStatus.WAITING_FOR_VENDOR_REPAIR: [*SERVICE_WORKFLOW_STATUSES, ServiceRequestStatus.CANCELLED],
    ServiceRequestStatus.COMPLETED: [],   # terminal
    ServiceRequestStatus.CANCELLED: [],   # terminal
}


class ServiceInvoiceWorkEntryEdit(BaseModel):
    key: str = Field(max_length=120)
    diagnosis: Optional[str] = Field(default=None, max_length=5000)
    work_done: Optional[str] = Field(default=None, max_length=5000)
    # Left off the invoice by Billing; the work order keeps it.
    hidden: bool = False


class ServiceInvoiceCreate(BaseModel):
    include_quotations: bool = False
    quotation_ids: Optional[list[int]] = None
    # Left out, sales tax is worked out: 8.25% of the whole invoice but travel
    # when it includes a quotation, else none. An amount sent replaces it.
    tax_amount: Optional[Decimal] = Field(default=None, ge=0)
    discount_amount: Decimal = Decimal("0")
    due_date: Optional[date] = None
    payment_method: Optional[str] = None
    notes: Optional[str] = None
    travel_charges: Decimal = Decimal("0")
    labor_fee_override: Optional[Decimal] = None
    # Left out, the tier's Service Call Fee is charged; 0 leaves it off this invoice.
    service_call_fee: Optional[Decimal] = Field(default=None, ge=0)
    # The diagnosis and work done as the administrator worded them for this invoice.
    work_entries: Optional[list[ServiceInvoiceWorkEntryEdit]] = Field(default=None, max_length=500)


class ServiceInvoiceUpdate(BaseModel):
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    customer_phone: Optional[str] = None
    customer_address: Optional[str] = None
    subtotal: Optional[Decimal] = None
    tax_amount: Optional[Decimal] = None
    discount_amount: Optional[Decimal] = None
    total_amount: Optional[Decimal] = None
    amount_paid: Optional[Decimal] = None
    issue_date: Optional[date] = None
    due_date: Optional[date] = None
    status: Optional[InvoiceStatus] = None
    payment_method: Optional[str] = None
    notes: Optional[str] = None
    line_items: Optional[list[dict[str, Any]]] = None
    labels: Optional[dict[str, Any]] = None
    summary_rows: Optional[list[dict[str, Any]]] = None
    # The Notes box on the customer's copy and link; null on a sales invoice shows its quotation's.
    document_notes: Optional[str] = Field(default=None, max_length=5000)
    # Why an invoice with a payment is being changed; required for that change.
    edit_reason: Optional[str] = Field(default=None, max_length=2000)


def _money(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value))


def _service_labor_rate(sr: ServiceRequest) -> Decimal:
    tier = sr.equipment.tier if sr.equipment and sr.equipment.tier else None
    return Decimal(str(tier.labor_rate_per_hour or 0)) if tier else Decimal("0")


def _calculate_service_cost(sr: ServiceRequest) -> Decimal:
    hours = Decimal(str(sr.time_spent_hours or 0))
    return (hours * _service_labor_rate(sr)).quantize(Decimal("0.01"))


def _tier_service_call_fee(sr: ServiceRequest) -> Decimal:
    """Charged once per request on its invoice, on top of labour for the hours
    logged: with no hours, it is all the service bills."""
    tier = sr.equipment.tier if sr.equipment and sr.equipment.tier else None
    return Decimal(str(tier.service_call_fee or 0)).quantize(Decimal("0.01")) if tier else Decimal("0.00")


def _role_name(user: User) -> str:
    return user.role.value if hasattr(user.role, "value") else str(user.role)


SERVICE_CUSTOMER_ROLES = {
    UserRole.FACILITY_ADMIN,
    UserRole.FACILITY_MANAGER,
    UserRole.CLIENT,
    UserRole.EMPLOYEE,
}
CUSTOMER_EDITABLE_REQUEST_FIELDS = {
    "priority",
    "problem_description",
    "service_required",
    "preferred_datetime",
    "requested_by_name",
    "reference_number",
    "request_image_url",
}
CUSTOMER_PAYMENT_FIELDS = {"amount_paid", "status", "payment_method", "notes"}


# Shared with the assistant's write tools, which are a second way into the
# same records. Two copies of an authorization rule eventually disagree.
from app.utils.numbering import assign_unique_number  # noqa: E402
from app.utils.service_access import (  # noqa: E402
    can_work_on_service_request as _can_work_on_service,
    is_internal_service_user as _is_internal_service_user,
)


def _is_service_customer_user(user: User) -> bool:
    return (
        user.role in SERVICE_CUSTOMER_ROLES
        or (user.role == UserRole.ADMIN and user.facility_id is not None)
    )


def _can_self_authorize_quotation(user: User) -> bool:
    return user.role in {
        UserRole.FACILITY_ADMIN,
        UserRole.FACILITY_MANAGER,
        UserRole.CLIENT,
    } or (user.role == UserRole.ADMIN and user.facility_id is not None)


def _require_service_facility_access(
    db: Session,
    user: User,
    facility_id: Optional[int],
) -> None:
    """Apply canonical and migrated facility-account scope to service data."""
    if _is_service_customer_user(user):
        if facility_id is None or facility_id not in get_user_facility_ids(db, user):
            raise HTTPException(status_code=403, detail="You do not have access to this facility")
        return
    require_facility_access(db, user, facility_id)


def _require_view_as_technician_or_requester(user: User, sr: ServiceRequest) -> None:
    """The per-request view rules for technicians and employees, in one place.

    Facility access is checked separately and first. A user also working as a
    technician may always open a job assigned to them; their own role's rules
    decide everything else.
    """
    assigned_to_user = sr.assigned_technician_id == user.id
    if assigned_only(user, "service-requests") and not assigned_to_user:
        raise HTTPException(status_code=403, detail="You can only view service requests assigned to you")
    if user.role == UserRole.EMPLOYEE and sr.requester_id != user.id:
        if not (also_assigned(user, "service-requests") and assigned_to_user):
            raise HTTPException(status_code=403, detail="You can only view service requests you submitted")


def _scope_service_query(query, facility_column, db: Session, user: User):
    if _is_service_customer_user(user):
        return query.filter(facility_column.in_(get_user_facility_ids(db, user)))
    return scope_query_to_user_facilities(query, facility_column, db, user)


def _authorize_service_request_update(
    user: User,
    service_request: ServiceRequest,
    update_data: dict[str, Any],
) -> None:
    """Enforce field-level service-request ownership and workflow boundaries."""
    if _is_internal_service_user(user):
        return

    if user.role == UserRole.TECHNICIAN:
        raise HTTPException(
            status_code=403,
            detail="Technicians must update service progress through a work session",
        )

    if not _is_service_customer_user(user):
        raise HTTPException(status_code=403, detail="Not authorized to update this service request")

    if service_request.requester_id != user.id:
        raise HTTPException(
            status_code=403,
            detail="Only the requester can change a submitted service request",
        )

    if service_request.status != ServiceRequestStatus.NEW:
        raise HTTPException(
            status_code=409,
            detail="This request is already being processed; contact the service team for changes",
        )

    submitted_fields = set(update_data)
    requested_status = update_data.get("status")
    if requested_status is not None:
        if requested_status != ServiceRequestStatus.CANCELLED.value:
            raise HTTPException(
                status_code=403,
                detail="Facility users cannot update operational service status",
            )
        submitted_fields.remove("status")

    disallowed_fields = submitted_fields - CUSTOMER_EDITABLE_REQUEST_FIELDS
    if disallowed_fields:
        raise HTTPException(
            status_code=403,
            detail=f"Facility users cannot update: {', '.join(sorted(disallowed_fields))}",
        )


def _authorization_dict(authorization: QuotationAuthorization) -> dict[str, Any]:
    return {
        **{column.name: getattr(authorization, column.name) for column in authorization.__table__.columns},
        "requested_by_name": authorization.requested_by.full_name if authorization.requested_by else None,
        "recorded_by_name": authorization.recorded_by.full_name if authorization.recorded_by else None,
    }


def _payment_dict(payment: QuotationPayment) -> dict[str, Any]:
    return {
        **{column.name: getattr(payment, column.name) for column in payment.__table__.columns},
        "paid_by_name": payment.created_by.full_name if payment.created_by else None,
    }


def _ledger_dict(entry: QuotationLedgerEntry) -> dict[str, Any]:
    return {column.name: getattr(entry, column.name) for column in entry.__table__.columns}


def _quotation_dict(quotation: ServiceRequestQuotation, *, include_ledger: bool = True) -> dict[str, Any]:
    data = {column.name: getattr(quotation, column.name) for column in quotation.__table__.columns}
    data["subtotal"] = quotation.subtotal
    data["line_items"] = [
        {column.name: getattr(item, column.name) for column in item.__table__.columns}
        for item in (quotation.line_items or [])
    ]
    data["payments"] = [_payment_dict(payment) for payment in (quotation.payments or [])]
    data["authorizations"] = (
        [_authorization_dict(authorization) for authorization in (quotation.authorizations or [])]
        if include_ledger else []
    )
    data["ledger_entries"] = (
        [_ledger_dict(entry) for entry in (quotation.ledger_entries or [])]
        if include_ledger else []
    )
    return data


def _append_quotation_ledger(
    db: Session,
    quotation: ServiceRequestQuotation,
    event_type: str,
    actor: User,
    *,
    channel: Optional[str] = None,
    amount: Optional[Decimal] = None,
    reference_number: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
) -> QuotationLedgerEntry:
    clean_details = {
        key: _history_value(value)
        for key, value in (details or {}).items()
    }
    entry = QuotationLedgerEntry(
        quotation_id=quotation.id,
        event_type=event_type,
        actor_id=actor.id,
        actor_name=actor.full_name or actor.username,
        actor_role=_role_name(actor),
        channel=channel,
        amount=amount,
        reference_number=reference_number,
        details=clean_details,
    )
    db.add(entry)

    service_request = quotation.service_request
    if service_request:
        history = list(service_request.history or [])
        history.append(_history_entry(f"quotation_{event_type}", actor, {
            "quotation_id": quotation.id,
            "quotation_number": quotation.quotation_number,
            "channel": channel,
            "amount": float(amount) if amount is not None else None,
            "reference_number": reference_number,
            **clean_details,
        }))
        service_request.history = history
        flag_modified(service_request, "history")
    return entry


def _facility_authorizer_user_ids(db: Session, service_request: ServiceRequest) -> list[int]:
    facility_ids = {service_request.facility_id}
    if service_request.facility and service_request.facility.parent_facility_id:
        facility_ids.add(service_request.facility.parent_facility_id)
    secondary_ids = db.query(UserFacility.user_id).filter(UserFacility.facility_id.in_(facility_ids))
    users = (
        db.query(User.id)
        .filter(
            User.is_active.is_(True),
            User.role.in_([UserRole.FACILITY_ADMIN, UserRole.FACILITY_MANAGER]),
            or_(User.facility_id.in_(facility_ids), User.id.in_(secondary_ids)),
        )
        .all()
    )
    return [user_id for (user_id,) in users]


def _latest_active_authorization(quotation: ServiceRequestQuotation) -> Optional[QuotationAuthorization]:
    return next(
        (
            authorization
            for authorization in (quotation.authorizations or [])
            if authorization.status in {"requested", "authorized"}
        ),
        None,
    )


def _enrich(
    sr: ServiceRequest,
    *,
    include_quotation_ledger: bool = False,
    include_quotations: bool = True,
) -> dict:
    """Convert ORM object to dict with denormalised display names."""
    data = {c.name: getattr(sr, c.name) for c in sr.__table__.columns}
    # Enums → plain strings
    if data.get("priority"):
        data["priority"] = data["priority"].value if hasattr(data["priority"], "value") else data["priority"]
    if data.get("status"):
        data["status"] = data["status"].value if hasattr(data["status"], "value") else data["status"]
    data["history"] = data.get("history") or []
    # Nested names
    data["facility_name"] = sr.facility.name if sr.facility else None
    data["equipment_name"] = f"{sr.equipment.make} {sr.equipment.model}" if sr.equipment else None
    data["equipment_asset_tag"] = sr.equipment.asset_tag if sr.equipment else None
    data["equipment_serial_number"] = sr.equipment.serial_number if sr.equipment else None
    data["equipment_description"] = sr.equipment.description if sr.equipment else None
    tier = sr.equipment.tier if sr.equipment and sr.equipment.tier else None
    data["tier_id"] = tier.id if tier else None
    data["tier_name"] = tier.name if tier else None
    data["tier_labor_rate_per_hour"] = tier.labor_rate_per_hour if tier else None
    data["tier_mileage_rate"] = tier.mileage_rate if tier else None
    data["tier_service_call_fee"] = tier.service_call_fee if tier else None
    # 0 for a tax exempt facility.
    data["service_tax_rate"] = Decimal("0") if is_tax_exempt(sr) else SERVICE_TAX_RATE
    data["calculated_service_cost"] = _calculate_service_cost(sr)
    # How the recorded cost was worked out (4.00 hrs × $175.00/hr), when it adds up.
    data["service_cost_breakdown"] = labor_breakdown(
        sr.time_spent_hours, _service_labor_rate(sr), sr.total_cost, adjusted=False,
    )
    data["requester_name"] = sr.requester.full_name if sr.requester else None
    data["technician_name"] = sr.assigned_technician.full_name if sr.assigned_technician else None
    # Quotations (multiple)
    data["quotations"] = []
    if include_quotations and sr.quotations:
        for q in sr.quotations:
            data["quotations"].append(_quotation_dict(q, include_ledger=include_quotation_ledger))
    return data


def _history_value(value: Any) -> Any:
    if hasattr(value, "value"):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _history_entry(action: str, user: User, changes: Optional[dict] = None) -> dict:
    return {
        "timestamp": datetime.utcnow().isoformat(),
        "action": action,
        "user_id": user.id,
        "user": user.full_name or user.username,
        "changes": changes or {},
    }


def _active_clock_session(sr: ServiceRequest) -> Optional[dict]:
    for entry in reversed(sr.history or []):
        action = entry.get("action")
        if action == "technician_clock_out":
            return None
        if action == "technician_clock_in":
            return entry
    return None


def _test_equipment_history_items(db: Session, test_equipment_ids: list[int]) -> list[dict[str, Any]]:
    ids = list(dict.fromkeys(test_equipment_ids or []))
    if not ids:
        return []
    equipment_rows = db.query(TestEquipment).filter(TestEquipment.id.in_(ids)).all()
    found_ids = {item.id for item in equipment_rows}
    missing_ids = [item_id for item_id in ids if item_id not in found_ids]
    if missing_ids:
        raise HTTPException(status_code=404, detail=f"Test equipment not found: {', '.join(map(str, missing_ids))}")
    equipment_by_id = {item.id: item for item in equipment_rows}
    return [
        {
            "id": item.id,
            "tem": item.tem,
            "mrf": item.mrf,
            "model": item.model,
            "serial_number": item.serial_number,
            "description": item.description,
            "asset": item.asset,
            "image_url": item.image_url,
        }
        for item in (equipment_by_id[item_id] for item_id in ids)
    ]


def _service_part_option(part: InventoryPart) -> dict[str, Any]:
    return {
        "id": part.id,
        "facility_id": part.facility_id,
        "part_number": part.part_number,
        "description": part.description,
        "part_type": part.part_type,
        "make": part.make,
        "model": part.model,
        "serial_number": part.serial_number,
        "batch_number": part.batch_number,
        "default_picture_url": part.default_picture_url,
        "unit_price": float(part.unit_price or 0),
        "quantity_on_hand": int(part.quantity_on_hand or 0),
        "reorder_level": int(part.reorder_level or 0),
        "status": part.status,
    }


def _consume_service_parts(
    db: Session,
    service_request: ServiceRequest,
    usages: list[Any],
    current_user: User,
    session_id: str,
    source: str = "Service work session",
) -> list[dict[str, Any]]:
    """Atomically issue facility stock and return immutable history snapshots."""
    quantities: dict[int, int] = {}
    for usage in usages or []:
        part_id = int(usage.part_id)
        quantities[part_id] = quantities.get(part_id, 0) + int(usage.quantity)
    if not quantities:
        return []

    part_ids = sorted(quantities)
    parts = (
        db.query(InventoryPart)
        .filter(InventoryPart.id.in_(part_ids))
        .order_by(InventoryPart.id.asc())
        .with_for_update()
        .all()
    )
    parts_by_id = {part.id: part for part in parts}
    missing_ids = [part_id for part_id in part_ids if part_id not in parts_by_id]
    if missing_ids:
        raise HTTPException(status_code=404, detail=f"Inventory parts not found: {', '.join(map(str, missing_ids))}")

    snapshots: list[dict[str, Any]] = []
    for part_id in part_ids:
        part = parts_by_id[part_id]
        quantity = quantities[part_id]
        if str(part.status or "").lower() != "active":
            raise HTTPException(status_code=400, detail=f"Part {part.part_number} is not active")
        available = int(part.quantity_on_hand or 0)
        if available < quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Insufficient stock for {part.part_number}. Available: {available}, requested: {quantity}",
            )

        part.quantity_on_hand = available - quantity
        transaction = InventoryTransaction(
            part_id=part.id,
            # Parts are global inventory. Record where they were consumed while
            # deducting stock from the single global part record.
            facility_id=service_request.facility_id,
            transaction_type="issuance",
            quantity=quantity,
            unit_cost=part.unit_price,
            balance_after=part.quantity_on_hand,
            authorization_reference=service_request.request_number,
            authorization_details=f"{source} {session_id}",
            notes=f"Used during service request {service_request.request_number}",
            created_by_id=current_user.id,
        )
        db.add(transaction)
        db.flush()
        snapshots.append({
            **_service_part_option(part),
            "quantity_used": quantity,
            "balance_after": int(part.quantity_on_hand or 0),
            "inventory_transaction_id": transaction.id,
        })

        if part.quantity_on_hand <= part.reorder_level:
            notify_admins(
                db,
                title="Low stock alert",
                message=f"{part.part_number} is at or below reorder level after use on {service_request.request_number}.",
                notification_type="inventory",
                link_url="/inventory",
                actor_id=current_user.id,
            )
    return snapshots


SERVICE_INVOICE_PREFIX = "INV-SERVICE-"


def _facility_billing_address(facility: Optional[Facility]) -> Optional[str]:
    if not facility:
        return None
    billing_parts = [
        facility.billing_street,
        facility.billing_suite,
        facility.billing_city,
        facility.billing_state,
        facility.billing_zip_code,
    ]
    billing_address = ", ".join([part for part in billing_parts if part])
    return billing_address or facility.address


def _parse_fee_notes(notes: Optional[str]) -> tuple[Optional[Decimal], Optional[Decimal], Optional[Decimal]]:
    """Parse __FEES__:labor=X,travel=Y,service_call=Z:: prefix. Returns
    (labor_override, travel_charges, service_call_fee). An invoice generated
    before the Service Call Fee was billed has none, and so bills none."""
    if not notes or not notes.startswith("__FEES__:"):
        return None, None, None
    fee_part, _, _ = notes[len("__FEES__:"):].partition("::")
    labor: Optional[Decimal] = None
    travel: Optional[Decimal] = None
    service_call: Optional[Decimal] = None
    for kv in fee_part.split(","):
        k, _, v = kv.partition("=")
        try:
            if k.strip() == "labor":
                labor = _money(v.strip())
            elif k.strip() == "travel":
                travel = _money(v.strip())
            elif k.strip() == "service_call":
                service_call = _money(v.strip())
        except Exception:
            pass
    return labor, travel, service_call


QUOTES_WITH_TAX = "quotes=with_tax"


def _quotes_with_tax(notes: Optional[str]) -> bool:
    """An invoice whose included quotations went on at their full amount, their
    tax included (every invoice issued or updated since). One issued before
    included them before their tax, and prints as it was issued."""
    if not notes or not notes.startswith("__FEES__:"):
        return False
    fee_part, _, _ = notes[len("__FEES__:"):].partition("::")
    return QUOTES_WITH_TAX in [part.strip() for part in fee_part.split(",")]


def _quotation_notes(quotations: list, *, numbered: bool) -> Optional[str]:
    """The quotations' notes, for the Notes box of the service invoice they go on:
    each under its number when there is more than one."""
    written = [(quotation.quotation_number, (quotation.notes or "").strip()) for quotation in quotations]
    written = [(number, text) for number, text in written if text]
    if not written:
        return None
    return "\n\n".join(f"{number}: {text}" if numbered else text for number, text in written)


def _quotation_invoice_amount(quotation: Any) -> Decimal:
    """What a quotation adds to a service invoice: its full amount, its own tax included."""
    return _money(quotation.amount).quantize(Decimal("0.01"))


def _strip_fee_prefix(notes: Optional[str]) -> Optional[str]:
    """Remove __FEES__:..:: prefix from stored notes before returning to client."""
    notes = strip_invoice_edit_metadata(notes)
    if not notes or not notes.startswith("__FEES__:"):
        return notes
    _, _, rest = notes.partition("::")
    return rest or None


def _service_invoice_line_items(invoice: Invoice) -> list[dict[str, Any]]:
    custom_rows = editable_line_items(invoice.notes)
    if custom_rows:
        return custom_rows
    sr = invoice.service_request
    if not sr:
        return []
    rows: list[dict[str, Any]] = []
    hours = _money(sr.time_spent_hours).quantize(Decimal("0.01"))
    labor_rate = _service_labor_rate(sr)
    labor_override, travel_override, service_call_fee = _parse_fee_notes(invoice.notes)
    labor_total = labor_override if labor_override is not None else _calculate_service_cost(sr)
    if service_call_fee is not None and service_call_fee > Decimal("0"):
        rows.append({
            "item_number": sr.request_number,
            "description": "Service Fee",
            "quantity": Decimal("1"),
            "unit_price": service_call_fee,
            "shipping_fee": Decimal("0"),
            "setup_fee": Decimal("0"),
            "condition": None,
            "total_amount": service_call_fee,
        })
    labor_row = {
        "item_number": sr.request_number,
        "description": f"Service labor - {sr.equipment.make} {sr.equipment.model}" if sr.equipment else "Service labor",
        "quantity": hours,
        "unit_price": labor_rate,
        "shipping_fee": Decimal("0"),
        "setup_fee": Decimal("0"),
        "condition": None,
        "total_amount": labor_total,
    }
    rows.append(labor_row)
    with_tax = _quotes_with_tax(invoice.notes)
    if travel_override is not None and travel_override > Decimal("0"):
        rows.append({
            "item_number": sr.request_number,
            "description": "Travel Charges",
            "quantity": Decimal("1"),
            "unit_price": travel_override,
            "shipping_fee": Decimal("0"),
            "setup_fee": Decimal("0"),
            "condition": None,
            "total_amount": travel_override,
        })

    for quotation in sr.quotations or []:
        if quotation.status != "included_in_invoice":
            continue
        if with_tax and _money(quotation.tax_amount) > 0:
            # On the invoice at its full amount, its tax in it: one line, no separate tax line.
            full_amount = _quotation_invoice_amount(quotation)
            rows.append({
                "item_number": quotation.quotation_number,
                "description": quotation.description or "Service quotation",
                "quantity": Decimal("1"),
                "unit_price": full_amount,
                "shipping_fee": Decimal("0"),
                "setup_fee": Decimal("0"),
                "condition": None,
                "total_amount": full_amount,
            })
        elif quotation.line_items:
            for line in quotation.line_items:
                rows.append({
                    "item_number": quotation.quotation_number,
                    "description": line.description,
                    "quantity": line.quantity,
                    "unit_price": line.unit_price,
                    "shipping_fee": Decimal("0"),
                    "setup_fee": Decimal("0"),
                    "condition": line.item_type,
                    "total_amount": line.total,
                })
        else:
            rows.append({
                "item_number": quotation.quotation_number,
                "description": quotation.description or "Service quotation",
                "quantity": Decimal("1"),
                "unit_price": quotation_amount_before_tax(quotation),
                "shipping_fee": Decimal("0"),
                "setup_fee": Decimal("0"),
                "condition": None,
                "total_amount": quotation_amount_before_tax(quotation),
            })
    # No hours and no labour charged: no hours line, unless it is all there is.
    # Invoices from before the Service Call Fee stay as they were issued.
    if service_call_fee is not None and hours <= Decimal("0") and labor_total <= Decimal("0") and len(rows) > 1:
        rows = [row for row in rows if row is not labor_row]
    return rows


def _service_invoice_paid_quotations(invoice: Invoice) -> list[dict[str, Any]]:
    sr = invoice.service_request
    if not sr:
        return []

    paid_rows: list[dict[str, Any]] = []
    for quotation in sr.quotations or []:
        if quotation.status != "paid":
            continue
        payments = list(quotation.payments or [])
        paid_amount = sum((_money(payment.amount) for payment in payments), Decimal("0")).quantize(Decimal("0.01"))
        if paid_amount <= Decimal("0"):
            continue
        latest_payment = max(
            payments,
            key=lambda payment: payment.paid_at or payment.created_at or datetime.min,
            default=None,
        )
        paid_rows.append({
            "id": quotation.id,
            "quotation_number": quotation.quotation_number,
            "description": quotation.description or "Service quotation",
            "amount": quotation.amount,
            "paid_amount": paid_amount,
            "paid_at": latest_payment.paid_at if latest_payment else None,
            "payment_method": latest_payment.payment_method if latest_payment else None,
            "reference_number": latest_payment.reference_number if latest_payment else None,
            "line_items": [
                {c.name: getattr(line, c.name) for c in line.__table__.columns}
                for line in (quotation.line_items or [])
            ],
        })

    return paid_rows


def _sync_last_session_timestamps(sr: ServiceRequest, new_total: Decimal) -> None:
    """When time_spent_hours is manually edited, backfill the last clock-out
    entry's clocked_out_at so history stays consistent with the corrected total."""
    history = list(sr.history or [])
    clock_outs = [(i, e) for i, e in enumerate(history) if e.get("action") == "technician_clock_out"]
    if not clock_outs:
        return
    last_idx, last_entry = clock_outs[-1]
    other_total = sum(
        Decimal(str(e.get("changes", {}).get("duration_hours", 0) or 0))
        for _, e in clock_outs[:-1]
    )
    last_hours = max(new_total - other_total, Decimal("0"))
    changes = copy.deepcopy(last_entry.get("changes", {}))
    clocked_in_str = changes.get("clocked_in_at") or last_entry.get("timestamp")
    if not clocked_in_str:
        return
    try:
        clocked_in = datetime.fromisoformat(str(clocked_in_str).replace("Z", "+00:00"))
        if clocked_in.tzinfo is None:
            clocked_in = clocked_in.replace(tzinfo=timezone.utc)
        changes["clocked_out_at"] = (clocked_in + timedelta(hours=float(last_hours))).isoformat()
        changes["duration_hours"] = float(last_hours)
        changes["total_hours"] = float(new_total)
        history_copy = copy.deepcopy(list(sr.history or []))
        history_copy[last_idx]["changes"] = changes
        sr.history = history_copy
        flag_modified(sr, "history")
    except (ValueError, TypeError):
        pass


def _service_invoice_response(invoice: Invoice) -> dict[str, Any]:
    sr = invoice.service_request
    return {
        "id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "invoice_type": invoice.invoice_type.value if hasattr(invoice.invoice_type, "value") else invoice.invoice_type,
        "service_request_id": invoice.service_request_id,
        "request_number": sr.request_number if sr else None,
        "customer_name": invoice.customer_name,
        "customer_email": invoice.customer_email,
        "customer_phone": invoice.customer_phone,
        "customer_address": invoice.customer_address,
        "facility_id": invoice.facility_id,
        "facility_name": invoice.facility.name if invoice.facility else None,
        "subtotal": invoice.subtotal,
        "tax_amount": invoice.tax_amount,
        "discount_amount": invoice.discount_amount,
        "total_amount": invoice.total_amount,
        # Added when paid by card; part of the total.
        "card_fee_amount": invoice.card_fee_amount,
        "amount_paid": invoice.amount_paid,
        **refund_response(invoice),
        "balance_due": invoice.balance_due,
        "status": invoice.status.value if hasattr(invoice.status, "value") else invoice.status,
        "issue_date": invoice.issue_date,
        "due_date": invoice.due_date,
        "payment_method": invoice.payment_method,
        "notes": _strip_fee_prefix(invoice.notes),
        "document_notes": invoice_document_notes(invoice),
        # What a revision starts from: travel charged, and whether Billing
        # hand-edited the lines (a revision replaces those edits).
        "travel_charges": _parse_fee_notes(invoice.notes)[1] or Decimal("0"),
        "edited_in_billing": bool(editable_line_items(invoice.notes)),
        "created_at": invoice.created_at,
        "updated_at": invoice.updated_at,
        "transactions": [transaction_response(item) for item in invoice.transactions or []],
        "line_items": _service_invoice_line_items(invoice),
        "labels": editable_labels(invoice.notes),
        "summary_rows": editable_summary_rows(invoice.notes),
        "paid_quotations": _service_invoice_paid_quotations(invoice),
        **approval_response(invoice),
        "payment_pending_review": any(
            proof.status == "pending_verification" for proof in invoice.payment_proofs or []
        ),
    }


def _load_service_request_for_work(
    db: Session,
    request_id: int,
    current_user: User,
    existing_session_id: Optional[str] = None,
) -> ServiceRequest:
    # Serialize work-session writes so duration, history, and stock issuance
    # remain consistent under concurrent submissions or client retries.
    db_sr = (
        db.query(ServiceRequest)
        .filter(ServiceRequest.id == request_id)
        .with_for_update()
        .first()
    )
    if not db_sr:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, db_sr.facility_id)
    if not _can_work_on_service(current_user, db_sr):
        raise HTTPException(status_code=403, detail="Only the assigned technician or an admin can update service work")
    if existing_session_id and any(
        entry.get("action") in {"technician_work_session", "technician_clock_out"}
        and (entry.get("changes") or {}).get("session_id") == existing_session_id
        for entry in (db_sr.history or [])
    ):
        return db_sr
    if db_sr.status in [ServiceRequestStatus.COMPLETED, ServiceRequestStatus.CANCELLED]:
        raise HTTPException(status_code=400, detail="Completed or cancelled service requests cannot be updated")
    if not db_sr.assigned_technician_id:
        raise HTTPException(status_code=400, detail="Assign a technician before starting work")
    return db_sr


def _service_request_is_invoiced(db: Session, request_id: int) -> bool:
    """Whether the request has a service invoice that is not cancelled. Once
    it does, the work order is closed to additions and hours corrections."""
    return db.query(Invoice.id).filter(
        Invoice.service_request_id == request_id,
        Invoice.invoice_type == InvoiceType.SERVICE,
        Invoice.status != InvoiceStatus.CANCELLED,
    ).first() is not None


def _work_order_locked(db: Session, sr: ServiceRequest) -> bool:
    """Invoiced work is closed to additions and hours corrections -- except a
    request an administrator reopened, which stays open until it is closed
    again and its invoice updated."""
    return _service_request_is_invoiced(db, sr.id) and not sr.invoice_needs_revision


# Reopening a completed request is an administrator's decision.
REOPEN_ROLES = {UserRole.SUPERADMIN, UserRole.ADMIN}


def _require_reopen_admin(user: User) -> None:
    if user.role not in REOPEN_ROLES:
        raise HTTPException(status_code=403, detail="Only an Admin or Super Admin can do this")


def _active_service_invoice(db: Session, request_id: int, *, for_update: bool = False) -> Optional[Invoice]:
    query = db.query(Invoice).filter(
        Invoice.service_request_id == request_id,
        Invoice.invoice_type == InvoiceType.SERVICE,
        Invoice.status != InvoiceStatus.CANCELLED,
    )
    if for_update:
        query = query.with_for_update()
    return query.first()


def _has_payment(invoice: Invoice) -> bool:
    return _money(invoice.amount_paid) > 0 or invoice.status in {InvoiceStatus.PAID, InvoiceStatus.PARTIALLY_PAID}


def _invoice_payment_block(db: Session, invoice: Invoice, *, paid_ok: bool = False) -> Optional[str]:
    """Why this invoice may not be reopened, revised or cancelled -- money has
    reached it or is on its way -- or None.

    paid_ok: reopening and revising may go ahead once it is paid or partly paid
    (new work is added to it; it never goes down). Cancelling never may. Money
    on its way, or a bulk invoice it is still paid through, blocks all three.
    """
    if not paid_ok and _has_payment(invoice):
        return "has been paid or partly paid"
    bulk = locking_bulk(invoice)
    if bulk is not None:
        return "is in bulk invoice {}; remove it from the bulk invoice first".format(bulk.bulk_number)
    try:
        require_no_other_service_payment(db, invoice)
    except HTTPException as exc:
        return "has a payment in progress ({})".format(str(exc.detail).rstrip("."))
    pending = db.query(PaymentProof.id).filter(
        PaymentProof.invoice_id == invoice.id,
        PaymentProof.status == "pending_verification",
    ).first()
    if pending is not None:
        return "has a payment waiting for review"
    return None


def _cancel_service_invoice(db: Session, sr: ServiceRequest, user: User) -> Invoice:
    """Really cancel the request's invoice, so it is owed by nobody and the
    request can be invoiced again. Never once money has reached it."""
    if not _is_internal_service_user(user) or not has_module_permission(user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Billing edit permission is required to cancel an invoice")
    invoice = _active_service_invoice(db, sr.id, for_update=True)
    if invoice is None:
        raise HTTPException(status_code=409, detail="This service request has no invoice to cancel")
    blocked = _invoice_payment_block(db, invoice)
    if blocked:
        raise HTTPException(
            status_code=409,
            detail="Invoice {} cannot be cancelled: it {}.".format(invoice.invoice_number, blocked),
        )
    previous_status = invoice.status
    invoice.status = InvoiceStatus.CANCELLED
    record_status_change(db, invoice, previous_status, user,
                         "Cancelled from service request {}".format(sr.request_number))
    # Quotations it carried go back to how they were, to be billed again.
    released = []
    for quotation in sr.quotations or []:
        if quotation.status != "included_in_invoice":
            continue
        fulfilled = next(
            (item for item in (quotation.authorizations or []) if item.status == "fulfilled_in_invoice"),
            None,
        )
        if fulfilled is not None:
            fulfilled.status = "authorized"
            fulfilled.invalidated_at = None
        quotation.status = "authorized" if fulfilled is not None else "draft"
        quotation.updated_at = datetime.utcnow()
        _append_quotation_ledger(
            db, quotation, "released_from_cancelled_invoice", user,
            amount=quotation.amount,
            details={"invoice_id": invoice.id, "invoice_number": invoice.invoice_number},
        )
        released.append(quotation.quotation_number)
    sr.invoice_deleted = True
    sr.invoice_needs_revision = False
    sr.billing_status = "pending"
    history = list(sr.history or [])
    history.append(_history_entry("service_invoice_cancelled", user, {
        "invoice_id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "invoice_total": str(invoice.total_amount),
        "quotations_released": released,
    }))
    sr.history = history
    return invoice


# ── LIST ─────────────────────────────────────────────────────────────────────

@router.get("/", response_model=ServiceRequestListResponse)
def list_service_requests(
    db: Session = Depends(get_db),
    status: Optional[str] = Query(None),
    priority: Optional[str] = Query(None),
    facility_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    search_field: Optional[str] = Query(None),
    status_group: Optional[str] = Query(None),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=2000),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List service requests with filters."""
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="From date cannot be later than To date")

    base_query = _scope_service_query(
        db.query(ServiceRequest), ServiceRequest.facility_id, db, current_user
    )
    if priority:
        base_query = base_query.filter(ServiceRequest.priority == priority)
    if facility_id:
        base_query = base_query.filter(ServiceRequest.facility_id == facility_id)
    search_term = normalize_list_search(search)
    if search_term:
        requester = aliased(User)
        technician = aliased(User)
        normalized_value = search_term.lower().replace("-", "_").replace(" ", "_")
        search_by_field = {
            "request_number": [contains_ci(ServiceRequest.request_number, search_term)],
            "facility": [contains_ci(Facility.name, search_term)],
            "equipment": [
                contains_ci(Equipment.asset_tag, search_term),
                contains_ci(Equipment.make, search_term),
                contains_ci(Equipment.model, search_term),
                contains_ci(Equipment.serial_number, search_term),
            ],
            "priority": [value_contains_ci(ServiceRequest.priority, normalized_value)],
            "status": [value_contains_ci(ServiceRequest.status, normalized_value)],
            "requester": [
                contains_ci(requester.full_name, search_term),
                contains_ci(requester.username, search_term),
                contains_ci(requester.email, search_term),
                contains_ci(ServiceRequest.requested_by_name, search_term),
            ],
            "created": [value_contains_ci(ServiceRequest.created_at, search_term)],
            # The assigned technician, as the list shows them; "Unassigned" finds those with none.
            "technician": [
                contains_ci(technician.full_name, search_term),
                contains_ci(technician.username, search_term),
                contains_ci(technician.email, search_term),
            ],
        }
        if "unassigned".startswith(search_term.strip().lower()) and len(search_term.strip()) >= 3:
            search_by_field["technician"].append(ServiceRequest.assigned_technician_id.is_(None))
        created_bounds = parsed_date_bounds(search_term)
        if created_bounds:
            search_by_field["created"].append(and_(
                ServiceRequest.created_at >= created_bounds[0],
                ServiceRequest.created_at < created_bounds[1],
            ))
        search_predicates = predicates_for_field(search_field, search_by_field)
        base_query = (
            base_query
            .outerjoin(Facility, ServiceRequest.facility_id == Facility.id)
            .outerjoin(Equipment, ServiceRequest.equipment_id == Equipment.id)
            .outerjoin(requester, ServiceRequest.requester_id == requester.id)
            .outerjoin(technician, ServiceRequest.assigned_technician_id == technician.id)
            .filter(or_(*search_predicates))
        )
    if date_from:
        base_query = base_query.filter(ServiceRequest.created_at >= datetime.combine(date_from, time.min))
    if date_to:
        base_query = base_query.filter(ServiceRequest.created_at <= datetime.combine(date_to, time.max))

    # Technicians only see service requests they are assigned to -- as does a
    # user also working as one whose own role has no service-request access.
    if assigned_only(current_user, "service-requests"):
        base_query = base_query.filter(ServiceRequest.assigned_technician_id == current_user.id)

    # Employees only see requests they submitted, plus any assigned to them if
    # they also work as a technician. Clients are facility-scoped through
    # scope_query_to_user_facilities when assigned to facilities.
    if current_user.role == UserRole.EMPLOYEE:
        if also_assigned(current_user, "service-requests"):
            base_query = base_query.filter(or_(
                ServiceRequest.requester_id == current_user.id,
                ServiceRequest.assigned_technician_id == current_user.id,
            ))
        else:
            base_query = base_query.filter(ServiceRequest.requester_id == current_user.id)

    open_statuses = [ServiceRequestStatus.NEW, ServiceRequestStatus.ASSIGNED]
    active_statuses = [
        ServiceRequestStatus.IN_PROGRESS,
        ServiceRequestStatus.WAITING_ON_PARTS,
        ServiceRequestStatus.WAITING_FOR_APPROVAL,
        ServiceRequestStatus.WAITING_FOR_DEPOT_REPAIR,
        ServiceRequestStatus.WAITING_FOR_VENDOR_REPAIR,
    ]
    stats_row = base_query.with_entities(
        func.count(ServiceRequest.id),
        func.count(case((ServiceRequest.status.in_(open_statuses), 1))),
        func.count(case((ServiceRequest.status.in_(active_statuses), 1))),
        func.count(case((ServiceRequest.status == ServiceRequestStatus.COMPLETED, 1))),
    ).one()
    stats = {
        "total": int(stats_row[0] or 0),
        "new": int(stats_row[1] or 0),
        "in_progress": int(stats_row[2] or 0),
        "completed": int(stats_row[3] or 0),
    }

    query = base_query
    if status:
        query = query.filter(ServiceRequest.status == status)
    elif status_group == "new_open":
        query = query.filter(ServiceRequest.status.in_(open_statuses))
    elif status_group == "active":
        query = query.filter(ServiceRequest.status.in_(active_statuses))
    elif status_group == "completed":
        query = query.filter(ServiceRequest.status == ServiceRequestStatus.COMPLETED)

    query = query.options(
        joinedload(ServiceRequest.facility),
        joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
        joinedload(ServiceRequest.requester),
        joinedload(ServiceRequest.assigned_technician),
    )

    total = query.count()
    items = query.order_by(ServiceRequest.created_at.desc()).offset(skip).limit(limit).all()
    return {
        "items": [_enrich(sr, include_quotations=False) for sr in items],
        "total": total,
        "stats": stats,
    }


# ── GET ONE ──────────────────────────────────────────────────────────────────

# --- SERVICE INVOICES -------------------------------------------------------

@router.get("/invoices")
def list_service_invoices(
    db: Session = Depends(get_db),
    status_filter: Optional[InvoiceStatus] = Query(None, alias="status"),
    service_request_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    search_field: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=100),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List generated service invoices for billing."""
    if not has_module_permission(current_user, "billing", "view"):
        raise HTTPException(status_code=403, detail="Billing view permission is required")
    query = (
        _scope_service_query(db.query(Invoice), Invoice.facility_id, db, current_user)
        .options(
            joinedload(Invoice.facility),
            joinedload(Invoice.approved_for_billing_by),
            selectinload(Invoice.payment_proofs),
            selectinload(Invoice.transactions).joinedload(InvoiceTransaction.created_by),
            joinedload(Invoice.service_request).joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(Invoice.service_request)
            .selectinload(ServiceRequest.quotations)
            .selectinload(ServiceRequestQuotation.line_items),
            joinedload(Invoice.service_request)
            .selectinload(ServiceRequest.quotations)
            .selectinload(ServiceRequestQuotation.payments),
        )
        .filter(Invoice.invoice_type == InvoiceType.SERVICE)
    )
    query = scope_invoice_approval_visibility(query, current_user)
    if status_filter:
        query = query.filter(Invoice.status == status_filter)
    if service_request_id:
        query = query.filter(Invoice.service_request_id == service_request_id)
    search_term = normalize_list_search(search)
    if search_term:
        normalized_value = search_term.lower().replace("-", "_").replace(" ", "_")
        date_bounds = parsed_date_bounds(search_term)
        search_by_field = {
            "billing_number": [contains_ci(Invoice.invoice_number, search_term)],
            "related_number": [contains_ci(ServiceRequest.request_number, search_term)],
            "facility_customer": [
                contains_ci(Facility.name, search_term),
                contains_ci(Invoice.customer_name, search_term),
                contains_ci(Invoice.customer_email, search_term),
            ],
            "total": [value_contains_ci(Invoice.total_amount, search_term)],
            "paid": [value_contains_ci(Invoice.amount_paid, search_term)],
            "balance": [value_contains_ci(Invoice.balance_due, search_term)],
            "status": [value_contains_ci(Invoice.status, normalized_value)],
            "due": [value_contains_ci(Invoice.due_date, search_term)],
            "description": [
                contains_ci(Invoice.notes, search_term),
                contains_ci(ServiceRequest.problem_description, search_term),
            ],
        }
        if date_bounds:
            search_by_field["due"].append(
                and_(Invoice.due_date >= date_bounds[0].date(), Invoice.due_date < date_bounds[1].date())
            )
        query = (
            query
            .outerjoin(ServiceRequest, Invoice.service_request_id == ServiceRequest.id)
            .outerjoin(Facility, Invoice.facility_id == Facility.id)
            .filter(or_(*predicates_for_field(search_field, search_by_field)))
        )
    total = query.count()
    invoices = query.order_by(Invoice.created_at.desc()).offset(skip).limit(limit).all()
    return {
        "items": [_service_invoice_response(invoice) for invoice in invoices],
        "total": total,
        "skip": skip,
        "limit": limit,
    }


@router.put("/invoices/{invoice_id}")
def update_service_invoice(
    invoice_id: int,
    payload: ServiceInvoiceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Update a generated service invoice and record ledger transactions."""
    invoice = (
        db.query(Invoice)
        .options(
            joinedload(Invoice.facility),
            joinedload(Invoice.approved_for_billing_by),
            joinedload(Invoice.transactions),
            joinedload(Invoice.service_request).joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(Invoice.service_request).joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.line_items),
            joinedload(Invoice.service_request).joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.payments),
        )
        .filter(Invoice.id == invoice_id, Invoice.invoice_type == InvoiceType.SERVICE)
        .with_for_update(of=Invoice)
        .first()
    )
    if not invoice:
        raise HTTPException(status_code=404, detail="Service invoice not found")
    if invoice.facility_id is not None:
        _require_service_facility_access(db, current_user, invoice.facility_id)
    if not has_module_permission(current_user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Not enough permissions to update payment")

    previous_paid = invoice.amount_paid
    previous_status = invoice.status
    edit_before_values = {field: getattr(invoice, field) for field in ("subtotal", "tax_amount", "discount_amount", "total_amount")}
    edit_before_line_items = editable_line_items(invoice.notes)
    edit_before_summary_rows = editable_summary_rows(invoice.notes)
    update_data = payload.model_dump(exclude_unset=True)
    ensure_financial_edit_allowed(invoice, update_data, current_user)
    paid_edit = start_paid_edit(db, invoice, update_data, current_user, lambda: _service_invoice_response(invoice))
    financial_edit = has_financial_edits(invoice, update_data)

    requested_paid = _money(update_data.get("amount_paid", invoice.amount_paid))
    validate_requested_payment_status(invoice, update_data, requested_paid)
    if requested_paid != _money(invoice.amount_paid):
        require_invoice_approved(invoice)
        require_invoice_payer(current_user)
        require_no_other_service_payment(db, invoice)

    if is_facility_billing_user(current_user):
        require_invoice_approved(invoice)
    if not _is_internal_service_user(current_user):
        if not _is_service_customer_user(current_user):
            raise HTTPException(status_code=403, detail="Not authorized to update this invoice")
        disallowed_fields = set(update_data) - CUSTOMER_PAYMENT_FIELDS
        if disallowed_fields:
            raise HTTPException(
                status_code=403,
                detail="Facility users can pay invoices but cannot edit invoice contents",
            )
        if requested_paid != _money(invoice.amount_paid):
            # A customer cannot set what they have paid: a card payment is
            # reported through Billing and counts once staff verify it.
            raise HTTPException(
                status_code=409,
                detail="Report the payment through Billing; the invoice updates once an Admin or Super Admin verifies it",
            )
        if requested_paid > _money(invoice.total_amount):
            raise HTTPException(status_code=400, detail="Payment cannot exceed the invoice total")
        # Status is derived from the resulting balance; clients cannot select
        # an administrative invoice state such as cancelled.
        update_data.pop("status", None)

    existing_metadata = parse_invoice_edit_metadata(invoice.notes)
    if "line_items" in update_data:
        existing_metadata["line_items"] = update_data.pop("line_items") or []
    if "labels" in update_data:
        existing_metadata["labels"] = update_data.pop("labels") or {}
    if "summary_rows" in update_data:
        existing_metadata["summary_rows"] = update_data.pop("summary_rows") or []

    for field in [
        "customer_name", "customer_email", "customer_phone", "customer_address",
        "subtotal", "tax_amount", "discount_amount", "total_amount",
        "amount_paid", "issue_date", "due_date", "status", "payment_method", "document_notes",
    ]:
        if field in update_data:
            setattr(invoice, field, update_data[field])

    if "notes" in update_data or existing_metadata:
        invoice.notes = compose_invoice_edit_notes(invoice.notes, update_data.get("notes"), existing_metadata)
    if "total_amount" not in update_data and any(field in update_data for field in ["subtotal", "tax_amount", "discount_amount"]):
        invoice.total_amount = _money(invoice.subtotal) + _money(invoice.tax_amount) - _money(invoice.discount_amount)
    approval_invalidated = (
        invalidate_invoice_approval(db, invoice, current_user)
        if financial_edit
        else False
    )
    invoice.balance_due = _money(invoice.total_amount) - _money(invoice.amount_paid)
    if invoice.balance_due <= 0:
        invoice.status = InvoiceStatus.PAID
    elif _money(invoice.amount_paid) > 0 and invoice.status != InvoiceStatus.CANCELLED:
        invoice.status = InvoiceStatus.PARTIALLY_PAID
    elif not _is_internal_service_user(current_user):
        invoice.status = InvoiceStatus.PENDING
    finish_paid_edit(db, invoice, paid_edit, current_user)
    invoice.updated_at = datetime.utcnow()

    if invoice.service_request:
        if approval_invalidated:
            invoice.service_request.billing_status = "pending"
        history = list(invoice.service_request.history or [])
        history.append(_history_entry("service_invoice_updated", current_user, {
            "invoice_id": invoice.id,
            "invoice_number": invoice.invoice_number,
            "status": invoice.status.value if hasattr(invoice.status, "value") else invoice.status,
            "amount_paid": str(invoice.amount_paid),
            "balance_due": str(invoice.balance_due),
        }))
        invoice.service_request.history = history

    record_payment_delta(db, invoice, previous_paid, invoice.amount_paid, current_user, invoice.payment_method, update_data.get("notes"))
    record_status_change(db, invoice, previous_status, current_user)
    record_invoice_edit(db, invoice, before_values=edit_before_values, before_line_items=edit_before_line_items, before_summary_rows=edit_before_summary_rows, user=current_user)
    db.commit()
    db.refresh(invoice)
    return _service_invoice_response(invoice)


def _part_search_words(search: Optional[str]) -> list[str]:
    """The words of a part search; a word of punctuation only (the " - " in a pasted label) is dropped."""
    return [word for word in re.split(r"[\s,]+", (search or "").strip()) if re.search(r"[A-Za-z0-9]", word)]


def _escape_like(text: str) -> str:
    """Text matched literally by LIKE: its % and _ are not wildcards."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/{request_id}/available-parts")
def list_service_request_parts(
    request_id: int,
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """List active in-stock parts from the global inventory catalog."""
    service_request = db.query(ServiceRequest).filter(ServiceRequest.id == request_id).first()
    if not service_request:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, service_request.facility_id)
    if not _can_work_on_service(current_user, service_request):
        raise HTTPException(status_code=403, detail="Only the assigned technician or an admin can select service parts")

    query = db.query(InventoryPart).filter(
        InventoryPart.status == "active",
        InventoryPart.quantity_on_hand > 0,
    )
    # Every word typed must appear in one of the part's fields, in any order:
    # "philips probe" finds a Philips part described as a probe. A single
    # word, or a phrase found whole in one field, matches exactly as before.
    words = _part_search_words(search)
    for word in words:
        like = f"%{_escape_like(word)}%"
        query = query.filter(or_(
            InventoryPart.part_number.ilike(like, escape="\\"),
            InventoryPart.description.ilike(like, escape="\\"),
            InventoryPart.make.ilike(like, escape="\\"),
            InventoryPart.model.ilike(like, escape="\\"),
            InventoryPart.serial_number.ilike(like, escape="\\"),
            InventoryPart.batch_number.ilike(like, escape="\\"),
        ))
    total = query.count()
    ordering = [InventoryPart.updated_at.desc(), InventoryPart.id.desc()]
    if words:
        # The part whose number was typed comes first, then numbers starting with it.
        term = search.strip().lower()
        ordering = [
            case(
                (func.lower(InventoryPart.part_number) == term, 0),
                (func.lower(InventoryPart.part_number).like(f"{_escape_like(term)}%", escape="\\"), 1),
                else_=2,
            ),
            *ordering,
        ]
    parts = query.order_by(*ordering).offset(skip).limit(limit).all()
    return {"items": [_service_part_option(part) for part in parts], "total": total}


@router.get("/{request_id}/image")
def download_service_request_image(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Return a request attachment only to users allowed to view the request."""
    sr = db.query(ServiceRequest).filter(ServiceRequest.id == request_id).first()
    if not sr or not sr.request_image_url:
        raise HTTPException(status_code=404, detail="Image not found")
    _require_service_facility_access(db, current_user, sr.facility_id)
    _require_view_as_technician_or_requester(current_user, sr)

    try:
        file_path = protected_upload_path(
            SERVICE_REQUEST_UPLOAD_DIR,
            sr.request_image_url,
            "service_request_images",
        )
    except ValueError:
        raise HTTPException(status_code=404, detail="Image not found")
    if not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="Image not found")

    media_type = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
    return FileResponse(
        file_path,
        media_type=media_type,
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/{request_id}", response_model=ServiceRequestResponse)
def get_service_request(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Get a single service request by ID."""
    sr = (
        db.query(ServiceRequest)
        .options(
            joinedload(ServiceRequest.facility),
            joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(ServiceRequest.requester),
            joinedload(ServiceRequest.assigned_technician),
            selectinload(ServiceRequest.quotations).selectinload(ServiceRequestQuotation.line_items),
            selectinload(ServiceRequest.quotations).selectinload(ServiceRequestQuotation.payments),
            selectinload(ServiceRequest.quotations).selectinload(ServiceRequestQuotation.authorizations),
            selectinload(ServiceRequest.quotations).selectinload(ServiceRequestQuotation.ledger_entries),
        )
        .filter(ServiceRequest.id == request_id)
        .first()
    )
    if not sr:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, sr.facility_id)
    # Technicians can only view requests assigned to them; employees only those
    # they submitted, or are assigned if they also work as a technician.
    # Clients are facility-scoped.
    _require_view_as_technician_or_requester(current_user, sr)
    data = _enrich(sr, include_quotation_ledger=True)
    active_invoice = None
    if has_module_permission(current_user, "billing", "view"):
        active_invoice = (
            scope_invoice_approval_visibility(db.query(Invoice), current_user)
            .options(
                joinedload(Invoice.facility),
                joinedload(Invoice.approved_for_billing_by),
                joinedload(Invoice.transactions),
                joinedload(Invoice.service_request).joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
                joinedload(Invoice.service_request).joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.line_items),
                joinedload(Invoice.service_request).joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.payments),
            )
            .filter(
                Invoice.service_request_id == sr.id,
                Invoice.invoice_type == InvoiceType.SERVICE,
                Invoice.status != InvoiceStatus.CANCELLED,
            )
            .first()
        )
    data["service_invoice"] = _service_invoice_response(active_invoice) if active_invoice else None
    data["is_invoiced"] = _service_request_is_invoiced(db, sr.id)
    return data


@router.post("/upload")
async def upload_service_request_image(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Upload an image attachment for a service request."""
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Only JPG, PNG, GIF, and WebP images are allowed")

    content = await file.read()
    if len(content) > MAX_IMAGE_SIZE:
        raise HTTPException(status_code=400, detail="Image too large. Maximum size is 8MB")

    os.makedirs(SERVICE_REQUEST_UPLOAD_DIR, exist_ok=True)
    file_ext = os.path.splitext(file.filename or "image")[1].lower()
    if file_ext not in {".jpg", ".jpeg", ".png", ".gif", ".webp"}:
        file_ext = ".jpg"

    stored_name = f"{uuid.uuid4().hex}{file_ext}"
    file_path = os.path.join(SERVICE_REQUEST_UPLOAD_DIR, stored_name)
    with open(file_path, "wb") as f:
        f.write(content)

    return {
        "file_url": f"/uploads/service_request_images/{stored_name}",
        "file_name": file.filename or stored_name,
        "file_size": len(content),
        "file_type": file.content_type,
    }


# ── CREATE ───────────────────────────────────────────────────────────────────

@router.post("/", response_model=ServiceRequestResponse, status_code=status.HTTP_201_CREATED)
def create_service_request(
    sr_in: ServiceRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),  # any authenticated user
) -> Any:
    """Create a new service request (any authenticated user)."""
    # Validate facility
    if not db.query(Facility).filter(Facility.id == sr_in.facility_id).first():
        raise HTTPException(status_code=404, detail="Facility not found")
    _require_service_facility_access(db, current_user, sr_in.facility_id)
    # Validate equipment
    equipment = db.query(Equipment).filter(Equipment.id == sr_in.equipment_id).first()
    if not equipment:
        raise HTTPException(status_code=404, detail="Equipment not found")
    if equipment.facility_id != sr_in.facility_id:
        raise HTTPException(status_code=400, detail="Equipment does not belong to the selected facility")

    # The number is assigned at insert time, not guessed beforehand: two
    # people filing at the same moment used to compute the same one and
    # the second got a 500 from the unique constraint.
    db_sr = ServiceRequest(
        facility_id=sr_in.facility_id,
        equipment_id=sr_in.equipment_id,
        problem_description=sr_in.problem_description,
        service_required=sr_in.service_required or sr_in.problem_description,
        preferred_datetime=sr_in.preferred_datetime,
        requested_by_name=sr_in.requested_by_name,
        reference_number=sr_in.reference_number,
        request_image_url=sr_in.request_image_url,
        priority=sr_in.priority,
        requester_id=sr_in.requester_id or current_user.id,
        status=ServiceRequestStatus.NEW,
        history=[_history_entry("created", current_user, {
            "facility_id": sr_in.facility_id,
            "equipment_id": sr_in.equipment_id,
            "priority": sr_in.priority,
            "preferred_datetime": sr_in.preferred_datetime.isoformat() if sr_in.preferred_datetime else None,
            "requested_by_name": sr_in.requested_by_name,
            "reference_number": sr_in.reference_number,
        })],
    )
    request_number = assign_unique_number(
        db, db_sr, "request_number", prefix="SR-")
    db.commit()
    db.refresh(db_sr)
    notify_admins(
        db,
        title="New service request",
        message=f"Service request {db_sr.request_number} was created.",
        notification_type="service_request",
        link_url=f"/service-requests/{db_sr.id}",
        actor_id=current_user.id,
    )
    if db_sr.requester_id != current_user.id:
        create_notification(
            db,
            user_id=db_sr.requester_id,
            title="Service request created",
            message=f"Service request {db_sr.request_number} was created for you.",
            notification_type="service_request",
            link_url=f"/service-requests/{db_sr.id}",
            actor_id=current_user.id,
        )
    db.commit()

    # Re-query with joins for response
    return _enrich(
        db.query(ServiceRequest)
        .options(
            joinedload(ServiceRequest.facility),
            joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(ServiceRequest.requester),
            joinedload(ServiceRequest.assigned_technician),
            joinedload(ServiceRequest.quotations),
        )
        .filter(ServiceRequest.id == db_sr.id)
        .first()
    )


# ── UPDATE (with ordered transitions) ───────────────────────────────────────

@router.patch("/{request_id}", response_model=ServiceRequestResponse)
def update_service_request(
    request_id: int,
    sr_in: ServiceRequestUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Update a service request. Status changes follow ordered transitions."""
    db_sr = db.query(ServiceRequest).filter(ServiceRequest.id == request_id).first()
    if not db_sr:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, db_sr.facility_id)

    update_data = sr_in.model_dump(exclude_unset=True)
    _authorize_service_request_update(current_user, db_sr, update_data)
    if "time_spent_hours" in update_data:
        # Total hours bill as labour. They change through a work session, or an
        # administrator's hours correction - which records the reason and stops
        # once the request is invoiced - never through a plain edit.
        raise HTTPException(
            status_code=400,
            detail="Correct total hours with an hours correction, which records the reason",
        )
    if update_data.get("assigned_technician_id"):
        require_assignable_technician(db, update_data["assigned_technician_id"], db_sr.facility_id)
    if update_data.get("invoice_deleted") is True:
        # Deleting the invoice cancels it -- the flag alone once left a live,
        # payable invoice behind a request that said it had none.
        update_data.pop("invoice_deleted")
        _cancel_service_invoice(db, db_sr, current_user)
    changes = {}

    requested_billing_status = update_data.get("billing_status")
    if requested_billing_status is not None:
        if (
            not is_invoice_approver(current_user)
            or not has_module_permission(current_user, "billing", "edit")
        ):
            raise HTTPException(
                status_code=403,
                detail="Only a super admin or admin with Billing edit permission can change billing approval",
            )
        active_invoice = (
            db.query(Invoice)
            .filter(
                Invoice.service_request_id == db_sr.id,
                Invoice.invoice_type == InvoiceType.SERVICE,
                Invoice.status != InvoiceStatus.CANCELLED,
            )
            .with_for_update()
            .first()
        )
        if requested_billing_status == "approved":
            if not active_invoice:
                raise HTTPException(
                    status_code=409,
                    detail="Generate the service invoice before approving it for billing",
                )
            approve_invoice_for_billing(db, active_invoice, current_user)
        elif requested_billing_status in {"pending", "not_approved"} and active_invoice:
            if _money(active_invoice.amount_paid) > 0 or active_invoice.status == InvoiceStatus.PAID:
                raise HTTPException(
                    status_code=409,
                    detail="Billing approval cannot be withdrawn after payment has been recorded",
                )
            invalidate_invoice_approval(
                db,
                active_invoice,
                current_user,
                reason=f"Service invoice marked {requested_billing_status.replace('_', ' ')}",
            )

    # Enforce ordered status transitions
    if "status" in update_data and update_data["status"]:
        new_status = ServiceRequestStatus(update_data["status"])
        current_status = db_sr.status
        allowed = VALID_TRANSITIONS.get(current_status, [])

        if new_status not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot transition from '{current_status.value}' to '{new_status.value}'. "
                       f"Allowed: {[s.value for s in allowed]}",
            )

        # Auto-set timestamps based on transition
        if new_status == ServiceRequestStatus.ASSIGNED:
            update_data["assigned_at"] = datetime.utcnow()
        elif new_status in [
            ServiceRequestStatus.IN_PROGRESS,
            ServiceRequestStatus.WAITING_ON_PARTS,
            ServiceRequestStatus.WAITING_FOR_APPROVAL,
            ServiceRequestStatus.WAITING_FOR_DEPOT_REPAIR,
            ServiceRequestStatus.WAITING_FOR_VENDOR_REPAIR,
        ]:
            if not db_sr.started_at:
                update_data["started_at"] = datetime.utcnow()
        elif new_status == ServiceRequestStatus.COMPLETED:
            if _active_clock_session(db_sr):
                raise HTTPException(status_code=400, detail="End the active work session before marking this service request complete")
            update_data["completed_at"] = datetime.utcnow()
            update_data["total_cost"] = _calculate_service_cost(db_sr)

    for field, value in update_data.items():
        before = getattr(db_sr, field, None)
        if _history_value(before) != _history_value(value):
            changes[field] = {"from": _history_value(before), "to": _history_value(value)}
        setattr(db_sr, field, value)

    if "time_spent_hours" in update_data and "total_cost" not in update_data:
        db_sr.total_cost = _calculate_service_cost(db_sr)
        _sync_last_session_timestamps(db_sr, Decimal(str(update_data["time_spent_hours"])))

    if changes:
        history = list(db_sr.history or [])
        history.append(_history_entry("status_changed" if "status" in changes else "updated", current_user, changes))
        db_sr.history = history

    db.commit()
    db.refresh(db_sr)
    recipients = {db_sr.requester_id}
    if db_sr.assigned_technician_id:
        recipients.add(db_sr.assigned_technician_id)
    create_notifications(
        db,
        user_ids=[uid for uid in recipients if uid and uid != current_user.id],
        title="Service request updated",
        message=f"Service request {db_sr.request_number} was updated.",
        notification_type="service_request",
        link_url=f"/service-requests/{db_sr.id}",
        actor_id=current_user.id,
    )
    if "assigned_technician_id" in update_data and db_sr.assigned_technician_id:
        create_notification(
            db,
            user_id=db_sr.assigned_technician_id,
            title="Service request assigned",
            message=f"You were assigned to {db_sr.request_number}.",
            notification_type="service_request",
            link_url=f"/service-requests/{db_sr.id}",
            actor_id=current_user.id,
        )
    db.commit()

    return _enrich(
        db.query(ServiceRequest)
        .options(
            joinedload(ServiceRequest.facility),
            joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(ServiceRequest.requester),
            joinedload(ServiceRequest.assigned_technician),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.line_items),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequest.id == db_sr.id)
        .first()
    )


# ── DELETE ───────────────────────────────────────────────────────────────────

@router.post("/{request_id}/generate-invoice")
def generate_service_invoice(
    request_id: int,
    payload: ServiceInvoiceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Generate a service invoice from completed work, optionally bundling service quotations."""
    if not _is_internal_service_user(current_user):
        raise HTTPException(status_code=403, detail="Only an administrator can generate a service invoice")
    if not has_module_permission(current_user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Billing edit permission is required")

    # Hold the request while the invoice is built from it, so an hours
    # correction or work-order addition cannot land half way through.
    db.query(ServiceRequest.id).filter(ServiceRequest.id == request_id).with_for_update().first()
    db_sr = (
        db.query(ServiceRequest)
        .options(
            joinedload(ServiceRequest.facility),
            joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.line_items),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequest.id == request_id)
        .first()
    )
    if not db_sr:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, db_sr.facility_id)
    if db_sr.status != ServiceRequestStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="Complete the service request before generating an invoice")

    existing_invoice = (
        db.query(Invoice)
        .options(
            joinedload(Invoice.facility),
            joinedload(Invoice.transactions),
            joinedload(Invoice.service_request).joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(Invoice.service_request).joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.line_items),
            joinedload(Invoice.service_request).joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.payments),
        )
        .filter(
            Invoice.invoice_type == InvoiceType.SERVICE,
            Invoice.service_request_id == request_id,
            Invoice.status != InvoiceStatus.CANCELLED,
        )
        .first()
    )
    # A request reopened and closed again updates its own invoice, which keeps
    # its number; any other request with an invoice gets it back unchanged.
    revising = existing_invoice is not None and bool(db_sr.invoice_needs_revision)
    if existing_invoice and not revising:
        return _service_invoice_response(existing_invoice)
    if revising:
        blocked = _invoice_payment_block(db, existing_invoice, paid_ok=True)
        if blocked:
            raise HTTPException(
                status_code=409,
                detail="Invoice {} cannot be updated: it {}.".format(existing_invoice.invoice_number, blocked),
            )

    selected_quotations: list[ServiceRequestQuotation] = []
    if payload.include_quotations:
        eligible = [
            quotation for quotation in (db_sr.quotations or [])
            if quotation.status not in {"paid", "partially_paid", "included_in_invoice", "cancelled", "rejected"}
        ]
        selected_ids = set(payload.quotation_ids or [])
        selected_quotations = [
            quotation for quotation in eligible
            if payload.quotation_ids is None or quotation.id in selected_ids
        ]

    newly_selected = list(selected_quotations)
    tax_exempt = is_tax_exempt(db_sr)
    if tax_exempt:
        # Quoted with tax before the facility was exempt: it goes on without it.
        for quotation in newly_selected:
            quotation.amount = quotation_amount_before_tax(quotation)
            quotation.tax_amount = Decimal("0")
            quotation.tax_rate = Decimal("0")
    if revising:
        # Quotations already on the invoice stay on it.
        selected_quotations = [
            quotation for quotation in (db_sr.quotations or []) if quotation.status == "included_in_invoice"
        ] + newly_selected

    service_amount = (
        _money(payload.labor_fee_override).quantize(Decimal("0.01"))
        if payload.labor_fee_override is not None
        else _calculate_service_cost(db_sr)
    )
    service_call_fee = (
        _money(payload.service_call_fee).quantize(Decimal("0.01"))
        if payload.service_call_fee is not None
        else _tier_service_call_fee(db_sr)
    )
    travel_charges = _money(payload.travel_charges).quantize(Decimal("0.01"))
    # A quotation goes onto the invoice at its amount before its own tax:
    # the invoice is taxed as a whole instead.
    # Each quotation at its full amount, its own tax included, as the customer accepted it.
    quotation_amount = sum((_quotation_invoice_amount(quotation) for quotation in selected_quotations), Decimal("0"))
    subtotal = (service_call_fee + service_amount + travel_charges + quotation_amount).quantize(Decimal("0.01"))
    taxable_amount = service_invoice_taxable_amount(
        service_call_fee, service_amount, quotation_amount, includes_quotation=bool(selected_quotations),
    )
    # Left out, the tax is 8.25% of the taxable amount; an amount sent is what the administrator set.
    tax_entered = payload.tax_amount is not None
    tax_amount = (
        _money(payload.tax_amount).quantize(Decimal("0.01")) if tax_entered else tax_on(taxable_amount)
    )
    if tax_exempt:
        # No tax, even typed in. Tax already paid on a reopened invoice stays: a paid invoice never goes down.
        already_paid = revising and _has_payment(existing_invoice)
        tax_amount = min(tax_amount, _money(existing_invoice.tax_amount)) if already_paid else Decimal("0.00")
    discount_amount = _money(payload.discount_amount).quantize(Decimal("0.01"))
    total_amount = max((subtotal + tax_amount - discount_amount).quantize(Decimal("0.01")), Decimal("0"))

    if revising:
        return _revise_service_invoice(
            db, db_sr, existing_invoice, current_user, payload=payload,
            service_amount=service_amount, service_call_fee=service_call_fee,
            travel_charges=travel_charges, quotation_amount=quotation_amount,
            subtotal=subtotal, taxable_amount=taxable_amount, tax_amount=tax_amount,
            tax_entered=tax_entered, discount_amount=discount_amount, total_amount=total_amount,
            selected_quotations=selected_quotations, newly_selected=newly_selected,
        )

    facility = db_sr.facility
    invoice = Invoice(

        invoice_type=InvoiceType.SERVICE,
        customer_name=(facility.billing_name or facility.name) if facility else (db_sr.requested_by_name or "Service Customer"),
        customer_email=(facility.billing_email or facility.email) if facility else "billing@example.com",
        customer_phone=facility.phone if facility else None,
        customer_address=_facility_billing_address(facility),
        facility_id=db_sr.facility_id,
        service_request_id=db_sr.id,
        subtotal=subtotal,
        tax_amount=tax_amount,
        discount_amount=discount_amount,
        total_amount=total_amount,
        amount_paid=Decimal("0"),
        balance_due=total_amount,
        status=InvoiceStatus.PENDING,
        issue_date=date.today(),
        due_date=payload.due_date or date.today() + timedelta(days=30),
        payment_terms="Net 30",
        payment_method=payload.payment_method,
        document_notes=_quotation_notes(selected_quotations, numbered=len(selected_quotations) > 1),
        notes=f"__FEES__:labor={service_amount},travel={travel_charges},service_call={service_call_fee},{QUOTES_WITH_TAX}::{payload.notes or f'Service invoice for {db_sr.request_number}.'}",
        service_work_entries=service_work_entries(
            db_sr, {edit.key: edit.model_dump() for edit in payload.work_entries or []},
        ),
    )
    assign_unique_number(
        db, invoice, "invoice_number", prefix=SERVICE_INVOICE_PREFIX)
    record_invoice_created(db, invoice, current_user, f"Service invoice created for {db_sr.request_number}")

    for quotation in selected_quotations:
        active_authorization = _latest_active_authorization(quotation)
        if active_authorization:
            active_authorization.status = "fulfilled_in_invoice"
            active_authorization.invalidated_at = datetime.utcnow()
        quotation.status = "included_in_invoice"
        quotation.updated_at = datetime.utcnow()
        _append_quotation_ledger(
            db,
            quotation,
            "included_in_service_invoice",
            current_user,
            # Billed at its amount before tax: the invoice is taxed as a whole.
            amount=_quotation_invoice_amount(quotation),
            details={"invoice_id": invoice.id, "invoice_number": invoice.invoice_number},
        )

    db_sr.billing_status = "pending"
    db_sr.invoice_deleted = False
    history = list(db_sr.history or [])
    history.append(_history_entry("service_invoice_generated", current_user, {
        "invoice_id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "service_amount": str(service_amount),
        "service_call_fee": str(service_call_fee),
        "included_quotation_ids": [quotation.id for quotation in selected_quotations],
        "included_quotation_total": str(quotation_amount),
        "travel_charges": str(travel_charges),
        "tax_rate": "0" if is_tax_exempt(db_sr) else str(SERVICE_TAX_RATE),
        "taxable_amount": str(taxable_amount),
        "tax_amount": str(tax_amount),
        "tax_entered": tax_entered,
        "total_amount": str(total_amount),
        "quotations_billed_separately": not payload.include_quotations,
    }))
    db_sr.history = history
    create_notifications(
        db,
        user_ids=[uid for uid in {db_sr.requester_id, db_sr.assigned_technician_id} if uid and uid != current_user.id],
        title="Service invoice generated",
        message=f"Invoice {invoice.invoice_number} was generated for {db_sr.request_number}.",
        notification_type="service_request",
        link_url=f"/billing?highlightInvoice={invoice.id}",
        actor_id=current_user.id,
    )
    db.commit()
    db.refresh(invoice)
    return _service_invoice_response(invoice)


def _revise_service_invoice(
    db: Session,
    db_sr: ServiceRequest,
    invoice: Invoice,
    user: User,
    *,
    payload: "ServiceInvoiceCreate",
    service_amount: Decimal,
    service_call_fee: Decimal,
    travel_charges: Decimal,
    quotation_amount: Decimal,
    subtotal: Decimal,
    taxable_amount: Decimal,
    tax_amount: Decimal,
    tax_entered: bool,
    discount_amount: Decimal,
    total_amount: Decimal,
    selected_quotations: list,
    newly_selected: list,
) -> dict[str, Any]:
    """Put the request's current work and rates on its existing invoice.

    The invoice keeps its number, issue date and payment link; its figures
    become what the request now says. Every change is in its ledger.

    A paid or partly paid invoice keeps what was paid, and any card fee paid
    on it stays part of its total. It can only grow: the new work is its
    balance, approved by Billing before it can be paid.
    """
    paid = _has_payment(invoice)
    card_fee = _money(invoice.card_fee_amount)
    previous_charges = (_money(invoice.total_amount) - card_fee).quantize(Decimal("0.01"))
    if paid and total_amount < previous_charges:
        raise HTTPException(
            status_code=409,
            detail="Invoice {} has been paid: updating it would lower it from ${:,.2f} to ${:,.2f}. "
                   "A paid invoice can only have work added.".format(invoice.invoice_number, previous_charges, total_amount),
        )
    added = (total_amount - previous_charges).quantize(Decimal("0.01"))
    total_amount = (total_amount + card_fee).quantize(Decimal("0.01"))
    previous_status = invoice.status
    before_values = {field: getattr(invoice, field) for field in ("subtotal", "tax_amount", "discount_amount", "total_amount")}
    before_line_items = editable_line_items(invoice.notes)
    before_summary_rows = editable_summary_rows(invoice.notes)
    note_text = payload.notes or _strip_fee_prefix(invoice.notes) or "Service invoice for {}.".format(db_sr.request_number)

    invoice.subtotal = subtotal
    invoice.tax_amount = tax_amount
    invoice.discount_amount = discount_amount
    invoice.total_amount = total_amount
    invoice.balance_due = max((total_amount - _money(invoice.amount_paid)).quantize(Decimal("0.01")), Decimal("0"))
    if payload.due_date:
        invoice.due_date = payload.due_date
    if payload.payment_method is not None:
        invoice.payment_method = payload.payment_method
    # Rebuilt from the request: Billing's hand-edited lines, if any, are replaced.
    invoice.notes = "__FEES__:labor={},travel={},service_call={},{}::{}".format(
        service_amount, travel_charges, service_call_fee, QUOTES_WITH_TAX, note_text)
    invoice.service_work_entries = service_work_entries(
        db_sr, {edit.key: edit.model_dump() for edit in payload.work_entries or []},
    )

    # Quotations added now bring their notes, after what the invoice already says.
    added_notes = _quotation_notes(newly_selected, numbered=True)
    if added_notes:
        invoice.document_notes = "\n\n".join(part for part in [(invoice.document_notes or "").strip(), added_notes] if part)
    for quotation in newly_selected:
        active_authorization = _latest_active_authorization(quotation)
        if active_authorization:
            active_authorization.status = "fulfilled_in_invoice"
            active_authorization.invalidated_at = datetime.utcnow()
        quotation.status = "included_in_invoice"
        quotation.updated_at = datetime.utcnow()
        _append_quotation_ledger(
            db, quotation, "included_in_service_invoice", user,
            amount=_quotation_invoice_amount(quotation),
            details={"invoice_id": invoice.id, "invoice_number": invoice.invoice_number},
        )

    if paid:
        invoice.status = InvoiceStatus.PAID if invoice.balance_due <= 0 else InvoiceStatus.PARTIALLY_PAID
        record_status_change(db, invoice, previous_status, user)
        if added > 0:
            add_invoice_transaction(
                db, invoice, "reopen_addition", added,
                description="{} reopened after payment: ${:,.2f} of new work added".format(db_sr.request_number, added),
                user=user, reference_prefix="REV",
            )
    # It must be approved again before it can be paid -- a paid invoice only
    # when it now has more to pay; one with nothing added stays as it was.
    if not paid or added > 0:
        invalidate_invoice_approval(db, invoice, user, reason="Service invoice updated after the request was reopened")
        db_sr.billing_status = "pending"
    record_invoice_edit(
        db, invoice, before_values=before_values, before_line_items=before_line_items,
        before_summary_rows=before_summary_rows, user=user,
    )
    db_sr.invoice_needs_revision = False
    db_sr.invoice_deleted = False
    history = list(db_sr.history or [])
    history.append(_history_entry("service_invoice_revised", user, {
        "invoice_id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "previous_total": str(before_values["total_amount"]),
        "service_amount": str(service_amount),
        "service_call_fee": str(service_call_fee),
        "included_quotation_ids": [quotation.id for quotation in selected_quotations],
        "included_quotation_total": str(quotation_amount),
        "travel_charges": str(travel_charges),
        "tax_rate": "0" if is_tax_exempt(db_sr) else str(SERVICE_TAX_RATE),
        "taxable_amount": str(taxable_amount),
        "tax_amount": str(tax_amount),
        "tax_entered": tax_entered,
        "total_amount": str(total_amount),
        "amount_paid": str(_money(invoice.amount_paid)),
        "added_after_payment": str(added) if paid else None,
    }))
    db_sr.history = history
    db.commit()
    db.refresh(invoice)
    return _service_invoice_response(invoice)


class ServiceRequestReopen(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/{request_id}/reopen", response_model=ServiceRequestResponse)
def reopen_service_request(
    request_id: int,
    payload: ServiceRequestReopen,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Reopen a completed request so it can be worked on and closed again.

    Admins and Super Admins only, with a reason. Never once its invoice has
    been paid or partly paid, or while a payment is on its way. The invoice
    keeps its number; it is taken out of approval -- so it cannot be paid --
    and is updated when the request is closed again. Internal: the facility is
    not notified.

    A paid or partly paid invoice may be reopened too: new work is added to it
    when the request is closed again, and it never goes down. Fully paid, it
    has nothing to pay, so it stays approved and as the customer sees it.
    """
    _require_reopen_admin(current_user)
    db.query(ServiceRequest.id).filter(ServiceRequest.id == request_id).with_for_update().first()
    db_sr = db.query(ServiceRequest).filter(ServiceRequest.id == request_id).first()
    if not db_sr:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, db_sr.facility_id)
    if db_sr.status != ServiceRequestStatus.COMPLETED:
        raise HTTPException(status_code=409, detail="Only a completed service request can be reopened")
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=400, detail="Give the reason for reopening")

    invoice = _active_service_invoice(db, db_sr.id, for_update=True)
    fully_paid = invoice is not None and _has_payment(invoice) and _money(invoice.balance_due) <= 0
    if invoice is not None:
        blocked = _invoice_payment_block(db, invoice, paid_ok=True)
        if blocked:
            raise HTTPException(
                status_code=409,
                detail="{} cannot be reopened: its invoice {} {}.".format(
                    db_sr.request_number, invoice.invoice_number, blocked),
            )
        if not fully_paid:
            invalidate_invoice_approval(db, invoice, current_user, reason="Service request reopened: {}".format(reason))
        add_invoice_transaction(
            db, invoice, "revision_started", invoice.total_amount,
            description="{} reopened: {}. Invoice {} will be updated when the request is closed again.".format(
                db_sr.request_number, reason, invoice.invoice_number),
            user=current_user, reference_prefix="REV",
        )

    db_sr.status = ServiceRequestStatus.IN_PROGRESS
    db_sr.completed_at = None
    if not fully_paid:
        db_sr.billing_status = "pending"
    db_sr.invoice_needs_revision = invoice is not None
    if invoice is not None:
        # A live invoice: whatever the old flag said, it was never deleted.
        db_sr.invoice_deleted = False
    history = list(db_sr.history or [])
    history.append(_history_entry("request_reopened", current_user, {
        "reason": reason,
        "status": {"from": ServiceRequestStatus.COMPLETED.value, "to": ServiceRequestStatus.IN_PROGRESS.value},
        "invoice_number": invoice.invoice_number if invoice is not None else None,
        "invoice_total": str(invoice.total_amount) if invoice is not None else None,
        "invoice_paid": str(_money(invoice.amount_paid)) if invoice is not None else None,
    }))
    db_sr.history = history
    db.commit()
    if db_sr.assigned_technician_id and db_sr.assigned_technician_id != current_user.id:
        create_notification(
            db,
            user_id=db_sr.assigned_technician_id,
            title="Service request reopened",
            message="{} was reopened: {}".format(db_sr.request_number, reason),
            notification_type="service_request",
            link_url="/service-requests/{}".format(db_sr.id),
            actor_id=current_user.id,
        )
        db.commit()
    return get_service_request(request_id, db, current_user)


@router.post("/{request_id}/cancel-invoice", response_model=ServiceRequestResponse)
def cancel_service_request_invoice(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Cancel the request's invoice so the request can be invoiced again."""
    db.query(ServiceRequest.id).filter(ServiceRequest.id == request_id).with_for_update().first()
    db_sr = db.query(ServiceRequest).filter(ServiceRequest.id == request_id).first()
    if not db_sr:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, db_sr.facility_id)
    _cancel_service_invoice(db, db_sr, current_user)
    db.commit()
    return get_service_request(request_id, db, current_user)


@router.post("/{request_id}/clock-in", response_model=ServiceRequestResponse)
def clock_in_service_request(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Start a technician work session and move the request into progress."""
    db_sr = _load_service_request_for_work(db, request_id, current_user)
    if _active_clock_session(db_sr):
        raise HTTPException(status_code=400, detail="A work session is already active for this service request")

    now = datetime.utcnow()
    if db_sr.status == ServiceRequestStatus.ASSIGNED:
        db_sr.status = ServiceRequestStatus.IN_PROGRESS
        if not db_sr.started_at:
            db_sr.started_at = now
    elif db_sr.status != ServiceRequestStatus.IN_PROGRESS:
        raise HTTPException(status_code=400, detail="Service request must be assigned before clock-in")

    session_id = uuid.uuid4().hex
    history = list(db_sr.history or [])
    history.append(_history_entry("technician_clock_in", current_user, {
        "session_id": session_id,
        "clocked_in_at": now.isoformat() + "Z",
    }))
    db_sr.history = history
    db.commit()
    db.refresh(db_sr)
    return _enrich(
        db.query(ServiceRequest)
        .options(
            joinedload(ServiceRequest.facility),
            joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(ServiceRequest.requester),
            joinedload(ServiceRequest.assigned_technician),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.line_items),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequest.id == db_sr.id)
        .first()
    )


class ActiveSessionAdjust(BaseModel):
    session_hours: float


@router.post("/{request_id}/work-sessions", response_model=ServiceRequestResponse)
def create_manual_work_session(
    request_id: int,
    session: ServiceRequestWorkSessionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Save one manual technician work-session ledger entry."""
    db_sr = _load_service_request_for_work(db, request_id, current_user, session.session_id)
    session_id = session.session_id or uuid.uuid4().hex
    if session.session_id and any(
        entry.get("action") in {"technician_work_session", "technician_clock_out"}
        and (entry.get("changes") or {}).get("session_id") == session_id
        for entry in (db_sr.history or [])
    ):
        # Idempotent retry: the session, stock issuance, and ledger entry were
        # already committed together in the original request.
        return get_service_request(request_id, db, current_user)

    requested_status: Optional[ServiceRequestStatus] = None
    if session.status:
        try:
            requested_status = ServiceRequestStatus(session.status)
        except ValueError as error:
            raise HTTPException(status_code=400, detail="Invalid service request status") from error

        if requested_status != db_sr.status and requested_status not in VALID_TRANSITIONS.get(db_sr.status, []):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Cannot transition from '{db_sr.status.value}' to '{requested_status.value}'. "
                    f"Allowed: {[item.value for item in VALID_TRANSITIONS.get(db_sr.status, [])]}"
                ),
            )

    break_minutes = Decimal(str(session.break_minutes or 0))
    if break_minutes < 0:
        raise HTTPException(status_code=400, detail="Break time cannot be negative")

    manual_total_hours = Decimal(str(session.total_work_hours)) if session.total_work_hours is not None else None
    if manual_total_hours is not None and manual_total_hours < 0:
        raise HTTPException(status_code=400, detail="Total work hours cannot be negative")
    total_mileage = Decimal(str(session.total_mileage)) if session.total_mileage is not None else Decimal("0")
    if total_mileage < 0:
        raise HTTPException(status_code=400, detail="Total mileage cannot be negative")

    start_time = session.start_time
    end_time = session.end_time
    duration_source = "manual_total_hours"
    raw_hours: Optional[Decimal] = None
    if manual_total_hours is not None and manual_total_hours > 0:
        duration_hours = manual_total_hours.quantize(Decimal("0.01"))
    else:
        if not start_time or not end_time:
            raise HTTPException(status_code=400, detail="Start/end time or total work hours is required")
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)
        if end_time <= start_time:
            raise HTTPException(status_code=400, detail="End time must be after start time")
        raw_hours = Decimal(str((end_time - start_time).total_seconds() / 3600))
        break_hours = break_minutes / Decimal("60")
        duration_hours = max(raw_hours - break_hours, Decimal("0")).quantize(Decimal("0.01"))
        duration_source = "start_end_time"

    diagnosis = (session.diagnosis or "").strip()
    work_done = (session.work_done or "").strip()
    notes = (session.notes or "").strip()
    test_equipment_used = _test_equipment_history_items(db, list(session.test_equipment_ids or []))
    part_usages = list(session.part_usages or [])
    if duration_hours <= 0:
        raise HTTPException(status_code=400, detail="Work-session duration must be greater than zero after break time")
    # Hours logged must say what was found and what was done; notes, parts and test equipment are optional.
    if not diagnosis or not work_done:
        raise HTTPException(status_code=400, detail="Enter the diagnosis and the work done for this work session")

    now = datetime.utcnow()
    if db_sr.status == ServiceRequestStatus.NEW:
        raise HTTPException(status_code=400, detail="Assign a technician before saving work")
    if not db_sr.started_at:
        db_sr.started_at = now

    existing_hours = Decimal(str(db_sr.time_spent_hours or 0))
    db_sr.time_spent_hours = existing_hours + duration_hours
    db_sr.total_cost = _calculate_service_cost(db_sr)

    previous_status = db_sr.status
    target_status = requested_status
    if target_status is None and previous_status == ServiceRequestStatus.ASSIGNED:
        target_status = ServiceRequestStatus.IN_PROGRESS

    if target_status is not None and target_status != previous_status:
        if target_status == ServiceRequestStatus.COMPLETED:
            if _active_clock_session(db_sr):
                raise HTTPException(status_code=400, detail="End the active work session before marking this service request complete")
            db_sr.completed_at = now
        elif target_status in SERVICE_WORKFLOW_STATUSES and not db_sr.started_at:
            db_sr.started_at = now
        db_sr.status = target_status
        db_sr.total_cost = _calculate_service_cost(db_sr)

    parts_used = _consume_service_parts(db, db_sr, part_usages, current_user, session_id)
    history = list(db_sr.history or [])
    session_changes = {
        "session_id": session_id,
        "break_minutes": float(break_minutes),
        "duration_hours": float(duration_hours),
        "total_work_hours": float(duration_hours),
        "total_mileage": float(total_mileage.quantize(Decimal("0.01"))),
        "duration_source": duration_source,
        "total_hours": float(db_sr.time_spent_hours or 0),
        "diagnosis": diagnosis,
        "work_done": work_done,
        "notes": notes,
        "test_equipment": test_equipment_used,
        "parts": parts_used,
        "status": (
            {"from": previous_status.value, "to": db_sr.status.value}
            if previous_status != db_sr.status
            else db_sr.status.value
        ),
    }
    if start_time:
        session_changes["start_time"] = start_time.isoformat()
        # Compatibility for report utilities that still read clock fields.
        session_changes["clocked_in_at"] = start_time.isoformat()
    if end_time:
        session_changes["end_time"] = end_time.isoformat()
        session_changes["clocked_out_at"] = end_time.isoformat()
    if raw_hours is not None:
        session_changes["raw_hours"] = float(raw_hours.quantize(Decimal("0.01")))
    history.append(_history_entry("technician_work_session", current_user, session_changes))
    db_sr.history = history

    if previous_status != db_sr.status:
        recipients = {db_sr.requester_id, db_sr.assigned_technician_id}
        create_notifications(
            db,
            user_ids=[user_id for user_id in recipients if user_id and user_id != current_user.id],
            title="Service request updated",
            message=f"Service request {db_sr.request_number} is now {db_sr.status.value.replace('_', ' ')}.",
            notification_type="service_request",
            link_url=f"/service-requests/{db_sr.id}",
            actor_id=current_user.id,
        )
    db.commit()
    db.refresh(db_sr)
    return _enrich(
        db.query(ServiceRequest)
        .options(
            joinedload(ServiceRequest.facility),
            joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(ServiceRequest.requester),
            joinedload(ServiceRequest.assigned_technician),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.line_items),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequest.id == db_sr.id)
        .first()
    )


@router.patch("/{request_id}/active-session", response_model=ServiceRequestResponse)
def adjust_active_session(
    request_id: int,
    body: ActiveSessionAdjust,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Admin-only: adjust the effective start time of the active clock session."""
    if not _is_internal_service_user(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    db_sr = db.query(ServiceRequest).filter(ServiceRequest.id == request_id).first()
    if not db_sr:
        raise HTTPException(status_code=404, detail="Service request not found")

    history = list(db_sr.history or [])
    active_idx = None
    for i in range(len(history) - 1, -1, -1):
        action = history[i].get("action")
        if action == "technician_clock_out":
            break
        if action == "technician_clock_in":
            active_idx = i
            break

    if active_idx is None:
        raise HTTPException(status_code=400, detail="No active clock session found")

    hours = max(float(body.session_hours), 0)
    new_start = datetime.now(timezone.utc) - timedelta(hours=hours)
    history = copy.deepcopy(db_sr.history or [])
    history[active_idx]["changes"]["clocked_in_at"] = new_start.isoformat()
    db_sr.history = history
    flag_modified(db_sr, "history")
    db.commit()
    db.refresh(db_sr)

    return _enrich(
        db.query(ServiceRequest)
        .options(
            joinedload(ServiceRequest.facility),
            joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(ServiceRequest.requester),
            joinedload(ServiceRequest.assigned_technician),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.line_items),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequest.id == db_sr.id)
        .first()
    )


@router.post("/{request_id}/clock-out", response_model=ServiceRequestResponse)
def clock_out_service_request(
    request_id: int,
    clock_out: ServiceRequestClockOutCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """End the active technician work session, add duration, and store session report details."""
    db_sr = _load_service_request_for_work(db, request_id, current_user)
    active = _active_clock_session(db_sr)
    if not active:
        raise HTTPException(status_code=400, detail="No active work session found")

    diagnosis = (clock_out.diagnosis or "").strip()
    work_done = (clock_out.work_done or "").strip()
    notes = (clock_out.notes or "").strip()
    test_equipment_ids = list(dict.fromkeys(clock_out.test_equipment_ids or []))
    part_usages = list(clock_out.part_usages or [])
    total_mileage = Decimal(str(clock_out.total_mileage)) if clock_out.total_mileage is not None else Decimal("0")
    if total_mileage < 0:
        raise HTTPException(status_code=400, detail="Total mileage cannot be negative")
    # Hours logged must say what was found and what was done; notes, parts and test equipment are optional.
    if not diagnosis or not work_done:
        raise HTTPException(status_code=400, detail="Enter the diagnosis and the work done before clocking out")

    test_equipment_used = []
    if test_equipment_ids:
        equipment_rows = (
            db.query(TestEquipment)
            .filter(TestEquipment.id.in_(test_equipment_ids))
            .all()
        )
        found_ids = {item.id for item in equipment_rows}
        missing_ids = [item_id for item_id in test_equipment_ids if item_id not in found_ids]
        if missing_ids:
            raise HTTPException(status_code=404, detail=f"Test equipment not found: {', '.join(map(str, missing_ids))}")
        equipment_by_id = {item.id: item for item in equipment_rows}
        test_equipment_used = [
            {
                "id": item.id,
                "tem": item.tem,
                "mrf": item.mrf,
                "model": item.model,
                "serial_number": item.serial_number,
                "description": item.description,
                "asset": item.asset,
                "image_url": item.image_url,
            }
            for item in (equipment_by_id[item_id] for item_id in test_equipment_ids)
        ]

    now = datetime.now(timezone.utc)
    changes = active.get("changes") or {}
    clocked_in_str = changes.get("clocked_in_at") or active.get("timestamp")
    clocked_in_at = datetime.fromisoformat(clocked_in_str)
    if clocked_in_at.tzinfo is None:
        clocked_in_at = clocked_in_at.replace(tzinfo=timezone.utc)
    duration_hours = max((now - clocked_in_at).total_seconds() / 3600, 0)
    rounded_hours = Decimal(str(round(duration_hours, 2)))
    existing_hours = Decimal(str(db_sr.time_spent_hours or 0))
    db_sr.time_spent_hours = existing_hours + rounded_hours
    db_sr.total_cost = _calculate_service_cost(db_sr)

    session_id = changes.get("session_id") or uuid.uuid4().hex
    parts_used = _consume_service_parts(db, db_sr, part_usages, current_user, session_id)
    history = list(db_sr.history or [])
    history.append(_history_entry("technician_clock_out", current_user, {
        "session_id": session_id,
        "clocked_in_at": clocked_in_at.isoformat(),
        "clocked_out_at": now.isoformat(),
        "duration_hours": float(rounded_hours),
        "total_mileage": float(total_mileage.quantize(Decimal("0.01"))),
        "total_hours": float(db_sr.time_spent_hours or 0),
        "diagnosis": diagnosis,
        "work_done": work_done,
        "notes": notes,
        "test_equipment": test_equipment_used,
        "parts": parts_used,
    }))
    db_sr.history = history
    db.commit()
    db.refresh(db_sr)
    return _enrich(
        db.query(ServiceRequest)
        .options(
            joinedload(ServiceRequest.facility),
            joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(ServiceRequest.requester),
            joinedload(ServiceRequest.assigned_technician),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.line_items),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequest.id == db_sr.id)
        .first()
    )


@router.post("/{request_id}/notes", response_model=ServiceRequestResponse)
def add_service_request_note(
    request_id: int,
    note_in: ServiceRequestNoteCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Append a technician/admin service note to the request history."""
    note = (note_in.note or "").strip()
    if not note:
        raise HTTPException(status_code=400, detail="Note is required")
    db_sr = _load_service_request_for_work(db, request_id, current_user)
    history = list(db_sr.history or [])
    history.append(_history_entry("service_note", current_user, {"note": note}))
    db_sr.history = history
    db.commit()
    db.refresh(db_sr)
    return _enrich(
        db.query(ServiceRequest)
        .options(
            joinedload(ServiceRequest.facility),
            joinedload(ServiceRequest.equipment).joinedload(Equipment.tier),
            joinedload(ServiceRequest.requester),
            joinedload(ServiceRequest.assigned_technician),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.line_items),
            joinedload(ServiceRequest.quotations).joinedload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequest.id == db_sr.id)
        .first()
    )


@router.post("/{request_id}/work-order-additions", response_model=ServiceRequestResponse)
def add_to_work_order(
    request_id: int,
    addition: ServiceRequestWorkOrderAdditionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Record what was left out of the work order, without time.

    A part used, a note, diagnosis or test equipment forgotten in a work
    session. No hours are added, so the labour billed is unchanged; the status
    changes only if one is chosen, by a work session's rules. That includes
    closing the request, with or without hours logged: labour bills what was
    logged, which may be nothing, and an administrator can still correct the
    hours until it is invoiced. Parts come out of stock as in a work session and
    are billed only through a quotation, as before. Open to the assigned
    technician and administrators while the request is being worked on and,
    once completed, until it is invoiced; never after.
    """
    db_sr = (
        db.query(ServiceRequest)
        .filter(ServiceRequest.id == request_id)
        .with_for_update()
        .first()
    )
    if not db_sr:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, db_sr.facility_id)
    if not _can_work_on_service(current_user, db_sr):
        raise HTTPException(status_code=403, detail="Only the assigned technician or an admin can add to the work order")
    addition_id = addition.addition_id or uuid.uuid4().hex
    if addition.addition_id and any(
        entry.get("action") == "work_order_addition"
        and (entry.get("changes") or {}).get("addition_id") == addition_id
        for entry in (db_sr.history or [])
    ):
        # Idempotent retry: the addition and its stock issuance were committed together.
        return get_service_request(request_id, db, current_user)
    if db_sr.status == ServiceRequestStatus.CANCELLED:
        raise HTTPException(status_code=400, detail="A cancelled service request cannot be added to")
    if db_sr.status == ServiceRequestStatus.NEW or not db_sr.assigned_technician_id:
        raise HTTPException(status_code=400, detail="Assign a technician before adding to the work order")
    if _work_order_locked(db, db_sr):
        raise HTTPException(
            status_code=409,
            detail="This service request has been invoiced; nothing more can be added to its work order",
        )

    diagnosis = (addition.diagnosis or "").strip()
    work_done = (addition.work_done or "").strip()
    notes = (addition.notes or "").strip()
    test_equipment_used = _test_equipment_history_items(db, list(dict.fromkeys(addition.test_equipment_ids or [])))
    part_usages = list(addition.part_usages or [])
    # Without hours nothing is required. With nothing in it, it can still change the status
    # (to Completed, say); with nothing in it and no change of status, there is nothing to save.
    has_content = bool(diagnosis or work_done or notes or test_equipment_used or part_usages)

    # A status change made with the addition follows a work session's rules.
    requested_status: Optional[ServiceRequestStatus] = None
    if addition.status:
        try:
            requested_status = ServiceRequestStatus(addition.status)
        except ValueError as error:
            raise HTTPException(status_code=400, detail="Invalid service request status") from error
        if requested_status == db_sr.status:
            requested_status = None
        elif requested_status not in VALID_TRANSITIONS.get(db_sr.status, []):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Cannot transition from '{db_sr.status.value}' to '{requested_status.value}'. "
                    f"Allowed: {[item.value for item in VALID_TRANSITIONS.get(db_sr.status, [])]}"
                ),
            )
    if not has_content and requested_status is None:
        raise HTTPException(
            status_code=400,
            detail="Nothing to save: add something to the work order, or change the service status",
        )
    previous_status = db_sr.status
    if requested_status is not None:
        now = datetime.utcnow()
        if requested_status == ServiceRequestStatus.COMPLETED:
            if _active_clock_session(db_sr):
                raise HTTPException(status_code=400, detail="End the active work session before marking this service request complete")
            db_sr.completed_at = now
        elif requested_status in SERVICE_WORKFLOW_STATUSES and not db_sr.started_at:
            db_sr.started_at = now
        db_sr.status = requested_status
        db_sr.total_cost = _calculate_service_cost(db_sr)

    history = list(db_sr.history or [])
    if has_content:
        parts_used = _consume_service_parts(
            db, db_sr, part_usages, current_user, addition_id, source="Work order addition",
        )
        history.append(_history_entry("work_order_addition", current_user, {
            "addition_id": addition_id,
            "diagnosis": diagnosis,
            "work_done": work_done,
            "notes": notes,
            "test_equipment": test_equipment_used,
            "parts": parts_used,
            "status": (
                {"from": previous_status.value, "to": db_sr.status.value}
                if previous_status != db_sr.status
                else db_sr.status.value
            ),
        }))
    else:
        # Only the status changed: recorded as that, not as an empty addition (nothing reaches the invoice).
        history.append(_history_entry("status_changed", current_user, {
            "status": {"from": previous_status.value, "to": db_sr.status.value},
        }))
    db_sr.history = history
    if previous_status != db_sr.status:
        recipients = {db_sr.requester_id, db_sr.assigned_technician_id}
        create_notifications(
            db,
            user_ids=[user_id for user_id in recipients if user_id and user_id != current_user.id],
            title="Service request updated",
            message=f"Service request {db_sr.request_number} is now {db_sr.status.value.replace('_', ' ')}.",
            notification_type="service_request",
            link_url=f"/service-requests/{db_sr.id}",
            actor_id=current_user.id,
        )
    db.commit()
    return get_service_request(request_id, db, current_user)


@router.post("/{request_id}/hours-corrections", response_model=ServiceRequestResponse)
def correct_service_hours(
    request_id: int,
    correction: ServiceRequestHoursCorrectionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """An administrator corrects the request's total work hours, with a reason.

    For hours that were forgotten or mistyped. The new total bills as labour
    and the correction - from, to, reason, who - is kept in the history; the
    technicians' logged sessions are left exactly as they were. Possible until
    the request is invoiced; never after.
    """
    if not _is_internal_service_user(current_user) or not has_module_permission(current_user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Only an administrator with Billing edit permission can correct hours")
    db_sr = (
        db.query(ServiceRequest)
        .filter(ServiceRequest.id == request_id)
        .with_for_update()
        .first()
    )
    if not db_sr:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, db_sr.facility_id)
    if db_sr.status in {ServiceRequestStatus.NEW, ServiceRequestStatus.CANCELLED}:
        raise HTTPException(status_code=400, detail="Hours can be corrected once work has started, and not on a cancelled request")
    if _work_order_locked(db, db_sr):
        raise HTTPException(
            status_code=409,
            detail="This service request has been invoiced; its hours can no longer be corrected",
        )
    reason = correction.reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=400, detail="Give the reason for the correction")
    previous = Decimal(str(db_sr.time_spent_hours or 0)).quantize(Decimal("0.01"))
    corrected = Decimal(str(correction.total_hours)).quantize(Decimal("0.01"))
    if corrected == previous:
        raise HTTPException(status_code=400, detail=f"Total hours are already {previous}")

    db_sr.time_spent_hours = corrected
    db_sr.total_cost = _calculate_service_cost(db_sr)
    history = list(db_sr.history or [])
    history.append(_history_entry("hours_correction", current_user, {
        "from_hours": float(previous),
        "to_hours": float(corrected),
        "reason": reason,
    }))
    db_sr.history = history
    db.commit()
    return get_service_request(request_id, db, current_user)


@router.delete("/{request_id}")
def delete_service_request(
    request_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Delete a service request (admin only)."""
    if not _is_internal_service_user(current_user):
        raise HTTPException(status_code=403, detail="Only an administrator can delete a service request")
    db_sr = db.query(ServiceRequest).filter(ServiceRequest.id == request_id).first()
    if not db_sr:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, db_sr.facility_id)
    db.delete(db_sr)
    db.commit()
    return {"detail": "Service request deleted"}


# ══════════════════════════════════════════════════════════════════════════════
# ── QUOTATION ENDPOINTS ──────────────────────────────────────────────────────
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/{request_id}/quotations", response_model=ServiceRequestQuotationResponse, status_code=status.HTTP_201_CREATED)
def create_quotation(
    request_id: int,
    quotation_in: ServiceRequestQuotationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Create a new quotation for a service request. Multiple quotations allowed.
    Quotation can only be created if the service is NOT completed."""
    if not (_is_internal_service_user(current_user) or acts_as_technician(current_user)):
        raise HTTPException(status_code=403, detail="Not enough permissions")

    db_sr = db.query(ServiceRequest).filter(ServiceRequest.id == request_id).first()
    if not db_sr:
        raise HTTPException(status_code=404, detail="Service request not found")
    _require_service_facility_access(db, current_user, db_sr.facility_id)
    if (not _is_internal_service_user(current_user) and acts_as_technician(current_user)
            and db_sr.assigned_technician_id != current_user.id):
        raise HTTPException(status_code=403, detail="You can only create quotations for service requests assigned to you")

    if db_sr.status in {ServiceRequestStatus.COMPLETED, ServiceRequestStatus.CANCELLED}:
        raise HTTPException(status_code=400, detail="Cannot create quotation for a completed or cancelled service request")

    # Generate quotation number
    count = db.query(ServiceRequestQuotation).filter(
        ServiceRequestQuotation.service_request_id == request_id
    ).count()
    quotation_number = f"{db_sr.request_number}-Q{count + 1:02d}"

    # The lines' total plus sales tax on its part and other lines.
    tax_exempt = is_tax_exempt(db_sr)
    subtotal, _taxable, tax_amount = quotation_tax(quotation_in.line_items or [], tax_exempt=tax_exempt)
    total_amount = subtotal + tax_amount

    db_quotation = ServiceRequestQuotation(
        service_request=db_sr,
        created_by_id=current_user.id,
        quotation_number=quotation_number,
        amount=total_amount,
        tax_rate=Decimal("0") if tax_exempt else SERVICE_TAX_RATE,
        tax_amount=tax_amount,
        description=quotation_in.description,
        notes=(quotation_in.notes or "").strip() or None,
    )
    db.add(db_quotation)
    db.flush()

    # Add line items
    if quotation_in.line_items:
        for li in quotation_in.line_items:
            db_item = QuotationLineItem(
                quotation_id=db_quotation.id,
                item_type=li.item_type,
                description=li.description,
                quantity=li.quantity,
                unit_price=li.unit_price,
                total=li.total,
                no_tax=li.no_tax,
            )
            db.add(db_item)

    _append_quotation_ledger(
        db,
        db_quotation,
        "created",
        current_user,
        amount=total_amount,
        details={"status": "draft"},
    )

    db.commit()
    db.refresh(db_quotation)
    create_notifications(
        db,
        user_ids=[uid for uid in {db_sr.requester_id, db_sr.assigned_technician_id} if uid and uid != current_user.id],
        title="Quotation created",
        message=f"Quotation {quotation_number} was created for {db_sr.request_number}.",
        notification_type="service_request",
        link_url=f"/service-requests/{request_id}",
        actor_id=current_user.id,
    )
    db.commit()

    return db_quotation


@router.put("/quotations/{quotation_id}", response_model=ServiceRequestQuotationResponse)
def update_quotation(
    quotation_id: int,
    quotation_in: ServiceRequestQuotationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Update a quotation. Editable until the service request is completed."""
    if not (_is_internal_service_user(current_user) or acts_as_technician(current_user)):
        raise HTTPException(status_code=403, detail="Not enough permissions")

    db_quotation = (
        db.query(ServiceRequestQuotation)
        .options(
            joinedload(ServiceRequestQuotation.service_request),
            joinedload(ServiceRequestQuotation.line_items),
        )
        .filter(ServiceRequestQuotation.id == quotation_id)
        .first()
    )
    if not db_quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    _require_service_facility_access(db, current_user, db_quotation.service_request.facility_id)
    if (not _is_internal_service_user(current_user) and acts_as_technician(current_user)
            and db_quotation.service_request.assigned_technician_id != current_user.id):
        raise HTTPException(status_code=403, detail="You can only edit quotations for service requests assigned to you")

    if db_quotation.service_request.status in {ServiceRequestStatus.COMPLETED, ServiceRequestStatus.CANCELLED}:
        raise HTTPException(status_code=400, detail="Cannot edit a quotation for a completed or cancelled service request")
    if db_quotation.status in {"paid", "partially_paid", "included_in_invoice"} or db_quotation.payments:
        raise HTTPException(status_code=400, detail="A billed or paid quotation cannot be edited")

    update_data = quotation_in.model_dump(exclude_unset=True)
    protected_statuses = {
        "authorization_requested",
        "authorized",
        "partially_paid",
        "paid",
        "included_in_invoice",
    }
    if update_data.get("status") in protected_statuses:
        raise HTTPException(
            status_code=400,
            detail="Authorization and payment statuses can only be changed through their dedicated workflow",
        )
    authorization_sensitive_change = any(
        field in update_data for field in {"description", "line_items", "status"}
    )
    active_authorization = _latest_active_authorization(db_quotation)

    if "description" in update_data:
        db_quotation.description = update_data["description"]
    # Not part of what was authorized: changing the notes keeps the authorization.
    if "notes" in update_data:
        db_quotation.notes = (update_data["notes"] or "").strip() or None
    if "status" in update_data:
        db_quotation.status = update_data["status"]

    # Replace line items if provided
    if "line_items" in update_data and update_data["line_items"] is not None:
        old_amount = db_quotation.amount
        
        # Remove old line items
        db.query(QuotationLineItem).filter(
            QuotationLineItem.quotation_id == quotation_id
        ).delete()

        for li_data in quotation_in.line_items:
            db_item = QuotationLineItem(
                quotation_id=quotation_id,
                item_type=li_data.item_type,
                description=li_data.description,
                quantity=li_data.quantity,
                unit_price=li_data.unit_price,
                total=li_data.total,
                no_tax=li_data.no_tax,
            )
            db.add(db_item)
        # New lines are quoted with today's sales tax on the part and other lines.
        tax_exempt = is_tax_exempt(db_quotation.service_request)
        subtotal, _taxable, tax_amount = quotation_tax(quotation_in.line_items, tax_exempt=tax_exempt)
        total_amount = subtotal + tax_amount
        db_quotation.tax_rate = Decimal("0") if tax_exempt else SERVICE_TAX_RATE
        db_quotation.tax_amount = tax_amount

        if total_amount != old_amount:
            # Initialize revision_history if null
            rev_history = list(db_quotation.revision_history) if db_quotation.revision_history else []
            difference = total_amount - old_amount
            
            # Format history entry
            history_entry = {
                "timestamp": datetime.utcnow().isoformat(),
                "user": current_user.full_name or current_user.username,
                "old_amount": float(old_amount),
                "new_amount": float(total_amount),
                "difference": float(difference),
            }
            rev_history.append(history_entry)
            
            # Re-assign so SQLAlchemy detects the change
            db_quotation.revision_history = rev_history

        db_quotation.amount = total_amount

    if authorization_sensitive_change and active_authorization:
        active_authorization.status = "invalidated"
        active_authorization.invalidated_at = datetime.utcnow()
        db_quotation.status = "draft"
        _append_quotation_ledger(
            db,
            db_quotation,
            "authorization_invalidated",
            current_user,
            amount=db_quotation.amount,
            details={
                "authorization_id": active_authorization.id,
                "reason": "Quotation details or amount changed",
            },
        )

    db_quotation.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(db_quotation)
    sr = db_quotation.service_request
    create_notifications(
        db,
        user_ids=[uid for uid in {sr.requester_id, sr.assigned_technician_id} if uid and uid != current_user.id],
        title="Quotation updated",
        message=f"Quotation {db_quotation.quotation_number} was updated.",
        notification_type="service_request",
        link_url=f"/service-requests/{sr.id}",
        actor_id=current_user.id,
    )
    db.commit()

    return db_quotation


@router.delete("/quotations/{quotation_id}")
def delete_quotation(
    quotation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Delete a quotation."""
    if not (_is_internal_service_user(current_user) or acts_as_technician(current_user)):
        raise HTTPException(status_code=403, detail="Not enough permissions")

    db_quotation = (
        db.query(ServiceRequestQuotation)
        .options(joinedload(ServiceRequestQuotation.service_request))
        .filter(ServiceRequestQuotation.id == quotation_id)
        .first()
    )
    if not db_quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    _require_service_facility_access(db, current_user, db_quotation.service_request.facility_id)
    if (not _is_internal_service_user(current_user) and acts_as_technician(current_user)
            and db_quotation.service_request.assigned_technician_id != current_user.id):
        raise HTTPException(status_code=403, detail="You can only delete quotations for service requests assigned to you")

    if db_quotation.service_request.status in {ServiceRequestStatus.COMPLETED, ServiceRequestStatus.CANCELLED}:
        raise HTTPException(status_code=400, detail="Cannot delete a quotation for a completed or cancelled service request")
    if db_quotation.status in {"paid", "partially_paid", "included_in_invoice"} or db_quotation.payments:
        raise HTTPException(status_code=400, detail="A billed or paid quotation cannot be deleted")

    db.delete(db_quotation)
    db.commit()
    return {"detail": "Quotation deleted"}


@router.get("/quotations/all", response_model=list[ServiceRequestQuotationListResponse])
def get_all_quotations(
    db: Session = Depends(get_db),
    search: Optional[str] = Query(None),
    search_field: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Get all service request quotations."""
    quotations = (
        db.query(ServiceRequestQuotation)
        .join(ServiceRequest, ServiceRequest.id == ServiceRequestQuotation.service_request_id)
        .options(
            joinedload(ServiceRequestQuotation.service_request).joinedload(ServiceRequest.facility),
            selectinload(ServiceRequestQuotation.line_items),
            selectinload(ServiceRequestQuotation.payments),
            selectinload(ServiceRequestQuotation.authorizations),
            selectinload(ServiceRequestQuotation.ledger_entries),
        )
        .order_by(ServiceRequestQuotation.created_at.desc())
    )
    search_term = normalize_list_search(search)
    if search_term:
        normalized_value = search_term.lower().replace("-", "_").replace(" ", "_")
        search_by_field = {
            "billing_number": [contains_ci(ServiceRequestQuotation.quotation_number, search_term)],
            "related_number": [contains_ci(ServiceRequest.request_number, search_term)],
            "facility_customer": [contains_ci(Facility.name, search_term)],
            "total": [value_contains_ci(ServiceRequestQuotation.amount, search_term)],
            "paid": [
                ServiceRequestQuotation.payments.any(
                    value_contains_ci(QuotationPayment.amount, search_term)
                )
            ],
            "balance": [value_contains_ci(ServiceRequestQuotation.amount, search_term)],
            "status": [contains_ci(ServiceRequestQuotation.status, normalized_value)],
            "due": [value_contains_ci(ServiceRequestQuotation.created_at, search_term)],
            "description": [
                contains_ci(ServiceRequestQuotation.description, search_term),
                contains_ci(ServiceRequest.problem_description, search_term),
            ],
        }
        quotations = quotations.outerjoin(Facility, ServiceRequest.facility_id == Facility.id).filter(
            or_(*predicates_for_field(search_field, search_by_field))
        )
    quotations = (
        _scope_service_query(quotations, ServiceRequest.facility_id, db, current_user)
        .offset(skip)
        .limit(limit)
        .all()
    )

    result = []
    for q in quotations:
        q_dict = _quotation_dict(q)
        q_dict["request_number"] = q.service_request.request_number if q.service_request else "Unknown"
        q_dict["facility_name"] = q.service_request.facility.name if q.service_request and q.service_request.facility else None
        q_dict["facility_id"] = q.service_request.facility_id if q.service_request else None
        result.append(q_dict)

    return result


# ── QUOTATION PAYMENT ENDPOINTS ─────────────────────────────────────────────

@router.get("/quotations/{quotation_id}/authorization-candidates")
def get_quotation_authorization_candidates(
    quotation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    if not _is_internal_service_user(current_user):
        raise HTTPException(status_code=403, detail="Only an admin or super admin can record phone authorization")
    if not has_module_permission(current_user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Billing edit permission is required")
    quotation = (
        db.query(ServiceRequestQuotation)
        .options(joinedload(ServiceRequestQuotation.service_request).joinedload(ServiceRequest.facility))
        .filter(ServiceRequestQuotation.id == quotation_id)
        .first()
    )
    if not quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    candidate_ids = _facility_authorizer_user_ids(db, quotation.service_request)
    candidates = db.query(User).filter(User.id.in_(candidate_ids)).order_by(User.full_name.asc()).all() if candidate_ids else []
    return [
        {"id": candidate.id, "full_name": candidate.full_name, "email": candidate.email, "role": _role_name(candidate)}
        for candidate in candidates
    ]


@router.post(
    "/quotations/{quotation_id}/authorization-requests",
    response_model=QuotationAuthorizationResponse,
    status_code=status.HTTP_201_CREATED,
)
def request_quotation_authorization(
    quotation_id: int,
    payload: QuotationAuthorizationRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Request customer authorization for a service quotation."""
    if not _is_internal_service_user(current_user):
        raise HTTPException(status_code=403, detail="Only an admin or super admin can request authorization")
    if not has_module_permission(current_user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Billing edit permission is required")

    quotation = (
        db.query(ServiceRequestQuotation)
        .options(
            joinedload(ServiceRequestQuotation.service_request).joinedload(ServiceRequest.facility),
            selectinload(ServiceRequestQuotation.authorizations),
        )
        .filter(ServiceRequestQuotation.id == quotation_id)
        .with_for_update(of=ServiceRequestQuotation)
        .first()
    )
    if not quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    if quotation.service_request.status == ServiceRequestStatus.CANCELLED:
        raise HTTPException(status_code=400, detail="Cannot authorize a quotation for a cancelled service request")
    if quotation.status in {"paid", "included_in_invoice", "cancelled"}:
        raise HTTPException(status_code=400, detail="This quotation is no longer eligible for authorization")

    active = _latest_active_authorization(quotation)
    if active:
        if active.status == "requested":
            return _authorization_dict(active)
        raise HTTPException(status_code=409, detail="This quotation is already authorized")

    authorization = QuotationAuthorization(
        quotation=quotation,
        status="requested",
        authorized_amount=quotation.amount,
        requested_by_id=current_user.id,
        notes=payload.notes,
    )
    db.add(authorization)
    db.flush()
    quotation.status = "authorization_requested"
    quotation.updated_at = datetime.utcnow()
    _append_quotation_ledger(
        db,
        quotation,
        "authorization_requested",
        current_user,
        amount=quotation.amount,
        details={"authorization_id": authorization.id, "notes": payload.notes},
    )

    create_notifications(
        db,
        user_ids=[
            user_id for user_id in _facility_authorizer_user_ids(db, quotation.service_request)
            if user_id != current_user.id
        ],
        title="Quotation authorization requested",
        message=f"Authorization is required for {quotation.quotation_number} (${quotation.amount}).",
        notification_type="billing",
        link_url=f"/billing?search={quotation.quotation_number}",
        actor_id=current_user.id,
    )
    db.commit()
    db.refresh(authorization)
    return _authorization_dict(authorization)


@router.post(
    "/quotations/{quotation_id}/authorization-decisions",
    response_model=QuotationAuthorizationResponse,
)
def decide_quotation_authorization(
    quotation_id: int,
    payload: QuotationAuthorizationDecisionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Authorize/decline in self-service or record a customer's phone decision."""
    decision = payload.decision.strip().lower()
    channel = payload.channel.strip().lower()
    if decision not in {"authorized", "declined"}:
        raise HTTPException(status_code=400, detail="Decision must be authorized or declined")
    if channel not in {"self_service", "phone"}:
        raise HTTPException(status_code=400, detail="Authorization channel must be self_service or phone")
    if not has_module_permission(current_user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Billing edit permission is required")

    quotation = (
        db.query(ServiceRequestQuotation)
        .options(
            joinedload(ServiceRequestQuotation.service_request).joinedload(ServiceRequest.facility),
            selectinload(ServiceRequestQuotation.authorizations),
        )
        .filter(ServiceRequestQuotation.id == quotation_id)
        .with_for_update(of=ServiceRequestQuotation)
        .first()
    )
    if not quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    _require_service_facility_access(db, current_user, quotation.service_request.facility_id)
    if quotation.service_request.status == ServiceRequestStatus.CANCELLED:
        raise HTTPException(status_code=400, detail="Cannot authorize a quotation for a cancelled service request")

    authorization = next(
        (item for item in (quotation.authorizations or []) if item.status == "requested"),
        None,
    )
    if not authorization:
        raise HTTPException(status_code=409, detail="No pending authorization request exists for this quotation")
    if _money(authorization.authorized_amount) != _money(quotation.amount):
        raise HTTPException(status_code=409, detail="Quotation amount changed; request authorization again")

    authorizer: User
    recorded_by: Optional[User] = None
    if channel == "self_service":
        if not _can_self_authorize_quotation(current_user):
            raise HTTPException(status_code=403, detail="Self-service authorization is limited to facility billing users")
        authorizer = current_user
    else:
        if not _is_internal_service_user(current_user):
            raise HTTPException(status_code=403, detail="Only an admin or super admin can record phone authorization")
        if not payload.authorized_by_user_id:
            raise HTTPException(status_code=400, detail="Select the facility representative who authorized by phone")
        authorizer = db.query(User).filter(User.id == payload.authorized_by_user_id, User.is_active.is_(True)).first()
        if not authorizer or authorizer.role not in {UserRole.FACILITY_ADMIN, UserRole.FACILITY_MANAGER}:
            raise HTTPException(status_code=400, detail="Phone authorizer must be an active facility admin or manager")
        if quotation.service_request.facility_id not in get_user_facility_ids(db, authorizer):
            raise HTTPException(status_code=403, detail="Selected authorizer does not manage this facility")
        recorded_by = current_user

    now = datetime.utcnow()
    authorization.status = decision
    authorization.channel = channel
    authorization.authorized_by_id = authorizer.id
    authorization.authorized_by_name = authorizer.full_name or authorizer.username
    authorization.authorized_by_role = _role_name(authorizer)
    authorization.recorded_by_id = recorded_by.id if recorded_by else None
    authorization.notes = payload.notes or authorization.notes
    authorization.decided_at = now
    if decision == "authorized":
        authorization.confirmation_reference = payload.confirmation_reference or f"AUTH-{quotation.quotation_number}-{authorization.id:04d}"
        quotation.status = "authorized"
    else:
        authorization.confirmation_reference = payload.confirmation_reference
        quotation.status = "rejected"
    quotation.updated_at = now

    ledger_actor = current_user if recorded_by else authorizer
    _append_quotation_ledger(
        db,
        quotation,
        f"authorization_{decision}",
        ledger_actor,
        channel=channel,
        amount=authorization.authorized_amount,
        reference_number=authorization.confirmation_reference,
        details={
            "authorization_id": authorization.id,
            "authorized_by_id": authorizer.id,
            "authorized_by_name": authorization.authorized_by_name,
            "authorized_by_role": authorization.authorized_by_role,
            "recorded_by_id": recorded_by.id if recorded_by else None,
            "recorded_by_name": (recorded_by.full_name or recorded_by.username) if recorded_by else None,
            "notes": payload.notes,
        },
    )

    notify_ids = {
        authorization.requested_by_id,
        quotation.service_request.requester_id,
        quotation.service_request.assigned_technician_id,
    }
    create_notifications(
        db,
        user_ids=[user_id for user_id in notify_ids if user_id and user_id != current_user.id],
        title=f"Quotation authorization {decision}",
        message=f"{quotation.quotation_number} was {decision} by {authorization.authorized_by_name}.",
        notification_type="billing",
        link_url=f"/billing?search={quotation.quotation_number}",
        actor_id=current_user.id,
    )
    db.commit()
    db.refresh(authorization)
    return _authorization_dict(authorization)


def _apply_quotation_payment_locked(
    db: Session,
    quotation: ServiceRequestQuotation,
    payment_in: QuotationPaymentCreate,
    payment_amount: Decimal,
    authorization: QuotationAuthorization,
    current_user: User,
) -> QuotationPayment:
    existing_count = db.query(QuotationPayment).filter(
        QuotationPayment.quotation_id == quotation.id
    ).count()
    q_num = quotation.quotation_number or f"Q-{quotation.id}"
    method_prefix = {
        "credit_card": "CC",
        "ach": "ACH",
        "mbmts_ach": "MACH",
        "cheque": "CHK",
        "bank_transfer": "BANK",
    }
    reference_number = f"PAY-{q_num}-{method_prefix.get(payment_in.payment_method, 'PAY')}-{existing_count + 1:02d}"
    paid_to_date = sum(
        (_money(payment.amount) for payment in (quotation.payments or []) if payment.status == "completed"),
        Decimal("0"),
    ).quantize(Decimal("0.01"))
    remaining_balance = max((_money(quotation.amount) - paid_to_date).quantize(Decimal("0.01")), Decimal("0"))
    if remaining_balance <= Decimal("0"):
        raise HTTPException(status_code=409, detail="This quotation is already fully paid")
    if payment_amount > remaining_balance:
        raise HTTPException(status_code=400, detail=f"Payment cannot exceed the remaining balance of ${remaining_balance}")

    db_payment = QuotationPayment(
        quotation_id=quotation.id,
        payment_method=payment_in.payment_method,
        amount=payment_amount,
        reference_number=reference_number,
        notes=payment_in.notes,
        status="completed",
        paid_at=datetime.utcnow(),
        created_by_id=current_user.id,
        authorization_id=authorization.id,
        payment_channel=(
            "payment_link" if isinstance(current_user, LinkPayer)
            else "admin_assisted" if _is_internal_service_user(current_user) else "facility_self_service"
        ),
        payer_role=_role_name(current_user),
        bank_name=payment_in.bank_name,
        account_last_four=payment_in.account_last_four,
        routing_number_last_four=payment_in.routing_number_last_four,
        mbmts_account_name=payment_in.mbmts_account_name,
        mbmts_routing_number=payment_in.mbmts_routing_number,
        mbmts_account_number=payment_in.mbmts_account_number,
        mbmts_bank_name=payment_in.mbmts_bank_name,
        mbmts_bank_address=payment_in.mbmts_bank_address,
    )
    db.add(db_payment)
    db.flush()
    new_paid_total = (paid_to_date + payment_amount).quantize(Decimal("0.01"))
    new_balance = max((_money(quotation.amount) - new_paid_total).quantize(Decimal("0.01")), Decimal("0"))
    quotation.status = "paid" if new_balance == Decimal("0") else "partially_paid"
    quotation.updated_at = datetime.utcnow()
    _append_quotation_ledger(
        db,
        quotation,
        "payment_recorded",
        current_user,
        channel=db_payment.payment_channel,
        amount=payment_amount,
        reference_number=reference_number,
        details={
            "authorization_id": authorization.id,
            "authorization_reference": authorization.confirmation_reference,
            "authorized_by_id": authorization.authorized_by_id,
            "authorized_by_name": authorization.authorized_by_name,
            "authorized_by_role": authorization.authorized_by_role,
            "paid_by_id": current_user.id,
            "paid_by_name": current_user.full_name or current_user.username,
            "paid_by_role": _role_name(current_user),
            "payment_channel": db_payment.payment_channel,
            "payment_method": payment_in.payment_method,
            "paid_total": new_paid_total,
            "remaining_balance": new_balance,
            "quotation_status": quotation.status,
        },
    )
    sr = quotation.service_request
    create_notifications(
        db,
        user_ids=[uid for uid in {sr.requester_id, sr.assigned_technician_id} if uid and uid != current_user.id],
        title="Quotation payment recorded",
        message=f"Payment {reference_number} was recorded.",
        notification_type="service_request",
        link_url=f"/service-requests/{sr.id}",
        actor_id=current_user.id,
    )
    return db_payment


def _require_quotation_payable(quotation: ServiceRequestQuotation, payment_amount: Decimal) -> QuotationAuthorization:
    """The quotation's live authorization, if ``payment_amount`` can be paid now."""
    if quotation.status not in {"authorized", "partially_paid"}:
        raise HTTPException(status_code=409, detail="Only an authorized quotation can be paid")

    authorization = next(
        (item for item in (quotation.authorizations or []) if item.status == "authorized"),
        None,
    )
    if not authorization:
        raise HTTPException(status_code=409, detail="Quotation payment must be authorized first")
    if _money(authorization.authorized_amount) != _money(quotation.amount):
        raise HTTPException(status_code=409, detail="Authorization no longer matches the quotation amount")

    paid_to_date = sum(
        (_money(payment.amount) for payment in (quotation.payments or []) if payment.status == "completed"),
        Decimal("0"),
    ).quantize(Decimal("0.01"))
    remaining_balance = max((_money(quotation.amount) - paid_to_date).quantize(Decimal("0.01")), Decimal("0"))
    if remaining_balance <= Decimal("0"):
        raise HTTPException(status_code=409, detail="This quotation is already fully paid")
    if payment_amount > remaining_balance:
        raise HTTPException(status_code=400, detail=f"Payment cannot exceed the remaining balance of ${remaining_balance}")
    return authorization


@router.post("/quotations/{quotation_id}/payments", response_model=QuotationPaymentResponse, status_code=status.HTTP_201_CREATED)
def create_quotation_payment(
    quotation_id: int,
    payment_in: QuotationPaymentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Record a payment for a quotation via Credit Card, ACH, or MBMTS ACH."""
    if current_user.role not in [
        UserRole.SUPERADMIN,
        UserRole.ADMIN,
        UserRole.FACILITY_ADMIN,
        UserRole.FACILITY_MANAGER,
        UserRole.CLIENT,
    ]:
        raise HTTPException(status_code=403, detail="Not enough permissions")
    if not has_module_permission(current_user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Billing edit permission is required")

    db_quotation = (
        db.query(ServiceRequestQuotation)
        .options(
            joinedload(ServiceRequestQuotation.service_request),
            selectinload(ServiceRequestQuotation.authorizations),
            selectinload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequestQuotation.id == quotation_id)
        .with_for_update(of=ServiceRequestQuotation)
        .first()
    )
    if not db_quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    _require_service_facility_access(db, current_user, db_quotation.service_request.facility_id)

    valid_methods = ["credit_card", "ach", "mbmts_ach"]
    if payment_in.payment_method not in valid_methods:
        raise HTTPException(status_code=400, detail=f"Invalid payment method. Allowed: {valid_methods}")

    payment_amount = _money(payment_in.amount).quantize(Decimal("0.01"))
    if payment_amount <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Payment amount must be greater than zero")

    if payment_in.payment_method == "credit_card":
        # A card payment is taken through Square, never typed in: no card
        # payment is recorded without a completed charge.
        raise HTTPException(
            status_code=409,
            detail="Card payments are taken through the secure card form, with the card processing fee",
        )
    if not _is_internal_service_user(current_user):
        raise HTTPException(
            status_code=409,
            detail="Upload payment proof for non-card payments; the quotation will update after Admin or Super Admin approval",
        )

    from uuid import uuid4
    from app.utils.payment_idempotency import (
        get_or_create_operation,
        mark_operation_succeeded,
        payment_fingerprint,
        replay_or_raise,
    )

    operation_key = payment_in.idempotency_key or f"legacy-service-quote-{quotation_id}-{uuid4()}"
    operation, replay = get_or_create_operation(
        db,
        idempotency_key=operation_key,
        fingerprint=payment_fingerprint(
            "service_quotation_payment",
            quotation_id=quotation_id,
            amount=payment_amount,
            attributes={"payment_method": payment_in.payment_method, "actor_id": current_user.id},
        ),
        operation_type="service_quotation_payment",
        quotation_id=quotation_id,
        amount=payment_amount,
        created_by_id=current_user.id,
    )
    if replay:
        replay_or_raise(operation)
        existing_payment_id = (operation.response_data or {}).get("payment_id")
        existing_payment = db.query(QuotationPayment).filter(QuotationPayment.id == existing_payment_id).first()
        if existing_payment:
            return _payment_dict(existing_payment)
        raise HTTPException(status_code=409, detail="The payment was already recorded")

    authorization = _require_quotation_payable(db_quotation, payment_amount)

    if payment_in.payment_method in {"ach", "mbmts_ach", "cheque", "bank_transfer"}:
        raise HTTPException(
            status_code=409,
            detail="Upload payment proof for non-card payments; the quotation will update after Admin or Super Admin approval",
        )
    db_payment = _apply_quotation_payment_locked(
        db,
        db_quotation,
        payment_in,
        payment_amount,
        authorization,
        current_user,
    )
    reference_number = db_payment.reference_number
    mark_operation_succeeded(
        operation,
        provider_reference=reference_number,
        response_data={"payment_id": db_payment.id, "reference_number": reference_number},
    )
    db.commit()
    db.refresh(db_payment)

    return _payment_dict(db_payment)


# ── Card payments through Square ────────────────────────────────────────────
# A quotation's remaining balance plus the card processing fee, in one Square
# charge. The quotation is paid its own amount (so its authorization still
# matches); the fee is charged with it and recorded on the payment.

QUOTATION_PAYER_ROLES = {
    UserRole.SUPERADMIN,
    UserRole.ADMIN,
    UserRole.FACILITY_ADMIN,
    UserRole.FACILITY_MANAGER,
    UserRole.CLIENT,
}


@dataclass(frozen=True)
class LinkPayer:
    """Whoever pays a quotation through its link: the name they give, no account.
    Stands in for the signed-in user in a payment's record, ledger and history."""
    full_name: str
    id: None = None
    username: str = ""
    role: str = "payment_link"
    facility_id: None = None


Payer = Union[User, LinkPayer]
# Where a link card payment keeps its payer's name, for the Square webhook to settle it.
LINK_PAYER_KEY = "link_payer"


def link_payer_of(operation: Any) -> Optional[LinkPayer]:
    data = operation.response_data if isinstance(operation.response_data, dict) else {}
    name = str(data.get(LINK_PAYER_KEY) or "").strip()
    return LinkPayer(full_name=name) if name else None


class QuotationSquarePayment(BaseModel):
    source_id: str = Field(min_length=8, max_length=500)
    idempotency_key: str = Field(min_length=16, max_length=64)
    charge_amount: Decimal


def _require_quotation_card_payer(user: User) -> None:
    if user.role not in QUOTATION_PAYER_ROLES:
        raise HTTPException(status_code=403, detail="Not enough permissions")
    if not has_module_permission(user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Billing edit permission is required")


def _quotation_for_card(db: Session, quotation_id: int, user: User, *, for_update: bool = False) -> ServiceRequestQuotation:
    query = (
        db.query(ServiceRequestQuotation)
        .options(
            joinedload(ServiceRequestQuotation.service_request),
            selectinload(ServiceRequestQuotation.authorizations),
            selectinload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequestQuotation.id == quotation_id)
    )
    if for_update:
        query = query.populate_existing().with_for_update(of=ServiceRequestQuotation)
    quotation = query.first()
    if not quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    _require_service_facility_access(db, user, quotation.service_request.facility_id)
    if (
        db.query(PaymentProof.id)
        .filter(PaymentProof.service_quotation_id == quotation.id, PaymentProof.status == "pending_verification")
        .first()
    ):
        raise HTTPException(
            status_code=409,
            detail="A payment for this quotation is waiting for review. It must be approved or rejected first.",
        )
    return quotation


def _quotation_remaining(quotation: ServiceRequestQuotation) -> Decimal:
    paid = sum(
        (_money(payment.amount) for payment in (quotation.payments or []) if payment.status == "completed"),
        Decimal("0"),
    )
    return max((_money(quotation.amount) - paid).quantize(Decimal("0.01")), Decimal("0"))


def record_quotation_card_payment(
    db: Session,
    quotation: ServiceRequestQuotation,
    *,
    payment_id: str,
    charged: Decimal,
    fee: Decimal,
    user: Payer,
    card: Optional[dict[str, Any]] = None,
) -> Optional[QuotationPayment]:
    """Record a completed Square card payment of a quotation, once.

    Used by the payment request itself and by the Square webhook settling an
    uncertain one. `charged` is what Square took; `fee` the card processing fee
    within it. Returns None when that Square payment is already recorded.
    """
    if (
        db.query(QuotationLedgerEntry.id)
        .filter(QuotationLedgerEntry.quotation_id == quotation.id, QuotationLedgerEntry.reference_number == payment_id)
        .first()
    ):
        return None
    base = (_money(charged) - _money(fee)).quantize(Decimal("0.01"))
    authorization = _require_quotation_payable(quotation, base)
    card = card or {}
    card_text = f"{card.get('card_brand') or 'Card'} ending {card.get('last_4')}" if card.get("last_4") else "Card"
    payment = _apply_quotation_payment_locked(
        db,
        quotation,
        QuotationPaymentCreate(
            payment_method="credit_card",
            amount=base,
            notes=f"{card_text} through Square ({payment_id}); {card_fee_label()} ${_money(fee):.2f} charged with it",
            account_last_four=(str(card.get("last_4") or "")[-4:] or None),
        ),
        base,
        authorization,
        user,
    )
    payment.card_fee_amount = _money(fee)
    _append_quotation_ledger(
        db,
        quotation,
        "card_charged",
        user,
        channel=payment.payment_channel,
        amount=_money(charged),
        reference_number=payment_id,
        details={
            "quotation_payment": base,
            "card_fee": _money(fee),
            "card_fee_label": card_fee_label(),
            "payment_reference": payment.reference_number,
        },
    )
    return payment


@router.get("/quotations/{quotation_id}/card-payment")
def read_quotation_card_payment(
    quotation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """What a card payment of this quotation charges, and the secure card form's settings."""
    _require_quotation_card_payer(current_user)
    quotation = _quotation_for_card(db, quotation_id, current_user)
    remaining = _quotation_remaining(quotation)
    _require_quotation_payable(quotation, remaining)
    square = square_public_config()
    return {
        "quotation_id": quotation.id,
        "quotation_number": quotation.quotation_number,
        "balance_due": f"{remaining:.2f}",
        **card_charge(remaining).as_dict(),
        "payer_name": current_user.full_name or current_user.username,
        "payer_email": current_user.email,
        "square_payment": square,
        "can_pay": remaining > 0 and bool(square.get("enabled")),
    }


@router.post("/quotations/{quotation_id}/square-payment")
def pay_quotation_by_card(
    quotation_id: int,
    payload: QuotationSquarePayment,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    _require_quotation_card_payer(current_user)
    enforce_rate_limit(
        bucket="quotation-card-payment",
        identity=f"user:{current_user.id}:quotation:{quotation_id}",
        limit=8,
        window_seconds=600,
    )

    def load(for_update: bool) -> ServiceRequestQuotation:
        if for_update:
            return _quotation_for_card(db, quotation_id, current_user, for_update=True)
        quotation = db.query(ServiceRequestQuotation).filter(ServiceRequestQuotation.id == quotation_id).first()
        _require_service_facility_access(db, current_user, quotation.service_request.facility_id)
        return quotation

    def price(remaining: Decimal) -> CardCharge:
        charge = card_charge(remaining)
        if _money(payload.charge_amount).quantize(Decimal("0.01")) != charge.total:
            raise HTTPException(
                status_code=409,
                detail=f"The amount due has changed to ${charge.total:.2f}. Review it and pay again.",
            )
        return charge

    return take_quotation_card_payment(
        db, quotation_id,
        source_id=payload.source_id,
        idempotency_key=payload.idempotency_key,
        payer=current_user,
        load=load,
        price=price,
        customer_email=current_user.email,
        respond=_quotation_dict,
    )


def take_quotation_card_payment(
    db: Session,
    quotation_id: int,
    *,
    source_id: str,
    idempotency_key: str,
    payer: Payer,
    load: Callable[[bool], ServiceRequestQuotation],
    price: Callable[[Decimal], CardCharge],
    customer_email: Optional[str],
    respond: Callable[[ServiceRequestQuotation], Any],
) -> Any:
    """Charge a quotation by card through Square and record it, once: signed in, or
    through its link. `load(for_update)` finds it and refuses whoever may not pay it;
    `price(remaining)` is what is charged now, refused if not what the payer was shown."""
    # The same payment sent again (a browser retrying after a dropped
    # connection): once it has succeeded, answer as it did, never charge again.
    completed = (
        db.query(PaymentOperation)
        .filter(PaymentOperation.idempotency_key == idempotency_key)
        .first()
    )
    if completed is not None and completed.status == "succeeded":
        if completed.quotation_id != quotation_id:
            raise HTTPException(status_code=409, detail="This payment retry key was already used for different payment details")
        return respond(load(False))
    quotation = load(True)
    remaining = _quotation_remaining(quotation)
    _require_quotation_payable(quotation, remaining)
    charge = price(remaining)
    operation, replay = get_or_create_operation(
        db,
        idempotency_key=idempotency_key,
        fingerprint=payment_fingerprint(
            "square_quotation_payment",
            quotation_id=quotation.id,
            amount=charge.total,
            currency=settings.SQUARE_CURRENCY,
            attributes={"card_fee": f"{charge.fee:.2f}", "payer_id": payer.id},
        ),
        operation_type="square_quotation_payment",
        quotation_id=quotation.id,
        amount=charge.total,
        currency=settings.SQUARE_CURRENCY,
        provider="square",
        created_by_id=payer.id,
    )
    if replay:
        replay_or_raise(operation)
        db.refresh(quotation)
        return respond(quotation)
    remember_card_charge(operation, charge)
    if isinstance(payer, LinkPayer):
        operation.response_data = {**(operation.response_data or {}), LINK_PAYER_KEY: payer.full_name}

    quotation_number = quotation.quotation_number or f"Q-{quotation.id}"
    operation_id = operation.id
    db.commit()
    try:
        square_payment = create_square_payment(
            source_id=source_id,
            idempotency_key=idempotency_key,
            amount=charge.total,
            invoice_number=quotation_number,
            customer_email=customer_email,
        )
    except SquareConfigurationError as exc:
        operation = db.query(PaymentOperation).filter(PaymentOperation.id == operation_id).with_for_update().first()
        mark_operation_failed(operation, str(exc))
        db.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SquareRequestError as exc:
        operation = db.query(PaymentOperation).filter(PaymentOperation.id == operation_id).with_for_update().first()
        mark_operation_failed(operation, str(exc), unknown=exc.indeterminate)
        db.commit()
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    quotation = load(True)
    operation = db.query(PaymentOperation).filter(PaymentOperation.id == operation_id).with_for_update().first()
    payment_id = str(square_payment.get("id") or "").strip()
    payment_status = str(square_payment.get("status") or "").upper()
    money_block = square_payment.get("amount_money") or {}
    square_amount = minor_units_to_amount(money_block.get("amount"))
    square_currency = str(money_block.get("currency") or "").upper()
    if payment_status != "COMPLETED":
        mark_operation_failed(operation, f"Square payment status was {payment_status or 'unknown'}", unknown=True)
        db.commit()
        raise HTTPException(status_code=409, detail=f"Square payment is {payment_status.lower() or 'not completed'}")
    if square_amount != charge.total or square_currency != (settings.SQUARE_CURRENCY.strip().upper() or "USD"):
        mark_operation_failed(operation, "Square returned an unexpected amount or currency", unknown=True)
        db.commit()
        raise HTTPException(status_code=409, detail="Square completed an unexpected amount or currency; the quotation was not changed")
    try:
        record_quotation_card_payment(
            db, quotation,
            payment_id=payment_id, charged=square_amount, fee=charge.fee, user=payer,
            card=(square_payment.get("card_details") or {}).get("card") or {},
        )
    except HTTPException as exc:
        # The card was charged but the quotation changed meanwhile: keep the
        # charge on record for review rather than lose it.
        mark_operation_failed(operation, f"Charged but not recorded: {exc.detail}", unknown=True)
        notify_admins(
            db,
            title="Card payment needs attention",
            message=f"{quotation_number}: ${square_amount:.2f} was charged by card ({payment_id}) but could not be recorded: {exc.detail}",
            notification_type="billing",
            link_url=f"/billing?search={quotation_number}",
            actor_id=payer.id,
        )
        db.commit()
        raise HTTPException(status_code=409, detail="The card was charged, but the quotation changed meanwhile; an administrator has been asked to review it") from exc
    mark_operation_succeeded(operation, provider_reference=payment_id,
                             response_data=succeeded_response(operation, {"quotation_id": quotation.id, "payment_id": payment_id}))
    db.commit()
    db.refresh(quotation)
    return respond(quotation)


@router.post("/quotations/{quotation_id}/payment-proofs", status_code=status.HTTP_201_CREATED)
async def submit_quotation_payment_proof(
    quotation_id: int,
    payment_method: str = Form(...),
    amount: Decimal = Form(...),
    notes: Optional[str] = Form(None),
    proof_file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    if current_user.role not in {
        UserRole.SUPERADMIN,
        UserRole.ADMIN,
        UserRole.FACILITY_ADMIN,
        UserRole.FACILITY_MANAGER,
        UserRole.CLIENT,
    }:
        raise HTTPException(status_code=403, detail="Not enough permissions")
    if not has_module_permission(current_user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Billing edit permission is required")
    enforce_rate_limit(
        bucket="authenticated-payment-proof-upload",
        identity=f"user:{current_user.id}",
        limit=10,
        window_seconds=60,
        message="Too many payment proof uploads. Please wait before trying again.",
    )
    amount = _money(amount).quantize(Decimal("0.01"))
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Payment amount must be greater than zero")
    method = normalize_non_card_method(payment_method)
    quotation = (
        db.query(ServiceRequestQuotation)
        .options(
            joinedload(ServiceRequestQuotation.service_request),
            selectinload(ServiceRequestQuotation.authorizations),
            selectinload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequestQuotation.id == quotation_id)
        .first()
    )
    if not quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    _require_service_facility_access(db, current_user, quotation.service_request.facility_id)
    if quotation.status not in {"authorized", "partially_paid"}:
        raise HTTPException(status_code=409, detail="Only an authorized quotation can receive payment proof")
    authorization = next((item for item in quotation.authorizations or [] if item.status == "authorized"), None)
    if not authorization or _money(authorization.authorized_amount) != _money(quotation.amount):
        raise HTTPException(status_code=409, detail="Quotation payment authorization is missing or no longer valid")
    paid_to_date = sum(
        (_money(item.amount) for item in quotation.payments or [] if item.status == "completed"),
        Decimal("0"),
    )
    balance = max(_money(quotation.amount) - paid_to_date, Decimal("0"))
    if amount > balance:
        raise HTTPException(status_code=400, detail=f"Payment cannot exceed the remaining balance of ${balance}")

    data, mime_type, original_name = await read_and_validate_payment_proof(proof_file)
    sha256 = payment_proof_sha256(data)
    duplicate = (
        db.query(PaymentProof)
        .filter(
            PaymentProof.service_quotation_id == quotation.id,
            PaymentProof.sha256 == sha256,
            PaymentProof.claimed_amount == amount,
            PaymentProof.status.in_(["pending_verification", "approved"]),
        )
        .order_by(PaymentProof.id.desc())
        .first()
    )
    if duplicate:
        return payment_proof_response(duplicate, include_ocr_text=_is_internal_service_user(current_user))

    stored_name, storage_backend = store_encrypted_payment_proof(data)
    proof = PaymentProof(
        service_quotation_id=quotation.id,
        submitted_by_id=current_user.id,
        payment_method=method,
        claimed_amount=amount,
        notes=notes,
        original_filename=original_name,
        stored_filename=stored_name,
        storage_backend=storage_backend,
        mime_type=mime_type,
        file_size=len(data),
        sha256=sha256,
        status="pending_verification",
        extraction_status="queued",
        extraction_next_attempt_at=datetime.utcnow(),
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
            current_user,
            channel="document_upload",
            amount=amount,
            reference_number=f"PROOF-{proof.id}",
            details={
                "proof_id": proof.id,
                "payment_method": method,
                "status": proof.status,
                "mismatch_flags": proof.mismatch_flags,
            },
        )
        notify_admins(
            db,
            title="Payment proof awaiting review",
            message=f"{quotation.quotation_number}: {method.replace('_', ' ').title()} proof for ${amount}",
            notification_type="billing",
            link_url=f"/billing?search={quotation.quotation_number}",
            actor_id=current_user.id,
        )
        db.commit()
        db.refresh(proof)
    except Exception:
        db.rollback()
        delete_payment_proof_file(stored_name, storage_backend)
        raise
    return payment_proof_response(proof, include_ocr_text=_is_internal_service_user(current_user))


@router.get("/quotations/{quotation_id}/payment-proofs")
def list_quotation_payment_proofs(
    quotation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    quotation = (
        db.query(ServiceRequestQuotation)
        .options(joinedload(ServiceRequestQuotation.service_request))
        .filter(ServiceRequestQuotation.id == quotation_id)
        .first()
    )
    if not quotation:
        raise HTTPException(status_code=404, detail="Quotation not found")
    _require_service_facility_access(db, current_user, quotation.service_request.facility_id)
    proofs = (
        db.query(PaymentProof)
        .filter(PaymentProof.service_quotation_id == quotation.id)
        .order_by(PaymentProof.created_at.desc())
        .all()
    )
    show_ocr = _is_internal_service_user(current_user)
    return [payment_proof_response(proof, include_ocr_text=show_ocr) for proof in proofs]


@router.post("/payment-proofs/{proof_id}/approve")
def approve_quotation_payment_proof(
    proof_id: int,
    payload: ServicePaymentProofReview,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    if not _is_internal_service_user(current_user) or not has_module_permission(current_user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Only an Admin or Super Admin can approve payment proof")
    proof = db.query(PaymentProof).filter(PaymentProof.id == proof_id).with_for_update().first()
    if not proof:
        raise HTTPException(status_code=404, detail="Payment proof not found")
    if proof.status == "approved":
        return payment_proof_response(proof, include_ocr_text=True)
    if proof.status != "pending_verification" or not proof.service_quotation_id:
        raise HTTPException(status_code=409, detail=f"This {proof.status} proof cannot be approved here")
    if proof.extraction_status not in REVIEWABLE_EXTRACTION_STATUSES:
        raise HTTPException(status_code=409, detail="OCR processing is still in progress. Review the proof when processing finishes")
    quotation = (
        db.query(ServiceRequestQuotation)
        .options(
            joinedload(ServiceRequestQuotation.service_request),
            selectinload(ServiceRequestQuotation.authorizations),
            selectinload(ServiceRequestQuotation.payments),
        )
        .filter(ServiceRequestQuotation.id == proof.service_quotation_id)
        .with_for_update(of=ServiceRequestQuotation)
        .first()
    )
    if not quotation or quotation.status not in {"authorized", "partially_paid"}:
        raise HTTPException(status_code=409, detail="The quotation is no longer payable")
    authorization = next((item for item in quotation.authorizations or [] if item.status == "authorized"), None)
    if not authorization or _money(authorization.authorized_amount) != _money(quotation.amount):
        raise HTTPException(status_code=409, detail="Quotation authorization is missing or no longer valid")
    payment_input = QuotationPaymentCreate(
        payment_method=proof.payment_method,
        amount=proof.claimed_amount,
        notes=payload.notes or proof.notes or f"Approved payment proof #{proof.id}",
        account_last_four=proof.card_last4,
    )
    payment = _apply_quotation_payment_locked(
        db,
        quotation,
        payment_input,
        _money(proof.claimed_amount),
        authorization,
        current_user,
    )
    proof.status = "approved"
    proof.reviewed_by_id = current_user.id
    proof.reviewed_at = datetime.utcnow()
    proof.review_notes = payload.notes
    proof.quotation_payment_id = payment.id
    proof.updated_at = datetime.utcnow()
    _append_quotation_ledger(
        db,
        quotation,
        "payment_proof_approved",
        current_user,
        channel="admin_review",
        amount=proof.claimed_amount,
        reference_number=payment.reference_number,
        details={"proof_id": proof.id, "payment_id": payment.id},
    )
    if proof.submitted_by_id and proof.submitted_by_id != current_user.id:
        create_notification(
            db,
            user_id=proof.submitted_by_id,
            title="Payment proof approved",
            message=f"Payment proof #{proof.id} for {quotation.quotation_number} was approved.",
            notification_type="billing",
            link_url=f"/billing?search={quotation.quotation_number}",
            actor_id=current_user.id,
        )
    db.commit()
    db.refresh(proof)
    return payment_proof_response(proof, include_ocr_text=True)


@router.post("/payment-proofs/{proof_id}/reject")
def reject_quotation_payment_proof(
    proof_id: int,
    payload: ServicePaymentProofReview,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    if not _is_internal_service_user(current_user) or not has_module_permission(current_user, "billing", "edit"):
        raise HTTPException(status_code=403, detail="Only an Admin or Super Admin can reject payment proof")
    reason = (payload.notes or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="A rejection reason is required")
    proof = db.query(PaymentProof).filter(PaymentProof.id == proof_id).with_for_update().first()
    if not proof:
        raise HTTPException(status_code=404, detail="Payment proof not found")
    if proof.status == "rejected":
        return payment_proof_response(proof, include_ocr_text=True)
    if proof.status != "pending_verification" or not proof.service_quotation_id:
        raise HTTPException(status_code=409, detail=f"This {proof.status} proof cannot be rejected here")
    quotation = db.query(ServiceRequestQuotation).filter(ServiceRequestQuotation.id == proof.service_quotation_id).first()
    proof.status = "rejected"
    if proof.extraction_status in {"queued", "retry", "processing"}:
        proof.extraction_status = "cancelled"
        proof.extraction_started_at = None
        proof.extraction_next_attempt_at = None
    proof.reviewed_by_id = current_user.id
    proof.reviewed_at = datetime.utcnow()
    proof.review_notes = reason
    proof.updated_at = datetime.utcnow()
    if quotation:
        _append_quotation_ledger(
            db,
            quotation,
            "payment_proof_rejected",
            current_user,
            channel="admin_review",
            amount=proof.claimed_amount,
            reference_number=f"PROOF-{proof.id}",
            details={"proof_id": proof.id, "reason": reason},
        )
        if proof.submitted_by_id and proof.submitted_by_id != current_user.id:
            create_notification(
                db,
                user_id=proof.submitted_by_id,
                title="Payment proof rejected",
                message=f"Payment proof #{proof.id} for {quotation.quotation_number} was rejected: {reason}",
                notification_type="billing",
                link_url=f"/billing?search={quotation.quotation_number}",
                actor_id=current_user.id,
            )
    db.commit()
    db.refresh(proof)
    return payment_proof_response(proof, include_ocr_text=True)
