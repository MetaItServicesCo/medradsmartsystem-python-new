"""What a service invoice shows: the service report and the charges on one page.

Built from the service request's work order. The diagnosis and work done are
copied onto the invoice when it is generated, as the administrator left them;
an invoice from before that has no copy and reads the work order instead. A
work order is closed to changes once invoiced, so the two cannot drift apart.

Technician notes are internal and never appear here. Parts are listed for the
record and carry no amounts: they are billed only through a quotation.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from types import SimpleNamespace
from typing import Any, Optional

from app.utils.card_fee import card_fee_label
from app.api.v1.endpoints.reports import _service_session_entries
from app.models.invoice import Invoice
from app.models.service_request import ServiceRequest
from app.utils.invoice_ledger import refund_response
from app.utils.service_charges import invoice_charges

MAX_WORK_TEXT = 5000


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _history(sr: ServiceRequest) -> list[dict[str, Any]]:
    """The request's history with anything malformed set aside. Old
    records came across from the previous system; one bad entry must not stop an
    invoice from being generated or opened."""
    entries = sr.history if isinstance(sr.history, list) else []
    clean = []
    for entry in entries:
        if isinstance(entry, dict):
            changes = entry.get("changes")
            clean.append({**entry, "changes": changes if isinstance(changes, dict) else {}})
    return clean


def _sessions(sr: ServiceRequest) -> list[dict[str, Any]]:
    return _service_session_entries(SimpleNamespace(history=_history(sr), assigned_technician=sr.assigned_technician))


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _number(value: Any) -> Optional[float]:
    try:
        return float(value) if value is not None and not isinstance(value, bool) else None
    except (TypeError, ValueError):
        return None


def _day(*values: Any) -> Optional[str]:
    for value in values:
        if value:
            return str(value)[:10]
    return None


def service_work_entries(sr: ServiceRequest, edits: Optional[dict[str, dict[str, Any]]] = None) -> list[dict[str, Any]]:
    """One row per visit or addition, in the order they happened. `edits` holds
    the administrator's wording by row key, and the rows left off the invoice
    ("hidden"); hours and times are never edited. The work order keeps every row."""
    rows: list[dict[str, Any]] = []
    for index, session in enumerate(_sessions(sr)):
        rows.append({
            "key": session.get("session_id") or f"session-{index}",
            "date": _day(session.get("work_date"), session.get("start_time"), session.get("timestamp")),
            "diagnosis": _text(session.get("diagnosis")),
            "work_done": _text(session.get("work_done")),
            "technician": _text(session.get("user")),
            "check_in": session.get("start_time"),
            "check_out": session.get("end_time"),
            "hours": _number(session.get("duration_hours")),
        })
    for index, entry in enumerate(_history(sr)):
        if entry.get("action") != "work_order_addition":
            continue
        changes = entry["changes"]
        # An addition with only a part or a note has nothing to say here.
        if not _text(changes.get("diagnosis")) and not _text(changes.get("work_done")):
            continue
        rows.append({
            "key": changes.get("addition_id") or f"addition-{index}",
            "date": _day(entry.get("timestamp")),
            "diagnosis": _text(changes.get("diagnosis")),
            "work_done": _text(changes.get("work_done")),
            "technician": _text(entry.get("user")),
            "check_in": None,
            "check_out": None,
            "hours": None,
        })
    rows.sort(key=lambda row: row["date"] or "")
    # Requests carried over from the previous system kept one resolution text.
    if not rows and _text(sr.resolution_description):
        technician = sr.assigned_technician.full_name if sr.assigned_technician else ""
        rows.append({
            "key": "resolution",
            "date": _day(sr.completed_at, sr.updated_at),
            "diagnosis": "",
            "work_done": _text(sr.resolution_description),
            "technician": technician,
            "check_in": None,
            "check_out": None,
            "hours": None,
        })
    for row in rows:
        edit = (edits or {}).get(str(row["key"]))
        if edit:
            for field in ("diagnosis", "work_done"):
                if edit.get(field) is not None:
                    row[field] = _text(edit[field])[:MAX_WORK_TEXT]
    return [row for row in rows if not ((edits or {}).get(str(row["key"])) or {}).get("hidden")]


def _latest_correction_at(history: list[dict[str, Any]]) -> Optional[int]:
    for index in range(len(history) - 1, -1, -1):
        if history[index].get("action") == "hours_correction":
            return index
    return None


def latest_hours_correction(sr: Optional[ServiceRequest]) -> Optional[dict[str, Any]]:
    """The administrator's last hours correction on the request, or None."""
    if not sr:
        return None
    history = _history(sr)
    index = _latest_correction_at(history)
    if index is None:
        return None
    entry = history[index]
    changes = entry["changes"]
    return {
        "from_hours": _number(changes.get("from_hours")),
        "to_hours": _number(changes.get("to_hours")),
        "reason": _text(changes.get("reason")),
        "user": _text(entry.get("user")),
        "timestamp": entry.get("timestamp"),
    }


