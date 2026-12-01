"""Leads: people and businesses that may become customers.

A module of its own. Who may list, view, add, edit or delete leads is the
"leads" row of the permission matrix (superadmin and admin by default).
"""
import re
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import String, and_, cast, false, func, or_
from sqlalchemy.orm import Session, joinedload

from app.core.deps import get_current_user
from app.db.base import get_db
from app.models.lead import LEAD_SOURCES, LEAD_STATUSES, LEAD_WON_MODULES, Lead, lead_number
from app.models.user import User
from app.schemas.lead import URL_REQUIRED, LeadCreate, LeadListResponse, LeadResponse, LeadUpdate, check_outcome
from app.utils.list_search import contains_ci, normalize_list_search
from app.utils.logging import log_activity
from app.utils.permission_deps import require_module_access

router = APIRouter(dependencies=[Depends(require_module_access("leads"))])

# The fields a search can be limited to; "all" (or anything else) searches every one.
SEARCH_FIELDS = ("name", "company", "email", "phone", "notes", "source_url", "won_item", "won_enquiry", "lost_note")
WON_FIELDS = ("won_enquiry", "won_item", "won_value", "won_modules")
# "LEAD-000012", "lead-12" or "LEAD12": the lead with that number. A bare number
# counts only when searching the number itself, so a phone digit finds no lead.
LEAD_NUMBER_WORD = re.compile(r"^lead-?0*(\d{1,9})$", re.IGNORECASE)
BARE_NUMBER = re.compile(r"^0*(\d{1,9})$")
LOST_FIELDS = ("lost_reason", "lost_note")
SORTS = {
    "newest": (Lead.created_at.desc(), Lead.id.desc()),
    "oldest": (Lead.created_at.asc(), Lead.id.asc()),
    "name": (func.lower(Lead.name).asc(), Lead.id.asc()),
    "updated": (Lead.updated_at.desc(), Lead.id.desc()),
}


def _response(lead: Lead) -> dict[str, Any]:
    return {
        "id": lead.id,
        "lead_number": lead_number(lead.id),
        "name": lead.name,
        "company": lead.company,
        "email": lead.email,
        "phone": lead.phone,
        "source": lead.source,
        "source_url": lead.source_url,
        "status": lead.status,
        "notes": lead.notes,
        "won_enquiry": lead.won_enquiry,
        "won_item": lead.won_item,
        "won_value": float(lead.won_value) if lead.won_value is not None else None,
        "won_modules": lead.won_modules or None,
        "lost_reason": lead.lost_reason,
        "lost_note": lead.lost_note,
        "closed_at": lead.closed_at,
        "created_by_id": lead.created_by_id,
        "created_by_name": (lead.created_by.full_name or lead.created_by.username) if lead.created_by else None,
        "created_at": lead.created_at,
        "updated_at": lead.updated_at,
    }


def _choice(value: Optional[str], allowed: tuple[str, ...], label: str) -> Optional[str]:
    if value is None or not value.strip():
        return None
    key = value.strip().lower()
    if key not in allowed:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown {label}: {value}")
    return key


def _search_condition(term: str, field: Optional[str]):
    """Every word must appear in the chosen field, or in any field for "all".

    "acme jones" finds the lead named Jones at Acme. Wildcards are literal.
    """
    chosen = (field or "all").strip().lower()
    words = term.split()[:8]
    if chosen == "lead_number":
        matches = [LEAD_NUMBER_WORD.match(word) or BARE_NUMBER.match(word) for word in words]
        return and_(*(Lead.id == int(match.group(1)) if match else false() for match in matches))
    columns = [getattr(Lead, chosen)] if chosen in SEARCH_FIELDS else [getattr(Lead, name) for name in SEARCH_FIELDS]

    def word_condition(word: str):
        found = or_(*(contains_ci(column, word) for column in columns))
        number = LEAD_NUMBER_WORD.match(word) if chosen not in SEARCH_FIELDS else None
        return or_(found, Lead.id == int(number.group(1))) if number else found

    return and_(*(word_condition(word) for word in words))


def _get_lead(db: Session, lead_id: int) -> Lead:
    lead = db.query(Lead).options(joinedload(Lead.created_by)).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found")
    return lead


