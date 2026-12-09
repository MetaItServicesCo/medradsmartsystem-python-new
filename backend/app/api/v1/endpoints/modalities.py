from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import String, cast, or_
from sqlalchemy.orm import Session

from app import crud
from app.core.deps import get_current_user, get_superadmin_user
from app.db.base import get_db
from app.models.user import User
from app.models.equipment import Equipment
from app.models.inventory import InventoryPart
from app.models.modality import Modality
from app.models.inspection_form import InspectionForm
from app.schemas.modality import (
    ModalityCreate, ModalityUpdate, ModalityResponse, ModalityListResponse
)
from app.utils.read_cache import cached_read

router = APIRouter()


def _modality_matches(modality: Modality, search: str) -> bool:
    """Return true when a modality matches the normalized search term."""
    category = modality.category.value if modality.category else ""
    values = (modality.name or "", modality.description or "", category)
    return any(search in value.lower() for value in values)


def _build_tree(modality: Modality, search: Optional[str] = None) -> Optional[dict]:
    """Recursively build modality tree."""
    children = [
        child_tree
        for child in sorted(modality.children or [], key=lambda item: item.id or 0, reverse=True)
        if (child_tree := _build_tree(child, search)) is not None
    ]
    if search and not _modality_matches(modality, search) and not children:
        return None
    return {
        "id": modality.id,
        "name": modality.name,
        "category": modality.category.value if modality.category else None,
        "description": modality.description,
        "inspection_frequency_days": modality.inspection_frequency_days,
        "parent_id": modality.parent_id,
        "children": children,
        "is_legacy": bool(modality.is_legacy),
        "inspection_form_id": modality.inspection_form_id,
        "inspection_form_name": modality.inspection_form.name if modality.inspection_form else None,
        "inspection_form_hidden": bool(modality.inspection_form and modality.inspection_form.archived_at),
    }


def _require_visible_form(db: Session, form_id: Optional[int]) -> None:
    """A type's form must be a visible one: a hidden form is out of use."""
    if form_id is None:
        return
    form = db.query(InspectionForm).filter(InspectionForm.id == form_id).first()
    if not form:
        raise HTTPException(status_code=404, detail="Inspection form not found")
    if form.archived_at is not None:
        raise HTTPException(status_code=422, detail="A hidden inspection form cannot be given to a modality")


@router.get("/", response_model=ModalityListResponse)
@cached_read("modalities", ttl_seconds=300, scope="shared")
def list_modalities(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    parent_only: bool = Query(True, description="If true, return only root modalities with children nested"),
    search: Optional[str] = Query(None, description="Search modalities by name, description, or category"),
) -> Any:
    """List modalities. By default returns tree structure (root nodes only with nested children)."""
    search_term = search.strip().lower() if search and search.strip() else None
    if parent_only:
        items = (
            db.query(Modality)
            .filter(Modality.parent_id == None)
            .order_by(Modality.id.desc())
            .all()
        )
        tree = [
            item
            for modality in items
            if (item := _build_tree(modality, search_term)) is not None
        ]
    else:
        query = db.query(Modality)
        if search_term:
            like = f"%{search_term}%"
            query = query.filter(
                or_(
                    Modality.name.ilike(like),
                    Modality.description.ilike(like),
                    cast(Modality.category, String).ilike(like),
                )
            )
        items = query.order_by(Modality.id.desc()).all()
        tree = [_build_tree(m) for m in items]
    return {"items": tree, "total": len(tree)}


@router.get("/{id}", response_model=ModalityResponse)
@cached_read("modalities", ttl_seconds=300, scope="shared")
def get_modality(
    id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Get a single modality with its children."""
    modality = db.query(Modality).filter(Modality.id == id).first()
    if not modality:
        raise HTTPException(status_code=404, detail="Modality not found")
    return _build_tree(modality)


@router.post("/", response_model=ModalityResponse, status_code=201)
def create_modality(
    modality_in: ModalityCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_superadmin_user),
) -> Any:
    """Create a modality or sub-modality."""
    parent = None
    if modality_in.parent_id:
        parent = db.query(Modality).filter(Modality.id == modality_in.parent_id).first()
        if not parent:
            raise HTTPException(status_code=404, detail="Parent modality not found")
    _require_visible_form(db, modality_in.inspection_form_id)
    modality = crud.modality.create(db=db, obj_in=modality_in)
    # A sub-modality belongs to its modality's list.
    if parent is not None and parent.is_legacy and not modality.is_legacy:
        modality.is_legacy = True
        db.commit()
        db.refresh(modality)
    return _build_tree(modality)


@router.put("/{id}", response_model=ModalityResponse)
def update_modality(
    id: int,
    modality_in: ModalityUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_superadmin_user),
) -> Any:
    """Update a modality."""
    modality = db.query(Modality).filter(Modality.id == id).first()
    if not modality:
        raise HTTPException(status_code=404, detail="Modality not found")
    changes = modality_in.model_dump(exclude_unset=True)
    if changes.get("inspection_form_id") is not None and changes["inspection_form_id"] != modality.inspection_form_id:
        _require_visible_form(db, changes["inspection_form_id"])
    updated = crud.modality.update(db=db, db_obj=modality, obj_in=modality_in)
    return _build_tree(updated)


@router.post("/{id}/duplicate", response_model=ModalityResponse, status_code=201)
def duplicate_modality(
    id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_superadmin_user),
) -> Any:
    """Duplicate a modality (and optionally its children)."""
    original = db.query(Modality).filter(Modality.id == id).first()
    if not original:
        raise HTTPException(status_code=404, detail="Modality not found")

    def _dup(mod: Modality, new_parent_id=None) -> Modality:
        new_mod = Modality(
            name=f"{mod.name} (Copy)",
            category=mod.category,
            description=mod.description,
            inspection_frequency_days=mod.inspection_frequency_days,
            parent_id=new_parent_id,
            is_legacy=mod.is_legacy,
            inspection_form_id=mod.inspection_form_id,
        )
        db.add(new_mod)
        db.flush()
        for child in mod.children:
            _dup(child, new_mod.id)
        return new_mod

    new_modality = _dup(original, original.parent_id)
    db.commit()
    db.refresh(new_modality)
    return _build_tree(new_modality)


@router.delete("/{id}")
def delete_modality(
    id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_superadmin_user),
) -> Any:
    """Delete a modality and all its children."""
    modality = db.query(Modality).filter(Modality.id == id).first()
    if not modality:
        raise HTTPException(status_code=404, detail="Modality not found")
    # Deleting would unlink (or fail on) what uses it, its sub-modalities included.
    ids, stack = [], [modality]
    while stack:
        item = stack.pop()
        ids.append(item.id)
        stack.extend(item.children or [])
    used = [
        (db.query(Equipment.id).filter(Equipment.modality_id.in_(ids)).count(), "asset"),
        (db.query(InventoryPart.id).filter(InventoryPart.modality_id.in_(ids)).count(), "inventory part"),
        (db.query(InspectionForm.id).filter(InspectionForm.modality_id.in_(ids)).count(), "inspection form"),
    ]
    used = [f"{count} {name}{'' if count == 1 else 's'}" for count, name in used if count]
    if used:
        raise HTTPException(
            status_code=409,
            detail=f"{modality.name} cannot be deleted: {', '.join(used)} use it or its sub-modalities. Move them to another modality first.",
        )
    db.delete(modality)
    db.commit()
    return {"detail": "Modality deleted"}
