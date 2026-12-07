"""Tax Exempt Facility: a facility with the box ticked is charged no tax of any kind.

The facility's setting is read when something is priced: a quotation saved,
sent or accepted, an invoice made, a rental period billed. An invoice already
issued keeps the tax it was issued with until staff edit it.

It is always the customer's facility that counts, read by ``facility_id``. An
agreement with no facility (an outside customer) is never exempt; in
particular a rental is not made exempt by the facility its equipment is
stored at.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import object_session

from app.models.facility import Facility

EXEMPT = "Exempt"


def is_tax_exempt(owner: Any) -> bool:
    """Whether the facility a quotation, agreement, request or invoice is for is tax exempt."""
    if owner is None or getattr(owner, "facility_id", None) is None:
        return False
    session = object_session(owner) if hasattr(owner, "_sa_instance_state") else None
    if session is not None:
        # By id, not owner.facility: that still holds the old facility right after facility_id is changed.
        with session.no_autoflush:
            facility = session.get(Facility, owner.facility_id)
    else:
        facility = getattr(owner, "facility", None)
    return bool(getattr(facility, "tax_exemption", False))


def invoice_is_tax_exempt(invoice: Any) -> bool:
    """An invoice's customer. A rental invoice can carry the facility the equipment
    is stored at, so its agreement decides."""
    if getattr(invoice, "rental_id", None) is not None:
        return is_tax_exempt(getattr(invoice, "rental", None))
    return is_tax_exempt(invoice)


def tax_label(name: str, rate: Any, exempt: bool) -> str:
    """"Tax (8.25%)", or "Tax (Exempt)"."""
    return f"{name} ({EXEMPT})" if exempt else f"{name} ({rate}%)"
