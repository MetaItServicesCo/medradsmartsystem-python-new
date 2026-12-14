import json
from decimal import Decimal
from typing import Any, Optional


INVOICE_EDIT_MARKER = "__INVOICE_EDIT__:"


def strip_invoice_edit_metadata(notes: Optional[str]) -> Optional[str]:
    """Remove invoice-edit metadata from notes while preserving user-visible text."""
    if not notes or INVOICE_EDIT_MARKER not in notes:
        return notes
    visible, _, _ = notes.rpartition(INVOICE_EDIT_MARKER)
    return visible.rstrip() or None


def parse_invoice_edit_metadata(notes: Optional[str]) -> dict[str, Any]:
    """Read invoice-specific edit metadata stored at the end of notes."""
    if not notes or INVOICE_EDIT_MARKER not in notes:
        return {}
    _, _, raw = notes.rpartition(INVOICE_EDIT_MARKER)
    try:
        parsed = json.loads(raw.strip())
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}


def compose_invoice_edit_notes(
    current_notes: Optional[str],
    user_notes: Optional[str],
    metadata: Optional[dict[str, Any]],
) -> Optional[str]:
    """Preserve internal fee prefixes, replace visible notes, and append metadata."""
    fee_prefix = ""
    existing_visible = strip_invoice_edit_metadata(current_notes) or ""

    if existing_visible.startswith("__FEES__:"):
        prefix, sep, rest = existing_visible.partition("::")
        if sep:
            fee_prefix = f"{prefix}{sep}"
            existing_visible = rest

    visible = existing_visible if user_notes is None else user_notes
    pieces = [f"{fee_prefix}{visible or ''}".rstrip()]
    if metadata:
        pieces.append(f"{INVOICE_EDIT_MARKER}{json.dumps(metadata, default=_json_default, separators=(',', ':'))}")
    return "\n".join(piece for piece in pieces if piece).strip() or None


def editable_line_items(notes: Optional[str]) -> list[dict[str, Any]]:
    metadata = parse_invoice_edit_metadata(notes)
    items = metadata.get("line_items")
    return items if isinstance(items, list) else []


def _with_sales_line_kinds(rows: list[dict[str, Any]], quotation: Any) -> list[dict[str, Any]]:
    """Give each sales line its kind (product, trade_in, refund) when it was saved
    without one: an invoice edited in Billing kept its lines but not their kinds.
    Matched by stored line id, else a credit (negative) line by its trade-in number."""
    kinds = {f"sales-line-{line.id}": line.item_kind for line in quotation.line_items or []}
    trade_in_numbers = {
        str(((line.item_metadata or {}).get("inventory_part") or {}).get("part_number") or "TRADE-IN")
        for line in quotation.line_items or []
        if line.item_kind == "trade_in"
    }

    def kind_of(row: dict[str, Any]) -> Optional[str]:
        if str(row.get("id")) in kinds:
            return kinds[str(row.get("id"))]
        try:
            credit = float(row.get("total_amount", row.get("total")) or 0) < 0
        except (TypeError, ValueError):
            credit = False
        return "trade_in" if credit and str(row.get("item_number")) in trade_in_numbers else None

    return [
        row if row.get("item_kind") or not kind_of(row) else {**row, "item_kind": kind_of(row)}
        for row in rows
    ]


def with_part_serials(rows: list[dict[str, Any]], invoice: Any) -> list[dict[str, Any]]:
    """Add each line's part serial, live from inventory: a sales line is matched by its
    stored line id, a rental rent line by its part number (one line per part). A sales
    line also gets back its kind if it lost it, so a trade-in always reads as one."""
    quotation = getattr(invoice, "sales_quotation", None)
    rental = getattr(invoice, "rental", None)
    if quotation is not None:
        rows = _with_sales_line_kinds(rows, quotation)
        key = "id"
        serials = {
            f"sales-line-{line.id}": line.part.serial_number
            for line in quotation.line_items or []
            if line.part is not None and line.part.serial_number
        }
    elif rental is not None:
        key = "item_number"
        serials = {
            item.part_number or item.part.part_number: item.part.serial_number
            for item in rental.items or []
            if item.part is not None and item.part.serial_number
        }
    else:
        return rows
    return [
        {**row, "serial_number": serials[str(row.get(key))]} if str(row.get(key)) in serials else row
        for row in rows
    ]


def invoice_document_notes(invoice: Any) -> Optional[str]:
    """What the Notes box on an invoice's customer copy and link says, or None to show none.

    Its own notes once written in Billing (empty: none). Until then a sales invoice
    shows its quotation's notes (terms, warranty), as it always has."""
    own = getattr(invoice, "document_notes", None)
    if own is not None:
        return own.strip() or None
    quotation = getattr(invoice, "sales_quotation", None)
    return ((quotation.notes or "").strip() or None) if quotation is not None else None


def editable_labels(notes: Optional[str]) -> dict[str, str]:
    metadata = parse_invoice_edit_metadata(notes)
    labels = metadata.get("labels")
    if not isinstance(labels, dict):
        return {}
    return {
        str(key): str(value)
        for key, value in labels.items()
        if value is not None and str(value).strip()
    }


def editable_summary_rows(notes: Optional[str]) -> list[dict[str, Any]]:
    """Return invoice-only custom total/summary rows stored in edit metadata."""
    metadata = parse_invoice_edit_metadata(notes)
    rows = metadata.get("summary_rows")
    return rows if isinstance(rows, list) else []


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    return str(value)
