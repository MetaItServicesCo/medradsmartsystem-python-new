import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.lead import LEAD_LOST_REASONS, LEAD_SOURCES, LEAD_STATUSES, LEAD_WON_MODULES

# Deliberately plain: an address a person typed is kept if it has the shape
# name@domain.tld. (EmailStr also refuses reserved domains such as .local,
# which a real company's internal address can use.)
_EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean(value: Optional[str]) -> Optional[str]:
    """A one-line field: spaces collapsed, blank read as empty."""
    if value is None:
        return None
    return " ".join(str(value).split()) or None


def _required_name(value: Optional[str]) -> str:
    cleaned = _clean(value)
    if not cleaned:
        raise ValueError("Lead name is required")
    if len(cleaned) > 200:
        raise ValueError("Lead name must be 200 characters or fewer")
    return cleaned


def _optional_text(limit: int, label: str):
    def check(value: Optional[str]) -> Optional[str]:
        cleaned = _clean(value)
        if cleaned and len(cleaned) > limit:
            raise ValueError(f"{label} must be {limit} characters or fewer")
        return cleaned
    return check


def _email(value: Optional[str]) -> Optional[str]:
    cleaned = _clean(value)
    if not cleaned:
        return None
    if len(cleaned) > 320 or not _EMAIL_SHAPE.match(cleaned):
        raise ValueError("Enter a valid email address")
    return cleaned


