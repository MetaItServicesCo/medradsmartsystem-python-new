import unicodedata
from copy import deepcopy
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, false, func, or_
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.deps import get_admin_user, get_current_user
from app.utils.permission_deps import require_module_access
from app.db.base import get_db
from app.models.facility import Facility
from app.models.facility_tier import FacilityTier
from app.models.equipment import Equipment, EquipmentStatus
from app.models.inspection import Inspection, InspectionBatch, InspectionResult, InspectionStatus
from app.models.inspection_form import InspectionForm
from app.models.inventory import InventoryPart
from app.models.invoice import Invoice, InvoiceStatus, InvoiceTransaction, InvoiceType
from app.models.modality import Modality
from app.models.tier import Tier
from app.models.user import User, UserRole
from app.utils.inspection_schedule import canonical_inspection_frequency, inspection_frequency_from_schedule, next_inspection_date
from app.utils.modality_forms import form_for_new_asset, require_type
from app.utils.invoice_editing import compose_invoice_edit_notes, editable_labels, editable_line_items, editable_summary_rows, parse_invoice_edit_metadata, strip_invoice_edit_metadata
from app.utils.invoice_ledger import add_invoice_transaction, record_invoice_created, record_invoice_edit, record_payment_delta, record_status_change, refund_response, transaction_response
from app.utils.tax_exemption import is_tax_exempt
from app.utils.paid_invoice_edit import finish_paid_edit, start_paid_edit
from app.utils.invoice_approval import (
    BILLING_APPROVAL_APPROVED,
    approval_response,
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
from app.utils.logging import log_activity
from app.utils.notifications import create_notification, notify_admins, notify_facility_users
from app.utils.facility_access import (
    require_assignable_technician, require_facility_access, scope_query_to_user_facilities,
)
from app.utils.permissions import assigned_only, has_module_permission, require_module_permission
from app.utils.list_search import (
    contains_ci,
    normalize_list_search,
    parsed_date_bounds,
    parsed_date_value,
    predicates_for_field,
    value_contains_ci,
)

router = APIRouter(dependencies=[Depends(require_module_access("inspections"))])


ADVANCED_REPORT_SCHEMA = {
    "title": "Advanced Facility Inventory Inspection Report",
    "sections": [
        {
            "key": "identity",
            "label": "Inventory Identity",
            "fields": ["asset_number", "description", "make", "model", "serial_number", "location", "risk_ranking", "pm_schedule"],
        },
        {
            "key": "checks",
            "label": "Inspection Checks",
            "fields": [
                {"key": "physical_inspection", "label": "Physical Inspection", "type": "radio", "options": ["pass", "fail", "na"]},
                {"key": "cleaning", "label": "Cleaning", "type": "radio", "options": ["pass", "fail", "na"]},
                {"key": "display", "label": "Display", "type": "radio", "options": ["pass", "fail", "na"]},
                {"key": "lubrication", "label": "Lubrication", "type": "radio", "options": ["pass", "fail", "na"]},
                {"key": "functional", "label": "Functional", "type": "radio", "options": ["pass", "fail", "na"]},
                {"key": "calibration", "label": "Calibration", "type": "radio", "options": ["pass", "fail", "na"]},
                {"key": "electrical_safety", "label": "Electrical Safety", "type": "radio", "options": ["pass", "fail", "na"]},
                {"key": "battery", "label": "Battery", "type": "radio", "options": ["pass", "fail", "na"]},
                {"key": "pm_kit", "label": "PM Kit", "type": "radio", "options": ["pass", "fail", "na"]},
            ],
        },
        {
            "key": "diagnostics",
            "label": "Diagnostics",
            "fields": ["reported_problem", "problem_found", "corrective_action_taken", "summary"],
        },
        {
            "key": "measurements",
            "label": "Measurements",
            "fields": ["name", "set_value", "read_value", "unit", "status", "notes"],
        },
        {
            "key": "photo_documentation",
            "label": "Photo Documentation",
            "fields": ["label", "url", "notes"],
        },
        {
            "key": "compliance",
            "label": "Compliance Certification",
            "fields": ["certified", "standard", "certificate_notes", "recommendations"],
        },
        {
            "key": "parts",
            "label": "Parts Used",
            "fields": ["description", "part_number", "price", "condition"],
        },
        {
            "key": "test_equipment",
            "label": "Test Equipment",
            "fields": ["description", "make", "serial_number"],
        },
        {
            "key": "billing",
            "label": "Invoicing",
            "fields": ["parts", "inspection_charges", "others"],
        },
        {
            "key": "dates",
            "label": "Inspector & Due Dates",
            "fields": ["inspected_by", "inspection_date", "inspection_due_date", "next_inspection_due_date"],
        },
    ],
}


class InstantInspectionCreate(BaseModel):
    facility_id: int
    equipment_ids: Optional[list[int]] = None
    frequency: str = "instant"
    scheduled_date: Optional[datetime] = None
    notes: Optional[str] = None
    # The technician for the batch and every asset in it; the creator if not given.
    inspector_id: Optional[int] = None


class InspectionScheduleCreate(BaseModel):
    facility_id: int
    equipment_ids: Optional[list[int]] = None
    frequency: str = "annual"
    scheduled_date: datetime
    compliance_requirement: Optional[str] = None
    criticality: Optional[str] = None
    notes: Optional[str] = None
    # The technician for the batch and every asset in it; the creator if not given.
    inspector_id: Optional[int] = None


class InspectionBatchReschedule(BaseModel):
    scheduled_date: datetime


class UpcomingGenerationRequest(BaseModel):
    facility_id: Optional[int] = None
    days_ahead: int = 90


class InspectionComplete(BaseModel):
    result: InspectionResult = InspectionResult.PASS
    form_data: dict[str, Any]
    form_template_id: Optional[int] = None
    corrective_actions: Optional[str] = None
    labor_hours: Decimal = Decimal("0")
    parts_amount: Optional[Decimal] = None
    inspection_charge: Optional[Decimal] = None
    other_charges: Optional[Decimal] = None
    tax_amount: Decimal = Decimal("0")
    discount_amount: Decimal = Decimal("0")
    notes: Optional[str] = None


class InspectionReportUpdate(InspectionComplete):
    status: InspectionStatus = InspectionStatus.COMPLETED


class InspectionTechnicianUpdate(BaseModel):
    inspector_id: Optional[int] = None


class BatchAssetSelection(BaseModel):
    """Assets chosen in a batch, by their inspection ids."""
    inspection_ids: list[int] = Field(min_length=1, max_length=1000)


class BatchAssetTechnicianUpdate(BatchAssetSelection):
    inspector_id: Optional[int] = None


class InspectionDetailsUpdate(BaseModel):
    scheduled_date: Optional[datetime] = None
    inspection_frequency: Optional[str] = None
    compliance_requirement: Optional[str] = None
    criticality: Optional[str] = None
    inspector_id: Optional[int] = None
    form_template_id: Optional[int] = None


class InspectionReopen(BaseModel):
    scheduled_date: Optional[datetime] = None


class BatchAssetCreate(BaseModel):
    asset_tag: str
    make: str
    model: str
    serial_number: str
    modality_id: int
    tier_id: Optional[int] = None
    inspection_form_id: Optional[int] = None
    description: Optional[str] = None
    risk_priority: Optional[str] = None
    risk_name: Optional[str] = None
    location: Optional[str] = None
    pm_scheduling: Optional[str] = None
    last_pm_date: Optional[date] = None
    installation_date: Optional[date] = None
    inventory_date: Optional[date] = None


class BatchExistingAssetsCreate(BaseModel):
    equipment_ids: list[int]


class BatchTravelCostUpdate(BaseModel):
    travel_cost: Optional[Decimal] = Field(None, ge=0, le=Decimal("1000000"))


class InspectionInvoiceUpdate(BaseModel):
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
    payment_terms: Optional[str] = None
    payment_method: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[InvoiceStatus] = None
    travel_charges: Optional[Decimal] = None
    service_charges: Optional[Decimal] = None
    line_items: Optional[list[dict[str, Any]]] = None
    labels: Optional[dict[str, Any]] = None
    summary_rows: Optional[list[dict[str, Any]]] = None
    # The Notes box on the customer's copy and link; null on a sales invoice shows its quotation's.
    document_notes: Optional[str] = Field(default=None, max_length=5000)
    # Why an invoice with a payment is being changed; required for that change.
    edit_reason: Optional[str] = Field(default=None, max_length=2000)


class InspectionFormUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    modality_id: Optional[int] = None
    schema: Optional[dict[str, Any]] = None


class InspectionFormCreate(BaseModel):
    name: str
    description: Optional[str] = None
    modality_id: Optional[int] = None
    schema: dict[str, Any]


def _value(value: Any) -> Any:
    if hasattr(value, "value"):
        return value.value
    return value


def _money(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value))


def _parse_inspection_fees(notes: Optional[str]) -> tuple[Optional[Decimal], Optional[Decimal]]:
    """Parse __FEES__:travel=X,service=Y:: prefix from inspection invoice notes."""
    if not notes or not notes.startswith("__FEES__:"):
        return None, None
    fee_part, _, _ = notes[len("__FEES__:"):].partition("::")
    travel: Optional[Decimal] = None
    service: Optional[Decimal] = None
    for kv in fee_part.split(","):
        k, _, v = kv.partition("=")
        try:
            if k.strip() == "travel":
                travel = _money(v.strip())
            elif k.strip() == "service":
                service = _money(v.strip())
        except Exception:
            pass
    return travel, service


def _strip_inspection_fee_prefix(notes: Optional[str]) -> Optional[str]:
    notes = strip_invoice_edit_metadata(notes)
    if not notes or not notes.startswith("__FEES__:"):
        return notes
    _, _, rest = notes.partition("::")
    return rest or None


def _part_name(part: Optional[InventoryPart]) -> str:
    if not part:
        return "Inventory item"
    bits = [part.part_number, part.make, part.model]
    return " ".join(str(bit) for bit in bits if bit) or part.description or f"Inventory #{part.id}"


def _equipment_name(equipment: Optional[Equipment]) -> str:
    if not equipment:
        return "Equipment"
    bits = [equipment.asset_tag, equipment.make, equipment.model]
    return " ".join(str(bit) for bit in bits if bit) or f"Equipment #{equipment.id}"


def _frequency_is(column: Any, canonical: str):
    """An exact frequency match on a stored value, whatever its case or separators.

    A blank frequency reads as annual, as the inspection lists display it.
    """
    normalized = func.replace(func.replace(func.lower(func.trim(column)), "-", "_"), " ", "_")
    if canonical == "annual":
        return or_(column.is_(None), func.trim(column) == "", normalized == canonical)
    return normalized == canonical


def _frequency_filter(column: Any, value: Optional[str]):
    """The list filter for a chosen frequency: its stored value, or the raw value when it names none."""
    canonical = canonical_inspection_frequency(value)
    if canonical:
        return _frequency_is(column, canonical)
    raw = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return func.replace(func.replace(func.lower(func.trim(column)), "-", "_"), " ", "_") == raw


def _search_condition(search_term: str, predicates_for_term):
    """Every word must match somewhere, or the whole phrase must.

    One word behaves as before. Several words ("brookvale annual") narrow the
    list: each one has to match a field, so the facility and the frequency can
    be named together. The whole phrase also counts on its own, so a phrase
    such as "semi annual" still matches a semi-annual inspection.
    """
    words = search_term.split()[:6]
    phrase = or_(*predicates_for_term(search_term))
    if len(words) < 2:
        return phrase
    return or_(phrase, and_(*(or_(*predicates_for_term(word)) for word in words)))


def _frequency_days(frequency: str) -> int:
    return {
        "instant": 0,
        "quarterly": 90,
        "semi_annual": 182,
        "annual": 365,
    }.get((frequency or "annual").lower(), 365)


def _equipment_criticality(equipment: Equipment) -> str:
    modality_name = (equipment.modality.name if equipment.modality else "").lower()
    asset_text = f"{equipment.asset_tag} {equipment.make} {equipment.model}".lower()
    critical_words = ["ct", "mri", "x-ray", "xray", "defib", "ventilator", "anesthesia", "monitor", "infusion"]
    if any(word in modality_name or word in asset_text for word in critical_words):
        return "high"
    if equipment.warranty_expiration and equipment.warranty_expiration <= date.today() + timedelta(days=90):
        return "medium"
    return "standard"


def _frequency_for_criticality(criticality: str) -> str:
    if criticality == "high":
        return "quarterly"
    if criticality == "medium":
        return "semi_annual"
    return "annual"


def _compliance_requirement(equipment: Equipment, criticality: str) -> str:
    modality_name = equipment.modality.name if equipment.modality else "General biomedical equipment"
    if criticality == "high":
        return f"High criticality {modality_name} compliance inspection"
    return f"Preventive maintenance and safety inspection for {modality_name}"


def _customer_address(facility: Facility) -> str:
    billing_parts = [
        facility.billing_street,
        facility.billing_suite,
        facility.billing_city,
        facility.billing_state,
        facility.billing_zip_code,
    ]
    general_parts = [facility.address, facility.suite, facility.city, facility.state, facility.zip_code]
    return ", ".join(part for part in billing_parts if part) or ", ".join(part for part in general_parts if part)


def _get_default_form(db: Session) -> InspectionForm:
    form = db.query(InspectionForm).filter(InspectionForm.name == ADVANCED_REPORT_SCHEMA["title"]).first()
    if form:
        check_section = next((section for section in (form.schema or {}).get("sections", []) if section.get("key") == "checks"), None)
        if check_section and any(isinstance(field, str) for field in check_section.get("fields", [])):
            form.schema = ADVANCED_REPORT_SCHEMA
            db.flush()
        return form
    form = InspectionForm(
        name=ADVANCED_REPORT_SCHEMA["title"],
        description="Facility inventory inspection report based on identity, checks, diagnostics, parts, test equipment, billing, and due dates.",
        schema=ADVANCED_REPORT_SCHEMA,
    )
    db.add(form)
    db.flush()
    return form


def _form_usage(db: Session, form_ids: list[int]) -> dict[int, int]:
    """How many inspections and batches point at each of these forms.

    Two grouped queries for the whole list rather than one per form: the
    forms screen shows every form at once, and this decides what its menu
    is allowed to offer.
    """
    usage: dict[int, int] = {form_id: 0 for form_id in form_ids}
    if not form_ids:
        return usage
    for model in (Inspection, InspectionBatch):
        rows = (
            db.query(model.form_template_id, func.count(model.id))
            .filter(model.form_template_id.in_(form_ids))
            .group_by(model.form_template_id)
            .all()
        )
        for form_id, count in rows:
            usage[form_id] = usage.get(form_id, 0) + int(count or 0)
    return usage


def _is_default_form(db: Session, form: InspectionForm) -> bool:
    """The built-in report form, which is recreated on demand and so
    cannot meaningfully be removed or hidden."""
    return form.name == ADVANCED_REPORT_SCHEMA["title"]


# The parts of a form's schema a person reads: titles, labels, options, hints.
# Keys, types, ids and layout settings ("radio", "left", "custom_grid", 1080)
# are left out, so a search for "label" or "grid" does not match every form.
_FORM_TEXT_KEYS = {
    "title", "label", "placeholder", "description", "tooltip", "text", "legend",
    "content", "options", "values", "prefix", "suffix",
}


