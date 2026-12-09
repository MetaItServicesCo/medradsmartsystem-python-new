"""Only a Super Admin adds, edits, duplicates or deletes modalities; everyone signed in can see them.
A modality that assets, inventory parts or inspection forms use (or whose sub-modalities they use) is never deleted.

    DATABASE_URL=sqlite:// venv312/Scripts/python.exe -m pytest tests/test_modality_management.py
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

import app.models  # noqa: F401
from app.core.deps import get_current_user
from app.db.base import Base, get_db
from app.main import app as api
from app.models.equipment import Equipment
from app.models.facility import Facility
from app.models.inventory import InventoryPart
from app.models.modality import Modality, ModalityCategory
from app.models.user import User, UserRole, UserType

URL = "/api/v1/modalities/"


@pytest.fixture()
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    def buildable(table):
        try:
            CreateTable(table).compile(dialect=engine.dialect)
            return True
        except Exception:
            return False

    Base.metadata.create_all(engine, tables=[t for t in Base.metadata.sorted_tables if buildable(t)])
    db = sessionmaker(bind=engine, autoflush=False)()
    people = {role: User(username=role.value, email=f"{role.value}@x.example.com", full_name=role.value, hashed_password="x",
                         role=role, is_active=True, user_type=UserType.EMPLOYEE)
              for role in (UserRole.SUPERADMIN, UserRole.ADMIN)}
    db.add_all(people.values())
    db.commit()
    who = {"user": people[UserRole.SUPERADMIN]}

    def session():
        try:
            yield db
        finally:
            db.rollback()

    api.dependency_overrides[get_db] = session
    api.dependency_overrides[get_current_user] = lambda: who["user"]
    yield db, people, who, TestClient(api)
    api.dependency_overrides.clear()
    db.close()
    engine.dispose()


def modality(db, name, parent=None):
    row = Modality(name=name, category=ModalityCategory.IMAGING, parent_id=parent.id if parent else None)
    db.add(row)
    db.commit()
    return row


def test_only_a_super_admin_changes_modalities(env):
    db, people, who, client = env
    mri = modality(db, "MRI")
    who["user"] = people[UserRole.ADMIN]
    assert client.get(URL).status_code == 200, "an Admin still sees them"
    for answer in (client.post(URL, json={"name": "CT", "category": "imaging"}),
                   client.put(f"{URL}{mri.id}", json={"name": "MRI 2"}),
                   client.post(f"{URL}{mri.id}/duplicate"),
                   client.delete(f"{URL}{mri.id}")):
        assert answer.status_code == 403, answer.text
    who["user"] = people[UserRole.SUPERADMIN]
    created = client.post(URL, json={"name": "CT", "category": "imaging"})
    sub = client.post(URL, json={"name": "Spiral CT", "category": "imaging", "parent_id": created.json()["id"]})
    assert (created.status_code, sub.status_code) == (201, 201)
    assert client.put(f"{URL}{sub.json()['id']}", json={"name": "Helical CT"}).json()["name"] == "Helical CT"
    assert client.post(f"{URL}{mri.id}/duplicate").status_code == 201
    assert client.delete(f"{URL}{created.json()['id']}").status_code == 200
    assert db.query(Modality).filter(Modality.name.in_(["CT", "Helical CT"])).count() == 0, "a sub-modality goes with it"


def test_a_modality_in_use_is_never_deleted(env):
    db, _, _, client = env
    xray = modality(db, "X-Ray")
    portable = modality(db, "Portable X-Ray", xray)
    facility = Facility(name="Clinic", phone="1", email="c@x.example.com", address="1 St", city="Waco", state="TX",
                        zip_code="76701", country="US", status="active")
    db.add(facility)
    db.commit()
    db.add(Equipment(facility_id=facility.id, modality_id=portable.id, asset_tag="A-1", make="GE", model="M", serial_number="S-1"))
    db.add(InventoryPart(part_number="P-1", part_type="part", description="Tube", modality_id=xray.id))
    db.commit()
    answer = client.delete(f"{URL}{xray.id}")
    assert answer.status_code == 409 and "1 asset, 1 inventory part" in answer.text, answer.text
    assert db.query(Modality).count() == 2
    assert db.query(InventoryPart).one().modality_id == xray.id, "nothing is unlinked"