def _notes(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = str(value).strip()
    if len(cleaned) > 5000:
        raise ValueError("Notes must be 5,000 characters or fewer")
    return cleaned or None


_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
URL_REQUIRED = "Enter the website the lead came from"


def _url(value: Optional[str]) -> Optional[str]:
    """A web address as typed ("acme.com/contact" or "https://acme.com"), kept with its scheme.

    Only http and https are kept, so a stored link can never run a script.
    """
    cleaned = str(value or "").strip()
    if not cleaned:
        return None
    if not _SCHEME.match(cleaned):
        cleaned = f"https://{cleaned}"
    parsed = urlparse(cleaned)
    host = parsed.hostname or ""
    if (
        parsed.scheme.lower() not in ("http", "https")
        or not host
        or "." not in host.strip(".")
        or any(char.isspace() for char in cleaned)
        or len(cleaned) > 500
    ):
        raise ValueError("Enter a valid website address, such as https://example.com")
    return cleaned


WON_ITEM_REQUIRED = "Enter what was won"
WON_VALUE_REQUIRED = "Enter the value won"
WON_MODULES_REQUIRED = "Choose at least one module the lead was won for"
LOST_REASON_REQUIRED = "Choose why the lead was lost"
LOST_NOTE_REQUIRED = "Add a note when the reason is Other"
MAX_WON_VALUE = Decimal("99999999.99")


def _long_text(limit: int, label: str):
    def check(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = str(value).strip()
        if len(cleaned) > limit:
            raise ValueError(f"{label} must be {limit:,} characters or fewer")
        return cleaned or None
    return check


def _won_value(value) -> Optional[Decimal]:
    """Dollars and cents, more than nothing: "12,400" -> 12400.00."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        amount = Decimal(str(value).replace(",", "").replace("$", "").strip())
    except (InvalidOperation, ValueError):
        raise ValueError("Enter the value won as an amount, such as 12400.00")
    if not amount.is_finite() or amount <= 0:
        raise ValueError("The value won must be more than $0.00")
    if amount > MAX_WON_VALUE:
        raise ValueError("The value won is too large")
    return amount.quantize(Decimal("0.01"))


def _won_modules(value) -> Optional[list[str]]:
    """The modules a won lead goes to, each once, in a fixed order; none as empty."""
    if value is None:
        return None
    if not isinstance(value, (list, tuple)):
        raise ValueError("Choose the modules the lead was won for from the list")
    keys = {str(item).strip().lower() for item in value}
    if keys - set(LEAD_WON_MODULES):
        raise ValueError("Choose the modules the lead was won for from the list")
    return [key for key in LEAD_WON_MODULES if key in keys] or None


def _lost_reason(value: Optional[str]) -> Optional[str]:
    if value is None or not str(value).strip():
        return None
    key = str(value).strip().lower()
    if key not in LEAD_LOST_REASONS:
        raise ValueError("Choose a lost reason from the list")
    return key


def check_outcome(status: str, won_item, won_value, won_modules, lost_reason, lost_note) -> None:
    """A won lead says what was won, its value and the modules it goes to; a lost lead says why."""
    if status == "won":
        if not won_item:
            raise ValueError(WON_ITEM_REQUIRED)
        if won_value is None:
            raise ValueError(WON_VALUE_REQUIRED)
        if not won_modules:
            raise ValueError(WON_MODULES_REQUIRED)
    if status == "lost":
        if not lost_reason:
            raise ValueError(LOST_REASON_REQUIRED)
        if lost_reason == "other" and not lost_note:
            raise ValueError(LOST_NOTE_REQUIRED)


def _source(value: Optional[str]) -> str:
    key = (value or "").strip().lower()
    if key not in LEAD_SOURCES:
        raise ValueError("Choose a lead source from the list")
    return key


def _status(value: Optional[str]) -> str:
    key = (value or "").strip().lower()
    if key not in LEAD_STATUSES:
        raise ValueError("Choose a status from the list")
    return key


class LeadCreate(BaseModel):
    name: str = Field(default=None, validate_default=True)
    company: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    # Checked even when missing, so the reason reads as the rule, not "Field required".
    source: str = Field(default=None, validate_default=True)
    source_url: Optional[str] = None
    status: str = "new"
    notes: Optional[str] = None
    won_enquiry: Optional[str] = None
    won_item: Optional[str] = None
    won_value: Optional[Decimal] = None
    won_modules: Optional[list[str]] = None
    lost_reason: Optional[str] = None
    lost_note: Optional[str] = None

    _name = field_validator("name", mode="before")(_required_name)
    _company = field_validator("company", mode="before")(_optional_text(200, "Company"))
    _phone = field_validator("phone", mode="before")(_optional_text(40, "Phone"))
    _email_v = field_validator("email", mode="before")(_email)
    _notes_v = field_validator("notes", mode="before")(_notes)
    _source_v = field_validator("source", mode="before")(_source)
    _status_v = field_validator("status", mode="before")(_status)
    _url_v = field_validator("source_url", mode="before")(_url)
    _enquiry_v = field_validator("won_enquiry", mode="before")(_long_text(1000, "What they asked for"))
    _item_v = field_validator("won_item", mode="before")(_long_text(500, "What was won"))
    _value_v = field_validator("won_value", mode="before")(_won_value)
    _modules_v = field_validator("won_modules", mode="before")(_won_modules)
    _reason_v = field_validator("lost_reason", mode="before")(_lost_reason)
    _lost_note_v = field_validator("lost_note", mode="before")(_long_text(1000, "Lost note"))

    @model_validator(mode="after")
    def _website_needs_its_url(self) -> "LeadCreate":
        # A website lead says which website; any other source keeps no URL.
        if self.source == "website" and not self.source_url:
            raise ValueError(URL_REQUIRED)
        if self.source != "website":
            self.source_url = None
        return self

    @model_validator(mode="after")
    def _outcome(self) -> "LeadCreate":
        # The outcome belongs to won and lost leads only.
        check_outcome(self.status, self.won_item, self.won_value, self.won_modules, self.lost_reason, self.lost_note)
        if self.status != "won":
            self.won_enquiry = self.won_item = self.won_value = self.won_modules = None
        if self.status != "lost":
            self.lost_reason = self.lost_note = None
        return self


class LeadUpdate(BaseModel):
    """Only the fields sent change. Name, source and status cannot be emptied."""

    name: Optional[str] = None
    company: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    source: Optional[str] = None
    source_url: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None
    won_enquiry: Optional[str] = None
    won_item: Optional[str] = None
    won_value: Optional[Decimal] = None
    won_modules: Optional[list[str]] = None
    lost_reason: Optional[str] = None
    lost_note: Optional[str] = None

    _name = field_validator("name", mode="before")(_required_name)
    _company = field_validator("company", mode="before")(_optional_text(200, "Company"))
    _phone = field_validator("phone", mode="before")(_optional_text(40, "Phone"))
    _email_v = field_validator("email", mode="before")(_email)
    _notes_v = field_validator("notes", mode="before")(_notes)
    _source_v = field_validator("source", mode="before")(_source)
    _status_v = field_validator("status", mode="before")(_status)
    _url_v = field_validator("source_url", mode="before")(_url)
    _enquiry_v = field_validator("won_enquiry", mode="before")(_long_text(1000, "What they asked for"))
    _item_v = field_validator("won_item", mode="before")(_long_text(500, "What was won"))
    _value_v = field_validator("won_value", mode="before")(_won_value)
    _modules_v = field_validator("won_modules", mode="before")(_won_modules)
    _reason_v = field_validator("lost_reason", mode="before")(_lost_reason)
    _lost_note_v = field_validator("lost_note", mode="before")(_long_text(1000, "Lost note"))


class LeadResponse(BaseModel):
    id: int
    lead_number: str
    name: str
    company: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    source: str
    source_url: Optional[str] = None
    status: str
    notes: Optional[str] = None
    won_enquiry: Optional[str] = None
    won_item: Optional[str] = None
    won_value: Optional[float] = None
    won_modules: Optional[list[str]] = None
    lost_reason: Optional[str] = None
    lost_note: Optional[str] = None
    closed_at: Optional[datetime] = None
    created_by_id: Optional[int] = None
    created_by_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class LeadListResponse(BaseModel):
    items: list[LeadResponse]
    total: int
    # How many leads match the search and source in each status (the status
    # filter itself left out), so the status tabs show their counts.
    status_counts: dict[str, int]
    # The value of the won leads matching the search and source.
    won_value_total: float = 0
