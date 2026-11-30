"""Per-person module permissions: My Attendance and Policies & Notices in the
editor, and "Locked" (shown in the menu with a lock, granting nothing).

    cd backend
    DATABASE_URL=sqlite:// venv312/Scripts/python.exe tests/test_permission_lock.py
"""
from __future__ import annotations

import logging
import os
import pathlib
import sys

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
logging.disable(logging.CRITICAL)

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from starlette.requests import Request  # noqa: E402

import app.models  # noqa: E402,F401
from app.api.v1.endpoints.attendance import require_my_attendance  # noqa: E402
from app.api.v1.endpoints.users import get_permission_catalog, update_user_permissions  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.models.user import User, UserRole, UserType  # noqa: E402
from app.schemas.user import UserPermissionsUpdate  # noqa: E402
from app.utils.permissions import has_module_permission  # noqa: E402

failures: list[str] = []


def ok(label: str, condition: bool, detail: object = "") -> None:
    print("{}  {}{}".format("PASS" if condition else "FAIL", label, f"  {detail}" if not condition else ""))
    if not condition:
        failures.append(label)


engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
Base.metadata.create_all(engine)
db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


def person(username: str, role: UserRole) -> User:
    user = User(username=username, email=f"{username}@x.test", full_name=username.title(), hashed_password="x",
                user_type=UserType.EMPLOYEE, role=role, is_active=True)
    db.add(user)
    db.commit()
    return user


boss = person("boss", UserRole.SUPERADMIN)
amir = person("amir", UserRole.TECHNICIAN)
dana = person("dana", UserRole.ADMIN)


def rule(**flags):
    base = {"index": False, "view": False, "add": False, "edit": False, "delete": False, "scope": "none", "locked": False}
    base.update(flags)
    return base


def attendance_guard(user: User, method: str = "GET", path: str = "/api/v1/attendance/me/status") -> bool:
    request = Request({"type": "http", "method": method, "path": path, "headers": [], "query_string": b""})
    try:
        require_my_attendance(request=request, current_user=user)
        return True
    except HTTPException as error:
        return error.status_code != 403


print("The editor lists every self-service module")
keys = [module["key"] for module in get_permission_catalog(current_user=boss)["modules"]]
ok("My Attendance is listed", "my-attendance" in keys)
ok("Policies & Notices is listed", "company-policies" in keys)
ok("no module is listed twice", len(keys) == len(set(keys)))

print("\nDefaults are unchanged for a person with no saved rule")
ok("a technician still has My Attendance (view)", has_module_permission(amir, "my-attendance", "view"))
ok("and Policies & Notices (view)", has_module_permission(amir, "company-policies", "view"))
ok("the My Attendance guard lets them read", attendance_guard(amir))
ok("and check in (POST needs only view)", attendance_guard(amir, "POST", "/api/v1/attendance/me/check"))

print("\nTaking My Attendance away, per person")
update_user_permissions(amir.id, UserPermissionsUpdate(permissions={
    "my-attendance": rule(), "company-policies": rule(index=True, view=True, scope="all"),
}), db=db, current_user=boss)
db.refresh(amir)
ok("saved", amir.permissions.get("my-attendance") == rule(), amir.permissions.get("my-attendance"))
ok("the guard now refuses reading", not attendance_guard(amir))
ok("and checking in", not attendance_guard(amir, "POST", "/api/v1/attendance/me/check"))
ok("Policies & Notices kept as granted", has_module_permission(amir, "company-policies", "view"))

print("\nLocked: shown with a lock, granting nothing")
update_user_permissions(dana.id, UserPermissionsUpdate(permissions={
    # A request that tries to lock and still grant: the lock wins.
    "leads": rule(index=True, view=True, add=True, edit=True, delete=True, scope="all", locked=True),
    "billing": rule(index=True, view=True, scope="all"),
    "my-attendance": rule(locked=True),
}), db=db, current_user=boss)
db.refresh(dana)
saved = dana.permissions.get("leads")
ok("a locked rule is saved with every action off and no records", saved == rule(locked=True), saved)
for action in ("index", "view", "add", "edit", "delete"):
    ok(f"  locked Leads refuses {action}", not has_module_permission(dana, "leads", action))
ok("a granted module beside it still works", has_module_permission(dana, "billing", "view"))
ok("locked My Attendance is refused by its guard", not attendance_guard(dana))
ok("an admin's role default does not leak through a lock", not has_module_permission(dana, "leads", "index"))

print("\nUnlocking gives back exactly what is granted")
update_user_permissions(dana.id, UserPermissionsUpdate(permissions={
    "leads": rule(index=True, view=True, scope="all"),
}), db=db, current_user=boss)
db.refresh(dana)
ok("unlocked with view: can list and view", has_module_permission(dana, "leads", "index") and has_module_permission(dana, "leads", "view"))
ok("  but not add", not has_module_permission(dana, "leads", "add"))
ok("  and it is no longer locked", dana.permissions["leads"]["locked"] is False)

print("\nOlder saved rules (no lock flag) read as unlocked")
dana.permissions = {"leads": {"index": True, "view": True, "add": False, "edit": False, "delete": False, "scope": "all"}}
db.commit()
db.refresh(dana)
ok("a rule saved before locks existed still grants as before", has_module_permission(dana, "leads", "view"))

db.close()
print("\n" + ("All permission lock checks passed" if not failures else f"{len(failures)} failed: {failures}"))
sys.exit(1 if failures else 0)