def _fold_search_text(value: Any) -> str:
    """Lower-case, accents removed, spaces collapsed: "Sécurité  Électrique" -> "securite electrique"."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return " ".join(text.casefold().split())


def _form_visible_text(schema: Any) -> str:
    found: list[str] = []

    def walk(node: Any, visible: bool) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, key in _FORM_TEXT_KEYS)
        elif isinstance(node, list):
            for item in node:
                walk(item, visible)
        elif visible and isinstance(node, str):
            found.append(node)

    walk(schema, False)
    return _fold_search_text(" ".join(found))


def _form_matches_search(form: InspectionForm, search_term: str, search_field: Optional[str]) -> bool:
    """Whether a form matches the forms screen's search.

    One field, or all of them when the field is "all" or unknown. The whole
    phrase may match, or every word somewhere ("defibrillator checklist"
    finds "Defibrillator PM Checklist"). Case and accents are ignored.
    """
    texts = {
        "name": lambda: _fold_search_text(form.name),
        "description": lambda: _fold_search_text(form.description),
        "modality": lambda: _fold_search_text(form.modality.name if form.modality else ""),
        "content": lambda: _form_visible_text(form.schema),
    }
    field = search_field.strip().lower() if isinstance(search_field, str) else "all"
    haystacks = [texts[field]()] if field in texts else [read() for read in texts.values()]
    phrase = _fold_search_text(search_term)
    if not phrase:
        return True
    if any(phrase in text for text in haystacks):
        return True
    words = phrase.split()[:8]
    return len(words) > 1 and all(any(word in text for text in haystacks) for word in words)


def _form_response(form: InspectionForm) -> dict[str, Any]:
    return {
        "id": form.id,
        "name": form.name,
        "description": form.description,
        "modality_id": form.modality_id,
        "modality_name": form.modality.name if form.modality else None,
        "schema": form.schema,
        "created_at": form.created_at,
        "updated_at": form.updated_at,
        "archived_at": form.archived_at,
    }


def _get_billable_tier(
    facility: Facility,
    part: Optional[InventoryPart],
    equipment: Optional[Equipment] = None,
) -> Optional[Tier]:
    if part and part.tier:
        return part.tier
    if equipment and equipment.tier:
        return equipment.tier
    if not part:
        return facility.tier
    if facility.tier:
        return facility.tier
    for facility_tier in facility.facility_tiers or []:
        if facility_tier.tier:
            return facility_tier.tier
    return None


def _next_inspection_number(db: Session) -> str:
    last = db.query(Inspection).order_by(Inspection.id.desc()).first()
    next_num = (last.id + 1) if last else 1
    return f"INSP-{next_num:06d}"


def _next_batch_number(db: Session) -> str:
    last_inspection = db.query(Inspection).order_by(Inspection.id.desc()).first()
    last_batch = db.query(InspectionBatch).order_by(InspectionBatch.id.desc()).first()
    next_num = max(last_inspection.id if last_inspection else 0, last_batch.id if last_batch else 0) + 1
    while True:
        batch_number = f"INSP-{next_num:06d}"
        if (
            not db.query(InspectionBatch.id).filter(InspectionBatch.batch_number == batch_number).first()
            and not db.query(Inspection.id).filter(Inspection.inspection_number == batch_number).first()
        ):
            return batch_number
        next_num += 1


def _batch_asset_number(batch_number: str, position: int) -> str:
    return f"{batch_number}-{position:03d}"


def _next_batch_asset_number(db: Session, batch: InspectionBatch) -> str:
    position = len(batch.inspections or []) + 1
    while True:
        inspection_number = _batch_asset_number(batch.batch_number, position)
        if not db.query(Inspection.id).filter(Inspection.inspection_number == inspection_number).first():
            return inspection_number
        position += 1


def _next_invoice_number(db: Session) -> str:
    last = db.query(Invoice).order_by(Invoice.id.desc()).first()
    next_num = (last.id + 1) if last else 1
    return f"INV-INSP-{next_num:06d}"


def _invoice_response(invoice: Optional[Invoice]) -> Optional[dict[str, Any]]:
    if not invoice:
        return None
    data = {c.name: getattr(invoice, c.name) for c in invoice.__table__.columns}
    # What the customer's link is made from stays on the server.
    data.pop("public_link_nonce", None)
    data.pop("public_link_hash", None)
    data["invoice_type"] = _value(data.get("invoice_type"))
    data["status"] = _value(data.get("status"))
    data["facility_name"] = invoice.facility.name if invoice.facility else None
    data["inspection_batch_number"] = invoice.inspection_batch.batch_number if getattr(invoice, "inspection_batch", None) else None
    batch = getattr(invoice, "inspection_batch", None)
    batch_count = getattr(invoice, "_batch_asset_count", None)
    data["batch_asset_count"] = (
        batch_count
        if batch_count is not None
        else len(batch.inspections or [])
        if batch
        else None
    )
    data["batch_items"] = getattr(invoice, "_batch_items", _stored_batch_invoice_items(invoice.notes))
    data["travel_cost"] = _stored_batch_travel_cost(invoice.notes) if invoice.inspection_batch_id else None
    data["line_items"] = editable_line_items(invoice.notes)
    data["labels"] = editable_labels(invoice.notes)
    data["summary_rows"] = editable_summary_rows(invoice.notes)
    data["transactions"] = [transaction_response(item) for item in invoice.transactions or []]
    data.update(refund_response(invoice))
    travel, service = _parse_inspection_fees(invoice.notes)
    data["travel_charges"] = travel
    data["service_charges"] = service
    data["notes"] = _strip_inspection_fee_prefix(invoice.notes)
    data.update(approval_response(invoice))
    return data


def _stored_batch_invoice_items(notes: Optional[str]) -> list[dict[str, Any]]:
    items = parse_invoice_edit_metadata(notes).get("batch_items")
    return items if isinstance(items, list) else []


def _batch_invoice_items_for_listing(invoice: Invoice) -> list[dict[str, Any]]:
    """Return a stable snapshot and safely support invoices created before snapshots."""
    stored_items = _stored_batch_invoice_items(invoice.notes)
    if stored_items or not invoice.inspection_batch:
        return stored_items
    try:
        return _batch_invoice_line_items(invoice.inspection_batch, strict=False)
    except (HTTPException, ArithmeticError, TypeError, ValueError):
        # A malformed legacy report must not make the entire Billing list unavailable.
        return []


def _stored_batch_travel_cost(notes: Optional[str]) -> Optional[Decimal]:
    value = parse_invoice_edit_metadata(notes).get("travel_cost")
    try:
        amount = _money(value)
    except (ArithmeticError, TypeError, ValueError):
        return None
    return amount if amount > 0 else None


def _batch_invoice_notes(
    current_notes: Optional[str],
    visible_notes: str,
    line_items: list[dict[str, Any]],
    travel_cost: Decimal = Decimal("0"),
    edited_rows: Optional[list[dict[str, Any]]] = None,
) -> Optional[str]:
    """Persist the generated batch breakdown so list requests stay lightweight.

    What Billing edited (its rows, labels and summary rows) is kept: only the
    batch's own figures, the per-asset breakdown and the travel cost, change."""
    metadata = parse_invoice_edit_metadata(current_notes)
    metadata["batch_items"] = line_items
    if travel_cost > 0:
        metadata["travel_cost"] = float(travel_cost)
    else:
        metadata.pop("travel_cost", None)
    if edited_rows is not None:
        metadata["line_items"] = edited_rows
    return compose_invoice_edit_notes(current_notes, visible_notes, metadata)


# The batch invoice's travel line. Billing shows it as a row like any other;
# its item number is how it is found again.
TRAVEL_LINE_NUMBER = "TRAVEL"
TRAVEL_LINE_DESCRIPTION = "Travel Cost"


def _batch_travel_cost(batch: InspectionBatch) -> Decimal:
    return _money(getattr(batch, "travel_cost", None)).quantize(Decimal("0.01"))


def _is_travel_line(row: Any) -> bool:
    return isinstance(row, dict) and str(row.get("item_number") or "").strip().upper() == TRAVEL_LINE_NUMBER


def _travel_cost_from_rows(rows: list[Any]) -> Decimal:
    total = Decimal("0")
    for row in rows:
        if _is_travel_line(row):
            try:
                total += _money(row.get("total_amount"))
            except (ArithmeticError, TypeError, ValueError):
                continue
    return max(total, Decimal("0")).quantize(Decimal("0.01"))


def _amount_row(row: dict[str, Any], amount: Decimal) -> dict[str, Any]:
    return {**row, "quantity": 1, "unit_price": float(amount), "shipping_fee": 0, "setup_fee": 0, "total_amount": float(amount)}


def _refreshed_edited_rows(
    edited: list[Any],
    asset_items: list[dict[str, Any]],
    previous_items: list[dict[str, Any]],
    travel_cost: Decimal,
    batch_number: str,
) -> list[dict[str, Any]]:
    """Billing's edited rows, brought up to date with the batch.

    An asset's row keeps what Billing set unless its report's amount changed;
    an asset added gets a row and an asset removed loses its row; the travel
    row follows the batch's travel cost; every row Billing added is kept."""
    current = {str(item["inspection_number"]): item for item in asset_items}
    before = {str(item.get("inspection_number")): _money(item.get("subtotal")) for item in previous_items if isinstance(item, dict)}
    own_prefix = f"{batch_number}-"
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    last_asset_at = -1
    travel_at = -1
    for row in edited:
        if not isinstance(row, dict):
            continue
        number = str(row.get("item_number") or "")
        if number in current:
            if number in seen:
                continue
            seen.add(number)
            amount = _money(current[number]["subtotal"])
            rows.append(row if before.get(number) == amount else _amount_row(row, amount))
            last_asset_at = len(rows) - 1
        elif number.startswith(own_prefix):
            continue  # an asset no longer in the batch
        elif _is_travel_line(row):
            if travel_at >= 0 or travel_cost <= 0:
                continue
            rows.append(_amount_row(row, travel_cost))
            travel_at = len(rows) - 1
        else:
            rows.append(row)
    added = [
        _amount_row({"item_number": item["inspection_number"], "description": item.get("asset_name") or "Inspection asset",
                     "condition": item.get("serial_number") or item.get("asset_tag"), "custom_cells": []}, _money(item["subtotal"]))
        for item in asset_items if str(item["inspection_number"]) not in seen
    ]
    if added:
        at = last_asset_at + 1
        rows[at:at] = added
        if travel_at >= at:
            travel_at += len(added)
        last_asset_at += len(added)
    if travel_cost > 0 and travel_at < 0:
        at = last_asset_at + 1
        rows[at:at] = [_amount_row({"item_number": TRAVEL_LINE_NUMBER, "description": TRAVEL_LINE_DESCRIPTION, "condition": None, "custom_cells": []}, travel_cost)]
    return rows


def _summary_rows_total(notes: Optional[str]) -> Decimal:
    total = Decimal("0")
    for row in editable_summary_rows(notes):
        if isinstance(row, dict):
            try:
                total += _money(row.get("value"))
            except (ArithmeticError, TypeError, ValueError):
                continue
    return total


def _inspection_invoice_line_item(inspection: Inspection, invoice: Optional[Invoice]) -> dict[str, Any]:
    return {
        "inspection_id": inspection.id,
        "inspection_number": inspection.inspection_number,
        "asset_name": _part_name(inspection.inventory_part) if inspection.inventory_part else _equipment_name(inspection.equipment),
        "asset_tag": inspection.equipment.asset_tag if inspection.equipment else inspection.inventory_part.part_number if inspection.inventory_part else None,
        "serial_number": inspection.equipment.serial_number if inspection.equipment else inspection.inventory_part.serial_number if inspection.inventory_part else None,
        "subtotal": float(invoice.subtotal or 0) if invoice else 0,
        "tax_amount": float(invoice.tax_amount or 0) if invoice else 0,
        "discount_amount": float(invoice.discount_amount or 0) if invoice else 0,
        "total_amount": float(invoice.total_amount or 0) if invoice else 0,
    }


def _inspection_response(inspection: Inspection) -> dict[str, Any]:
    invoice = getattr(inspection, "_inspection_invoice", None)
    if invoice is None and not hasattr(inspection, "_inspection_invoice"):
        invoice = next((item for item in getattr(inspection, "invoices", []) or []), None)
    data = {c.name: getattr(inspection, c.name) for c in inspection.__table__.columns}
    data["status"] = _value(data.get("status"))
    data["result"] = _value(data.get("result"))
    data["facility_name"] = inspection.facility.name if inspection.facility else None
    data["batch_id"] = inspection.batch_id
    data["batch_number"] = inspection.batch.batch_number if inspection.batch else None
    data["inventory_part_name"] = _part_name(inspection.inventory_part) if inspection.inventory_part else None
    data["equipment_name"] = _equipment_name(inspection.equipment) if inspection.equipment else None
    data["asset_name"] = data["inventory_part_name"] or data["equipment_name"] or "Inspection asset"
    # The asset's own description from its inventory record, printed beside its name.
    _described = inspection.inventory_part or inspection.equipment
    data["equipment_description"] = (getattr(_described, "description", None) or None) if _described else None
    data["part_number"] = inspection.inventory_part.part_number if inspection.inventory_part else None
    data["asset_tag"] = inspection.equipment.asset_tag if inspection.equipment else None
    data["serial_number"] = (
        inspection.inventory_part.serial_number
        if inspection.inventory_part
        else inspection.equipment.serial_number
        if inspection.equipment
        else None
    )
    data["make"] = (
        inspection.inventory_part.make
        if inspection.inventory_part
        else inspection.equipment.make
        if inspection.equipment
        else None
    )
    data["model"] = (
        inspection.inventory_part.model
        if inspection.inventory_part
        else inspection.equipment.model
        if inspection.equipment
        else None
    )
    data["tier_name"] = (
        inspection.inventory_part.tier.name
        if inspection.inventory_part and inspection.inventory_part.tier
        else inspection.equipment.tier.name
        if inspection.equipment and inspection.equipment.tier
        else inspection.facility.tier.name
        if inspection.facility and inspection.facility.tier
        else None
    )
    # The inspection cost the report starts from: the PM cost of the tier the invoice
    # will use. None when no tier applies, which the report warns about.
    billable_tier = (
        _get_billable_tier(inspection.facility, inspection.inventory_part, inspection.equipment)
        if inspection.facility
        else None
    )
    data["tier_pm_fee"] = float(_money(billable_tier.preventive_maintenance_fee)) if billable_tier else None
    data["inspector_name"] = inspection.inspector.full_name if inspection.inspector else None
    data["form_template_name"] = inspection.form_template.name if inspection.form_template else None
    data["form_template_schema"] = inspection.form_template.schema if inspection.form_template else None
    attached_form = (
        inspection.inventory_part.inspection_form
        if inspection.inventory_part and inspection.inventory_part.inspection_form
        else inspection.equipment.inspection_form
        if inspection.equipment and inspection.equipment.inspection_form
        else None
    )
    data["attached_form_id"] = attached_form.id if attached_form else None
    data["attached_form_name"] = attached_form.name if attached_form else None
    data["attached_form_schema"] = attached_form.schema if attached_form else None
    data["invoice"] = _invoice_response(invoice)
    return data


def _batch_response(
    batch: InspectionBatch,
    include_assets: bool = False,
    counts: Optional[dict[str, int]] = None,
) -> dict[str, Any]:
    inspections = (
        sorted(list(batch.inspections or []), key=lambda item: item.inspection_number or "")
        if include_assets or counts is None
        else []
    )
    completed_count = counts["completed"] if counts is not None else sum(
        1 for item in inspections if item.status == InspectionStatus.COMPLETED
    )
    in_progress_count = counts["in_progress"] if counts is not None else sum(
        1 for item in inspections if item.status == InspectionStatus.IN_PROGRESS
    )
    closed_count = counts.get("closed", 0) if counts is not None else sum(
        1 for item in inspections if item.status == InspectionStatus.CLOSED
    )
    asset_count = counts["total"] if counts is not None else len(inspections)
    data = {c.name: getattr(batch, c.name) for c in batch.__table__.columns}
    data["status"] = _value(data.get("status"))
    data["facility_name"] = batch.facility.name if batch.facility else None
    data["inspector_name"] = batch.inspector.full_name if batch.inspector else None
    data["asset_count"] = asset_count
    data["completed_count"] = completed_count
    data["in_progress_count"] = in_progress_count
    data["closed_count"] = closed_count
    data["pending_count"] = max(asset_count - completed_count - closed_count, 0)
    data["batch_invoice"] = _invoice_response(getattr(batch, "_batch_invoice", None))
    if include_assets:
        data["assets"] = [{**_inspection_response(item), **_batch_asset_details(item)} for item in inspections]
    return data


def _batch_asset_details(inspection: Inspection) -> dict[str, Any]:
    """What the batch window shows beside each asset, as its inventory record
    names it: the modality and sub-modality, and the description."""
    asset = inspection.inventory_part or inspection.equipment
    modality = asset.modality if asset else None
    parent = modality.parent if modality else None
    return {
        "modality_name": (parent.name if parent else modality.name) if modality else None,
        "sub_modality_name": modality.name if parent else None,
        "equipment_description": (asset.description or None) if asset else None,
    }


def _batch_counts(db: Session, batch_ids: list[int]) -> dict[int, dict[str, int]]:
    if not batch_ids:
        return {}
    rows = (
        db.query(
            Inspection.batch_id,
            func.count(Inspection.id),
            func.sum(case((Inspection.status == InspectionStatus.COMPLETED, 1), else_=0)),
            func.sum(case((Inspection.status == InspectionStatus.IN_PROGRESS, 1), else_=0)),
            func.sum(case((Inspection.status == InspectionStatus.CLOSED, 1), else_=0)),
        )
        .filter(Inspection.batch_id.in_(batch_ids))
        .group_by(Inspection.batch_id)
        .all()
    )
    return {
        int(batch_id): {
            "total": int(total or 0),
            "completed": int(completed or 0),
            "in_progress": int(in_progress or 0),
            "closed": int(closed or 0),
        }
        for batch_id, total, completed, in_progress, closed in rows
        if batch_id is not None
    }


def _assignable_technician(db: Session, inspector_id: Optional[int], facility_id: int) -> Optional[User]:
    """The technician being given work: an active user who may work at the
    facility (the same rule as changing an asset's technician)."""
    if not inspector_id:
        return None
    technician = db.query(User).filter(User.id == inspector_id, User.is_active.is_(True)).first()
    if not technician:
        raise HTTPException(status_code=404, detail="Technician not found")
    require_assignable_technician(db, inspector_id, facility_id)
    return technician


def _tell_technician(db: Session, technician_id: Optional[int], actor: User, title: str, message: str) -> None:
    """A bell for the technician given (or taken off) inspection work, unless
    they did it themselves."""
    if not technician_id or technician_id == actor.id:
        return
    create_notification(
        db,
        user_id=technician_id,
        title=title,
        message=message,
        notification_type="inspection",
        link_url="/inspections",
        actor_id=actor.id,
    )


def _batch_asset_names(db: Session, batch_ids: list[int]) -> dict[int, list[str]]:
    """Each batch's asset names, in the batch window's order."""
    if not batch_ids:
        return {}
    rows = (
        db.query(Inspection)
        .options(joinedload(Inspection.equipment), joinedload(Inspection.inventory_part))
        .filter(Inspection.batch_id.in_(batch_ids))
        .order_by(Inspection.inspection_number)
        .all()
    )
    names: dict[int, list[str]] = {}
    for inspection in rows:
        name = _part_name(inspection.inventory_part) if inspection.inventory_part else _equipment_name(inspection.equipment)
        names.setdefault(int(inspection.batch_id), []).append(name or "Inspection asset")
    return names