@router.get("/", response_model=LeadListResponse)
def list_leads(
    search: Optional[str] = Query(None),
    search_field: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    source: Optional[str] = Query(None),
    won_for: Optional[str] = Query(None),
    sort: str = Query("newest"),
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    chosen_status = _choice(status_filter, LEAD_STATUSES, "status")
    chosen_source = _choice(source, LEAD_SOURCES, "source")
    chosen_module = _choice(won_for, LEAD_WON_MODULES, "module")

    base = db.query(Lead)
    term = normalize_list_search(search)
    if term:
        base = base.filter(_search_condition(term, search_field))
    if chosen_source:
        base = base.filter(Lead.source == chosen_source)
    if chosen_module:
        # Won for that module, among others or alone. The keys are fixed words,
        # each stored in quotes, so one cannot match inside another.
        base = base.filter(Lead.status == "won", cast(Lead.won_modules, String).like(f'%"{chosen_module}"%'))

    # Counts per status for the same search and source, before the status filter.
    counted = dict(
        base.with_entities(Lead.status, func.count(Lead.id)).group_by(Lead.status).all()
    )
    status_counts = {key: int(counted.get(key, 0)) for key in LEAD_STATUSES}
    won_value_total = base.filter(Lead.status == "won").with_entities(func.coalesce(func.sum(Lead.won_value), 0)).scalar() or 0

    query = base.filter(Lead.status == chosen_status) if chosen_status else base
    total = query.count()
    order = SORTS.get((sort or "newest").strip().lower(), SORTS["newest"])
    leads = (
        query.options(joinedload(Lead.created_by))
        .order_by(*order)
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {
        "items": [_response(lead) for lead in leads],
        "total": total,
        "status_counts": status_counts,
        "won_value_total": float(won_value_total),
    }


@router.get("/{lead_id}", response_model=LeadResponse)
def get_lead(
    lead_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    return _response(_get_lead(db, lead_id))


@router.post("/", response_model=LeadResponse, status_code=status.HTTP_201_CREATED)
def create_lead(
    lead_in: LeadCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    now = datetime.utcnow()
    lead = Lead(
        **lead_in.model_dump(), created_by_id=current_user.id, created_at=now, updated_at=now,
        closed_at=now if lead_in.status in ("won", "lost") else None,
    )
    db.add(lead)
    db.flush()
    log_activity(db, "leads", lead.id, "CREATE", current_user, {"name": lead.name, "source": lead.source, "status": lead.status})
    db.commit()
    return _response(_get_lead(db, lead.id))


@router.put("/{lead_id}", response_model=LeadResponse)
def update_lead(
    lead_id: int,
    lead_in: LeadUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    lead = _get_lead(db, lead_id)
    changes = lead_in.model_dump(exclude_unset=True)
    # The website URL follows the source: kept only for a website lead, and
    # asked for when a lead becomes one (or its URL is cleared). A website
    # lead saved before URLs were kept can still change its status or notes.
    final_source = changes.get("source", lead.source)
    if final_source != "website":
        if lead.source_url is not None or "source_url" in changes:
            changes["source_url"] = None
    elif ("source" in changes and lead.source != "website") or "source_url" in changes:
        if not changes.get("source_url", lead.source_url):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=URL_REQUIRED)

    # The outcome belongs to won and lost leads only. Becoming won asks what was
    # won and its value; becoming lost asks why. Reopening clears it (the audit
    # log keeps it). A lead won or lost before outcomes were kept can still
    # change its notes or contact details without one.
    final_status = changes.get("status", lead.status)
    for kept_for, fields in (("won", WON_FIELDS), ("lost", LOST_FIELDS)):
        if final_status != kept_for:
            for field in fields:
                if getattr(lead, field) is not None or field in changes:
                    changes[field] = None
    entering = "status" in changes and changes["status"] != lead.status
    kept = WON_FIELDS if final_status == "won" else LOST_FIELDS if final_status == "lost" else ()
    touched = any(field in changes for field in kept)
    if final_status in ("won", "lost") and (entering or touched):
        merged = {field: changes.get(field, getattr(lead, field)) for field in WON_FIELDS + LOST_FIELDS}
        try:
            check_outcome(final_status, merged["won_item"], merged["won_value"], merged["won_modules"], merged["lost_reason"], merged["lost_note"])
        except ValueError as error:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error))
    if entering:
        changes["closed_at"] = datetime.utcnow() if final_status in ("won", "lost") else None
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for field, value in changes.items():
        if getattr(lead, field) != value:
            before[field] = getattr(lead, field)
            after[field] = value
            setattr(lead, field, value)
    if after:
        lead.updated_at = datetime.utcnow()
        log_activity(db, "leads", lead.id, "UPDATE", current_user, {"before": before, "after": after})
        db.commit()
    return _response(_get_lead(db, lead.id))


@router.delete("/{lead_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_lead(
    lead_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    lead = _get_lead(db, lead_id)
    log_activity(db, "leads", lead.id, "DELETE", current_user, {"name": lead.name, "company": lead.company, "status": lead.status})
    db.delete(lead)
    db.commit()
