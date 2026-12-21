import pytest
from sqlalchemy import select
from app.domain import enums
from app.models import AuditEvent, Permission, RolePermission
from app.db.session import SessionLocal
from app.services.audit import AuditContext, record_event
from app.api.deps import role_allows_permission
from test_file07_permissions import c, put, state, headers, url


def test_names_preserved():
    expected = {
        "UserRole": {"ADMIN": "admin", "OPERATOR": "operator", "EMPLOYEE": "employee"},
        "PermissionCode": {
            "DASHBOARD_VIEW": "dashboard.view",
            "USERS_VIEW": "users.view",
            "USERS_CREATE": "users.create",
            "USERS_EDIT": "users.edit",
            "USERS_DELETE": "users.delete",
            "ATTENDANCE_VIEW": "attendance.view",
            "ATTENDANCE_MANAGE": "attendance.manage",
            "ATTENDANCE_CLOCK_OUT": "attendance.clock_out",
            "GUESTS_VIEW": "guests.view",
            "GUESTS_EDIT": "guests.edit",
            "GUESTS_DELETE": "guests.delete",
            "LEAVE_VIEW": "leave.view",
            "LEAVE_MANAGE": "leave.manage",
            "LEAVE_APPROVE": "leave.approve",
            "LEAVE_REJECT": "leave.reject",
            "SHIFTS_VIEW": "shifts.view",
            "SHIFTS_MANAGE": "shifts.manage",
            "SHIFT_ASSIGNMENTS_VIEW": "shift_assignments.view",
            "SHIFT_ASSIGNMENTS_MANAGE": "shift_assignments.manage",
            "SHIFT_OVERRIDES_VIEW": "shift_overrides.view",
            "SHIFT_OVERRIDES_MANAGE": "shift_overrides.manage",
            "SHIFT_ROSTER_VIEW": "shift_roster.view",
            "PERMISSIONS_VIEW": "permissions.view",
            "PERMISSIONS_MANAGE": "permissions.manage",
        },
        "AttendanceStatus": {
            "CHECKED_IN": "checked_in",
            "CHECKED_OUT": "checked_out",
            "MISSING_CLOCK_OUT": "missing_clock_out",
        },
        "GuestStatus": {
            "REGISTERED": "registered",
            "CHECKED_IN": "checked_in",
            "CHECKED_OUT": "checked_out",
            "CANCELLED": "cancelled",
        },
        "TokenType": {"ACCESS": "access", "REFRESH": "refresh", "GUEST": "guest"},
        "AuditEventType": {
            "LOGIN_SUCCEEDED": "login.succeeded",
            "LOGIN_FAILED": "login.failed",
            "TOKEN_REFRESHED": "token.refreshed",
            "LOGOUT": "logout",
            "USER_CREATED": "user.created",
            "USER_UPDATED": "user.updated",
            "ATTENDANCE_CHECK_IN": "attendance.check_in",
            "ATTENDANCE_CHECK_OUT": "attendance.check_out",
            "ATTENDANCE_MISSING_CLOCK_OUT": "attendance.missing_clock_out",
            "ATTENDANCE_ADMIN_CLOCK_OUT": "attendance.admin_clock_out",
            "GUEST_REGISTERED": "guest.registered",
            "GUEST_CHECK_IN": "guest.check_in",
            "GUEST_CHECK_OUT": "guest.check_out",
            "ROLE_PERMISSIONS_UPDATED": "role_permissions.updated",
        },
    }
    for name, members in expected.items():
        enum = getattr(enums, name)
        assert len(enum) == len(enum.__members__)
        for key, value in members.items():
            assert enum[key].value == value
    assert max(len(p.value) for p in enums.PermissionCode) <= Permission.code.type.length
    assert max(len(e.value) for e in enums.AuditEventType) <= AuditEvent.event_type.type.length


@pytest.mark.parametrize(
    "role,code", [("operator", "teams.view"), ("operator", "teams.manage"), ("employee", "teams.manage")]
)
def test_prohibit(c, role, code):
    before = state(role)
    r = put(c, role, ["guests.view", code])
    assert r.status_code == 422 and r.json()["error"]["details"]["blocked_permissions"] == [code]
    assert state(role) == before


def test_employee_grant(c):
    assert not role_allows_permission("admin", "shift_assignments.manage")
    assert "teams.view" not in c.get(url("employee"), headers=headers("admin")).json()["permissions"]
    r = put(c, "employee", ["teams.view", "shift_assignments.manage"])
    assert r.status_code == 200 and r.json()["permissions"] == ["shift_assignments.manage", "teams.view"]
    assert c.get("/api/v1/auth/me", headers=headers("employee")).json()["permissions"] == r.json()["permissions"]
    assert put(c, "employee", []).status_code == 200
    assert c.get("/api/v1/auth/me", headers=headers("employee")).json()["permissions"] == []


@pytest.mark.parametrize(
    "role,expected", [("admin", {"teams.view", "teams.manage"}), ("employee", {"teams.view"}), ("operator", set())]
)
def test_stored_grants(c, role, expected):
    teams = {"teams.view", "teams.manage"}
    with SessionLocal() as db:
        for p in db.scalars(select(Permission).where(Permission.code.in_(teams))):
            db.add(RolePermission(role=role, permission_id=p.id))
        db.commit()
    for path, actor in [("/api/v1/auth/me", role), (url(role), "admin")]:
        r = c.get(path, headers=headers(actor))
        assert r.status_code == 200
        assert set(r.json()["permissions"]) & teams == expected


def test_audit_event_values(c):
    events = [
        enums.AuditEventType.TEAM_OPERATOR_ASSIGNED,
        enums.AuditEventType.TEAM_OPERATOR_REASSIGNED,
        enums.AuditEventType.TEAM_OPERATOR_REMOVED,
    ]
    with SessionLocal() as db:
        for event in events:
            record_event(
                db,
                event_type=event.value,
                context=AuditContext(None, None, None),
                actor_user_id=1,
                target_type="team_assignment",
                target_id="1",
            )
        db.commit()
    with SessionLocal() as db:
        assert list(db.scalars(select(AuditEvent.event_type).order_by(AuditEvent.id))) == [
            "team.operator_assigned",
            "team.operator_reassigned",
            "team.operator_removed",
        ]