def _load_batch_for_update(db: Session, batch_id: int, current_user: User) -> InspectionBatch:
    batch = (
        db.query(InspectionBatch)
        .options(selectinload(InspectionBatch.inspections))
        .filter(InspectionBatch.id == batch_id)
        .with_for_update(of=InspectionBatch)
        .first()
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Inspection batch not found")
    require_facility_access(db, current_user, batch.facility_id)
    return batch


WORKABLE_STATUSES = (InspectionStatus.UPCOMING, InspectionStatus.IN_PROGRESS)


def _selected_batch_assets(batch: InspectionBatch, inspection_ids: list[int]) -> list[Inspection]:
    """The chosen assets, each of which must be in this batch."""
    wanted = list(dict.fromkeys(inspection_ids))
    by_id = {item.id: item for item in batch.inspections}
    missing = [item_id for item_id in wanted if item_id not in by_id]
    if missing:
        raise HTTPException(status_code=404, detail="One or more chosen assets are not in this batch")
    return [by_id[item_id] for item_id in wanted]


def _batch_invoice_exists(db: Session, batch: InspectionBatch) -> bool:
    """An invoice for the batch, or for any asset in it (the rule that also stops deleting it)."""
    inspection_ids = [item.id for item in batch.inspections]
    return db.query(Invoice.id).filter(
        or_(
            Invoice.inspection_batch_id == batch.id,
            Invoice.inspection_id.in_(inspection_ids) if inspection_ids else false(),
        )
    ).first() is not None


def _require_assets_removable(db: Session, batch: InspectionBatch, assets: list[Inspection]) -> None:
    """Assets leave a batch only while it is being worked and before anything is invoiced."""
    if batch.status not in WORKABLE_STATUSES:
        raise HTTPException(status_code=400, detail="Assets can only be removed from an upcoming or in-progress batch")
    if any(item.status == InspectionStatus.COMPLETED for item in assets):
        raise HTTPException(status_code=400, detail="Completed assets cannot be removed from a batch")
    if _batch_invoice_exists(db, batch):
        raise HTTPException(status_code=409, detail="This batch has an invoice, so assets cannot be removed from it")


def _delete_batch(db: Session, batch: InspectionBatch, current_user: User, extra_technicians: set[int] = frozenset()) -> dict[str, Any]:
    """Delete the batch and whatever asset inspections remain in it, tell its
    technicians, and commit. The callers have checked that it may go."""
    inspection_ids = [item.id for item in batch.inspections]
    technician_ids = (
        {item.inspector_id for item in batch.inspections if item.inspector_id}
        | ({batch.inspector_id} if batch.inspector_id else set())
        | set(extra_technicians)
    )
    facility = db.query(Facility).filter(Facility.id == batch.facility_id).first()
    for inspection in batch.inspections:
        log_activity(db, "inspections", inspection.id, "DELETE_WITH_BATCH", current_user, {
            "batch_id": batch.id,
            "batch_number": batch.batch_number,
            "equipment_id": inspection.equipment_id,
            "inventory_part_id": inspection.inventory_part_id,
            "status": _value(inspection.status),
        })
    log_activity(db, "inspection_batches", batch.id, "DELETE", current_user, {
        "batch_number": batch.batch_number,
        "facility_id": batch.facility_id,
        "status": _value(batch.status),
        "asset_count": len(inspection_ids),
        "inspection_ids": inspection_ids,
    })
    for technician_id in technician_ids:
        _tell_technician(db, technician_id, current_user, f"Inspection cancelled: {batch.batch_number}",
                         f"The inspection batch at {facility.name if facility else 'the facility'} was deleted.")
    batch_id, batch_number = batch.id, batch.batch_number
    db.delete(batch)
    db.commit()
    return {"detail": f"{batch_number} deleted", "id": batch_id, "batch_number": batch_number,
            "deleted_inspections": len(inspection_ids), "deleted": True}


def _remove_batch_assets(db: Session, batch: InspectionBatch, assets: list[Inspection], current_user: User) -> Any:
    """Take the assets out of the batch. Its last asset going deletes the batch."""
    removed_technicians = {item.inspector_id for item in assets if item.inspector_id}
    for inspection in assets:
        log_activity(db, "inspections", inspection.id, "REMOVE_BATCH_ASSET", current_user,
                     {"batch_id": batch.id, "equipment_id": inspection.equipment_id})
        db.delete(inspection)
    db.flush()
    db.expire(batch, ["inspections"])
    if not batch.inspections:
        return _delete_batch(db, batch, current_user, removed_technicians)
    _sync_batch_status(batch)
    db.commit()
    db.refresh(batch)
    return get_inspection_batch(batch.id, db, current_user)


def _give_batch_to(db: Session, batch: InspectionBatch, inspector_id: Optional[int], current_user: User) -> None:
    """The batch, and every asset in it not yet completed or closed, to one technician."""
    now = datetime.utcnow()
    previous = batch.inspector_id
    batch.inspector_id = inspector_id
    batch.updated_at = now
    changed = 0
    for inspection in batch.inspections:
        if inspection.status not in WORKABLE_STATUSES:
            continue
        if inspection.inspector_id != inspector_id:
            inspection.inspector_id = inspector_id
            inspection.updated_at = now
            log_activity(db, "inspections", inspection.id, "CHANGE_TECHNICIAN", current_user,
                         {"inspector_id": inspector_id, "batch_id": batch.id})
            changed += 1
    log_activity(db, "inspection_batches", batch.id, "CHANGE_TECHNICIAN", current_user,
                 {"before": previous, "after": inspector_id, "assets_changed": changed})
    if inspector_id and inspector_id != previous:
        facility = db.query(Facility).filter(Facility.id == batch.facility_id).first()
        _tell_technician(db, inspector_id, current_user, f"Inspection assigned: {batch.batch_number}",
                         f"{len(batch.inspections)} asset(s) at {facility.name if facility else 'the facility'}.")


def _sync_batch_status(batch: Optional[InspectionBatch]) -> None:
    if not batch:
        return
    inspections = list(batch.inspections or [])
    if not inspections:
        return
    if all(item.status == InspectionStatus.COMPLETED for item in inspections):
        batch.status = InspectionStatus.COMPLETED
        batch.completed_at = datetime.utcnow()
    elif any(item.status == InspectionStatus.IN_PROGRESS for item in inspections):
        batch.status = InspectionStatus.IN_PROGRESS
        batch.completed_at = None
        if not batch.started_at:
            batch.started_at = datetime.utcnow()
    elif all(item.status in {InspectionStatus.COMPLETED, InspectionStatus.CLOSED} for item in inspections):
        # A batch containing a closed asset is intentionally not considered a
        # fully completed/billable inspection batch.
        batch.status = InspectionStatus.CLOSED
        batch.completed_at = None
    else:
        batch.status = InspectionStatus.UPCOMING
        batch.completed_at = None
    batch.updated_at = datetime.utcnow()


def _require_batch_invoice_mutable(
    invoice: Optional[Invoice],
    *,
    action: str,
) -> None:
    """Protect an approved or paid batch invoice from scope/financial changes."""
    if not invoice:
        return
    if invoice.billing_approval_status == BILLING_APPROVAL_APPROVED:
        raise HTTPException(
            status_code=409,
            detail=f"{action} after the batch invoice is approved for billing",
        )
    if _money(invoice.amount_paid) > 0 or invoice.status == InvoiceStatus.PAID:
        raise HTTPException(
            status_code=409,
            detail=f"{action} after a payment has been recorded for the batch invoice",
        )


def _require_batch_invoice_allows_asset_changes(invoice: Optional[Invoice]) -> None:
    _require_batch_invoice_mutable(invoice, action="Assets cannot be added")


def _lock_active_batch_invoice(
    db: Session,
    batch_id: int,
) -> Optional[Invoice]:
    return (
        db.query(Invoice)
        .filter(
            Invoice.invoice_type == InvoiceType.INSPECTION,
            Invoice.inspection_batch_id == batch_id,
            Invoice.status != InvoiceStatus.CANCELLED,
        )
        .with_for_update(of=Invoice)
        .first()
    )


def _require_upcoming_inspection(inspection: Inspection, action: str) -> None:
    if inspection.status != InspectionStatus.UPCOMING:
        raise HTTPException(
            status_code=409,
            detail=f"Only upcoming inspections can be {action}",
        )


def _inspection_invoice_amounts(
    inspection: Inspection,
    complete_in: InspectionComplete,
) -> tuple[Decimal, Decimal, Decimal, Decimal, str]:
    facility = inspection.facility
    part = inspection.inventory_part
    equipment = inspection.equipment
    tier = _get_billable_tier(facility, part, equipment)
    billing = complete_in.form_data.get("billing") or {}

    tier_inspection_fee = _money(tier.preventive_maintenance_fee if tier else 0)
    labor_rate = _money(tier.labor_rate_per_hour if tier else 0)
    parts_amount = complete_in.parts_amount if complete_in.parts_amount is not None else _money(billing.get("parts"))
    raw_inspection_charge = (
        complete_in.inspection_charge
        if complete_in.inspection_charge is not None
        else _money(billing.get("inspection_charges"))
    )
    inspection_charge = _money(raw_inspection_charge)
    if inspection_charge <= 0:
        inspection_charge = tier_inspection_fee
    other_charges = complete_in.other_charges if complete_in.other_charges is not None else _money(billing.get("others"))
    labor_amount = _money(complete_in.labor_hours) * labor_rate
    subtotal = parts_amount + inspection_charge + other_charges + labor_amount
    tax_amount = Decimal("0") if is_tax_exempt(inspection) else _money(complete_in.tax_amount)
    total = subtotal + tax_amount - _money(complete_in.discount_amount)
    invoice_notes = (
        complete_in.notes
        or f"Inspection invoice for {_part_name(part) if part else _equipment_name(equipment)}. Tier: {tier.name if tier else 'No tier assigned'}."
    )
    return subtotal, tax_amount, _money(complete_in.discount_amount), total, invoice_notes


def _create_inspection_invoice(
    db: Session,
    inspection: Inspection,
    complete_in: InspectionComplete,
    current_user: Optional[User] = None,
) -> Invoice:
    facility = inspection.facility
    subtotal, tax_amount, discount_amount, total, invoice_notes = _inspection_invoice_amounts(inspection, complete_in)

    existing = db.query(Invoice).filter(Invoice.inspection_id == inspection.id).first()
    if existing:
        financial_update = {
            "subtotal": subtotal,
            "tax_amount": tax_amount,
            "discount_amount": discount_amount,
            "total_amount": total,
        }
        ensure_financial_edit_allowed(existing, financial_update)
        existing.customer_name = facility.billing_name or facility.name
        existing.customer_email = facility.billing_email or facility.email
        existing.customer_phone = facility.phone
        existing.customer_address = _customer_address(facility)
        existing.subtotal = subtotal
        existing.tax_amount = tax_amount
        existing.discount_amount = discount_amount
        existing.total_amount = total
        existing.balance_due = total - _money(existing.amount_paid)
        if existing.status == InvoiceStatus.CANCELLED:
            existing.status = InvoiceStatus.PENDING
        existing.notes = invoice_notes
        existing.updated_at = datetime.utcnow()
        if current_user:
            invalidate_invoice_approval(
                db,
                existing,
                current_user,
                reason="Inspection invoice was regenerated with updated financial details",
            )
        db.flush()
        inspection.quotation_notes = existing.notes
        return existing

    invoice = Invoice(
        invoice_number=_next_invoice_number(db),
        invoice_type=InvoiceType.INSPECTION,
        customer_name=facility.billing_name or facility.name,
        customer_email=facility.billing_email or facility.email,
        customer_phone=facility.phone,
        customer_address=_customer_address(facility),
        facility_id=facility.id,
        inspection_id=inspection.id,
        subtotal=subtotal,
        tax_amount=tax_amount,
        discount_amount=discount_amount,
        total_amount=total,
        amount_paid=Decimal("0"),
        balance_due=total,
        status=InvoiceStatus.PENDING,
        issue_date=date.today(),
        due_date=date.today() + timedelta(days=30),
        payment_terms="Net 30",
        notes=invoice_notes,
    )
    db.add(invoice)
    db.flush()
    record_invoice_created(db, invoice, current_user, f"Inspection invoice created from {inspection.inspection_number}")
    inspection.quotation_notes = invoice.notes
    return invoice


def _invoice_payload_from_completed_inspection(inspection: Inspection) -> InspectionComplete:
    if inspection.status != InspectionStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="Inspection must be completed before generating an invoice")
    if not inspection.form_data:
        raise HTTPException(status_code=400, detail="Inspection report data is required before generating an invoice")
    billing = inspection.form_data.get("billing") or {}
    return InspectionComplete(
        result=inspection.result if inspection.result != InspectionResult.PENDING else InspectionResult.PASS,
        form_data=inspection.form_data,
        form_template_id=inspection.form_template_id,
        corrective_actions=inspection.corrective_actions,
        parts_amount=_money(billing.get("parts")),
        inspection_charge=_money(billing.get("inspection_charges")),
        other_charges=_money(billing.get("others")),
        notes=f"Inspection invoice for {inspection.inspection_number}.",
    )


def _create_inspection_batch_invoice(
    db: Session,
    batch: InspectionBatch,
    current_user: Optional[User] = None,
) -> Invoice:
    inspections = list(batch.inspections or [])
    if not inspections:
        raise HTTPException(status_code=400, detail="Batch has no inspections to invoice")
    if any(item.status != InspectionStatus.COMPLETED for item in inspections):
        raise HTTPException(status_code=400, detail="All inspections in the batch must be completed before generating a batch invoice")
    if any(not item.form_data for item in inspections):
        raise HTTPException(status_code=400, detail="Every inspection in the batch must have report data before generating a batch invoice")

    existing_batch_invoice = _lock_active_batch_invoice(db, batch.id)
    line_items = _batch_invoice_line_items(batch)
    travel_cost = _batch_travel_cost(batch)
    subtotal = sum(_money(item["subtotal"]) for item in line_items) + travel_cost
    tax = sum(_money(item["tax_amount"]) for item in line_items)
    discount = sum(_money(item["discount_amount"]) for item in line_items)
    total = subtotal + tax - discount
    edited_rows: Optional[list[dict[str, Any]]] = None
    facility = batch.facility
    visible_notes = (
        f"Inspection batch invoice for {batch.batch_number}. "
        f"Includes {len(inspections)} completed asset inspection(s)."
    )

    if existing_batch_invoice:
        if existing_batch_invoice.billing_approval_status == BILLING_APPROVAL_APPROVED:
            existing_batch_invoice._batch_items = line_items
            return existing_batch_invoice
        _require_batch_invoice_allows_asset_changes(existing_batch_invoice)
        previous_total = _money(existing_batch_invoice.total_amount)
        edited = editable_line_items(existing_batch_invoice.notes)
        if edited:
            # Billing edited this invoice: its rows, tax and discount stand, brought
            # up to date with the batch, and the total is what those rows add up to.
            edited_rows = _refreshed_edited_rows(
                edited, line_items, _stored_batch_invoice_items(existing_batch_invoice.notes), travel_cost, batch.batch_number,
            )
            subtotal = sum((_money(row.get("total_amount")) for row in edited_rows), Decimal("0"))
            tax = Decimal("0") if is_tax_exempt(batch) else _money(existing_batch_invoice.tax_amount)
            discount = _money(existing_batch_invoice.discount_amount)
        total = subtotal + _summary_rows_total(existing_batch_invoice.notes) + tax - discount
        previous_notes = strip_invoice_edit_metadata(existing_batch_invoice.notes) or ""
        needs_refresh = previous_total != total or previous_notes != visible_notes

        existing_batch_invoice.customer_name = facility.billing_name or facility.name
        existing_batch_invoice.customer_email = facility.billing_email or facility.email
        existing_batch_invoice.customer_phone = facility.phone
        existing_batch_invoice.customer_address = _customer_address(facility)
        existing_batch_invoice.subtotal = subtotal
        existing_batch_invoice.tax_amount = tax
        existing_batch_invoice.discount_amount = discount
        existing_batch_invoice.total_amount = total
        existing_batch_invoice.balance_due = total - _money(existing_batch_invoice.amount_paid)
        existing_batch_invoice.status = (
            InvoiceStatus.PAID
            if existing_batch_invoice.balance_due <= 0
            else InvoiceStatus.PARTIALLY_PAID
            if _money(existing_batch_invoice.amount_paid) > 0
            else InvoiceStatus.PENDING
        )
        existing_batch_invoice.notes = _batch_invoice_notes(
            existing_batch_invoice.notes,
            visible_notes,
            line_items,
            travel_cost,
            edited_rows,
        )
        existing_batch_invoice.updated_at = datetime.utcnow()
        existing_batch_invoice._batch_items = line_items
        if needs_refresh:
            add_invoice_transaction(
                db,
                existing_batch_invoice,
                "invoice_recalculated",
                total,
                description=(
                    f"Batch invoice recalculated after inspection scope changed "
                    f"from {previous_total:.2f} to {total:.2f}"
                ),
                user=current_user,
                reference_prefix="CALC",
            )
        db.flush()
        return existing_batch_invoice

    existing_individual = (
        db.query(Invoice)
        .filter(
            Invoice.invoice_type == InvoiceType.INSPECTION,
            Invoice.inspection_id.in_([item.id for item in inspections]),
            Invoice.status != InvoiceStatus.CANCELLED,
        )
        .all()
    )
    if existing_individual:
        raise HTTPException(
            status_code=400,
            detail="One or more assets in this batch already have an individual invoice. Cancel those in Billing before generating a batch invoice.",
        )

    invoice = Invoice(
        invoice_number=_next_invoice_number(db),
        invoice_type=InvoiceType.INSPECTION,
        customer_name=facility.billing_name or facility.name,
        customer_email=facility.billing_email or facility.email,
        customer_phone=facility.phone,
        customer_address=_customer_address(facility),
        facility_id=facility.id,
        inspection_batch_id=batch.id,
        subtotal=subtotal,
        tax_amount=tax,
        discount_amount=discount,
        total_amount=total,
        amount_paid=Decimal("0"),
        balance_due=total,
        status=InvoiceStatus.PENDING,
        issue_date=date.today(),
        due_date=date.today() + timedelta(days=30),
        payment_terms="Net 30",
        notes=_batch_invoice_notes(None, visible_notes, line_items, travel_cost),
    )
    db.add(invoice)
    db.flush()
    invoice._batch_items = line_items
    record_invoice_created(db, invoice, current_user, f"Inspection batch invoice created from {batch.batch_number}")
    return invoice


def _refresh_existing_batch_invoice_if_complete(
    db: Session,
    batch: Optional[InspectionBatch],
    current_user: User,
) -> Optional[Invoice]:
    """Recalculate an existing unapproved batch invoice without replacing it."""
    if not batch or batch.status != InspectionStatus.COMPLETED:
        return None
    existing = _lock_active_batch_invoice(db, batch.id)
    if not existing:
        return None
    if existing.billing_approval_status == BILLING_APPROVAL_APPROVED:
        raise HTTPException(
            status_code=409,
            detail="An approved batch invoice cannot be recalculated",
        )
    _require_batch_invoice_mutable(
        existing,
        action="The batch invoice cannot be recalculated",
    )
    return _create_inspection_batch_invoice(db, batch, current_user)


def _batch_invoice_line_items(
    batch: InspectionBatch,
    *,
    strict: bool = True,
) -> list[dict[str, Any]]:
    """Build billable rows without letting an incomplete reopened batch break lists."""
    line_items: list[dict[str, Any]] = []
    inspections = list(batch.inspections or [])
    for inspection in inspections:
        if inspection.status != InspectionStatus.COMPLETED or not inspection.form_data:
            if strict:
                raise HTTPException(
                    status_code=400,
                    detail="Every inspection in the batch must be completed with report data before invoicing",
                )
            continue
        payload = _invoice_payload_from_completed_inspection(inspection)
        line_subtotal, line_tax, line_discount, line_total, _notes = _inspection_invoice_amounts(inspection, payload)
        line_items.append({
            "inspection_id": inspection.id,
            "inspection_number": inspection.inspection_number,
            "asset_name": _part_name(inspection.inventory_part) if inspection.inventory_part else _equipment_name(inspection.equipment),
            "asset_tag": inspection.equipment.asset_tag if inspection.equipment else inspection.inventory_part.part_number if inspection.inventory_part else None,
            "serial_number": inspection.equipment.serial_number if inspection.equipment else inspection.inventory_part.serial_number if inspection.inventory_part else None,
            "subtotal": float(line_subtotal),
            "tax_amount": float(line_tax),
            "discount_amount": float(line_discount),
            "total_amount": float(line_total),
        })
    return line_items


