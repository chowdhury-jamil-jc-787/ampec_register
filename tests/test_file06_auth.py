import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.core.config import settings
from app.core.security import hash_password
from app.models import User, Permission, RolePermission
from app.domain.enums import PermissionCode
from app.schemas.auth import TokenPairResponse
from app.schemas.user import UserPublic

BASE = "/api/v1/auth"
SCHEDULING = {"shifts.manage", "shift_assignments.manage", "shift_overrides.manage"}
VIEW = {
    "dashboard.view",
    "shift_assignments.view",
    "shift_roster.view",
    "shifts.view",
    "shift_overrides.view",
    "attendance.view",
}
GRANTS = SCHEDULING | VIEW | {"guests.view", "attendance.manage", "attendance.clock_out"}
EXPECTED = {
    "admin": {p.value for p in PermissionCode} - SCHEDULING - {"attendance.manage", "attendance.clock_out"},
    "employee": GRANTS - {"attendance.clock_out"},
    "operator": {"guests.view"},
}


@pytest.fixture(scope="module")
def pw_hash():
    return hash_password("test-pass-for-06")


@pytest.fixture
def client(pw_hash):
    assert engine.dialect.name == "sqlite" and engine.url.database == ":memory:"
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        for i, role in enumerate(EXPECTED, 1):
            db.add(
                User(
                    id=i,
                    employee_no=str(i),
                    username=role,
                    full_name=role,
                    role=role,
                    access_page="admin" if role != "admin" else "employee",
                    password_hash=pw_hash,
                    is_active=True,
                )
            )
        for code in GRANTS:
            perm = Permission(code=code, name=code)
            db.add(perm)
            db.flush()
            for role in ("operator", "employee"):
                db.add(RolePermission(role=role, permission_id=perm.id))
        db.commit()
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(engine)


def login(client, role):
    r = client.post(BASE + "/login", json={"username": role, "password": "test-pass-for-06"})
    assert r.status_code == 200
    return r.json()


def profile(client, pair):
    return client.get(BASE + "/me", headers={"Authorization": "Bearer " + pair["access_token"]})


def refresh(client, pair):
    return client.post(BASE + "/refresh", json={"refresh_token": pair["refresh_token"]})


@pytest.mark.parametrize("role", EXPECTED)
def test_filtered_permissions_and_response_contract(client, role):
    pair = login(client, role)
    fresh = refresh(client, pair)
    assert fresh.status_code == 200
    assert fresh.json()["refresh_token"] != pair["refresh_token"]
    for response in (pair, fresh.json()):
        assert set(response) == set(TokenPairResponse.model_fields)
        assert response["token_type"] == "bearer"
        assert response["access_expires_in_seconds"] == settings.access_token_minutes * 60
        assert response["refresh_expires_in_seconds"] == settings.refresh_token_days * 86400
        user = response["user"]
        assert set(user) == set(UserPublic.model_fields)
        assert user["role"] == role and user["access_page"] != role
        assert set(user["permissions"]) == EXPECTED[role]
        assert len(user["permissions"]) == len(EXPECTED[role])
        assert profile(client, response).json() == user


def test_revoked_grants(client):
    pair = login(client, "employee")
    assert "shift_assignments.manage" in pair["user"]["permissions"]
    with SessionLocal() as db:
        db.query(RolePermission).filter_by(role="employee").delete()
        db.commit()
    assert profile(client, pair).json()["permissions"] == []
    assert refresh(client, pair).json()["user"]["permissions"] == []


def test_role_change(client):
    pair = login(client, "admin")
    with SessionLocal() as db:
        db.get(User, 1).role = "operator"
        db.commit()
    for user in [profile(client, pair).json(), refresh(client, pair).json()["user"]]:
        assert user["role"] == "operator"
        assert user["permissions"] == ["guests.view"]


def test_inactive_account(client):
    pair = login(client, "employee")
    with SessionLocal() as db:
        db.get(User, 2).is_active = False
        db.commit()
    assert profile(client, pair).status_code == 401
    assert refresh(client, pair).status_code == 401


def test_logout(client):
    pair = login(client, "operator")
    r = client.post(BASE + "/logout", json={"refresh_token": pair["refresh_token"]})
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Logged out successfully"}
    assert refresh(client, pair).status_code == 401


def test_unauthenticated(client):
    assert client.get(BASE + "/me").status_code == 401