def _hours(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _moved_clock(value: Any, delta: Decimal) -> Any:
    """A clock time moved by `delta` hours, written the way it was given."""
    if not isinstance(value, str) or not value.strip():
        return value
    raw = value.strip()
    try:
        moment = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
    except ValueError:
        return value
    moved = (moment + timedelta(hours=float(delta))).isoformat()
    return moved[:-6] + "Z" if raw.endswith("Z") and moved.endswith("+00:00") else moved


def billed_work_entries(sr: Optional[ServiceRequest], entries: list[Any]) -> list[Any]:
    """The invoice's visit rows with their hours as billed.

    An administrator's hours correction changes what the request bills, not the
    technicians' logged visits. On the invoice the visits must add up to the
    hours billed, so the difference is shown on the last visit logged before
    the correction (a reduction larger than that visit carries on to the one
    before; visits logged after it are shown as logged), and its check-out
    moves by the same amount, a break inside the visit kept. The work order
    itself is untouched. Each changed row keeps its logged hours under
    "logged_hours" for Billing; the customer's copy leaves that out.
    """
    history = _history(sr) if sr else []
    corrected_at = _latest_correction_at(history)
    if corrected_at is None:
        return entries
    rows = [dict(row) if isinstance(row, dict) else row for row in entries]
    timed = [row for row in rows if isinstance(row, dict) and _number(row.get("hours")) is not None]
    # The correction set the total for the visits logged before it; a visit
    # logged afterwards added its own hours and is shown as logged.
    before = {
        str(session.get("session_id") or f"session-{index}")
        for index, session in enumerate(_service_session_entries(
            SimpleNamespace(history=history[:corrected_at], assigned_technician=sr.assigned_technician)))
    }
    if not timed:
        return rows
    adjustable = [row for row in timed if str(row.get("key")) in before] or timed
    remaining = _hours(sr.time_spent_hours or 0) - sum((_hours(row["hours"]) for row in timed), Decimal("0"))
    for row in reversed(adjustable):
        if remaining == 0:
            break
        logged = _hours(row["hours"])
        billed = max(logged + remaining, Decimal("0"))
        delta = billed - logged
        if delta == 0:
            continue
        remaining -= delta
        row["logged_hours"] = float(logged)
        row["hours"] = float(billed)
        row["check_out"] = _moved_clock(row.get("check_out"), delta)
    return rows


def customer_work_entries(entries: list[Any]) -> list[Any]:
    """Rows as the customer sees them: the hours billed, nothing internal."""
    return [
        {key: value for key, value in row.items() if key != "logged_hours"} if isinstance(row, dict) else row
        for row in entries
    ]


def _work_order_items(sr: ServiceRequest) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parts and test equipment recorded across the sessions and additions."""
    sources = [*_sessions(sr)]
    sources += [entry["changes"] for entry in _history(sr) if entry.get("action") == "work_order_addition"]
    parts: list[dict[str, Any]] = []
    equipment: dict[str, dict[str, Any]] = {}
    for source in sources:
        for part in _dicts(source.get("parts")):
            parts.append({
                "part_number": part.get("part_number"),
                "description": part.get("description"),
                "quantity": part.get("quantity_used") or part.get("quantity"),
                "condition": part.get("condition"),
            })
        for item in _dicts(source.get("test_equipment")):
            key = str(item.get("id") or item.get("serial_number") or item.get("description"))
            equipment[key] = {
                "description": item.get("description"),
                "make": item.get("mrf") or item.get("make"),
                "model": item.get("model"),
                "serial_number": item.get("serial_number"),
            }
    return parts, list(equipment.values())


def _facility_address(facility: Any) -> Optional[str]:
    if not facility:
        return None
    parts = [facility.address, facility.suite, facility.city, facility.state, facility.zip_code]
    return ", ".join(str(part) for part in parts if part) or None


def _money_text(value: Any) -> str:
    return f"{float(value or 0):.2f}"


def build_service_invoice_document(
    invoice: Invoice,
    line_items: list[dict[str, Any]],
) -> dict[str, Any]:
    sr: Optional[ServiceRequest] = invoice.service_request
    facility = invoice.facility
    equipment = sr.equipment if sr else None
    entries = invoice.service_work_entries if isinstance(invoice.service_work_entries, list) else (
        service_work_entries(sr) if sr else []
    )
    # The visits add up to the hours billed, after any hours correction.
    entries = customer_work_entries(billed_work_entries(sr, entries))
    parts, test_equipment = _work_order_items(sr) if sr else ([], [])
    status = invoice.status.value if hasattr(invoice.status, "value") else invoice.status
    technician = sr.assigned_technician.full_name if sr and sr.assigned_technician else None
    # Work added after the invoice was paid, when its request was reopened: shown
    # so the customer sees what was paid before and what is new.
    additions = [row for row in getattr(invoice, "transactions", None) or [] if row.transaction_type == "reopen_addition"]
    return {
        "invoice_number": invoice.invoice_number,
        "request_number": sr.request_number if sr else None,
        "status": status,
        "issue_date": invoice.issue_date,
        "due_date": invoice.due_date,
        "installment_plan": (facility.installment_type if facility else None) or "No",
        "po": sr.reference_number if sr else None,
        "facility": {
            "name": facility.name if facility else invoice.customer_name,
            "address": _facility_address(facility) or invoice.customer_address,
            # The same address in its parts, so it prints as two lines (street;
            # city, state zip, country) by the rule the reports use.
            "address_fields": {
                "address": facility.address,
                "suite": getattr(facility, "suite", None),
                "city": facility.city,
                "state": facility.state,
                "zip_code": facility.zip_code,
                "country": getattr(facility, "country", None),
            } if facility else None,
            "contact_name": (facility.contact_person if facility else None) or invoice.customer_name,
            "phone": (facility.phone if facility else None) or invoice.customer_phone,
            "email": (facility.email if facility else None) or invoice.customer_email,
        },
        "equipment": {
            "service_required": (sr.service_required or sr.problem_description) if sr else None,
            # The asset's own Description ("C ARM"), as on the service and inspection reports.
            "description": (getattr(equipment, "description", None) or None) if equipment else None,
            "serial_number": equipment.serial_number if equipment else None,
            "asset_tag": equipment.asset_tag if equipment else None,
            "make": equipment.make if equipment else None,
            "model": equipment.model if equipment else None,
        },
        # The customer sees one technician: the one assigned to the request. Who
        # logged each visit stays on the work order and in the invoice's saved rows.
        "work_entries": [
            {**row, "technician": technician or ""} if isinstance(row, dict) else row for row in entries
        ],
        "total_hours": float(sr.time_spent_hours or 0) if sr else 0,
        "parts": parts,
        "test_equipment": test_equipment,
        "technician": technician,
        "client": facility.name if facility else invoice.customer_name,
        "preferred_date": sr.preferred_datetime if sr else None,
        "actual_date": (sr.completed_at or sr.started_at) if sr else None,
        # Each line with how it was worked out: Labor (4.00 hrs × $175.00/hr).
        "charges": invoice_charges(line_items),
        "subtotal": _money_text(invoice.subtotal),
        "tax_amount": _money_text(invoice.tax_amount),
        "discount_amount": _money_text(invoice.discount_amount),
        # Added when the invoice was paid by card; part of the total.
        "card_fee_amount": _money_text(getattr(invoice, "card_fee_amount", 0)),
        "card_fee_label": card_fee_label(),
        "total_amount": _money_text(invoice.total_amount),
        "amount_paid": _money_text(invoice.amount_paid),
        **refund_response(invoice),
        "balance_due": _money_text(invoice.balance_due),
        "added_after_payment": _money_text(sum((row.amount or 0 for row in additions), Decimal("0"))) if additions else None,
        "added_after_payment_on": max(row.created_at for row in additions) if additions else None,
    }
