"""Other charges: named, optional charges on a Sales quotation line or a rental item.

A charge sits beside Shipping & Packing, Delivery & Setup and Labor. It has a
name ("Others" unless renamed), an amount, and whether it is taxed. A rental
charge also says which invoice bills it:

    first   the first invoice, as Delivery & Setup is billed (the default)
    period  the invoice of one billing period, ``period`` (2 or later)
    every   every period's invoice, beside the rent
    last    the final invoice, made when the agreement is converted

A charge is printed only when its amount is more than $0. On a rental invoice
each billed charge is a line coded ``OTHER-<id>`` (taxed) or ``OTHER-NT-<id>``
(not taxed): the code carries the tax rule, as the other rental codes do, and
the id says which charge an invoice has already billed, so a one-time charge
is never billed twice.
"""

from __future__ import annotations

import re
import secrets
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable, Optional

from pydantic import BaseModel, field_validator, model_validator

MAX_OTHER_CHARGES = 10
LABEL_MAX = 60
DEFAULT_LABEL = "Others"
# The money columns are Numeric(10, 2).
MAX_CHARGE_AMOUNT = Decimal("99999999.99")
BILL_ON = ("first", "period", "every", "last")
MAX_BILLING_PERIOD = 1200
CODE_TAXED = "OTHER-"
CODE_NOT_TAXED = "OTHER-NT-"
_ID = re.compile(r"^[0-9A-F]{6}$")


def new_charge_id() -> str:
    return secrets.token_hex(3).upper()


def _money(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return Decimal("0")


class OtherChargeIn(BaseModel):
    id: Optional[str] = None
    label: str = DEFAULT_LABEL
    amount: Decimal = Decimal("0")
    taxable: bool = False

    @field_validator("id", mode="before")
    @classmethod
    def _id(cls, value: Any) -> Optional[str]:
        text = str(value or "").strip().upper()
        return text if _ID.match(text) else None

    @field_validator("label", mode="before")
    @classmethod
    def _label(cls, value: Any) -> str:
        text = " ".join(str(value or "").split())
        if len(text) > LABEL_MAX:
            raise ValueError(f"An other charge's name must be {LABEL_MAX} characters or fewer")
        return text or DEFAULT_LABEL

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, value: Any) -> Decimal:
        if value in (None, ""):
            return Decimal("0")
        try:
            amount = Decimal(str(value))
        except (InvalidOperation, ValueError):
            raise ValueError("An other charge's amount must be a number, such as 25.00")
        if not amount.is_finite():
            raise ValueError("An other charge's amount must be a number, such as 25.00")
        if amount < 0:
            raise ValueError("An other charge's amount cannot be negative")
        amount = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if amount > MAX_CHARGE_AMOUNT:
            raise ValueError("An other charge's amount is too large")
        return amount


class RentalOtherChargeIn(OtherChargeIn):
    bill_on: str = "first"
    period: Optional[int] = None

    @field_validator("bill_on", mode="before")
    @classmethod
    def _bill_on(cls, value: Any) -> str:
        text = str(value or "first").strip().lower()
        if text not in BILL_ON:
            raise ValueError("Choose when the other charge is billed: first, a numbered, every, or the last invoice")
        return text

    @model_validator(mode="after")
    def _period(self) -> "RentalOtherChargeIn":
        if self.bill_on == "period":
            if self.period is None or not 2 <= int(self.period) <= MAX_BILLING_PERIOD:
                raise ValueError("Enter the invoice number that bills the other charge: 2 or later")
            self.period = int(self.period)
        else:
            self.period = None
        return self


def _stored(charge: OtherChargeIn, charge_id: str) -> dict[str, Any]:
    stored: dict[str, Any] = {
        "id": charge_id,
        "label": charge.label,
        "amount": f"{charge.amount:.2f}",
        "taxable": bool(charge.taxable),
    }
    if isinstance(charge, RentalOtherChargeIn):
        stored["bill_on"] = charge.bill_on
        stored["period"] = charge.period
    return stored


def store_other_charges(charges: Optional[Iterable[OtherChargeIn]], taken: Optional[set[str]] = None) -> list[dict[str, Any]]:
    """The charges as they are kept: validated, each with an id unique in ``taken``.

    ``taken`` is shared across the lines of one record, so two charges never
    share an id (the id is how a rental invoice says which charge it billed).
    A charge keeps the id it came with, so editing an agreement does not make
    an already billed charge look new.
    """
    charges = list(charges or [])
    if len(charges) > MAX_OTHER_CHARGES:
        raise ValueError(f"A line can have at most {MAX_OTHER_CHARGES} other charges")
    taken = taken if taken is not None else set()
    stored = []
    for charge in charges:
        charge_id = charge.id if charge.id and charge.id not in taken else None
        while charge_id is None or charge_id in taken:
            charge_id = new_charge_id()
        taken.add(charge_id)
        stored.append(_stored(charge, charge_id))
    return stored


