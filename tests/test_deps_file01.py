import pytest
from fastapi.testclient import TestClient
from app.api.deps import OperatorUser, require_permission, effective_permission_codes
from app.main import app
from app.core.security import create_access_token, create_guest_token
from app.core.exceptions import AppError
from app.domain.enums import PermissionCode as P
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models.user import User
from app.models.permission import Permission, RolePermission


@app.get("/test-operator")
def identity(user: OperatorUser):
    return {"id": user.id}


@pytest.fixture(scope="module")
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        for i, role in enumerate(["admin", "employee", "operator", "operator"], 1):
            s.add(
                User(
                    id=i,
                    role=role,
                    employee_no=str(i),
                    username=str(i),
                    full_name=role,
                    password_hash="unused",
                    is_active=i != 4,
                )
            )
        for p in P:
            perm = Permission(code=p.value, name=p.name)
            s.add(perm)
            s.flush()
            for role in ("employee", "operator"):
                s.add(RolePermission(role=role, permission_id=perm.id))
        s.commit()
        yield s
    Base.metadata.drop_all(engine)


@pytest.mark.parametrize(
    "uid,expected", [(1, 403), (2, 403), (3, 200), (4, 401), (5, 401), (None, 401), ("guest", 401)]
)
def test_operator_dependency(db, uid, expected):
    headers = {}
    if uid:
        tok = (
            create_guest_token(1)[0]
            if uid == "guest"
            else create_access_token(uid, "operator" if uid != 3 else "employee")[0]
        )
        headers = {"Authorization": "Bearer " + tok}
    r = TestClient(app).get("/test-operator", headers=headers)
    assert r.status_code == expected
    if expected == 200:
        assert r.json() == {"id": 3}


@pytest.mark.parametrize("uid", [1, 2, 3])
@pytest.mark.parametrize("perm", list(P))
def test_role_limits(db, uid, perm):
    user = db.get(User, uid)
    if perm == P.ATTENDANCE_CLOCK_OUT:
        allowed = False
    elif perm in (P.SHIFTS_MANAGE, P.SHIFT_ASSIGNMENTS_MANAGE, P.SHIFT_OVERRIDES_MANAGE, P.ATTENDANCE_MANAGE):
        allowed = uid == 2
    elif perm == P.TEAMS_MANAGE:
        allowed = uid == 1
    elif perm in (
        P.LEAVE_APPROVE,
        P.LEAVE_REJECT,
        P.TEAMS_VIEW,
        P.SHIFTS_VIEW,
        P.SHIFT_ASSIGNMENTS_VIEW,
        P.SHIFT_OVERRIDES_VIEW,
        P.SHIFT_ROSTER_VIEW,
        P.DASHBOARD_VIEW,
        P.ATTENDANCE_VIEW,
    ):
        allowed = uid != 3
    else:
        allowed = True
    assert (perm.value in effective_permission_codes(db, user)) == allowed
    for code in (perm, perm.value):
        guard = require_permission(code)
        if allowed:
            assert guard(db, user) is user
        else:
            with pytest.raises(AppError) as err:
                guard(db, user)
            assert err.value.status_code == 403 and err.value.code == "insufficient_permissions"


def test_no_grant_no_scheduling(db):
    db.query(RolePermission).filter_by(role="employee").delete()
    try:
        u = db.get(User, 2)
        assert not effective_permission_codes(db, u)
        with pytest.raises(AppError) as err:
            require_permission(P.SHIFTS_MANAGE)(db, u)
        assert err.value.status_code == 403
    finally:
        db.rollback()
