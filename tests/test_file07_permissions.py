import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.main import app
from app.core.security import create_access_token
from app.core.exceptions import AppError
from app.db.base import Base
from app.db.session import engine, SessionLocal
from app.models import User, Permission, RolePermission, AuditEvent
from app.domain.enums import PermissionCode, UserRole
from app.services import permissions as svc
from app.services.audit import AuditContext
from app.repositories.permissions import PermissionRepository

base = "/api/v1/admin/permissions"
roles = ["admin", "employee", "operator"]
admin_blocked = {
    "attendance.manage",
    "attendance.clock_out",
    "shifts.manage",
    "shift_assignments.manage",
    "shift_overrides.manage",
}
operator_blocked = admin_blocked | {
    "dashboard.view",
    "attendance.view",
    "shifts.view",
    "shift_assignments.view",
    "shift_overrides.view",
    "shift_roster.view",
}


def headers(role):
    uid = roles.index(role) + 1
    return {"Authorization": "Bearer " + create_access_token(uid, role)[0]}


def url(role):
    return base + "/roles/" + role


def put(c, role, grants, actor="admin"):
    return c.put(url(role), json={"permissions": grants}, headers=headers(actor))


def state(role):
    with SessionLocal() as db:
        grants = PermissionRepository(db).list_codes_for_role(role=role)
        events = list(
            db.scalars(
                select(AuditEvent).where(AuditEvent.event_type == "role_permissions.updated").order_by(AuditEvent.id)
            )
        )
        return grants, [x.metadata_json for x in events]


@pytest.fixture
def c():
    assert engine.dialect.name == "sqlite" and engine.url.database == ":memory:"
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        for i, role in enumerate(roles, 1):
            db.add(
                User(
                    id=i,
                    username=role,
                    employee_no=str(i),
                    role=role,
                    full_name="Test " + role,
                    access_page="admin",
                    is_active=True,
                    password_hash="unused",
                )
            )
        for p in PermissionCode:
            perm = Permission(code=p.value, name=p.name)
            db.add(perm)
            db.flush()
            if p.value in {"dashboard.view", "attendance.clock_out", "shift_assignments.manage", "guests.edit"}:
                for role in ("employee", "operator"):
                    db.add(RolePermission(role=role, permission_id=perm.id))
        db.commit()
    with TestClient(app) as client:
        yield client
    Base.metadata.drop_all(engine)


@pytest.mark.parametrize("role", roles)
def test_listing_matches_profile(c, role):
    before = state(role)
    r = c.get(url(role), headers=headers("admin"))
    assert r.status_code == 200
    expected = {
        "admin": {p.value for p in PermissionCode} - admin_blocked,
        "employee": {"dashboard.view", "shift_assignments.manage", "guests.edit"},
        "operator": {"guests.edit"},
    }[role]
    assert r.json() == {"role": role, "permissions": sorted(expected)}
    assert set(c.get("/api/v1/auth/me", headers=headers(role)).json()["permissions"]) == expected
    assert state(role) == before


@pytest.mark.parametrize("code", sorted(operator_blocked))
def test_operator_rejects_whole_request(c, code):
    before = state("operator")
    r = put(c, "operator", ["guests.view", code, code])
    assert r.status_code == 422 and r.json()["error"]["code"] == "permissions_not_allowed_for_role"
    assert r.json()["error"]["details"] == {"role": "operator", "blocked_permissions": [code]}
    assert state("operator") == before


@pytest.mark.parametrize(
    "role,codes,status,err",
    [
        ("employee", ["attendance.clock_out", "shifts.manage"], 422, "permissions_not_allowed_for_role"),
        ("employee", ["unknown", "dashboard.view"], 422, "invalid_permission_codes"),
        ("admin", [], 409, "admin_permissions_protected"),
        ("operator", ["made.up", "dashboard.view"], 422, "invalid_permission_codes"),
    ],
)
def test_protection(c, role, codes, status, err):
    before = state(role)
    r = put(c, role, codes)
    assert r.status_code == status and r.json()["error"]["code"] == err
    assert state(role) == before


@pytest.mark.parametrize("role", ["employee", "operator"])
def test_manager_route_gate(c, role):
    assert put(c, "employee", ["shift_assignments.manage"], role).status_code == 403
    assert c.get(url("employee"), headers=headers(role)).status_code == 403


def test_save_employee(c):
    grants = ["shift_assignments.manage", "shifts.manage", "shift_overrides.manage", "shift_roster.view"]
    expected = sorted(grants)
    r = put(c, "employee", grants + ["  shifts.manage ", ""])
    assert r.status_code == 200 and r.json() == {"role": "employee", "permissions": expected}
    stored, events = state("employee")
    assert stored == expected and len(events) == 1
    assert events[0]["removed_permissions"] == ["attendance.clock_out", "dashboard.view", "guests.edit"]
    assert events[0]["added_permissions"] == sorted(set(grants) - {"shift_assignments.manage"})
    assert c.get("/api/v1/auth/me", headers=headers("employee")).json()["permissions"] == expected
    assert put(c, "employee", grants[::-1]).status_code == 200
    assert state("employee") == (stored, events)
    assert put(c, "employee", []).json()["permissions"] == []
    assert state("employee")[0] == [] and len(state("employee")[1]) == 2


def test_explicit_cleanup(c):
    r = put(c, "operator", ["guests.edit"])
    assert r.status_code == 200 and r.json()["permissions"] == ["guests.edit"]
    stored, events = state("operator")
    assert stored == ["guests.edit"] and len(events) == 1
    assert events[0]["removed_permissions"] == ["attendance.clock_out", "dashboard.view", "shift_assignments.manage"]


@pytest.mark.parametrize(
    "exception", [RuntimeError("audit failed"), IntegrityError("rollback", None, ValueError("test"))]
)
def test_rollback(c, monkeypatch, exception):
    previous = state("employee")

    def fail(*args, **kwargs):
        raise exception

    monkeypatch.setattr(svc, "record_event", fail)
    with SessionLocal() as db:
        with pytest.raises((AppError, RuntimeError)) as err:
            svc.update_role_permissions(
                db,
                role=UserRole.EMPLOYEE,
                permission_codes=["shifts.manage"],
                actor=db.get(User, 1),
                context=AuditContext(None, None, None),
            )
        if isinstance(exception, IntegrityError):
            assert err.value.status_code == 409
        else:
            assert err.value is exception
        assert PermissionRepository(db).list_codes_for_role(role="employee") == previous[0]
    assert state("employee") == previous


def test_catalogue_and_role_normalization(c):
    r = c.get(base, headers=headers("admin"))
    assert r.status_code == 200 and {i["code"] for i in r.json()} == {p.value for p in PermissionCode}
    with SessionLocal() as db:
        assert svc.get_role_permission_codes(db, role=" operator ") == ["guests.edit"]
        with pytest.raises(AppError) as e:
            svc.get_role_permission_codes(db, role="other")
        assert e.value.code == "invalid_role"