def other_charges_of(line: Any) -> list[dict[str, Any]]:
    """The kept charges of a line, an item, or a dict of one, amounts as Decimal."""
    raw = line.get("other_charges") if isinstance(line, dict) else getattr(line, "other_charges", None)
    charges = []
    for charge in raw if isinstance(raw, list) else []:
        if isinstance(charge, BaseModel):
            charge = charge.model_dump()
        if not isinstance(charge, dict):
            continue
        bill_on = str(charge.get("bill_on") or "first").lower()
        period = charge.get("period")
        charges.append({
            "id": str(charge.get("id") or ""),
            "label": str(charge.get("label") or DEFAULT_LABEL),
            "amount": _money(charge.get("amount")),
            "taxable": bool(charge.get("taxable")),
            "bill_on": bill_on if bill_on in BILL_ON else "first",
            "period": int(period) if bill_on == "period" and period not in (None, "") else None,
        })
    return charges


def other_charges_response(line: Any, *, rental: bool = False) -> list[dict[str, Any]]:
    """The charges for a response: amounts as numbers."""
    response = []
    for charge in other_charges_of(line):
        row: dict[str, Any] = {
            "id": charge["id"],
            "label": charge["label"],
            "amount": float(charge["amount"]),
            "taxable": charge["taxable"],
        }
        if rental:
            row["bill_on"] = charge["bill_on"]
            row["period"] = charge["period"]
        response.append(row)
    return response


def other_charges_total(line: Any) -> tuple[Decimal, Decimal]:
    """All of a line's other charges, and the taxed part of them."""
    total = Decimal("0")
    taxable = Decimal("0")
    for charge in other_charges_of(line):
        total += charge["amount"]
        if charge["taxable"]:
            taxable += charge["amount"]
    return total, taxable


def other_charge_cells(line: Any, prefix: str) -> list[dict[str, str]]:
    """The printed cells of a Sales line's charges: only those with a value."""
    return [
        {
            "id": f"other-{prefix}-{charge['id'] or index}",
            "label": charge["label"],
            "value": f"${charge['amount']:,.2f}",
        }
        for index, charge in enumerate(other_charges_of(line))
        if charge["amount"] > 0
    ]


def charge_code(charge: dict[str, Any]) -> str:
    return f"{CODE_TAXED if charge['taxable'] else CODE_NOT_TAXED}{charge['id']}"


def charge_id_from_code(code: Any) -> Optional[str]:
    text = str(code or "").strip().upper()
    for prefix in (CODE_NOT_TAXED, CODE_TAXED):
        if text.startswith(prefix):
            charge_id = text[len(prefix):]
            return charge_id if _ID.match(charge_id) else None
    return None


def is_untaxed_charge_code(code: Any) -> bool:
    return str(code or "").strip().upper().startswith(CODE_NOT_TAXED)


def rental_item_label(item: Any) -> str:
    getter = item.get if isinstance(item, dict) else (lambda key, default=None: getattr(item, key, default))
    return str(getter("part_description") or getter("part_number") or "Rental product")


def rental_charges_for_period(rental: Any, period_index: int) -> list[tuple[Any, dict[str, Any]]]:
    """The (item, charge) pairs a scheduled period's invoice bills.

    Period one bills "first" and "every" charges; a later period bills "every"
    charges and the charges numbered for it. "last" charges wait for the final
    invoice.
    """
    pairs = []
    for item in getattr(rental, "items", None) or []:
        for charge in other_charges_of(item):
            if charge["amount"] <= 0:
                continue
            if (
                charge["bill_on"] == "every"
                or (charge["bill_on"] == "first" and period_index == 1)
                or (charge["bill_on"] == "period" and charge["period"] == period_index)
            ):
                pairs.append((item, charge))
    return pairs


def charge_totals(pairs: Iterable[tuple[Any, dict[str, Any]]]) -> tuple[Decimal, Decimal]:
    total = Decimal("0")
    taxable = Decimal("0")
    for _, charge in pairs:
        total += charge["amount"]
        if charge["taxable"]:
            taxable += charge["amount"]
    return total, taxable