@router.get("/report-template")
def get_report_template(current_user: User = Depends(get_current_user)) -> Any:
    return ADVANCED_REPORT_SCHEMA


@router.get("/forms")
def list_inspection_forms(
    modality_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    search_field: Optional[str] = Query(None),
    include_archived: bool = Query(
        False, description="Include forms that were archived.",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    form = _get_default_form(db)
    query = db.query(InspectionForm).options(joinedload(InspectionForm.modality))
    if not include_archived:
        # Archived forms are out of circulation, not gone. They stay
        # readable by id so an inspection built on one still opens.
        query = query.filter(InspectionForm.archived_at.is_(None))

    if modality_id is not None:
        modality = db.query(Modality).filter(Modality.id == modality_id).first()
        if not modality:
            raise HTTPException(status_code=404, detail="Modality not found")

        allowed_modality_ids = {modality.id}
        parent = modality.parent
        while parent:
            allowed_modality_ids.add(parent.id)
            parent = parent.parent

        query = query.filter(
            or_(
                InspectionForm.modality_id.is_(None),
                InspectionForm.modality_id.in_(allowed_modality_ids),
            )
        )

    search_term = normalize_list_search(search)
    forms = query.order_by(InspectionForm.name.asc()).all()
    if search_term:
        # Matched in Python: forms are few, every one is returned with its
        # schema anyway, and only here can the search read a form's labels
        # rather than its stored JSON (see _form_matches_search).
        forms = [item for item in forms if _form_matches_search(item, search_term, search_field)]
    if form not in forms and not search_term:
        forms.append(form)
    usage = _form_usage(db, [item.id for item in forms if item.id])
    items = []
    for item in forms:
        payload = _form_response(item)
        # What the three-dots menu is allowed to offer: a form nothing
        # has ever used can be deleted outright; one that is in use can
        # only be archived, because inspections point at it with a NOT
        # NULL column and would lose the form they were run against.
        payload["usage_count"] = usage.get(item.id, 0)
        payload["can_delete"] = (
            usage.get(item.id, 0) == 0 and not _is_default_form(db, item)
        )
        payload["is_default"] = _is_default_form(db, item)
        items.append(payload)
    return {
        "items": items,
        "total": len(items),
    }


@router.post("/forms", status_code=status.HTTP_201_CREATED)
def create_inspection_form(
    form_in: InspectionFormCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "add")

    name = form_in.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Form name is required")
    if form_in.modality_id is not None:
        modality = db.query(Modality).filter(Modality.id == form_in.modality_id).first()
        if not modality:
            raise HTTPException(status_code=404, detail="Modality not found")

    existing = db.query(InspectionForm.id).filter(InspectionForm.name == name).first()
    if existing:
        raise HTTPException(status_code=400, detail="An inspection form with this name already exists")

    form = InspectionForm(
        name=name,
        description=form_in.description,
        modality_id=form_in.modality_id,
        schema=form_in.schema,
    )
    db.add(form)
    db.flush()
    log_activity(db, "inspection_forms", form.id, "CREATE", current_user, {"name": form.name})
    db.commit()
    db.refresh(form)
    return _form_response(form)


@router.patch("/forms/{form_id}")
def update_inspection_form(
    form_id: int,
    form_in: InspectionFormUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
) -> Any:
    form = db.query(InspectionForm).filter(InspectionForm.id == form_id).first()
    if not form:
        raise HTTPException(status_code=404, detail="Inspection form not found")

    if form_in.modality_id is not None:
        modality = db.query(Modality).filter(Modality.id == form_in.modality_id).first()
        if not modality:
            raise HTTPException(status_code=404, detail="Modality not found")

    if form_in.name is not None:
        name = form_in.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Form name is required")
        duplicate = db.query(InspectionForm.id).filter(InspectionForm.name == name, InspectionForm.id != form.id).first()
        if duplicate:
            raise HTTPException(status_code=400, detail="An inspection form with this name already exists")
        form.name = name
    if form_in.description is not None:
        form.description = form_in.description
    if "modality_id" in form_in.model_fields_set:
        form.modality_id = form_in.modality_id
    if form_in.schema is not None:
        form.schema = form_in.schema
    db.commit()
    db.refresh(form)
    return _form_response(form)


def _load_form_for_removal(db: Session, form_id: int) -> InspectionForm:
    form = db.query(InspectionForm).filter(InspectionForm.id == form_id).first()
    if not form:
        raise HTTPException(status_code=404, detail="Inspection form not found")
    if _is_default_form(db, form):
        raise HTTPException(
            status_code=400,
            detail="The default inspection report cannot be removed. It is "
                   "recreated automatically and every inspection falls back to it.",
        )
    return form


@router.delete("/forms/{form_id}")
def delete_inspection_form(
    form_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
) -> Any:
    """Delete a form nothing has ever used.

    Refused, never forced, when an inspection or a batch holds it.
    form_template_id is NOT NULL on both, so removing the row would either
    be rejected by the database or leave inspections that cannot be opened.
    The refusal says how many, and archiving is offered instead.
    """
    form = _load_form_for_removal(db, form_id)
    used = _form_usage(db, [form.id]).get(form.id, 0)
    if used:
        raise HTTPException(
            status_code=409,
            detail=(
                "This form is used by {} inspection{}. Archive it instead to "
                "take it out of the picker while those inspections keep "
                "working.".format(used, "" if used == 1 else "s")
            ),
        )

    # Equipment and parts may point at it, and those columns are nullable,
    # so they are detached rather than blocking the delete.
    detached_equipment = (
        db.query(Equipment)
        .filter(Equipment.inspection_form_id == form.id)
        .update({"inspection_form_id": None}, synchronize_session=False)
    )
    detached_parts = (
        db.query(InventoryPart)
        .filter(InventoryPart.inspection_form_id == form.id)
        .update({"inspection_form_id": None}, synchronize_session=False)
    )

    name = form.name
    log_activity(db, "inspection_forms", form.id, "DELETE", current_user, {
        "name": name,
        "detached_equipment": int(detached_equipment or 0),
        "detached_parts": int(detached_parts or 0),
    })
    db.delete(form)
    db.commit()
    return {
        "deleted": True,
        "name": name,
        "detached_equipment": int(detached_equipment or 0),
        "detached_parts": int(detached_parts or 0),
    }


@router.post("/forms/{form_id}/archive")
def archive_inspection_form(
    form_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
) -> Any:
    """Take a form out of circulation without touching what was built on it.

    It leaves the picker and the forms list; every inspection already run
    against it opens exactly as before, because the row is still there.
    """
    form = _load_form_for_removal(db, form_id)
    if form.archived_at is None:
        form.archived_at = datetime.utcnow()
        log_activity(db, "inspection_forms", form.id, "ARCHIVE", current_user, {
            "name": form.name,
            "usage_count": _form_usage(db, [form.id]).get(form.id, 0),
        })
        db.commit()
        db.refresh(form)
    return _form_response(form)


@router.post("/forms/{form_id}/unarchive")
def unarchive_inspection_form(
    form_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_admin_user),
) -> Any:
    """Put an archived form back in the picker."""
    form = db.query(InspectionForm).filter(InspectionForm.id == form_id).first()
    if not form:
        raise HTTPException(status_code=404, detail="Inspection form not found")
    if form.archived_at is not None:
        form.archived_at = None
        log_activity(db, "inspection_forms", form.id, "UNARCHIVE", current_user, {
            "name": form.name,
        })
        db.commit()
        db.refresh(form)
    return _form_response(form)


def _copy_name(db: Session, name: str) -> str:
    """The first free "<name> (Copy)", "<name> (Copy 2)", ... -- names are
    unique across every form, archived ones included."""
    taken = {
        row[0] for row in db.query(InspectionForm.name)
        .filter(InspectionForm.name.like(f"{name} (Copy%")).all()
    }
    candidate, number = f"{name} (Copy)", 1
    while candidate in taken:
        number += 1
        candidate = f"{name} (Copy {number})"
    return candidate


@router.post("/forms/{form_id}/duplicate", status_code=status.HTTP_201_CREATED)
def duplicate_inspection_form(
    form_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """A new form exactly like this one: its layout, description and modality.

    Only the name differs, as names are unique. The copy starts in the
    picker even when the original is archived, and nothing built on the
    original moves to it.
    """
    require_module_permission(current_user, "inspections", "add")
    form = db.query(InspectionForm).filter(InspectionForm.id == form_id).first()
    if not form:
        raise HTTPException(status_code=404, detail="Inspection form not found")
    copy = InspectionForm(
        name=_copy_name(db, form.name),
        description=form.description,
        modality_id=form.modality_id,
        schema=deepcopy(form.schema),
    )
    db.add(copy)
    db.flush()
    log_activity(db, "inspection_forms", copy.id, "CREATE", current_user, {
        "name": copy.name,
        "duplicated_from": form.id,
    })
    db.commit()
    db.refresh(copy)
    return _form_response(copy)


@router.get("/facilities")
def inspection_facilities(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    facilities = (
        scope_query_to_user_facilities(db.query(Facility), Facility.id, db, current_user)
        .options(joinedload(Facility.tier))
        .order_by(Facility.name.asc())
        .all()
    )
    facility_ids = [facility.id for facility in facilities]
    equipment_counts = {
        int(facility_id): int(count)
        for facility_id, count in (
            db.query(Equipment.facility_id, func.count(Equipment.id))
            .filter(Equipment.facility_id.in_(facility_ids))
            .group_by(Equipment.facility_id)
            .all()
            if facility_ids
            else []
        )
    }
    return [
        {
            "id": facility.id,
            "name": facility.name,
            "city": facility.city,
            "state": facility.state,
            "tier_name": facility.tier.name if facility.tier else None,
            "inventory_count": equipment_counts.get(facility.id, 0),
        }
        for facility in facilities
    ]


@router.get("/facilities/{facility_id}/inventory")
def facility_inventory_for_inspection(
    facility_id: int,
    db: Session = Depends(get_db),
    search: Optional[str] = Query(None),
    search_field: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_facility_access(db, current_user, facility_id)
    query = (
        db.query(InventoryPart)
        .options(joinedload(InventoryPart.facility), joinedload(InventoryPart.tier))
        .filter(InventoryPart.facility_id == facility_id)
    )
    search_term = normalize_list_search(search)
    if search_term:
        search_by_field = {
            "part_number": [contains_ci(InventoryPart.part_number, search_term)],
            "description": [contains_ci(InventoryPart.description, search_term)],
            "make_model": [
                contains_ci(InventoryPart.make, search_term),
                contains_ci(InventoryPart.model, search_term),
            ],
            "serial": [contains_ci(InventoryPart.serial_number, search_term)],
        }
        query = query.filter(or_(*predicates_for_field(search_field, search_by_field)))
    parts = query.order_by(InventoryPart.updated_at.desc(), InventoryPart.id.desc()).all()
    return [
        {
            "id": part.id,
            "facility_id": part.facility_id,
            "facility_name": part.facility.name if part.facility else None,
            "tier_id": part.tier_id,
            "tier_name": part.tier.name if part.tier else None,
            "part_number": part.part_number,
            "part_type": part.part_type,
            "description": part.description,
            "make": part.make,
            "model": part.model,
            "serial_number": part.serial_number,
            "location": part.location,
            "condition": part.condition,
            "unit_price": float(part.unit_price or 0),
            "is_critical": part.is_critical,
            "status": part.status,
        }
        for part in parts
    ]


@router.get("/facilities/{facility_id}/equipment")
def facility_equipment_for_inspection(
    facility_id: int,
    search: Optional[str] = Query(None),
    search_field: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_facility_access(db, current_user, facility_id)
    query = (
        db.query(Equipment)
        .options(joinedload(Equipment.facility), joinedload(Equipment.tier), joinedload(Equipment.modality))
        .filter(Equipment.facility_id == facility_id)
    )
    search_term = normalize_list_search(search)
    if search_term:
        tier_match = (
            db.query(Tier.id)
            .filter(
                Tier.id == Equipment.tier_id,
                contains_ci(Tier.name, search_term),
            )
            .exists()
        )
        modality_match = (
            db.query(Modality.id)
            .filter(
                Modality.id == Equipment.modality_id,
                contains_ci(Modality.name, search_term),
            )
            .exists()
        )
        search_by_field = {
            "asset_tag": [contains_ci(Equipment.asset_tag, search_term)],
            "equipment": [
                contains_ci(Equipment.make, search_term),
                contains_ci(Equipment.model, search_term),
            ],
            "serial": [contains_ci(Equipment.serial_number, search_term)],
            "status": [value_contains_ci(Equipment.status, search_term)],
            "tier": [tier_match],
            "modality": [modality_match],
        }
        query = query.filter(or_(*predicates_for_field(search_field, search_by_field)))
    equipment = query.order_by(Equipment.created_at.desc(), Equipment.id.desc()).all()
    return [
        {
            "id": item.id,
            "facility_id": item.facility_id,
            "facility_name": item.facility.name if item.facility else None,
            "tier_name": item.tier.name if item.tier else None,
            "asset_tag": item.asset_tag,
            "make": item.make,
            "model": item.model,
            "serial_number": item.serial_number,
            "modality_name": item.modality.name if item.modality else None,
            "status": _value(item.status),
            "criticality": _equipment_criticality(item),
        }
        for item in equipment
    ]


@router.get("/summary")
def inspection_summary(
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="From date cannot be later than To date")
    inspections = scope_query_to_user_facilities(
        db.query(Inspection), Inspection.facility_id, db, current_user
    )
    batches = scope_query_to_user_facilities(
        db.query(InspectionBatch), InspectionBatch.facility_id, db, current_user
    )
    if assigned_only(current_user, "inspections"):
        inspections = inspections.filter(Inspection.inspector_id == current_user.id)
        batches = batches.filter(InspectionBatch.inspector_id == current_user.id)
    elif current_user.role == UserRole.EMPLOYEE:
        inspections = inspections.filter(False)
        batches = batches.filter(False)
    equipment = scope_query_to_user_facilities(
        db.query(Equipment), Equipment.facility_id, db, current_user
    )
    invoices = scope_query_to_user_facilities(
        db.query(Invoice), Invoice.facility_id, db, current_user
    )
    invoices = scope_invoice_approval_visibility(invoices, current_user)
    def date_conditions(column) -> list[Any]:
        conditions: list[Any] = []
        if date_from:
            conditions.append(column >= datetime.combine(date_from, time.min))
        if date_to:
            conditions.append(column <= datetime.combine(date_to, time.max))
        return conditions

    inspection_counts = inspections.with_entities(
        func.coalesce(
            func.sum(
                case(
                    (
                        and_(
                            Inspection.status == InspectionStatus.UPCOMING,
                            Inspection.batch_id.is_(None),
                            *date_conditions(Inspection.scheduled_date),
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ),
        func.coalesce(
            func.sum(
                case(
                    (
                        and_(
                            Inspection.status == InspectionStatus.IN_PROGRESS,
                            Inspection.batch_id.is_(None),
                            *date_conditions(func.coalesce(Inspection.started_at, Inspection.scheduled_date)),
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ),
        func.coalesce(
            func.sum(
                case(
                    (
                        and_(
                            Inspection.status == InspectionStatus.COMPLETED,
                            Inspection.batch_id.is_(None),
                            *date_conditions(Inspection.completed_at),
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ),
    ).one()
    batch_counts = batches.with_entities(
        func.coalesce(
            func.sum(
                case(
                    (
                        and_(
                            InspectionBatch.status == InspectionStatus.UPCOMING,
                            *date_conditions(InspectionBatch.scheduled_date),
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ),
        func.coalesce(
            func.sum(
                case(
                    (
                        and_(
                            InspectionBatch.status == InspectionStatus.IN_PROGRESS,
                            *date_conditions(func.coalesce(InspectionBatch.started_at, InspectionBatch.scheduled_date)),
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ),
        func.coalesce(
            func.sum(
                case(
                    (
                        and_(
                            InspectionBatch.status == InspectionStatus.COMPLETED,
                            *date_conditions(InspectionBatch.completed_at),
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        ),
    ).one()
    return {
        "upcoming": int(inspection_counts[0] or 0) + int(batch_counts[0] or 0),
        "in_progress": int(inspection_counts[1] or 0) + int(batch_counts[1] or 0),
        "completed": int(inspection_counts[2] or 0) + int(batch_counts[2] or 0),
        "assets": equipment.count(),
        "quotations": invoices.filter(Invoice.invoice_type == InvoiceType.INSPECTION).count(),
    }


@router.get("/")
def list_inspections(
    db: Session = Depends(get_db),
    status_filter: Optional[InspectionStatus] = Query(None, alias="status"),
    facility_id: Optional[int] = Query(None),
    unbatched_only: bool = Query(False),
    search: Optional[str] = Query(None),
    search_field: Optional[str] = Query(None),
    frequency: Optional[str] = Query(None),
    inspector_id: Optional[int] = Query(None),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    current_user: User = Depends(get_current_user),
) -> Any:
    query = (
        scope_query_to_user_facilities(db.query(Inspection), Inspection.facility_id, db, current_user)
        .options(
            joinedload(Inspection.facility).joinedload(Facility.tier),
            joinedload(Inspection.inventory_part).joinedload(InventoryPart.tier),
            joinedload(Inspection.inventory_part).joinedload(InventoryPart.inspection_form),
            joinedload(Inspection.equipment).joinedload(Equipment.tier),
            joinedload(Inspection.equipment).joinedload(Equipment.inspection_form),
            joinedload(Inspection.inspector),
            joinedload(Inspection.batch),
            joinedload(Inspection.form_template),
        )
    )
    if status_filter:
        query = query.filter(Inspection.status == status_filter)
    if facility_id:
        query = query.filter(Inspection.facility_id == facility_id)
    if unbatched_only:
        query = query.filter(Inspection.batch_id.is_(None))
    if isinstance(frequency, str) and frequency.strip():
        query = query.filter(_frequency_filter(Inspection.inspection_frequency, frequency))
    if isinstance(inspector_id, int) and inspector_id:
        query = query.filter(Inspection.inspector_id == inspector_id)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="From date cannot be later than To date")
    inspection_date_column = Inspection.scheduled_date
    if status_filter == InspectionStatus.IN_PROGRESS:
        inspection_date_column = func.coalesce(Inspection.started_at, Inspection.scheduled_date)
    elif status_filter == InspectionStatus.COMPLETED:
        inspection_date_column = Inspection.completed_at
    if date_from:
        query = query.filter(inspection_date_column >= datetime.combine(date_from, time.min))
    if date_to:
        query = query.filter(inspection_date_column <= datetime.combine(date_to, time.max))
    search_term = normalize_list_search(search)

    def inspection_predicates(search_term: str) -> list:
        normalized_value = search_term.lower().replace("-", "_").replace(" ", "_")
        canonical_frequency = canonical_inspection_frequency(search_term)
        tier_match = (
            db.query(Tier.id)
            .filter(
                or_(Tier.id == Equipment.tier_id, Tier.id == InventoryPart.tier_id),
                contains_ci(Tier.name, search_term),
            )
            .exists()
        )
        modality_match = (
            db.query(Modality.id)
            .filter(
                Modality.id == Equipment.modality_id,
                contains_ci(Modality.name, search_term),
            )
            .exists()
        )
        search_by_field = {
            "inspection_number": [contains_ci(Inspection.inspection_number, search_term)],
            # A frequency name matches that frequency exactly ("annual" is not "semi_annual").
            "frequency": [
                _frequency_is(Inspection.inspection_frequency, canonical_frequency)
                if canonical_frequency
                else contains_ci(Inspection.inspection_frequency, normalized_value)
            ],
            "requirement": [contains_ci(Inspection.compliance_requirement, search_term)],
            "criticality": [contains_ci(Inspection.criticality, search_term)],
            "status": [
                value_contains_ci(Inspection.status, normalized_value),
                value_contains_ci(Inspection.result, normalized_value),
            ],
            "date": [
                value_contains_ci(Inspection.scheduled_date, search_term),
                value_contains_ci(Inspection.started_at, search_term),
                value_contains_ci(Inspection.completed_at, search_term),
            ],
            "batch": [contains_ci(InspectionBatch.batch_number, search_term)],
            "facility": [contains_ci(Facility.name, search_term)],
            "asset": [
                contains_ci(Equipment.asset_tag, search_term),
                contains_ci(Equipment.make, search_term),
                contains_ci(Equipment.model, search_term),
                contains_ci(InventoryPart.part_number, search_term),
                contains_ci(InventoryPart.description, search_term),
                contains_ci(InventoryPart.make, search_term),
                contains_ci(InventoryPart.model, search_term),
            ],
            "serial": [
                contains_ci(Equipment.serial_number, search_term),
                contains_ci(InventoryPart.serial_number, search_term),
            ],
            "technician": [contains_ci(User.full_name, search_term)],
            "tier": [tier_match],
            "modality": [modality_match],
        }
        searched_date = parsed_date_bounds(search_term)
        if searched_date:
            search_by_field["date"].append(
                and_(
                    inspection_date_column >= searched_date[0],
                    inspection_date_column < searched_date[1],
                )
            )
        return predicates_for_field(search_field, search_by_field)

    if search_term:
        query = (
            query
            .outerjoin(Facility, Inspection.facility_id == Facility.id)
            .outerjoin(Equipment, Inspection.equipment_id == Equipment.id)
            .outerjoin(InventoryPart, Inspection.inventory_part_id == InventoryPart.id)
            .outerjoin(InspectionBatch, Inspection.batch_id == InspectionBatch.id)
            .outerjoin(User, Inspection.inspector_id == User.id)
            .filter(_search_condition(search_term, inspection_predicates))
        )
    if assigned_only(current_user, "inspections"):
        query = query.filter(Inspection.inspector_id == current_user.id)
    elif current_user.role == UserRole.EMPLOYEE:
        query = query.filter(False)

    total = query.count()
    inspections = query.order_by(Inspection.created_at.desc()).offset(skip).limit(limit).all()
    inspection_ids = [item.id for item in inspections]
    invoice_map = {
        invoice.inspection_id: invoice
        for invoice in (
            scope_invoice_approval_visibility(db.query(Invoice), current_user)
            .options(
                joinedload(Invoice.facility),
                joinedload(Invoice.approved_for_billing_by),
                joinedload(Invoice.transactions),
            )
            .filter(Invoice.inspection_id.in_(inspection_ids))
            .all()
            if inspection_ids
            else []
        )
        if invoice.inspection_id
    }
    for inspection in inspections:
        inspection._inspection_invoice = invoice_map.get(inspection.id)
    return {
        "items": [_inspection_response(item) for item in inspections],
        "total": total,
        "skip": skip,
        "limit": limit,
    }


@router.get("/batches")
def list_inspection_batches(
    db: Session = Depends(get_db),
    status_filter: Optional[InspectionStatus] = Query(None, alias="status"),
    facility_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    search_field: Optional[str] = Query(None),
    frequency: Optional[str] = Query(None),
    inspector_id: Optional[int] = Query(None),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    current_user: User = Depends(get_current_user),
) -> Any:
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="From date cannot be later than To date")
    query = (
        scope_query_to_user_facilities(db.query(InspectionBatch), InspectionBatch.facility_id, db, current_user)
        .options(
            joinedload(InspectionBatch.facility),
            joinedload(InspectionBatch.inspector),
        )
    )
    if status_filter:
        query = query.filter(InspectionBatch.status == status_filter)
    if facility_id:
        require_facility_access(db, current_user, facility_id)
        query = query.filter(InspectionBatch.facility_id == facility_id)
    if isinstance(frequency, str) and frequency.strip():
        query = query.filter(_frequency_filter(InspectionBatch.inspection_frequency, frequency))
    if isinstance(inspector_id, int) and inspector_id:
        query = query.filter(InspectionBatch.inspector_id == inspector_id)
    search_term = normalize_list_search(search)

    def batch_predicates(search_term: str) -> list:
        normalized_value = search_term.lower().replace("-", "_").replace(" ", "_")
        canonical_frequency = canonical_inspection_frequency(search_term)

        def child_match(*conditions):
            # A batch matches when one of its inspections (or that inspection's asset) does.
            return (
                db.query(Inspection.id)
                .outerjoin(Equipment, Inspection.equipment_id == Equipment.id)
                .outerjoin(InventoryPart, Inspection.inventory_part_id == InventoryPart.id)
                .filter(Inspection.batch_id == InspectionBatch.id, or_(*conditions))
                .exists()
            )

        tier_child_match = (
            db.query(Inspection.id)
            .outerjoin(Equipment, Inspection.equipment_id == Equipment.id)
            .outerjoin(InventoryPart, Inspection.inventory_part_id == InventoryPart.id)
            .join(Tier, or_(Tier.id == Equipment.tier_id, Tier.id == InventoryPart.tier_id))
            .filter(Inspection.batch_id == InspectionBatch.id, contains_ci(Tier.name, search_term))
            .exists()
        )
        modality_child_match = (
            db.query(Inspection.id)
            .join(Equipment, Inspection.equipment_id == Equipment.id)
            .join(Modality, Modality.id == Equipment.modality_id)
            .filter(Inspection.batch_id == InspectionBatch.id, contains_ci(Modality.name, search_term))
            .exists()
        )
        asset_match = (
            db.query(Inspection.id)
            .outerjoin(Equipment, Inspection.equipment_id == Equipment.id)
            .outerjoin(InventoryPart, Inspection.inventory_part_id == InventoryPart.id)
            .filter(
                Inspection.batch_id == InspectionBatch.id,
                or_(
                    contains_ci(Inspection.inspection_number, search_term),
                    contains_ci(Equipment.asset_tag, search_term),
                    contains_ci(Equipment.make, search_term),
                    contains_ci(Equipment.model, search_term),
                    contains_ci(Equipment.serial_number, search_term),
                    contains_ci(InventoryPart.part_number, search_term),
                    contains_ci(InventoryPart.description, search_term),
                    contains_ci(InventoryPart.make, search_term),
                    contains_ci(InventoryPart.model, search_term),
                    contains_ci(InventoryPart.serial_number, search_term),
                ),
            )
            .exists()
        )
        search_by_field = {
            "inspection_number": [asset_match],
            "batch": [contains_ci(InspectionBatch.batch_number, search_term)],
            "facility": [contains_ci(Facility.name, search_term)],
            "technician": [contains_ci(User.full_name, search_term)],
            # A frequency name matches that frequency exactly ("annual" is not "semi_annual").
            "frequency": [
                _frequency_is(InspectionBatch.inspection_frequency, canonical_frequency)
                if canonical_frequency
                else contains_ci(InspectionBatch.inspection_frequency, normalized_value)
            ],
            "status": [value_contains_ci(InspectionBatch.status, normalized_value)],
            "date": [
                value_contains_ci(InspectionBatch.scheduled_date, search_term),
                value_contains_ci(InspectionBatch.started_at, search_term),
                value_contains_ci(InspectionBatch.completed_at, search_term),
            ],
            "asset": [asset_match],
            # The fields the search menu offers that live on a batch's inspections and assets:
            # each one searches only itself instead of falling back to every field.
            "serial": [child_match(contains_ci(Equipment.serial_number, search_term), contains_ci(InventoryPart.serial_number, search_term))],
            "criticality": [child_match(contains_ci(Inspection.criticality, search_term))],
            "requirement": [child_match(contains_ci(Inspection.compliance_requirement, search_term))],
            "tier": [tier_child_match],
            "modality": [modality_child_match],
        }
        return predicates_for_field(search_field, search_by_field)

    if search_term:
        query = (
            query
            .outerjoin(Facility, InspectionBatch.facility_id == Facility.id)
            .outerjoin(User, InspectionBatch.inspector_id == User.id)
            .filter(_search_condition(search_term, batch_predicates))
        )
    batch_date_column = InspectionBatch.scheduled_date
    if status_filter == InspectionStatus.IN_PROGRESS:
        batch_date_column = func.coalesce(InspectionBatch.started_at, InspectionBatch.scheduled_date)
    elif status_filter == InspectionStatus.COMPLETED:
        batch_date_column = InspectionBatch.completed_at
    if date_from:
        query = query.filter(batch_date_column >= datetime.combine(date_from, time.min))
    if date_to:
        query = query.filter(batch_date_column <= datetime.combine(date_to, time.max))
    if assigned_only(current_user, "inspections"):
        query = query.filter(InspectionBatch.inspector_id == current_user.id)
    elif current_user.role == UserRole.EMPLOYEE:
        query = query.filter(False)

    total = query.count()
    batches = query.order_by(InspectionBatch.created_at.desc()).offset(skip).limit(limit).all()
    count_map = _batch_counts(db, [batch.id for batch in batches])
    # Upcoming batches are listed one row each, so the row names its assets.
    asset_names = _batch_asset_names(db, [batch.id for batch in batches]) if status_filter == InspectionStatus.UPCOMING else None
    return {
        "items": [
            {
                **_batch_response(
                    batch,
                    counts=count_map.get(batch.id, {"total": 0, "completed": 0, "in_progress": 0}),
                ),
                **({"asset_names": asset_names.get(batch.id, [])} if asset_names is not None else {}),
            }
            for batch in batches
        ],
        "total": total,
        "skip": skip,
        "limit": limit,
    }


@router.get("/batches/{batch_id}")
def get_inspection_batch(
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    batch = (
        db.query(InspectionBatch)
        .options(
            joinedload(InspectionBatch.facility),
            joinedload(InspectionBatch.inspector),
            selectinload(InspectionBatch.inspections).joinedload(Inspection.facility).joinedload(Facility.tier),
            selectinload(InspectionBatch.inspections).joinedload(Inspection.equipment).joinedload(Equipment.tier),
            selectinload(InspectionBatch.inspections).joinedload(Inspection.equipment).joinedload(Equipment.modality).joinedload(Modality.parent),
            selectinload(InspectionBatch.inspections).joinedload(Inspection.equipment).joinedload(Equipment.inspection_form),
            selectinload(InspectionBatch.inspections).joinedload(Inspection.inventory_part).joinedload(InventoryPart.modality).joinedload(Modality.parent),
            selectinload(InspectionBatch.inspections).joinedload(Inspection.inventory_part).joinedload(InventoryPart.tier),
            selectinload(InspectionBatch.inspections).joinedload(Inspection.inventory_part).joinedload(InventoryPart.inspection_form),
            selectinload(InspectionBatch.inspections).joinedload(Inspection.inspector),
            selectinload(InspectionBatch.inspections).joinedload(Inspection.form_template),
        )
        .filter(InspectionBatch.id == batch_id)
        .first()
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Inspection batch not found")
    require_facility_access(db, current_user, batch.facility_id)

    invoice_map = {
        invoice.inspection_id: invoice
        for invoice in scope_invoice_approval_visibility(
            db.query(Invoice), current_user
        ).filter(Invoice.inspection_id.in_([item.id for item in batch.inspections])).all()
        if invoice.inspection_id
    }
    for inspection in batch.inspections:
        inspection._inspection_invoice = invoice_map.get(inspection.id)
    batch._batch_invoice = (
        scope_invoice_approval_visibility(db.query(Invoice), current_user)
        .options(
            joinedload(Invoice.facility),
            joinedload(Invoice.inspection_batch),
            joinedload(Invoice.approved_for_billing_by),
            joinedload(Invoice.transactions),
        )
        .filter(
            Invoice.invoice_type == InvoiceType.INSPECTION,
            Invoice.inspection_batch_id == batch.id,
            Invoice.status != InvoiceStatus.CANCELLED,
        )
        .first()
    )
    return _batch_response(batch, include_assets=True)


@router.post("/batches/{batch_id}/assets", status_code=status.HTTP_201_CREATED)
def add_asset_to_inspection_batch(
    batch_id: int,
    payload: BatchAssetCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "add")

    batch = (
        db.query(InspectionBatch)
        .options(joinedload(InspectionBatch.facility), joinedload(InspectionBatch.inspections))
        .filter(InspectionBatch.id == batch_id)
        .with_for_update(of=InspectionBatch)
        .first()
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Inspection batch not found")
    require_facility_access(db, current_user, batch.facility_id)
    batch_invoice = _lock_active_batch_invoice(db, batch.id)
    _require_batch_invoice_allows_asset_changes(batch_invoice)
    reopening_completed_batch = batch.status == InspectionStatus.COMPLETED

    # A sub-modality where the modality has them, and its form unless another was chosen.
    asset_modality = require_type(db, payload.modality_id)
    asset_form_id = form_for_new_asset(db, asset_modality, payload.inspection_form_id)
    if payload.tier_id and not db.query(Tier.id).filter(Tier.id == payload.tier_id).first():
        raise HTTPException(status_code=404, detail="Tier not found")
    if payload.inspection_form_id and not db.query(InspectionForm.id).filter(InspectionForm.id == payload.inspection_form_id).first():
        raise HTTPException(status_code=404, detail="Inspection form not found")

    existing_asset = (
        db.query(Equipment.id)
        .filter(
            Equipment.facility_id == batch.facility_id,
            or_(Equipment.asset_tag == payload.asset_tag, Equipment.serial_number == payload.serial_number),
        )
        .first()
    )
    if existing_asset:
        raise HTTPException(status_code=400, detail="Asset tag or serial number already exists in this facility")

    equipment = Equipment(
        asset_tag=payload.asset_tag,
        make=payload.make,
        model=payload.model,
        serial_number=payload.serial_number,
        modality_id=payload.modality_id,
        facility_id=batch.facility_id,
        tier_id=payload.tier_id,
        inspection_form_id=asset_form_id,
        description=payload.description,
        risk_priority=payload.risk_priority,
        risk_name=payload.risk_name,
        location=payload.location,
        pm_scheduling=payload.pm_scheduling or batch.inspection_frequency or "annual",
        last_pm_date=payload.last_pm_date,
        next_generated_pm_date=next_inspection_date(payload.last_pm_date, payload.pm_scheduling or batch.inspection_frequency or "annual"),
        installation_date=payload.installation_date,
        inventory_date=payload.inventory_date,
        status=EquipmentStatus.ACTIVE,
    )
    db.add(equipment)
    db.flush()

    inspection_status = InspectionStatus.IN_PROGRESS if batch.status == InspectionStatus.COMPLETED else batch.status
    if inspection_status == InspectionStatus.COMPLETED:
        inspection_status = InspectionStatus.IN_PROGRESS
    inspection = Inspection(
        inspection_number=_next_batch_asset_number(db, batch),
        batch=batch,
        equipment_id=equipment.id,
        facility_id=batch.facility_id,
        inspector_id=batch.inspector_id or current_user.id,
        form_template_id=asset_form_id or batch.form_template_id,
        status=inspection_status,
        result=InspectionResult.PENDING,
        scheduled_date=batch.scheduled_date,
        started_at=datetime.utcnow() if inspection_status == InspectionStatus.IN_PROGRESS else None,
        inspection_scope=batch.inspection_scope or "facility_assets",
        inspection_frequency=batch.inspection_frequency,
        compliance_requirement="Runtime asset added to inspection batch",
        criticality=payload.risk_priority or batch.inspection_frequency or "standard",
        is_instant=batch.is_instant,
    )
    db.add(inspection)
    db.flush()
    if batch.status == InspectionStatus.COMPLETED:
        batch.status = InspectionStatus.IN_PROGRESS
        batch.completed_at = None
    _sync_batch_status(batch)
    if batch_invoice and reopening_completed_batch:
        batch_invoice.updated_at = datetime.utcnow()
        add_invoice_transaction(
            db,
            batch_invoice,
            "batch_scope_changed",
            batch_invoice.total_amount,
            description=(
                f"{equipment.asset_tag} was added to {batch.batch_number}; "
                "the existing invoice will be recalculated when the batch is completed"
            ),
            user=current_user,
            reference_prefix="SCOPE",
        )
    log_activity(db, "inspections", inspection.id, "ADD_BATCH_ASSET", current_user, {"batch_id": batch.id, "equipment_id": equipment.id})
    db.commit()
    db.refresh(batch)
    return get_inspection_batch(batch.id, db, current_user)


@router.post("/batches/{batch_id}/existing-assets", status_code=status.HTTP_201_CREATED)
def add_existing_assets_to_inspection_batch(
    batch_id: int,
    payload: BatchExistingAssetsCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "add")

    equipment_ids = list(dict.fromkeys(payload.equipment_ids or []))
    if not equipment_ids:
        raise HTTPException(status_code=400, detail="Select at least one existing asset")
    if len(equipment_ids) > 250:
        raise HTTPException(status_code=400, detail="You can add up to 250 existing assets at a time")

    batch = (
        db.query(InspectionBatch)
        .options(joinedload(InspectionBatch.facility), joinedload(InspectionBatch.inspections))
        .filter(InspectionBatch.id == batch_id)
        .with_for_update(of=InspectionBatch)
        .first()
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Inspection batch not found")
    require_facility_access(db, current_user, batch.facility_id)
    batch_invoice = _lock_active_batch_invoice(db, batch.id)
    _require_batch_invoice_allows_asset_changes(batch_invoice)
    reopening_completed_batch = batch.status == InspectionStatus.COMPLETED

    equipment_items = (
        db.query(Equipment)
        .filter(
            Equipment.facility_id == batch.facility_id,
            Equipment.id.in_(equipment_ids),
        )
        .all()
    )
    found_ids = {item.id for item in equipment_items}
    missing_ids = [item_id for item_id in equipment_ids if item_id not in found_ids]
    if missing_ids:
        raise HTTPException(status_code=404, detail="One or more selected assets were not found in this facility")

    already_added_ids = {
        equipment_id
        for (equipment_id,) in (
            db.query(Inspection.equipment_id)
            .filter(
                Inspection.batch_id == batch.id,
                Inspection.equipment_id.in_(equipment_ids),
            )
            .all()
        )
        if equipment_id is not None
    }
    if already_added_ids:
        raise HTTPException(status_code=400, detail="One or more selected assets are already in this inspection batch")

    inspection_status = InspectionStatus.IN_PROGRESS if batch.status == InspectionStatus.COMPLETED else batch.status
    if inspection_status == InspectionStatus.COMPLETED:
        inspection_status = InspectionStatus.IN_PROGRESS

    equipment_by_id = {item.id: item for item in equipment_items}
    for equipment_id in equipment_ids:
        equipment = equipment_by_id[equipment_id]
        inspection = Inspection(
            inspection_number=_next_batch_asset_number(db, batch),
            batch=batch,
            equipment_id=equipment.id,
            facility_id=batch.facility_id,
            inspector_id=batch.inspector_id or current_user.id,
            form_template_id=equipment.inspection_form_id or batch.form_template_id,
            status=inspection_status,
            result=InspectionResult.PENDING,
            scheduled_date=batch.scheduled_date,
            started_at=datetime.utcnow() if inspection_status == InspectionStatus.IN_PROGRESS else None,
            inspection_scope=batch.inspection_scope or "facility_assets",
            inspection_frequency=batch.inspection_frequency,
            compliance_requirement="Existing facility asset added to inspection batch",
            criticality=_equipment_criticality(equipment) or batch.inspection_frequency or "standard",
            is_instant=batch.is_instant,
        )
        db.add(inspection)
        db.flush()
        log_activity(
            db,
            "inspections",
            inspection.id,
            "ADD_EXISTING_BATCH_ASSET",
            current_user,
            {"batch_id": batch.id, "equipment_id": equipment.id},
        )

    if batch.status == InspectionStatus.COMPLETED:
        batch.status = InspectionStatus.IN_PROGRESS
        batch.completed_at = None
    db.expire(batch, ["inspections"])
    _sync_batch_status(batch)
    if batch_invoice and reopening_completed_batch:
        batch_invoice.updated_at = datetime.utcnow()
        add_invoice_transaction(
            db,
            batch_invoice,
            "batch_scope_changed",
            batch_invoice.total_amount,
            description=(
                f"{len(equipment_ids)} existing asset(s) were added to {batch.batch_number}; "
                "the existing invoice will be recalculated when the batch is completed"
            ),
            user=current_user,
            reference_prefix="SCOPE",
        )
    db.commit()
    db.refresh(batch)
    return get_inspection_batch(batch.id, db, current_user)


@router.delete("/batches/{batch_id}/assets/{inspection_id}")
def remove_asset_from_inspection_batch(
    batch_id: int,
    inspection_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "delete")
    batch = _load_batch_for_update(db, batch_id, current_user)
    inspection = next((item for item in batch.inspections if item.id == inspection_id), None)
    if not inspection:
        raise HTTPException(status_code=404, detail="Batch asset inspection not found")
    _require_assets_removable(db, batch, [inspection])
    return _remove_batch_assets(db, batch, [inspection], current_user)


@router.post("/batches/{batch_id}/assets/remove")
def remove_assets_from_inspection_batch(
    batch_id: int,
    payload: BatchAssetSelection,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Take the chosen assets out of the batch, all or none. Removing every
    asset deletes the batch."""
    require_module_permission(current_user, "inspections", "delete")
    batch = _load_batch_for_update(db, batch_id, current_user)
    assets = _selected_batch_assets(batch, payload.inspection_ids)
    if any(item.status == InspectionStatus.CLOSED for item in assets):
        raise HTTPException(status_code=400, detail="Closed assets cannot be removed with others; remove them one by one")
    _require_assets_removable(db, batch, assets)
    return _remove_batch_assets(db, batch, assets, current_user)


@router.patch("/batches/{batch_id}/assets/technician")
def change_inspection_batch_assets_technician(
    batch_id: int,
    payload: BatchAssetTechnicianUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Give the chosen assets to a technician. Choosing every asset still to be
    done gives the whole batch, exactly as changing the batch's technician does."""
    require_module_permission(current_user, "inspections", "edit")
    batch = _load_batch_for_update(db, batch_id, current_user)
    if batch.status not in WORKABLE_STATUSES:
        raise HTTPException(status_code=400, detail="Only upcoming or in-progress batches can change technician")
    assets = _selected_batch_assets(batch, payload.inspection_ids)
    if any(item.status not in WORKABLE_STATUSES for item in assets):
        raise HTTPException(status_code=400, detail="Completed or closed assets keep their technician")
    _assignable_technician(db, payload.inspector_id, batch.facility_id)

    workable = {item.id for item in batch.inspections if item.status in WORKABLE_STATUSES}
    if {item.id for item in assets} == workable:
        _give_batch_to(db, batch, payload.inspector_id, current_user)
        db.commit()
        return get_inspection_batch(batch.id, db, current_user)

    now = datetime.utcnow()
    changed = 0
    for inspection in assets:
        if inspection.inspector_id == payload.inspector_id:
            continue
        inspection.inspector_id = payload.inspector_id
        inspection.updated_at = now
        log_activity(db, "inspections", inspection.id, "CHANGE_TECHNICIAN", current_user,
                     {"inspector_id": payload.inspector_id, "batch_id": batch.id})
        changed += 1
    batch.updated_at = now
    log_activity(db, "inspection_batches", batch.id, "CHANGE_ASSET_TECHNICIANS", current_user, {
        "inspector_id": payload.inspector_id,
        "inspection_ids": [item.id for item in assets],
        "assets_changed": changed,
    })
    if payload.inspector_id and changed:
        facility = db.query(Facility).filter(Facility.id == batch.facility_id).first()
        # One message for all of them, not one per asset.
        _tell_technician(db, payload.inspector_id, current_user, f"Inspection assigned: {batch.batch_number}",
                         f"{changed} asset(s) at {facility.name if facility else 'the facility'}.")
    db.commit()
    return get_inspection_batch(batch.id, db, current_user)


@router.patch("/{inspection_id}/technician")
def update_inspection_technician(
    inspection_id: int,
    payload: InspectionTechnicianUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "edit")

    inspection = (
        db.query(Inspection)
        .options(joinedload(Inspection.facility), joinedload(Inspection.inspector), joinedload(Inspection.batch))
        .filter(Inspection.id == inspection_id)
        .first()
    )
    if not inspection:
        raise HTTPException(status_code=404, detail="Inspection not found")
    require_facility_access(db, current_user, inspection.facility_id)
    if payload.inspector_id:
        technician = db.query(User).filter(User.id == payload.inspector_id, User.is_active.is_(True)).first()
        if not technician:
            raise HTTPException(status_code=404, detail="Technician not found")
        require_assignable_technician(db, payload.inspector_id, inspection.facility_id)
    previous_technician_id = inspection.inspector_id
    inspection.inspector_id = payload.inspector_id
    inspection.updated_at = datetime.utcnow()
    log_activity(db, "inspections", inspection.id, "CHANGE_TECHNICIAN", current_user, {"inspector_id": payload.inspector_id})
    if payload.inspector_id and payload.inspector_id != previous_technician_id:
        label = inspection.batch.batch_number if inspection.batch else inspection.inspection_number
        _tell_technician(db, payload.inspector_id, current_user, f"Inspection assigned: {label}",
                         f"{inspection.inspection_number} at {inspection.facility.name if inspection.facility else 'the facility'}.")
    db.commit()
    db.refresh(inspection)
    return _inspection_response(inspection)


@router.post("/schedule", status_code=status.HTTP_201_CREATED)
def schedule_inspections(
    payload: InspectionScheduleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "add")

    facility = db.query(Facility).filter(Facility.id == payload.facility_id).first()
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    require_facility_access(db, current_user, payload.facility_id)

    query = (
        db.query(Equipment)
        .options(joinedload(Equipment.tier), joinedload(Equipment.modality), joinedload(Equipment.facility))
        .filter(Equipment.facility_id == payload.facility_id)
    )
    if payload.equipment_ids:
        query = query.filter(Equipment.id.in_(payload.equipment_ids))
    equipment_items = query.all()
    if not equipment_items:
        raise HTTPException(status_code=400, detail="No equipment found for scheduling")

    technician = _assignable_technician(db, payload.inspector_id, facility.id)
    technician_id = technician.id if technician else current_user.id
    form = _get_default_form(db)
    batch = InspectionBatch(
        batch_number=_next_batch_number(db),
        facility_id=facility.id,
        inspector_id=technician_id,
        form_template_id=form.id,
        status=InspectionStatus.UPCOMING,
        scheduled_date=payload.scheduled_date,
        inspection_frequency=payload.frequency,
        inspection_scope="equipment_compliance",
        notes=payload.notes,
        is_instant=False,
    )
    db.add(batch)
    db.flush()
    created: list[Inspection] = []
    for index, equipment in enumerate(equipment_items, start=1):
        criticality = payload.criticality or _equipment_criticality(equipment)
        inspection = Inspection(
            inspection_number=_batch_asset_number(batch.batch_number, index),
            batch_id=batch.id,
            equipment_id=equipment.id,
            inventory_part_id=None,
            facility_id=facility.id,
            inspector_id=technician_id,
            form_template_id=equipment.inspection_form_id or form.id,
            status=InspectionStatus.UPCOMING,
            result=InspectionResult.PENDING,
            scheduled_date=payload.scheduled_date,
            inspection_scope="equipment_compliance",
            inspection_frequency=payload.frequency,
            compliance_requirement=payload.compliance_requirement or _compliance_requirement(equipment, criticality),
            criticality=criticality,
            corrective_actions=payload.notes,
            is_instant=False,
        )
        db.add(inspection)
        db.flush()
        log_activity(db, "inspections", inspection.id, "SCHEDULE", current_user, {"equipment_id": equipment.id})
        created.append(inspection)

    _tell_technician(db, technician_id, current_user, f"Inspection assigned: {batch.batch_number}",
                     f"{len(created)} asset(s) at {facility.name}, scheduled for {payload.scheduled_date:%b %d, %Y}.")
    notify_facility_users(
        db,
        facility_id=facility.id,
        title="Inspection scheduled",
        message=f"{len(created)} upcoming inspection(s) were scheduled for {facility.name}.",
        notification_type="inspection",
        link_url="/inspections",
        actor_id=current_user.id,
    )
    db.commit()
    db.refresh(batch)
    return {"items": [_batch_response(batch, include_assets=True)], "total": 1}


@router.put("/batches/{batch_id}/start")
def start_inspection_batch(
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Start every upcoming asset in a batch together, so the whole batch
    moves to In Progress. Closed assets stay closed; a technician already
    assigned to an asset stays assigned."""
    require_module_permission(current_user, "inspections", "edit")
    batch = _load_batch_for_update(db, batch_id, current_user)
    upcoming = [item for item in batch.inspections if item.status == InspectionStatus.UPCOMING]
    if not upcoming:
        raise HTTPException(status_code=400, detail="This batch has no upcoming inspections to start")

    now = datetime.utcnow()
    for inspection in upcoming:
        inspection.status = InspectionStatus.IN_PROGRESS
        inspection.started_at = now
        if not inspection.inspector_id:
            inspection.inspector_id = current_user.id
        inspection.updated_at = now
        log_activity(db, "inspections", inspection.id, "START", current_user, {"status": "in_progress", "batch_id": batch.id})
    _sync_batch_status(batch)
    db.commit()
    return get_inspection_batch(batch.id, db, current_user)


@router.patch("/batches/{batch_id}/schedule")
def reschedule_inspection_batch(
    batch_id: int,
    payload: InspectionBatchReschedule,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Move an upcoming batch, and each of its upcoming assets, to a new date."""
    require_module_permission(current_user, "inspections", "edit")
    batch = _load_batch_for_update(db, batch_id, current_user)
    if batch.status != InspectionStatus.UPCOMING:
        raise HTTPException(status_code=400, detail="Only upcoming batches can be rescheduled")

    now = datetime.utcnow()
    previous = batch.scheduled_date
    batch.scheduled_date = payload.scheduled_date
    batch.updated_at = now
    for inspection in batch.inspections:
        if inspection.status != InspectionStatus.UPCOMING:
            continue
        before = inspection.scheduled_date
        inspection.scheduled_date = payload.scheduled_date
        inspection.updated_at = now
        log_activity(
            db, "inspections", inspection.id, "RESCHEDULE", current_user,
            {"before": {"scheduled_date": before}, "after": {"scheduled_date": payload.scheduled_date}, "batch_id": batch.id},
        )
    log_activity(
        db, "inspection_batches", batch.id, "RESCHEDULE", current_user,
        {"before": {"scheduled_date": previous}, "after": {"scheduled_date": payload.scheduled_date}},
    )
    db.commit()
    return get_inspection_batch(batch.id, db, current_user)


@router.put("/batches/{batch_id}/close")
def close_inspection_batch(
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Close every upcoming asset in a batch without completing or deleting them."""
    require_module_permission(current_user, "inspections", "edit")
    batch = _load_batch_for_update(db, batch_id, current_user)
    if batch.status != InspectionStatus.UPCOMING:
        raise HTTPException(status_code=400, detail="Only upcoming batches can be closed")
    upcoming = [item for item in batch.inspections if item.status == InspectionStatus.UPCOMING]
    if not upcoming:
        raise HTTPException(status_code=400, detail="This batch has no upcoming inspections to close")

    now = datetime.utcnow()
    for inspection in upcoming:
        inspection.status = InspectionStatus.CLOSED
        inspection.started_at = None
        inspection.completed_at = None
        inspection.updated_at = now
        log_activity(
            db, "inspections", inspection.id, "CLOSE", current_user,
            {
                "previous_status": InspectionStatus.UPCOMING.value,
                "status": InspectionStatus.CLOSED.value,
                "scheduled_date": inspection.scheduled_date,
                "batch_id": batch.id,
            },
        )
    _sync_batch_status(batch)
    db.commit()
    return get_inspection_batch(batch.id, db, current_user)


@router.patch("/batches/{batch_id}/technician")
def change_inspection_batch_technician(
    batch_id: int,
    payload: InspectionTechnicianUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Give a whole batch to a technician: the batch and every asset in it not
    yet completed or closed. Each asset can still be changed on its own."""
    require_module_permission(current_user, "inspections", "edit")
    batch = _load_batch_for_update(db, batch_id, current_user)
    if batch.status not in WORKABLE_STATUSES:
        raise HTTPException(status_code=400, detail="Only upcoming or in-progress batches can change technician")
    _assignable_technician(db, payload.inspector_id, batch.facility_id)
    _give_batch_to(db, batch, payload.inspector_id, current_user)
    db.commit()
    return get_inspection_batch(batch.id, db, current_user)


@router.delete("/batches/{batch_id}")
def delete_inspection_batch(
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Delete an upcoming or in-progress batch and its asset inspections. The
    assets stay in inventory. Refused when an asset in it is completed (its
    report is kept) or anything has been invoiced for it."""
    require_module_permission(current_user, "inspections", "delete")
    batch = _load_batch_for_update(db, batch_id, current_user)
    if batch.status not in (InspectionStatus.UPCOMING, InspectionStatus.IN_PROGRESS):
        raise HTTPException(status_code=400, detail="Only upcoming or in-progress batches can be deleted")
    completed = [item for item in batch.inspections if item.status == InspectionStatus.COMPLETED]
    if completed:
        raise HTTPException(
            status_code=400,
            detail=f"{len(completed)} asset(s) in this batch are completed, so it cannot be deleted. Remove the other assets one by one instead.",
        )
    if _batch_invoice_exists(db, batch):
        raise HTTPException(status_code=409, detail="This batch has an invoice, so it cannot be deleted")
    return _delete_batch(db, batch, current_user)


@router.post("/generate-upcoming", status_code=status.HTTP_201_CREATED)
def generate_upcoming_inspections(
    payload: UpcomingGenerationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "add")

    horizon = datetime.utcnow() + timedelta(days=max(payload.days_ahead, 1))
    query = (
        db.query(Equipment)
        .options(joinedload(Equipment.tier), joinedload(Equipment.modality), joinedload(Equipment.facility))
        .filter(Equipment.status == EquipmentStatus.ACTIVE)
    )
    if payload.facility_id:
        require_facility_access(db, current_user, payload.facility_id)
        query = query.filter(Equipment.facility_id == payload.facility_id)
    else:
        query = scope_query_to_user_facilities(query, Equipment.facility_id, db, current_user)

    form = _get_default_form(db)
    created: list[Inspection] = []
    for equipment in query.all():
        active_exists = (
            db.query(Inspection.id)
            .filter(
                Inspection.equipment_id == equipment.id,
                Inspection.status.in_([InspectionStatus.UPCOMING, InspectionStatus.IN_PROGRESS]),
            )
            .first()
        )
        if active_exists:
            continue

        criticality = _equipment_criticality(equipment)
        frequency = inspection_frequency_from_schedule(equipment.pm_scheduling) or _frequency_for_criticality(criticality)
        last_completed = (
            db.query(Inspection)
            .filter(Inspection.equipment_id == equipment.id, Inspection.status == InspectionStatus.COMPLETED)
            .order_by(Inspection.completed_at.desc())
            .first()
        )
        due_date = None
        if equipment.next_generated_pm_date:
            due_date = datetime.combine(equipment.next_generated_pm_date, datetime.min.time())
        elif equipment.last_pm_date and equipment.pm_scheduling:
            generated_due_date = next_inspection_date(equipment.last_pm_date, equipment.pm_scheduling)
            if generated_due_date:
                due_date = datetime.combine(generated_due_date, datetime.min.time())
        if due_date is None:
            base_date = last_completed.completed_at if last_completed and last_completed.completed_at else datetime.utcnow()
            due_date = base_date + timedelta(days=_frequency_days(frequency))
        if due_date > horizon:
            continue

        inspection = Inspection(
            inspection_number=_next_inspection_number(db),
            equipment_id=equipment.id,
            facility_id=equipment.facility_id,
            inspector_id=current_user.id,
            form_template_id=equipment.inspection_form_id or form.id,
            status=InspectionStatus.UPCOMING,
            result=InspectionResult.PENDING,
            scheduled_date=due_date,
            inspection_scope="equipment_compliance",
            inspection_frequency=frequency,
            compliance_requirement=_compliance_requirement(equipment, criticality),
            criticality=criticality,
            is_instant=False,
        )
        db.add(inspection)
        db.flush()
        log_activity(db, "inspections", inspection.id, "AUTO_SCHEDULE", current_user, {"equipment_id": equipment.id})
        created.append(inspection)

    db.commit()
    return {"items": [_inspection_response(item) for item in created], "total": len(created)}


@router.put("/{inspection_id}/start")
def start_scheduled_inspection(
    inspection_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "edit")

    inspection = (
        db.query(Inspection)
        .options(
            joinedload(Inspection.facility).joinedload(Facility.tier),
            joinedload(Inspection.inventory_part).joinedload(InventoryPart.tier),
            joinedload(Inspection.equipment).joinedload(Equipment.tier),
            joinedload(Inspection.inspector),
            joinedload(Inspection.batch),
        )
        .filter(Inspection.id == inspection_id)
        .first()
    )
    if not inspection:
        raise HTTPException(status_code=404, detail="Inspection not found")
    require_facility_access(db, current_user, inspection.facility_id)
    if inspection.status != InspectionStatus.UPCOMING:
        raise HTTPException(status_code=400, detail="Only upcoming inspections can be started")

    inspection.status = InspectionStatus.IN_PROGRESS
    inspection.started_at = datetime.utcnow()
    inspection.inspector_id = current_user.id
    inspection.updated_at = datetime.utcnow()
    _sync_batch_status(inspection.batch)
    log_activity(db, "inspections", inspection.id, "START", current_user, {"status": "in_progress"})
    db.commit()
    db.refresh(inspection)
    return _inspection_response(inspection)


@router.patch("/{inspection_id}")
def update_upcoming_inspection(
    inspection_id: int,
    payload: InspectionDetailsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Edit scheduling metadata without changing inspection identity or reports."""
    require_module_permission(current_user, "inspections", "edit")

    inspection = (
        db.query(Inspection)
        .options(
            joinedload(Inspection.facility).joinedload(Facility.tier),
            joinedload(Inspection.inventory_part).joinedload(InventoryPart.tier),
            joinedload(Inspection.equipment).joinedload(Equipment.tier),
            joinedload(Inspection.inspector),
            joinedload(Inspection.form_template),
            joinedload(Inspection.batch),
        )
        .filter(Inspection.id == inspection_id)
        .first()
    )
    if not inspection:
        raise HTTPException(status_code=404, detail="Inspection not found")
    require_facility_access(db, current_user, inspection.facility_id)
    _require_upcoming_inspection(inspection, "edited")

    update_data = payload.model_dump(exclude_unset=True)
    if not update_data:
        raise HTTPException(status_code=400, detail="No inspection changes were submitted")
    if "scheduled_date" in update_data and update_data["scheduled_date"] is None:
        raise HTTPException(status_code=400, detail="Scheduled date is required")
    if "inspection_frequency" in update_data:
        frequency = str(update_data["inspection_frequency"] or "").strip()
        if not frequency:
            raise HTTPException(status_code=400, detail="Inspection frequency is required")
        update_data["inspection_frequency"] = frequency
    if "form_template_id" in update_data:
        form_template_id = update_data["form_template_id"]
        if form_template_id is None:
            raise HTTPException(status_code=400, detail="Inspection form is required")
        if not db.query(InspectionForm.id).filter(InspectionForm.id == form_template_id).first():
            raise HTTPException(status_code=404, detail="Inspection form not found")
    if "inspector_id" in update_data and update_data["inspector_id"] is not None:
        technician = (
            db.query(User)
            .filter(User.id == update_data["inspector_id"], User.is_active.is_(True))
            .first()
        )
        if not technician:
            raise HTTPException(status_code=404, detail="Technician not found")
        require_assignable_technician(db, update_data["inspector_id"], inspection.facility_id)

    tracked_fields = [
        "scheduled_date",
        "inspection_frequency",
        "compliance_requirement",
        "criticality",
        "inspector_id",
        "form_template_id",
    ]
    before = {field: getattr(inspection, field) for field in tracked_fields if field in update_data}
    for field, value in update_data.items():
        setattr(inspection, field, value)
    inspection.updated_at = datetime.utcnow()
    after = {field: getattr(inspection, field) for field in tracked_fields if field in update_data}
    action = "RESCHEDULE" if set(update_data) == {"scheduled_date"} else "UPDATE_DETAILS"
    log_activity(
        db,
        "inspections",
        inspection.id,
        action,
        current_user,
        {"before": before, "after": after},
    )
    db.commit()
    db.refresh(inspection)
    return _inspection_response(inspection)


@router.put("/{inspection_id}/close")
def close_upcoming_inspection(
    inspection_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Close an upcoming inspection without completing or deleting it."""
    require_module_permission(current_user, "inspections", "edit")

    inspection = (
        db.query(Inspection)
        .options(
            joinedload(Inspection.facility).joinedload(Facility.tier),
            joinedload(Inspection.inventory_part).joinedload(InventoryPart.tier),
            joinedload(Inspection.equipment).joinedload(Equipment.tier),
            joinedload(Inspection.inspector),
            joinedload(Inspection.form_template),
            joinedload(Inspection.batch).joinedload(InspectionBatch.inspections),
        )
        .filter(Inspection.id == inspection_id)
        .first()
    )
    if not inspection:
        raise HTTPException(status_code=404, detail="Inspection not found")
    require_facility_access(db, current_user, inspection.facility_id)
    _require_upcoming_inspection(inspection, "closed")

    previous_status = _value(inspection.status)
    inspection.status = InspectionStatus.CLOSED
    inspection.started_at = None
    inspection.completed_at = None
    inspection.updated_at = datetime.utcnow()
    _sync_batch_status(inspection.batch)
    log_activity(
        db,
        "inspections",
        inspection.id,
        "CLOSE",
        current_user,
        {
            "previous_status": previous_status,
            "status": InspectionStatus.CLOSED.value,
            "scheduled_date": inspection.scheduled_date,
            "batch_id": inspection.batch_id,
        },
    )
    db.commit()
    db.refresh(inspection)
    return _inspection_response(inspection)


@router.put("/{inspection_id}/reopen")
def reopen_closed_inspection(
    inspection_id: int,
    payload: InspectionReopen,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Return a closed inspection to Upcoming, optionally with a new schedule."""
    require_module_permission(current_user, "inspections", "edit")

    inspection = (
        db.query(Inspection)
        .options(
            joinedload(Inspection.facility).joinedload(Facility.tier),
            joinedload(Inspection.inventory_part).joinedload(InventoryPart.tier),
            joinedload(Inspection.equipment).joinedload(Equipment.tier),
            joinedload(Inspection.inspector),
            joinedload(Inspection.form_template),
            joinedload(Inspection.batch).joinedload(InspectionBatch.inspections),
        )
        .filter(Inspection.id == inspection_id)
        .first()
    )
    if not inspection:
        raise HTTPException(status_code=404, detail="Inspection not found")
    require_facility_access(db, current_user, inspection.facility_id)
    if inspection.status != InspectionStatus.CLOSED:
        raise HTTPException(status_code=409, detail="Only closed inspections can be reopened")

    previous_schedule = inspection.scheduled_date
    if payload.scheduled_date is not None:
        inspection.scheduled_date = payload.scheduled_date
    inspection.status = InspectionStatus.UPCOMING
    inspection.result = InspectionResult.PENDING
    inspection.started_at = None
    inspection.completed_at = None
    inspection.updated_at = datetime.utcnow()
    _sync_batch_status(inspection.batch)
    action = "RESCHEDULE_REOPEN" if payload.scheduled_date is not None else "REOPEN"
    log_activity(
        db,
        "inspections",
        inspection.id,
        action,
        current_user,
        {
            "previous_status": InspectionStatus.CLOSED.value,
            "status": InspectionStatus.UPCOMING.value,
            "previous_scheduled_date": previous_schedule,
            "scheduled_date": inspection.scheduled_date,
            "batch_id": inspection.batch_id,
        },
    )
    db.commit()
    db.refresh(inspection)
    return _inspection_response(inspection)


@router.post("/instant", status_code=status.HTTP_201_CREATED)
def create_instant_inspection(
    payload: InstantInspectionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "add")

    facility = (
        db.query(Facility)
        .options(joinedload(Facility.tier), joinedload(Facility.facility_tiers).joinedload(FacilityTier.tier))
        .filter(Facility.id == payload.facility_id)
        .first()
    )
    if not facility:
        raise HTTPException(status_code=404, detail="Facility not found")
    require_facility_access(db, current_user, payload.facility_id)

    equipment_query = (
        db.query(Equipment)
        .options(joinedload(Equipment.tier), joinedload(Equipment.modality), joinedload(Equipment.facility))
        .filter(Equipment.facility_id == payload.facility_id)
    )
    if payload.equipment_ids:
        equipment_query = equipment_query.filter(Equipment.id.in_(payload.equipment_ids))
    equipment_items = equipment_query.order_by(Equipment.asset_tag.asc()).all()
    if not equipment_items:
        raise HTTPException(status_code=400, detail="No facility assets found for inspection")

    technician = _assignable_technician(db, payload.inspector_id, facility.id)
    technician_id = technician.id if technician else current_user.id
    form = _get_default_form(db)
    batch = InspectionBatch(
        batch_number=_next_batch_number(db),
        facility_id=facility.id,
        inspector_id=technician_id,
        form_template_id=form.id,
        status=InspectionStatus.IN_PROGRESS,
        scheduled_date=payload.scheduled_date or datetime.utcnow(),
        started_at=datetime.utcnow(),
        inspection_frequency=payload.frequency,
        inspection_scope="facility_assets",
        notes=payload.notes,
        is_instant=True,
    )
    db.add(batch)
    db.flush()
    created: list[Inspection] = []
    for index, equipment in enumerate(equipment_items, start=1):
        inspection = Inspection(
            inspection_number=_batch_asset_number(batch.batch_number, index),
            batch_id=batch.id,
            equipment_id=equipment.id,
            inventory_part_id=None,
            facility_id=facility.id,
            inspector_id=technician_id,
            form_template_id=equipment.inspection_form_id or form.id,
            status=InspectionStatus.IN_PROGRESS,
            result=InspectionResult.PENDING,
            scheduled_date=payload.scheduled_date or datetime.utcnow(),
            started_at=datetime.utcnow(),
            inspection_scope="facility_assets",
            inspection_frequency=payload.frequency,
            compliance_requirement="On-demand facility asset inspection",
            criticality="instant" if payload.frequency == "instant" else payload.frequency,
            corrective_actions=payload.notes,
            is_instant=True,
        )
        db.add(inspection)
        db.flush()
        log_activity(db, "inspections", inspection.id, "INITIATE", current_user, {"equipment_id": equipment.id})
        created.append(inspection)

    _tell_technician(db, technician_id, current_user, f"Inspection assigned: {batch.batch_number}",
                     f"{len(created)} asset(s) at {facility.name}, started now.")
    notify_facility_users(
        db,
        facility_id=facility.id,
        title="Inspection initiated",
        message=f"{len(created)} inspection(s) were started for {facility.name}.",
        notification_type="inspection",
        link_url="/inspections",
        actor_id=current_user.id,
    )
    db.commit()

    db.refresh(batch)
    return {"items": [_batch_response(batch, include_assets=True)], "total": 1}


@router.put("/{inspection_id}/complete")
def complete_inspection(
    inspection_id: int,
    payload: InspectionComplete,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "edit")

    inspection = (
        db.query(Inspection)
        .options(
            joinedload(Inspection.facility).joinedload(Facility.tier),
            joinedload(Inspection.facility).joinedload(Facility.facility_tiers).joinedload(FacilityTier.tier),
            joinedload(Inspection.inventory_part).joinedload(InventoryPart.tier),
            joinedload(Inspection.equipment).joinedload(Equipment.tier),
            joinedload(Inspection.inspector),
            joinedload(Inspection.batch),
        )
        .filter(Inspection.id == inspection_id)
        .first()
    )
    if not inspection:
        raise HTTPException(status_code=404, detail="Inspection not found")
    require_facility_access(db, current_user, inspection.facility_id)
    if inspection.batch_id:
        _require_batch_invoice_mutable(
            _lock_active_batch_invoice(db, inspection.batch_id),
            action="Inspection reports cannot be changed",
        )
    if payload.form_template_id is not None:
        if not db.query(InspectionForm.id).filter(InspectionForm.id == payload.form_template_id).first():
            raise HTTPException(status_code=404, detail="Inspection form not found")
        inspection.form_template_id = payload.form_template_id

    inspection.status = InspectionStatus.COMPLETED
    inspection.result = payload.result
    inspection.form_data = payload.form_data
    inspection.corrective_actions = payload.corrective_actions
    inspection.completed_at = datetime.utcnow()
    inspection.updated_at = datetime.utcnow()
    if not inspection.inspector_id:
        inspection.inspector_id = current_user.id
    if inspection.equipment:
        inspection.equipment.last_pm_date = inspection.completed_at.date()
        inspection.equipment.next_generated_pm_date = next_inspection_date(
            inspection.equipment.last_pm_date,
            inspection.equipment.pm_scheduling,
        )
    _sync_batch_status(inspection.batch)
    _refresh_existing_batch_invoice_if_complete(db, inspection.batch, current_user)

    log_activity(
        db,
        "inspections",
        inspection.id,
        "COMPLETE",
        current_user,
        {"result": payload.result.value, "inventory_part_id": inspection.inventory_part_id},
    )
    notify_admins(
        db,
        title="Inspection completed",
        message=f"{inspection.inspection_number} was completed.",
        notification_type="inspection",
        link_url="/inspections",
        actor_id=current_user.id,
    )
    db.commit()
    db.refresh(inspection)
    return _inspection_response(inspection)


@router.put("/{inspection_id}/report")
def save_inspection_report(
    inspection_id: int,
    payload: InspectionReportUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "edit")

    inspection = (
        db.query(Inspection)
        .options(
            joinedload(Inspection.facility).joinedload(Facility.tier),
            joinedload(Inspection.facility).joinedload(Facility.facility_tiers).joinedload(FacilityTier.tier),
            joinedload(Inspection.inventory_part).joinedload(InventoryPart.tier),
            joinedload(Inspection.equipment).joinedload(Equipment.tier),
            joinedload(Inspection.inspector),
            joinedload(Inspection.batch),
        )
        .filter(Inspection.id == inspection_id)
        .first()
    )
    if not inspection:
        raise HTTPException(status_code=404, detail="Inspection not found")
    require_facility_access(db, current_user, inspection.facility_id)
    if inspection.batch_id:
        _require_batch_invoice_mutable(
            _lock_active_batch_invoice(db, inspection.batch_id),
            action="Inspection reports cannot be changed",
        )
    if payload.form_template_id is not None:
        if not db.query(InspectionForm.id).filter(InspectionForm.id == payload.form_template_id).first():
            raise HTTPException(status_code=404, detail="Inspection form not found")
        inspection.form_template_id = payload.form_template_id

    inspection.form_data = payload.form_data
    inspection.corrective_actions = payload.corrective_actions
    inspection.updated_at = datetime.utcnow()
    if not inspection.inspector_id:
        inspection.inspector_id = current_user.id

    if payload.status == InspectionStatus.IN_PROGRESS:
        inspection.status = InspectionStatus.IN_PROGRESS
        inspection.result = InspectionResult.PENDING
        inspection.completed_at = None
        if not inspection.started_at:
            inspection.started_at = datetime.utcnow()
        existing_invoice = db.query(Invoice).filter(Invoice.inspection_id == inspection.id).first()
        if existing_invoice:
            existing_invoice.status = InvoiceStatus.CANCELLED
            existing_invoice.updated_at = datetime.utcnow()
        log_payload = {"status": "in_progress", "previous_result": _value(inspection.result)}
    elif payload.status == InspectionStatus.COMPLETED:
        inspection.status = InspectionStatus.COMPLETED
        inspection.result = payload.result
        inspection.completed_at = datetime.utcnow()
        if inspection.equipment:
            inspection.equipment.last_pm_date = inspection.completed_at.date()
            inspection.equipment.next_generated_pm_date = next_inspection_date(
                inspection.equipment.last_pm_date,
                inspection.equipment.pm_scheduling,
            )
        log_payload = {"status": "completed", "result": payload.result.value}
    else:
        raise HTTPException(status_code=400, detail="Report can only be saved as completed or in progress")

    _sync_batch_status(inspection.batch)
    if payload.status == InspectionStatus.COMPLETED:
        _refresh_existing_batch_invoice_if_complete(db, inspection.batch, current_user)
    log_activity(db, "inspections", inspection.id, "SAVE_REPORT", current_user, log_payload)
    db.commit()
    db.refresh(inspection)
    return _inspection_response(inspection)


@router.post("/{inspection_id}/invoice")
def generate_inspection_invoice(
    inspection_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "edit")

    inspection = (
        db.query(Inspection)
        .options(
            joinedload(Inspection.facility).joinedload(Facility.tier),
            joinedload(Inspection.facility).joinedload(Facility.facility_tiers).joinedload(FacilityTier.tier),
            joinedload(Inspection.inventory_part).joinedload(InventoryPart.tier),
            joinedload(Inspection.equipment).joinedload(Equipment.tier),
            joinedload(Inspection.inspector),
            joinedload(Inspection.batch),
        )
        .filter(Inspection.id == inspection_id)
        .first()
    )
    if not inspection:
        raise HTTPException(status_code=404, detail="Inspection not found")
    require_facility_access(db, current_user, inspection.facility_id)

    if inspection.batch_id:
        batch_invoice = (
            db.query(Invoice.id)
            .filter(
                Invoice.invoice_type == InvoiceType.INSPECTION,
                Invoice.inspection_batch_id == inspection.batch_id,
                Invoice.status != InvoiceStatus.CANCELLED,
            )
            .first()
        )
        if batch_invoice:
            raise HTTPException(status_code=400, detail="A batch invoice already exists for this inspection's batch")

    payload = _invoice_payload_from_completed_inspection(inspection)
    invoice = _create_inspection_invoice(db, inspection, payload, current_user)
    log_activity(db, "inspections", inspection.id, "GENERATE_INVOICE", current_user, {"invoice_id": invoice.id})
    db.commit()
    db.refresh(invoice)
    invoice._batch_items = []
    return {
        **_invoice_response(invoice),
        "inspection_number": inspection.inspection_number,
        "inventory_part_name": _part_name(inspection.inventory_part) if inspection.inventory_part else _equipment_name(inspection.equipment),
        "inspector_name": inspection.inspector.full_name if inspection.inspector else None,
    }


def _load_batch_for_invoicing(db: Session, batch_id: int) -> Optional[InspectionBatch]:
    return (
        db.query(InspectionBatch)
        .options(
            joinedload(InspectionBatch.facility).joinedload(Facility.tier),
            joinedload(InspectionBatch.facility).joinedload(Facility.facility_tiers).joinedload(FacilityTier.tier),
            joinedload(InspectionBatch.inspections).joinedload(Inspection.facility).joinedload(Facility.tier),
            joinedload(InspectionBatch.inspections).joinedload(Inspection.facility).joinedload(Facility.facility_tiers).joinedload(FacilityTier.tier),
            joinedload(InspectionBatch.inspections).joinedload(Inspection.inventory_part).joinedload(InventoryPart.tier),
            joinedload(InspectionBatch.inspections).joinedload(Inspection.equipment).joinedload(Equipment.tier),
            joinedload(InspectionBatch.inspections).joinedload(Inspection.inspector),
        )
        .filter(InspectionBatch.id == batch_id)
        .first()
    )


@router.patch("/batches/{batch_id}/travel-cost")
def set_inspection_batch_travel_cost(
    batch_id: int,
    payload: BatchTravelCostUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """The trip's cost, billed once on the batch invoice. Changeable until the
    batch invoice is approved for billing or paid; an invoice already made is
    recalculated with it."""
    require_module_permission(current_user, "inspections", "edit")
    batch = _load_batch_for_invoicing(db, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="Inspection batch not found")
    require_facility_access(db, current_user, batch.facility_id)
    invoice = _lock_active_batch_invoice(db, batch.id)
    _require_batch_invoice_mutable(invoice, action="The travel cost cannot be changed")

    before = _batch_travel_cost(batch)
    amount = _money(payload.travel_cost).quantize(Decimal("0.01"))
    batch.travel_cost = amount if amount > 0 else None
    db.flush()
    refreshed = _refresh_existing_batch_invoice_if_complete(db, batch, current_user) if invoice else None
    log_activity(db, "inspections", batch.id, "SET_TRAVEL_COST", current_user, {"before": str(before), "after": str(amount)})
    db.commit()
    if refreshed:
        db.refresh(refreshed)
    return {
        "id": batch.id,
        "travel_cost": batch.travel_cost,
        "batch_invoice": _invoice_response(refreshed) if refreshed else None,
    }


@router.post("/batches/{batch_id}/invoice")
def generate_inspection_batch_invoice(
    batch_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    require_module_permission(current_user, "inspections", "edit")

    batch = _load_batch_for_invoicing(db, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="Inspection batch not found")
    require_facility_access(db, current_user, batch.facility_id)

    invoice = _create_inspection_batch_invoice(db, batch, current_user)
    invoice._batch_items = _batch_invoice_line_items(batch)
    log_activity(db, "inspections", batch.id, "GENERATE_BATCH_INVOICE", current_user, {"invoice_id": invoice.id})
    db.commit()
    db.refresh(invoice)
    invoice._batch_items = _batch_invoice_line_items(batch)
    return {
        **_invoice_response(invoice),
        "inspection_number": batch.batch_number,
        "inventory_part_name": f"{len(batch.inspections or [])} asset inspection batch",
        "inspector_name": batch.inspector.full_name if batch.inspector else None,
    }


def _inspection_invoice_load_options(include_details: bool) -> list[Any]:
    load_options = [
        joinedload(Invoice.facility),
        joinedload(Invoice.approved_for_billing_by),
        selectinload(Invoice.transactions).joinedload(InvoiceTransaction.created_by),
        joinedload(Invoice.inspection).joinedload(Inspection.inventory_part),
        joinedload(Invoice.inspection).joinedload(Inspection.equipment),
        joinedload(Invoice.inspection).joinedload(Inspection.inspector),
    ]
    if include_details:
        load_options.extend([
            selectinload(Invoice.inspection_batch)
            .selectinload(InspectionBatch.inspections)
            .joinedload(Inspection.inventory_part)
            .joinedload(InventoryPart.tier),
            selectinload(Invoice.inspection_batch)
            .selectinload(InspectionBatch.inspections)
            .joinedload(Inspection.equipment)
            .joinedload(Equipment.tier),
            selectinload(Invoice.inspection_batch)
            .selectinload(InspectionBatch.inspections)
            .joinedload(Inspection.facility)
            .joinedload(Facility.tier),
        ])
    else:
        load_options.append(joinedload(Invoice.inspection_batch))
    return load_options


def _prepare_inspection_invoices(db: Session, invoices: list[Invoice], include_details: bool) -> None:
    batch_counts = _batch_counts(
        db,
        [invoice.inspection_batch_id for invoice in invoices if invoice.inspection_batch_id],
    )
    for invoice in invoices:
        if invoice.inspection_batch_id:
            invoice._batch_asset_count = batch_counts.get(
                invoice.inspection_batch_id, {}
            ).get("total", 0)
            invoice._batch_items = (
                _batch_invoice_items_for_listing(invoice)
                if include_details
                else _stored_batch_invoice_items(invoice.notes)
            )


def _inspection_invoice_listing_item(invoice: Invoice) -> dict[str, Any]:
    """One inspection invoice as Billing lists and prints it."""
    return {
        **_invoice_response(invoice),
        "inspection_number": invoice.inspection.inspection_number if invoice.inspection else None,
        "inspection_batch_number": invoice.inspection_batch.batch_number if invoice.inspection_batch else None,
        "batch_asset_count": getattr(invoice, "_batch_asset_count", None),
        "batch_items": getattr(invoice, "_batch_items", []),
        "inventory_part_name": (
            _part_name(invoice.inspection.inventory_part)
            if invoice.inspection and invoice.inspection.inventory_part
            else _equipment_name(invoice.inspection.equipment)
            if invoice.inspection and invoice.inspection.equipment
            else f"{getattr(invoice, '_batch_asset_count', 0)} asset inspection batch"
            if invoice.inspection_batch
            else None
        ),
        "inspector_name": invoice.inspection.inspector.full_name if invoice.inspection and invoice.inspection.inspector else None,
    }


def inspection_invoice_detail(db: Session, invoice_id: int) -> Optional[dict[str, Any]]:
    """One inspection invoice in full, as Billing shows it when opened."""
    invoice = (
        db.query(Invoice)
        .options(*_inspection_invoice_load_options(True))
        .filter(Invoice.id == invoice_id, Invoice.invoice_type == InvoiceType.INSPECTION)
        .first()
    )
    if invoice is None:
        return None
    _prepare_inspection_invoices(db, [invoice], True)
    return _inspection_invoice_listing_item(invoice)


@router.get("/quotations")
def list_inspection_quotations(
    db: Session = Depends(get_db),
    invoice_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None),
    search_field: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None),
    balance_filter: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    current_user: User = Depends(get_current_user),
) -> Any:
    query = (
        scope_query_to_user_facilities(db.query(Invoice), Invoice.facility_id, db, current_user)
        .filter(Invoice.invoice_type == InvoiceType.INSPECTION)
    )
    query = scope_invoice_approval_visibility(query, current_user)
    if invoice_id is not None:
        query = query.filter(Invoice.id == invoice_id)
    search_term = normalize_list_search(search)
    if search_term:
        normalized_value = search_term.lower().replace("-", "_").replace(" ", "_")
        searched_date = parsed_date_value(search_term)
        search_by_field = {
            "billing_number": [contains_ci(Invoice.invoice_number, search_term)],
            "related_number": [
                contains_ci(Inspection.inspection_number, search_term),
                contains_ci(InspectionBatch.batch_number, search_term),
            ],
            "facility_customer": [
                contains_ci(Facility.name, search_term),
                contains_ci(Invoice.customer_name, search_term),
                contains_ci(Invoice.customer_email, search_term),
            ],
            "total": [value_contains_ci(Invoice.total_amount, search_term)],
            "paid": [value_contains_ci(Invoice.amount_paid, search_term)],
            "balance": [value_contains_ci(Invoice.balance_due, search_term)],
            "status": [value_contains_ci(Invoice.status, normalized_value)],
            "due": [
                value_contains_ci(Invoice.issue_date, search_term),
                value_contains_ci(Invoice.due_date, search_term),
            ],
            "description": [
                contains_ci(Invoice.notes, search_term),
                contains_ci(Invoice.payment_method, normalized_value),
            ],
        }
        if searched_date:
            search_by_field["due"].extend(
                [Invoice.issue_date == searched_date, Invoice.due_date == searched_date]
            )
        query = (
            query
            .outerjoin(Facility, Invoice.facility_id == Facility.id)
            .outerjoin(Inspection, Invoice.inspection_id == Inspection.id)
            .outerjoin(InspectionBatch, Invoice.inspection_batch_id == InspectionBatch.id)
            .filter(or_(*predicates_for_field(search_field, search_by_field)))
        )

    # Keep the KPI summary consistent with the existing UI: it reflects the
    # selected source/search, while status and balance controls only narrow the
    # table below it.
    summary_row = (
        query.with_entities(
            func.coalesce(func.sum(Invoice.balance_due), 0),
            func.coalesce(func.sum(Invoice.amount_paid), 0),
            func.coalesce(func.sum(Invoice.total_amount), 0),
            func.count(Invoice.id),
        )
        .order_by(None)
        .one()
    )

    normalized_status = (status_filter or "").strip().lower()
    if normalized_status == "billing_pending":
        query = query.filter(Invoice.billing_approval_status == "pending")
    elif normalized_status == "approved":
        query = query.filter(Invoice.billing_approval_status == BILLING_APPROVAL_APPROVED)
    elif normalized_status:
        try:
            query = query.filter(Invoice.status == InvoiceStatus(normalized_status))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Unsupported invoice status filter") from exc

    normalized_balance = (balance_filter or "").strip().lower()
    if normalized_balance == "outstanding":
        query = query.filter(
            Invoice.balance_due > 0,
            Invoice.status != InvoiceStatus.CANCELLED,
        )
    elif normalized_balance == "paid":
        query = query.filter(
            or_(
                Invoice.status == InvoiceStatus.PAID,
                Invoice.balance_due <= 0,
            )
        )
    elif normalized_balance:
        raise HTTPException(status_code=422, detail="Unsupported invoice balance filter")

    total = query.count()
    include_details = invoice_id is not None
    invoices = (
        query.options(*_inspection_invoice_load_options(include_details))
        .order_by(Invoice.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    _prepare_inspection_invoices(db, invoices, include_details)
    return {
        "items": [_inspection_invoice_listing_item(invoice) for invoice in invoices],
        "total": total,
        "skip": skip,
        "limit": limit,
        "summary": {
            "outstanding": float(summary_row[0] or 0),
            "paid": float(summary_row[1] or 0),
            "total": float(summary_row[2] or 0),
            "count": int(summary_row[3] or 0),
        },
    }


@router.put("/invoices/{invoice_id}")
def update_inspection_invoice(
    invoice_id: int,
    payload: InspectionInvoiceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    can_edit_inspection_invoice = has_module_permission(current_user, "inspections", "edit")
    can_update_billing_payment = has_module_permission(current_user, "billing", "edit")
    if not (can_edit_inspection_invoice or can_update_billing_payment):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permission: inspections.edit or billing.edit",
        )

    invoice = (
        db.query(Invoice)
        .options(
            joinedload(Invoice.facility),
            joinedload(Invoice.inspection),
            joinedload(Invoice.approved_for_billing_by),
            joinedload(Invoice.transactions),
        )
        .filter(Invoice.id == invoice_id, Invoice.invoice_type == InvoiceType.INSPECTION)
        .with_for_update(of=Invoice)
        .first()
    )
    if not invoice:
        raise HTTPException(status_code=404, detail="Inspection invoice not found")
    require_facility_access(db, current_user, invoice.facility_id)

    before = {c.name: getattr(invoice, c.name) for c in invoice.__table__.columns}
    before_line_items = editable_line_items(invoice.notes)
    before_summary_rows = editable_summary_rows(invoice.notes)
    previous_paid = invoice.amount_paid
    previous_status = invoice.status
    update_data = payload.model_dump(exclude_unset=True)
    internal_editor = is_invoice_approver(current_user)
    facility_payer = is_facility_billing_user(current_user)
    if not (internal_editor or facility_payer):
        raise HTTPException(status_code=403, detail="Not authorized to update this invoice")

    ensure_financial_edit_allowed(invoice, update_data, current_user)
    paid_edit = start_paid_edit(db, invoice, update_data, current_user, lambda: _invoice_response(invoice))
    financial_edit = has_financial_edits(invoice, update_data)
    requested_paid = _money(update_data.get("amount_paid", invoice.amount_paid))
    validate_requested_payment_status(invoice, update_data, requested_paid)
    if requested_paid != _money(invoice.amount_paid):
        require_invoice_approved(invoice)
        require_invoice_payer(current_user)
    if facility_payer:
        require_invoice_approved(invoice)
        customer_fields = {"amount_paid", "status", "payment_method", "notes"}
        if set(update_data) - customer_fields:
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
        update_data.pop("status", None)
    if not can_edit_inspection_invoice:
        billing_only_fields = {
            "customer_name", "customer_email", "customer_phone", "customer_address",
            "subtotal", "tax_amount", "discount_amount", "total_amount",
            "amount_paid", "issue_date", "due_date", "payment_terms", "payment_method",
            "status", "notes", "line_items", "labels", "summary_rows", "document_notes", "edit_reason",
        }
        disallowed_fields = set(update_data) - billing_only_fields
        if disallowed_fields:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Billing permission can only update invoice billing fields",
            )

    # Extract fee fields before standard field assignment, preserving current fees unless explicitly changed.
    existing_travel_charges, existing_service_charges = _parse_inspection_fees(invoice.notes)
    travel_charges_raw = update_data.pop("travel_charges", None)
    service_charges_raw = update_data.pop("service_charges", None)
    travel_charges = _money(travel_charges_raw) if travel_charges_raw is not None else _money(existing_travel_charges)
    service_charges = _money(service_charges_raw) if service_charges_raw is not None else _money(existing_service_charges)
    existing_metadata = parse_invoice_edit_metadata(invoice.notes)
    if "line_items" in update_data:
        existing_metadata["line_items"] = update_data.pop("line_items") or []
        if invoice.inspection_batch_id:
            # The Travel Cost row is the batch's travel cost: editing it here
            # changes the batch, so the batch window and the invoice agree.
            edited_travel = _travel_cost_from_rows(existing_metadata["line_items"])
            batch = db.get(InspectionBatch, invoice.inspection_batch_id)
            if batch is not None:
                batch.travel_cost = edited_travel if edited_travel > 0 else None
            if edited_travel > 0:
                existing_metadata["travel_cost"] = float(edited_travel)
            else:
                existing_metadata.pop("travel_cost", None)
    if "labels" in update_data:
        existing_metadata["labels"] = update_data.pop("labels") or {}
    if "summary_rows" in update_data:
        existing_metadata["summary_rows"] = update_data.pop("summary_rows") or []

    for field in [
        "customer_name", "customer_email", "customer_phone", "customer_address",
        "subtotal", "tax_amount", "discount_amount", "amount_paid",
        "issue_date", "due_date", "payment_terms", "payment_method", "status", "document_notes",
    ]:
        if field in update_data:
            setattr(invoice, field, update_data[field])

    # Rebuild notes with fee prefix if any fee is set
    user_notes = update_data.get("notes", _strip_inspection_fee_prefix(invoice.notes)) or ""
    if travel_charges > Decimal("0") or service_charges > Decimal("0"):
        invoice.notes = compose_invoice_edit_notes(
            f"__FEES__:travel={travel_charges},service={service_charges}::{_strip_inspection_fee_prefix(invoice.notes) or ''}",
            user_notes,
            existing_metadata,
        )
    else:
        invoice.notes = compose_invoice_edit_notes(invoice.notes, user_notes, existing_metadata)

    if "total_amount" in update_data and update_data["total_amount"] is not None:
        invoice.total_amount = update_data["total_amount"]
    else:
        invoice.total_amount = (
            _money(invoice.subtotal) + travel_charges + service_charges
            + _money(invoice.tax_amount) - _money(invoice.discount_amount)
        )
    if financial_edit:
        invalidate_invoice_approval(db, invoice, current_user)

    invoice.balance_due = _money(invoice.total_amount) - _money(invoice.amount_paid)
    if invoice.balance_due <= 0:
        invoice.status = InvoiceStatus.PAID
    elif _money(invoice.amount_paid) > 0 and invoice.status != InvoiceStatus.CANCELLED:
        invoice.status = InvoiceStatus.PARTIALLY_PAID
    elif facility_payer:
        invoice.status = InvoiceStatus.PENDING
    finish_paid_edit(db, invoice, paid_edit, current_user)
    invoice.updated_at = datetime.utcnow()
    record_payment_delta(db, invoice, previous_paid, invoice.amount_paid, current_user, invoice.payment_method, update_data.get("notes"))
    record_status_change(db, invoice, previous_status, current_user)
    record_invoice_edit(db, invoice, before_values=before, before_line_items=before_line_items, before_summary_rows=before_summary_rows, user=current_user)
    db.flush()
    log_activity(db, "invoices", invoice.id, "UPDATE", current_user, {"before": before, "after": update_data})
    db.commit()
    db.refresh(invoice)
    return _invoice_response(invoice)
