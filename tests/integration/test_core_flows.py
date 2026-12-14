"""End-to-end API flows using SQLite.

Production uses the same service layer on MySQL.

This integration test covers:

Core Attendance / Guest flow
----------------------------
- Admin login
- Employee creation
- Employee login
- Normal Clock In / Clock Out
- Forgotten previous-day Clock Out
- Automatic missing_clock_out transition
- New-day Clock In after a forgotten Clock Out
- Admin historical missing Clock Out correction
- Admin Clock Out of a currently active employee
- Repeated Admin Clock Out is idempotent and preserves the original Clock Out time
- Attendance status updates
- Guest registration
- Guest Clock In / Clock Out

Leave Management flow
---------------------
- Employee Leave Request submission
- Weekend exclusion
- Backend total-day calculation
- Duplicate Leave Request date protection
- My Leave Requests
- Leave Request detail
- Pending Leave Request cancellation
- Resubmission after cancellation
- Sick Leave submission
- Doctor certificate upload after submission
- Employee certificate access
- Admin Leave Management listing
- Admin Leave Request detail
- Admin certificate access
- Admin approval
- Admin rejection
- Employee permission protection for admin Leave Management
- New Admin Dashboard KPI contract
- Session-based Total Clock In / Total Clock Out
- Today Attendance session list
- Pending Leave notification count
- Admin Leave Calendar
- Approved-only Leave Calendar filtering
- Leave Calendar date-range validation

Shift Management flow
---------------------
- Employee blocked from Admin Shift Management
- Shift create/list/detail/update/delete
- Shift name automatically generated from Start Time / End Time
- Shift code removed from request/response contract
- Partial Shift time update regenerates Shift name
- Day and overnight Shift support
- Operator Shift Assignment creation
- Assignment list/detail/update/delete
- Assignment overlap protection
- Admin can permanently delete historical Shift Assignments
- Used Shift delete protection
- Day Override create/list/detail/update/delete
- Normal On -> Off override
- Normal Off -> On override
- One-day Shift change
- Reset override to normal schedule
- Weekly Monday-Sunday roster
- Approved Annual Leave -> A/L
- Approved Sick Leave -> S/L
- Pending Leave does not override Shift
- Role-independent roster membership through Shift Assignment

Admin Guest Management flow
---------------------------
- Admin can view/edit/delete guests
- Operator with guests.view permission can view guests
- Operator cannot edit/delete guests without guests.edit/guests.delete
- access_page=admin does not grant backend edit/delete permission
- Employee cannot view/edit/delete guests
- Admin can edit guest name
- Admin can edit company/reason/host
- Partial PATCH preserves unchanged fields
- PATCH trims editable text fields
- Invalid guest update returns 422
- Unknown guest update returns 404
- Unauthenticated user cannot edit/delete guest
- Admin can delete guest
- Deleted guest disappears from Admin Guest listing
- Unknown guest delete returns 404
- Existing guest registration/check-in/check-out remains working
- Existing Admin Guest status filtering remains working
- Existing Admin Guest cursor pagination remains working
- Guest status remains system controlled

Admin User Management RBAC flow
-------------------------------
- Admin can view/create/edit users
- Operator has no user-management permissions by default
- Employee has no user-management permissions
- access_page=admin does not grant backend user-management permissions

Admin Leave Management RBAC flow
--------------------------------
- Admin can view/approve/reject Leave Requests
- Operator with leave.view can view Leave Requests
- Operator cannot approve/reject without leave.approve/leave.reject
- Employee cannot use administrative Leave Management
- access_page=admin does not grant approve/reject permission

Admin Shift Management RBAC flow
--------------------------------
- Admin can manage Shift Management
- Operator with Shift read permissions can view Shifts, Assignments, Overrides and Roster
- Operator cannot create/update/delete without the matching manage permission
- Employee cannot use administrative Shift Management
- access_page=admin does not grant Shift manage permissions

Admin Dashboard / Leave Calendar RBAC flow
------------------------------------------
- Admin can view Dashboard and Leave Calendar
- Operator with dashboard.view can view Dashboard
- Operator with leave.view can view Leave Calendar
- Employee cannot view Dashboard or Leave Calendar
- access_page=admin does not grant Dashboard or Leave Calendar access

Authentication Permission Response flow
---------------------------------------
- Login returns user.permissions
- Refresh returns user.permissions
- /auth/me returns permissions
- Admin receives every PermissionCode value
- Operator receives only role-assigned permissions
- Employee receives an empty permission list in the initial role mapping
- access_page does not affect permissions

Permission Management API flow
------------------------------
- Admin can list permission catalogue and read role permissions
- Admin permissions are protected against replacement
- Operator/Employee without permissions.view cannot read Permission Management
- Operator/Employee without permissions.manage cannot update roles
- Employee with access_page=admin still cannot use Permission Management
- PUT validates unknown permission codes without changing existing grants
- PUT de-duplicates codes and replaces the entire role mapping
- Updated role permissions appear immediately in /auth/me and protected APIs
- Actual changes generate audit events; rejected/no-op updates do not
- No-op replacement does not change mapping row IDs
- Operator with permissions.view but not permissions.manage can only read
- Test restores initial role permissions after completing
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.security import hash_password
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.main import app
from app.models.attendance import Attendance
from app.models.permission import Permission, RolePermission
from app.models.user import User
from app.repositories.permissions import PermissionRepository
from app.domain.enums import PermissionCode


def test_employee_and_guest_core_flow() -> None:
    # ============================================================
    # Database Setup
    # ============================================================

    Base.metadata.create_all(engine)

    with SessionLocal() as db:
        admin = (
            db.query(User)
            .filter(
                User.username == "integration-admin"
            )
            .first()
        )

        if admin is None:
            db.add(
                User(
                    employee_no="INTEGRATION-ADMIN",
                    username="integration-admin",
                    full_name="Integration Admin",
                    department="Management",
                    position="Administrator",
                    access_page="admin",
                    password_hash=hash_password(
                        "Integration-password-123"
                    ),
                    role="admin",
                    is_active=True,
                )
            )

            db.commit()

    client = TestClient(app)

    # ============================================================
    # Admin Login
    # ============================================================

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": "integration-admin",
            "password": "Integration-password-123",
        },
    )

    assert admin_login.status_code == 200

    admin_headers = {
        "Authorization": (
            f"Bearer "
            f"{admin_login.json()['access_token']}"
        )
    }

    # ============================================================
    # Create Employee
    # ============================================================

    create_employee = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "employee_no": "INTEGRATION-E001",
            "username": "integration-employee",
            "full_name": "Integration Employee",
            "department": "Production",
            "position": "Operator",
            "access_page": "employee",
            "password": "Integration-password-456",
            "role": "employee",
        },
    )

    assert create_employee.status_code in {
        201,
        409,
    }

    # ============================================================
    # Employee Login
    # ============================================================

    employee_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": "integration-employee",
            "password": "Integration-password-456",
        },
    )

    assert employee_login.status_code == 200

    employee_headers = {
        "Authorization": (
            f"Bearer "
            f"{employee_login.json()['access_token']}"
        )
    }

    location = {
        "latitude": 0,
        "longitude": 0,
        "accuracy": 5,
    }

    # ============================================================
    # Initial Attendance Status
    # ============================================================

    initial_status = client.get(
        "/api/v1/attendance/status",
        headers=employee_headers,
    )

    assert initial_status.status_code == 200

    assert (
        initial_status.json()["checked_in"]
        is False
    )

    # ============================================================
    # Normal Clock In
    # ============================================================

    check_in = client.post(
        "/api/v1/attendance/check-in",
        headers=employee_headers,
        json=location,
    )

    assert check_in.status_code == 200

    assert (
        check_in.json()["attendance"]["status"]
        == "checked_in"
    )

    first_attendance_id = (
        check_in.json()["attendance"]["id"]
    )

    # ============================================================
    # Status Should Now Be Clocked In
    # ============================================================

    status_after_check_in = client.get(
        "/api/v1/attendance/status",
        headers=employee_headers,
    )

    assert status_after_check_in.status_code == 200

    assert (
        status_after_check_in.json()["checked_in"]
        is True
    )

    assert (
        status_after_check_in.json()[
            "active_attendance"
        ]
        is not None
    )

    # ============================================================
    # Normal Clock Out
    # ============================================================

    check_out = client.post(
        "/api/v1/attendance/check-out",
        headers=employee_headers,
        json=location,
    )

    assert check_out.status_code == 200

    assert (
        check_out.json()["attendance"]["status"]
        == "checked_out"
    )

    # ============================================================
    # Status Should Return To Clocked Out
    # ============================================================

    status_after_check_out = client.get(
        "/api/v1/attendance/status",
        headers=employee_headers,
    )

    assert status_after_check_out.status_code == 200

    assert (
        status_after_check_out.json()["checked_in"]
        is False
    )

    # ============================================================
    # Missing Clock Out Scenario
    # ============================================================

    # Employee performs another Clock In.
    #
    # We will then move this Clock In timestamp into the previous
    # day directly in the test database to simulate:
    #
    #     Yesterday:
    #         Employee Clocked In
    #         Employee forgot to Clock Out
    #
    missing_scenario_check_in = client.post(
        "/api/v1/attendance/check-in",
        headers=employee_headers,
        json=location,
    )

    assert (
        missing_scenario_check_in.status_code
        == 200
    )

    missing_attendance_id = (
        missing_scenario_check_in
        .json()["attendance"]["id"]
    )

    # ============================================================
    # Move Active Attendance Into Previous Business Day
    # ============================================================

    with SessionLocal() as db:
        missing_attendance = db.get(
            Attendance,
            missing_attendance_id,
        )

        assert missing_attendance is not None

        # Move the Clock In far enough into the past that it is
        # guaranteed to belong to an earlier business day.
        previous_check_in_at = (
            datetime.now(UTC)
            .replace(tzinfo=None)
            - timedelta(
                days=1,
                hours=2,
            )
        )

        missing_attendance.check_in_at = (
            previous_check_in_at
        )

        db.commit()

    # ============================================================
    # Status Must Not Treat Previous-Day Session As Currently Active
    # ============================================================

    stale_status = client.get(
        "/api/v1/attendance/status",
        headers=employee_headers,
    )

    assert stale_status.status_code == 200

    assert (
        stale_status.json()["checked_in"]
        is False
    )

    assert (
        stale_status.json()["active_attendance"]
        is None
    )

    # ============================================================
    # New-Day Clock In
    # ============================================================

    # This is the critical new requirement.
    #
    # The employee must be able to Clock In even though yesterday's
    # attendance never received a Clock Out.
    new_day_check_in = client.post(
        "/api/v1/attendance/check-in",
        headers=employee_headers,
        json=location,
    )

    assert new_day_check_in.status_code == 200

    new_day_attendance = (
        new_day_check_in.json()["attendance"]
    )

    assert (
        new_day_attendance["status"]
        == "checked_in"
    )

    new_day_attendance_id = (
        new_day_attendance["id"]
    )

    assert (
        new_day_attendance_id
        != missing_attendance_id
    )

    # ============================================================
    # Verify Old Attendance Became Missing Clock Out
    # ============================================================

    with SessionLocal() as db:
        old_attendance = db.get(
            Attendance,
            missing_attendance_id,
        )

        assert old_attendance is not None

        assert (
            old_attendance.status
            == "missing_clock_out"
        )

        assert (
            old_attendance.check_out_at
            is None
        )

    # ============================================================
    # Verify Missing Attendance Is Visible To Admin
    # ============================================================

    missing_list = client.get(
        (
            "/api/v1/admin/attendance"
            "?status=missing_clock_out"
        ),
        headers=admin_headers,
    )

    assert missing_list.status_code == 200

    missing_items = (
        missing_list.json()["items"]
    )

    assert any(
        item["id"] == missing_attendance_id
        and item["status"] == "missing_clock_out"
        for item in missing_items
    )

    # ============================================================
    # Employee Must Still Be Currently Clocked In
    # ============================================================

    current_status = client.get(
        "/api/v1/attendance/status",
        headers=employee_headers,
    )

    assert current_status.status_code == 200

    assert (
        current_status.json()["checked_in"]
        is True
    )

    assert (
        current_status.json()[
            "active_attendance"
        ]["id"]
        == new_day_attendance_id
    )

    # ============================================================
    # Admin Corrects Historical Missing Clock Out
    # ============================================================

    # Give the missing attendance a reasonable Clock Out time.
    #
    # Because the old Clock In is more than one day old, adding
    # eight hours remains safely before today's active session.
    corrected_clock_out = (
        previous_check_in_at
        .replace(tzinfo=UTC)
        + timedelta(hours=8)
    )

    admin_correct_missing = client.patch(
        (
            "/api/v1/admin/attendance/"
            f"{missing_attendance_id}/clock-out"
        ),
        headers=admin_headers,
        json={
            "clock_out_at": (
                corrected_clock_out.isoformat()
            ),
            "reason": (
                "Employee forgot to clock out"
            ),
        },
    )

    assert (
        admin_correct_missing.status_code
        == 200
    )

    corrected_attendance = (
        admin_correct_missing.json()
    )

    assert (
        corrected_attendance["id"]
        == missing_attendance_id
    )

    assert (
        corrected_attendance["status"]
        == "checked_out"
    )

    assert (
        corrected_attendance["check_out_at"]
        is not None
    )

    # ============================================================
    # Historical Correction Must Not Clock Out Today's Session
    # ============================================================

    status_after_historical_fix = client.get(
        "/api/v1/attendance/status",
        headers=employee_headers,
    )

    assert (
        status_after_historical_fix.status_code
        == 200
    )

    assert (
        status_after_historical_fix
        .json()["checked_in"]
        is True
    )

    assert (
        status_after_historical_fix
        .json()["active_attendance"]["id"]
        == new_day_attendance_id
    )

    # ============================================================
    # Admin Clocks Out Currently Active Employee
    # ============================================================

    # clock_out_at is intentionally omitted.
    #
    # For a currently active session the backend must use the
    # current server time.
    admin_live_clock_out = client.patch(
        (
            "/api/v1/admin/attendance/"
            f"{new_day_attendance_id}/clock-out"
        ),
        headers=admin_headers,
        json={
            "reason": (
                "Integration test administrator "
                "Clock Out"
            ),
        },
    )

    assert (
        admin_live_clock_out.status_code
        == 200
    )

    assert (
        admin_live_clock_out
        .json()["status"]
        == "checked_out"
    )

    assert (
        admin_live_clock_out
        .json()["check_out_at"]
        is not None
    )

    original_admin_clock_out_at = (
        admin_live_clock_out
        .json()["check_out_at"]
    )

    # ============================================================
    # Repeated Admin Clock Out Must Be Idempotent
    #
    # A stale UI, double tap, retry, or repeated PATCH must not
    # return 409 once the attendance is already checked out.
    #
    # The backend should simply return the existing completed
    # attendance and MUST NOT overwrite its original Clock Out time.
    # ============================================================

    repeat_admin_live_clock_out = client.patch(
        (
            "/api/v1/admin/attendance/"
            f"{new_day_attendance_id}/clock-out"
        ),
        headers=admin_headers,
        json={
            "reason": (
                "Integration test repeated "
                "administrator Clock Out"
            ),
        },
    )

    assert (
        repeat_admin_live_clock_out.status_code
        == 200
    )

    repeat_admin_clock_out_body = (
        repeat_admin_live_clock_out.json()
    )

    assert (
        repeat_admin_clock_out_body["id"]
        == new_day_attendance_id
    )

    assert (
        repeat_admin_clock_out_body["status"]
        == "checked_out"
    )

    assert (
        repeat_admin_clock_out_body["check_out_at"]
        == original_admin_clock_out_at
    )

    # ============================================================
    # Admin Live Clock Out Must Immediately Clear Employee Status
    # ============================================================

    final_employee_status = client.get(
        "/api/v1/attendance/status",
        headers=employee_headers,
    )

    assert (
        final_employee_status.status_code
        == 200
    )

    assert (
        final_employee_status
        .json()["checked_in"]
        is False
    )

    assert (
        final_employee_status
        .json()["active_attendance"]
        is None
    )

    # ============================================================
    # Employee Attendance History
    # ============================================================

    history = client.get(
        "/api/v1/attendance/history",
        headers=employee_headers,
    )

    assert history.status_code == 200

    history_body = history.json()

    assert "items" in history_body
    assert "has_more" in history_body
    assert "next_before_date" in history_body

    # ============================================================
    # Guest Registration
    # ============================================================

    guest_register = client.post(
        "/api/v1/guests/register",
        json={
            "full_name": "Integration Guest",
            "company_name": "Test Company",
            "reason": "Test visit",
        },
    )

    assert guest_register.status_code == 200

    guest_headers = {
        "Authorization": (
            f"Bearer "
            f"{guest_register.json()['guest_token']}"
        )
    }

    # ============================================================
    # Guest Clock In
    # ============================================================

    guest_in = client.post(
        "/api/v1/guests/check-in",
        headers=guest_headers,
        json=location,
    )

    assert guest_in.status_code == 200

    # ============================================================
    # Guest Clock Out
    # ============================================================

    guest_out = client.post(
        "/api/v1/guests/check-out",
        headers=guest_headers,
        json=location,
    )

    assert guest_out.status_code == 200

    # ============================================================
    # New Administrator Dashboard Contract
    # ============================================================

    dashboard = client.get(
        "/api/v1/admin/dashboard",
        headers=admin_headers,
    )

    assert dashboard.status_code == 200

    dashboard_body = (
        dashboard.json()
    )

    assert "business_date" in dashboard_body
    assert "server_now" in dashboard_body
    assert "total_clock_in_today" in dashboard_body
    assert "total_clock_out_today" in dashboard_body
    assert "guests_today" in dashboard_body
    assert "leave_today" in dashboard_body
    assert "pending_leave_requests" in dashboard_body
    assert "today_attendance" in dashboard_body
    assert "leave_today_users" in dashboard_body

    assert "total_employees" not in dashboard_body
    assert "clocked_in_today" not in dashboard_body
    assert "not_clocked_in_today" not in dashboard_body
    assert "active_now" not in dashboard_body
    assert "active_attendance" not in dashboard_body

    dashboard_server_now = (
        datetime.fromisoformat(
            dashboard_body[
                "server_now"
            ].replace(
                "Z",
                "+00:00",
            )
        )
    )

    expected_business_date = (
        dashboard_server_now
        .astimezone(
            ZoneInfo(
                "Australia/Sydney"
            )
        )
        .date()
        .isoformat()
    )

    assert (
        dashboard_body["business_date"]
        == expected_business_date
    )

    assert (
        dashboard_body[
            "total_clock_in_today"
        ]
        >= 2
    )

    assert (
        dashboard_body[
            "total_clock_out_today"
        ]
        >= 2
    )

    assert (
        dashboard_body[
            "guests_today"
        ]
        >= 1
    )

    assert (
        dashboard_body[
            "leave_today"
        ]
        >= 0
    )

    assert (
        dashboard_body[
            "pending_leave_requests"
        ]
        >= 0
    )

    today_attendance_by_id = {
        item["attendance_id"]: item
        for item in dashboard_body[
            "today_attendance"
        ]
    }

    assert (
        first_attendance_id
        in today_attendance_by_id
    )

    assert (
        new_day_attendance_id
        in today_attendance_by_id
    )

    first_dashboard_session = (
        today_attendance_by_id[
            first_attendance_id
        ]
    )

    assert (
        first_dashboard_session["status"]
        == "checked_out"
    )

    assert (
        first_dashboard_session[
            "check_out_at"
        ]
        is not None
    )

    assert (
        first_dashboard_session[
            "duration_seconds"
        ]
        >= 0
    )

    new_day_dashboard_session = (
        today_attendance_by_id[
            new_day_attendance_id
        ]
    )

    assert (
        new_day_dashboard_session["status"]
        == "checked_out"
    )

    assert (
        new_day_dashboard_session[
            "check_out_at"
        ]
        is not None
    )

    assert (
        new_day_dashboard_session[
            "duration_seconds"
        ]
        >= 0
    )

    assert isinstance(
        dashboard_body[
            "leave_today_users"
        ],
        list,
    )




def test_auth_permission_responses() -> None:
    # ============================================================
    # Database Setup
    # ============================================================

    Base.metadata.create_all(
        engine
    )

    unique_suffix = (
        datetime.now(UTC)
        .strftime("%Y%m%d%H%M%S%f")
    )

    admin_username = (
        f"auth-perm-admin-{unique_suffix}"
    )

    operator_username = (
        f"auth-perm-operator-{unique_suffix}"
    )

    employee_username = (
        f"auth-perm-employee-{unique_suffix}"
    )

    admin_password = (
        "Auth-perm-admin-123"
    )

    operator_password = (
        "Auth-perm-operator-123"
    )

    employee_password = (
        "Auth-perm-employee-123"
    )

    with SessionLocal() as db:
        admin = User(
            employee_no=(
                f"AUTH-PERM-A-{unique_suffix}"
            ),
            username=admin_username,
            full_name=(
                "Auth Permission Admin"
            ),
            department="Management",
            position="Administrator",
            access_page="employee",
            password_hash=hash_password(
                admin_password
            ),
            role="admin",
            is_active=True,
        )

        # access_page=admin is intentional. It must not grant
        # permissions that are absent from the operator role.
        operator = User(
            employee_no=(
                f"AUTH-PERM-O-{unique_suffix}"
            ),
            username=operator_username,
            full_name=(
                "Auth Permission Operator"
            ),
            department="Operations",
            position="Operator",
            access_page="admin",
            password_hash=hash_password(
                operator_password
            ),
            role="operator",
            is_active=True,
        )

        employee = User(
            employee_no=(
                f"AUTH-PERM-E-{unique_suffix}"
            ),
            username=employee_username,
            full_name=(
                "Auth Permission Employee"
            ),
            department="Production",
            position="Technician",
            access_page="employee",
            password_hash=hash_password(
                employee_password
            ),
            role="employee",
            is_active=True,
        )

        db.add(admin)
        db.add(operator)
        db.add(employee)
        db.flush()

        permission_definitions = {
            "dashboard.view": (
                "View Dashboard",
                "View the administrator dashboard.",
            ),
            "attendance.view": (
                "View Attendance",
                "View administrative attendance monitoring records.",
            ),
            "leave.view": (
                "View Leave Management",
                "View administrative Leave Management records.",
            ),
        }

        permissions_by_code = {}

        for code, (
            name,
            description,
        ) in permission_definitions.items():
            permission = (
                db.query(Permission)
                .filter(
                    Permission.code == code
                )
                .first()
            )

            if permission is None:
                permission = Permission(
                    code=code,
                    name=name,
                    description=description,
                )
                db.add(permission)
                db.flush()

            permissions_by_code[code] = permission

        permission_ids = {
            permission.id
            for permission
            in permissions_by_code.values()
        }

        (
            db.query(RolePermission)
            .filter(
                RolePermission.role.in_(
                    {
                        "operator",
                        "employee",
                    }
                ),
                RolePermission.permission_id.in_(
                    permission_ids
                ),
            )
            .delete(
                synchronize_session=False
            )
        )

        # Operator receives only two permissions.
        for code in {
            "dashboard.view",
            "attendance.view",
        }:
            db.add(
                RolePermission(
                    role="operator",
                    permission_id=(
                        permissions_by_code[
                            code
                        ].id
                    ),
                )
            )

        # Employee intentionally receives no administrative
        # permissions in the initial RBAC model.

        db.commit()

    client = TestClient(
        app
    )

    # ============================================================
    # Login Responses
    # ============================================================

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": admin_username,
            "password": admin_password,
        },
    )

    assert (
        admin_login.status_code
        == 200
    )

    admin_login_body = (
        admin_login.json()
    )

    assert (
        "permissions"
        in admin_login_body["user"]
    )

    # Admin uses the backend hard-role bypass, so every known
    # PermissionCode must be present even if role_permissions rows
    # are incomplete.
    expected_admin_permissions = {
        "dashboard.view",
        "users.view",
        "users.create",
        "users.edit",
        "users.delete",
        "attendance.view",
        "attendance.manage",
        "attendance.clock_out",
        "guests.view",
        "guests.edit",
        "guests.delete",
        "leave.view",
        "leave.manage",
        "leave.approve",
        "leave.reject",
        "shifts.view",
        "shifts.manage",
        "shift_assignments.view",
        "shift_assignments.manage",
        "shift_overrides.view",
        "shift_overrides.manage",
        "shift_roster.view",
        "permissions.view",
        "permissions.manage",
    }

    assert (
        set(
            admin_login_body[
                "user"
            ]["permissions"]
        )
        == expected_admin_permissions
    )

    admin_headers = {
        "Authorization": (
            f"Bearer "
            f"{admin_login_body['access_token']}"
        )
    }

    operator_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": operator_username,
            "password": operator_password,
        },
    )

    assert (
        operator_login.status_code
        == 200
    )

    operator_login_body = (
        operator_login.json()
    )

    assert (
        set(
            operator_login_body[
                "user"
            ]["permissions"]
        )
        == {
            "attendance.view",
            "dashboard.view",
        }
    )

    assert (
        operator_login_body[
            "user"
        ]["access_page"]
        == "admin"
    )

    operator_headers = {
        "Authorization": (
            f"Bearer "
            f"{operator_login_body['access_token']}"
        )
    }

    employee_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": employee_username,
            "password": employee_password,
        },
    )

    assert (
        employee_login.status_code
        == 200
    )

    employee_login_body = (
        employee_login.json()
    )

    assert (
        employee_login_body[
            "user"
        ]["permissions"]
        == []
    )

    employee_headers = {
        "Authorization": (
            f"Bearer "
            f"{employee_login_body['access_token']}"
        )
    }

    # ============================================================
    # /auth/me Uses The Same Permission Contract
    # ============================================================

    admin_me = client.get(
        "/api/v1/auth/me",
        headers=admin_headers,
    )

    assert (
        admin_me.status_code
        == 200
    )

    assert (
        set(
            admin_me.json()[
                "permissions"
            ]
        )
        == expected_admin_permissions
    )

    operator_me = client.get(
        "/api/v1/auth/me",
        headers=operator_headers,
    )

    assert (
        operator_me.status_code
        == 200
    )

    assert (
        set(
            operator_me.json()[
                "permissions"
            ]
        )
        == {
            "attendance.view",
            "dashboard.view",
        }
    )

    assert (
        operator_me.json()[
            "access_page"
        ]
        == "admin"
    )

    employee_me = client.get(
        "/api/v1/auth/me",
        headers=employee_headers,
    )

    assert (
        employee_me.status_code
        == 200
    )

    assert (
        employee_me.json()[
            "permissions"
        ]
        == []
    )

    # ============================================================
    # Refresh Response Also Returns Current Role Permissions
    # ============================================================

    operator_refresh = client.post(
        "/api/v1/auth/refresh",
        json={
            "refresh_token": (
                operator_login_body[
                    "refresh_token"
                ]
            ),
        },
    )

    assert (
        operator_refresh.status_code
        == 200
    )

    assert (
        set(
            operator_refresh.json()[
                "user"
            ]["permissions"]
        )
        == {
            "attendance.view",
            "dashboard.view",
        }
    )

def test_admin_user_management_permissions() -> None:
    # ============================================================
    # Database Setup
    # ============================================================

    Base.metadata.create_all(
        engine
    )

    unique_suffix = (
        datetime.now(UTC)
        .strftime("%Y%m%d%H%M%S%f")
    )

    admin_username = (
        f"user-rbac-admin-{unique_suffix}"
    )

    operator_username = (
        f"user-rbac-operator-{unique_suffix}"
    )

    employee_username = (
        f"user-rbac-employee-{unique_suffix}"
    )

    admin_password = (
        "User-rbac-admin-123"
    )

    operator_password = (
        "User-rbac-operator-123"
    )

    employee_password = (
        "User-rbac-employee-123"
    )

    with SessionLocal() as db:
        admin = User(
            employee_no=(
                f"USER-RBAC-ADMIN-{unique_suffix}"
            ),
            username=admin_username,
            full_name=(
                "User RBAC Admin"
            ),
            department="Management",
            position="Administrator",
            access_page="admin",
            password_hash=hash_password(
                admin_password
            ),
            role="admin",
            is_active=True,
        )

        # --------------------------------------------------------
        # This operator deliberately uses access_page=admin.
        #
        # access_page controls frontend/page experience only.
        # Backend authorization must continue to use role-based
        # permissions, so this user must NOT gain users.view,
        # users.create or users.edit automatically.
        # --------------------------------------------------------

        operator = User(
            employee_no=(
                f"USER-RBAC-OP-{unique_suffix}"
            ),
            username=operator_username,
            full_name=(
                "User RBAC Operator"
            ),
            department="Operations",
            position="Operator",
            access_page="admin",
            password_hash=hash_password(
                operator_password
            ),
            role="operator",
            is_active=True,
        )

        employee = User(
            employee_no=(
                f"USER-RBAC-E-{unique_suffix}"
            ),
            username=employee_username,
            full_name=(
                "User RBAC Employee"
            ),
            department="Production",
            position="Technician",
            access_page="employee",
            password_hash=hash_password(
                employee_password
            ),
            role="employee",
            is_active=True,
        )

        db.add(admin)
        db.add(operator)
        db.add(employee)
        db.flush()

        # --------------------------------------------------------
        # The local SQLite integration database can persist between
        # test runs. Remove any old user-management mappings from
        # operator/employee so this test always verifies the intended
        # initial permission model deterministically.
        # --------------------------------------------------------

        user_permission_codes = {
            "users.view",
            "users.create",
            "users.edit",
        }

        user_permissions = (
            db.query(Permission)
            .filter(
                Permission.code.in_(
                    user_permission_codes
                )
            )
            .all()
        )

        user_permission_ids = {
            permission.id
            for permission in user_permissions
        }

        if user_permission_ids:
            (
                db.query(RolePermission)
                .filter(
                    RolePermission.role.in_(
                        {
                            "operator",
                            "employee",
                        }
                    ),
                    RolePermission.permission_id.in_(
                        user_permission_ids
                    ),
                )
                .delete(
                    synchronize_session=False
                )
            )

        db.commit()

    client = TestClient(
        app
    )

    # ============================================================
    # Login
    # ============================================================

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": admin_username,
            "password": admin_password,
        },
    )

    assert (
        admin_login.status_code
        == 200
    )

    admin_headers = {
        "Authorization": (
            f"Bearer "
            f"{admin_login.json()['access_token']}"
        )
    }

    operator_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": operator_username,
            "password": operator_password,
        },
    )

    assert (
        operator_login.status_code
        == 200
    )

    operator_headers = {
        "Authorization": (
            f"Bearer "
            f"{operator_login.json()['access_token']}"
        )
    }

    employee_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": employee_username,
            "password": employee_password,
        },
    )

    assert (
        employee_login.status_code
        == 200
    )

    employee_headers = {
        "Authorization": (
            f"Bearer "
            f"{employee_login.json()['access_token']}"
        )
    }

    # ============================================================
    # access_page=admin Must Not Change Backend Authorization
    # ============================================================

    operator_me = client.get(
        "/api/v1/auth/me",
        headers=operator_headers,
    )

    assert (
        operator_me.status_code
        == 200
    )

    assert (
        operator_me.json()["role"]
        == "operator"
    )

    assert (
        operator_me.json()["access_page"]
        == "admin"
    )

    # ============================================================
    # Admin Can View Users
    # ============================================================

    admin_user_list = client.get(
        "/api/v1/admin/users?limit=100",
        headers=admin_headers,
    )

    assert (
        admin_user_list.status_code
        == 200
    )

    admin_usernames = {
        item["username"]
        for item
        in admin_user_list.json()["items"]
    }

    assert (
        operator_username
        in admin_usernames
    )

    assert (
        employee_username
        in admin_usernames
    )

    # ============================================================
    # Operator Cannot View Users Without users.view
    # ============================================================

    operator_user_list = client.get(
        "/api/v1/admin/users",
        headers=operator_headers,
    )

    assert (
        operator_user_list.status_code
        == 403
    )

    # ============================================================
    # Employee Cannot View Users Without users.view
    # ============================================================

    employee_user_list = client.get(
        "/api/v1/admin/users",
        headers=employee_headers,
    )

    assert (
        employee_user_list.status_code
        == 403
    )

    # ============================================================
    # Operator Cannot Create User Without users.create
    # ============================================================

    operator_create_attempt = client.post(
        "/api/v1/admin/users",
        headers=operator_headers,
        json={
            "employee_no": (
                f"USER-RBAC-OP-CREATE-{unique_suffix}"
            ),
            "username": (
                f"user-rbac-op-created-{unique_suffix}"
            ),
            "full_name": (
                "Operator Unauthorized Create"
            ),
            "department": "Operations",
            "position": "Operator",
            "access_page": "employee",
            "password": (
                "Unauthorized-create-123"
            ),
            "role": "employee",
        },
    )

    assert (
        operator_create_attempt.status_code
        == 403
    )

    # ============================================================
    # Employee Cannot Create User Without users.create
    # ============================================================

    employee_create_attempt = client.post(
        "/api/v1/admin/users",
        headers=employee_headers,
        json={
            "employee_no": (
                f"USER-RBAC-E-CREATE-{unique_suffix}"
            ),
            "username": (
                f"user-rbac-e-created-{unique_suffix}"
            ),
            "full_name": (
                "Employee Unauthorized Create"
            ),
            "department": "Production",
            "position": "Technician",
            "access_page": "employee",
            "password": (
                "Unauthorized-create-456"
            ),
            "role": "employee",
        },
    )

    assert (
        employee_create_attempt.status_code
        == 403
    )

    # ============================================================
    # Admin Can Create User
    # ============================================================

    managed_username = (
        f"user-rbac-managed-{unique_suffix}"
    )

    admin_create_user = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "employee_no": (
                f"USER-RBAC-MANAGED-{unique_suffix}"
            ),
            "username": managed_username,
            "full_name": (
                "User RBAC Managed Employee"
            ),
            "department": "Production",
            "position": "Technician",
            "access_page": "employee",
            "password": (
                "Managed-user-password-123"
            ),
            "role": "employee",
        },
    )

    assert (
        admin_create_user.status_code
        == 201
    )

    managed_user = (
        admin_create_user.json()
    )

    managed_user_id = (
        managed_user["id"]
    )

    assert (
        managed_user["username"]
        == managed_username
    )

    # ============================================================
    # Operator Cannot Edit User Without users.edit
    #
    # access_page=admin must not bypass this permission.
    # ============================================================

    operator_edit_attempt = client.patch(
        (
            "/api/v1/admin/users/"
            f"{managed_user_id}"
        ),
        headers=operator_headers,
        json={
            "full_name": (
                "Operator Unauthorized Edit"
            ),
        },
    )

    assert (
        operator_edit_attempt.status_code
        == 403
    )

    # ============================================================
    # Employee Cannot Edit User Without users.edit
    # ============================================================

    employee_edit_attempt = client.patch(
        (
            "/api/v1/admin/users/"
            f"{managed_user_id}"
        ),
        headers=employee_headers,
        json={
            "full_name": (
                "Employee Unauthorized Edit"
            ),
        },
    )

    assert (
        employee_edit_attempt.status_code
        == 403
    )

    # ============================================================
    # Admin Can Edit User
    # ============================================================

    admin_edit_user = client.patch(
        (
            "/api/v1/admin/users/"
            f"{managed_user_id}"
        ),
        headers=admin_headers,
        json={
            "full_name": (
                "User RBAC Managed Employee Updated"
            ),
        },
    )

    assert (
        admin_edit_user.status_code
        == 200
    )

    assert (
        admin_edit_user.json()["id"]
        == managed_user_id
    )

    assert (
        admin_edit_user.json()["full_name"]
        == (
            "User RBAC Managed Employee Updated"
        )
    )

    # ============================================================
    # Admin List Immediately Reflects Updated User
    # ============================================================

    final_admin_user_list = client.get(
        "/api/v1/admin/users?limit=100",
        headers=admin_headers,
    )

    assert (
        final_admin_user_list.status_code
        == 200
    )

    final_managed_user = next(
        item
        for item
        in final_admin_user_list.json()["items"]
        if item["id"] == managed_user_id
    )

    assert (
        final_managed_user["full_name"]
        == (
            "User RBAC Managed Employee Updated"
        )
    )



def test_admin_leave_management_permissions() -> None:
    # ============================================================
    # Database Setup
    # ============================================================

    Base.metadata.create_all(
        engine
    )

    unique_suffix = (
        datetime.now(UTC)
        .strftime("%Y%m%d%H%M%S%f")
    )

    admin_username = (
        f"leave-rbac-admin-{unique_suffix}"
    )

    operator_username = (
        f"leave-rbac-operator-{unique_suffix}"
    )

    employee_username = (
        f"leave-rbac-employee-{unique_suffix}"
    )

    admin_password = (
        "Leave-rbac-admin-123"
    )

    operator_password = (
        "Leave-rbac-operator-123"
    )

    employee_password = (
        "Leave-rbac-employee-123"
    )

    with SessionLocal() as db:
        admin = User(
            employee_no=(
                f"LEAVE-RBAC-ADMIN-{unique_suffix}"
            ),
            username=admin_username,
            full_name=(
                "Leave RBAC Admin"
            ),
            department="Management",
            position="Administrator",
            access_page="admin",
            password_hash=hash_password(
                admin_password
            ),
            role="admin",
            is_active=True,
        )

        # --------------------------------------------------------
        # access_page=admin is intentional here.
        # It must not grant backend approve/reject permissions.
        # --------------------------------------------------------

        operator = User(
            employee_no=(
                f"LEAVE-RBAC-OP-{unique_suffix}"
            ),
            username=operator_username,
            full_name=(
                "Leave RBAC Operator"
            ),
            department="Operations",
            position="Operator",
            access_page="admin",
            password_hash=hash_password(
                operator_password
            ),
            role="operator",
            is_active=True,
        )

        employee = User(
            employee_no=(
                f"LEAVE-RBAC-E-{unique_suffix}"
            ),
            username=employee_username,
            full_name=(
                "Leave RBAC Employee"
            ),
            department="Production",
            position="Technician",
            access_page="employee",
            password_hash=hash_password(
                employee_password
            ),
            role="employee",
            is_active=True,
        )

        db.add(admin)
        db.add(operator)
        db.add(employee)
        db.flush()

        # --------------------------------------------------------
        # SQLite integration tests use Base.metadata.create_all(),
        # so Alembic permission seed rows are not guaranteed.
        # Make this test deterministic:
        #
        # operator -> leave.view only
        # employee -> no administrative Leave permission
        # --------------------------------------------------------

        permission_definitions = {
            "leave.view": (
                "View Leave Management",
                "View administrative Leave Management records.",
            ),
            "leave.approve": (
                "Approve Leave Requests",
                "Approve pending Leave Requests.",
            ),
            "leave.reject": (
                "Reject Leave Requests",
                "Reject pending Leave Requests.",
            ),
        }

        permissions_by_code = {}

        for code, (
            name,
            description,
        ) in permission_definitions.items():
            permission = (
                db.query(Permission)
                .filter(
                    Permission.code == code
                )
                .first()
            )

            if permission is None:
                permission = Permission(
                    code=code,
                    name=name,
                    description=description,
                )
                db.add(permission)
                db.flush()

            permissions_by_code[code] = permission

        permission_ids = {
            permission.id
            for permission
            in permissions_by_code.values()
        }

        (
            db.query(RolePermission)
            .filter(
                RolePermission.role.in_(
                    {
                        "operator",
                        "employee",
                    }
                ),
                RolePermission.permission_id.in_(
                    permission_ids
                ),
            )
            .delete(
                synchronize_session=False
            )
        )

        db.add(
            RolePermission(
                role="operator",
                permission_id=(
                    permissions_by_code[
                        "leave.view"
                    ].id
                ),
            )
        )

        db.commit()

    client = TestClient(
        app
    )

    # ============================================================
    # Login
    # ============================================================

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": admin_username,
            "password": admin_password,
        },
    )

    assert (
        admin_login.status_code
        == 200
    )

    admin_headers = {
        "Authorization": (
            f"Bearer "
            f"{admin_login.json()['access_token']}"
        )
    }

    operator_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": operator_username,
            "password": operator_password,
        },
    )

    assert (
        operator_login.status_code
        == 200
    )

    operator_headers = {
        "Authorization": (
            f"Bearer "
            f"{operator_login.json()['access_token']}"
        )
    }

    employee_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": employee_username,
            "password": employee_password,
        },
    )

    assert (
        employee_login.status_code
        == 200
    )

    employee_headers = {
        "Authorization": (
            f"Bearer "
            f"{employee_login.json()['access_token']}"
        )
    }

    operator_me = client.get(
        "/api/v1/auth/me",
        headers=operator_headers,
    )

    assert (
        operator_me.status_code
        == 200
    )

    assert (
        operator_me.json()["role"]
        == "operator"
    )

    assert (
        operator_me.json()["access_page"]
        == "admin"
    )

    # ============================================================
    # Employee Creates Two Pending Leave Requests
    # ============================================================

    approve_candidate = client.post(
        "/api/v1/leave-requests",
        headers=employee_headers,
        json={
            "leave_type": "annual_leave",
            "dates": [
                "2099-10-05",
            ],
            "reason": (
                "Leave RBAC approval test"
            ),
        },
    )

    assert (
        approve_candidate.status_code
        == 201
    )

    approve_candidate_id = (
        approve_candidate.json()["id"]
    )

    reject_candidate = client.post(
        "/api/v1/leave-requests",
        headers=employee_headers,
        json={
            "leave_type": "casual_leave",
            "dates": [
                "2099-10-06",
            ],
            "reason": (
                "Leave RBAC rejection test"
            ),
        },
    )

    assert (
        reject_candidate.status_code
        == 201
    )

    reject_candidate_id = (
        reject_candidate.json()["id"]
    )

    # ============================================================
    # Admin Can View Administrative Leave Management
    # ============================================================

    admin_list = client.get(
        "/api/v1/admin/leave-requests?status=pending",
        headers=admin_headers,
    )

    assert (
        admin_list.status_code
        == 200
    )

    admin_pending_ids = {
        item["id"]
        for item
        in admin_list.json()["items"]
    }

    assert (
        approve_candidate_id
        in admin_pending_ids
    )

    assert (
        reject_candidate_id
        in admin_pending_ids
    )

    admin_detail = client.get(
        (
            "/api/v1/admin/leave-requests/"
            f"{approve_candidate_id}"
        ),
        headers=admin_headers,
    )

    assert (
        admin_detail.status_code
        == 200
    )

    # ============================================================
    # Operator With leave.view Can View Administrative Leave Data
    # ============================================================

    operator_list = client.get(
        "/api/v1/admin/leave-requests?status=pending",
        headers=operator_headers,
    )

    assert (
        operator_list.status_code
        == 200
    )

    operator_pending_ids = {
        item["id"]
        for item
        in operator_list.json()["items"]
    }

    assert (
        approve_candidate_id
        in operator_pending_ids
    )

    assert (
        reject_candidate_id
        in operator_pending_ids
    )

    operator_detail = client.get(
        (
            "/api/v1/admin/leave-requests/"
            f"{approve_candidate_id}"
        ),
        headers=operator_headers,
    )

    assert (
        operator_detail.status_code
        == 200
    )

    # ============================================================
    # Employee Cannot View Administrative Leave Management
    # ============================================================

    employee_admin_list = client.get(
        "/api/v1/admin/leave-requests",
        headers=employee_headers,
    )

    assert (
        employee_admin_list.status_code
        == 403
    )

    employee_admin_detail = client.get(
        (
            "/api/v1/admin/leave-requests/"
            f"{approve_candidate_id}"
        ),
        headers=employee_headers,
    )

    assert (
        employee_admin_detail.status_code
        == 403
    )

    # ============================================================
    # Operator Cannot Approve Without leave.approve
    # access_page=admin Must Not Bypass This Permission
    # ============================================================

    operator_approve = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{approve_candidate_id}/approve"
        ),
        headers=operator_headers,
        json={
            "note": (
                "Operator unauthorized approval"
            ),
        },
    )

    assert (
        operator_approve.status_code
        == 403
    )

    # ============================================================
    # Employee Cannot Approve Without leave.approve
    # ============================================================

    employee_approve = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{approve_candidate_id}/approve"
        ),
        headers=employee_headers,
        json={
            "note": (
                "Employee unauthorized approval"
            ),
        },
    )

    assert (
        employee_approve.status_code
        == 403
    )

    # ============================================================
    # Operator Cannot Reject Without leave.reject
    # access_page=admin Must Not Bypass This Permission
    # ============================================================

    operator_reject = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{reject_candidate_id}/reject"
        ),
        headers=operator_headers,
        json={
            "reason": (
                "Operator unauthorized rejection"
            ),
        },
    )

    assert (
        operator_reject.status_code
        == 403
    )

    # ============================================================
    # Employee Cannot Reject Without leave.reject
    # ============================================================

    employee_reject = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{reject_candidate_id}/reject"
        ),
        headers=employee_headers,
        json={
            "reason": (
                "Employee unauthorized rejection"
            ),
        },
    )

    assert (
        employee_reject.status_code
        == 403
    )

    # ============================================================
    # Admin Can Approve
    # ============================================================

    admin_approve = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{approve_candidate_id}/approve"
        ),
        headers=admin_headers,
        json={
            "note": (
                "Admin approved Leave RBAC test"
            ),
        },
    )

    assert (
        admin_approve.status_code
        == 200
    )

    assert (
        admin_approve.json()["status"]
        == "approved"
    )

    # ============================================================
    # Admin Can Reject
    # ============================================================

    admin_reject = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{reject_candidate_id}/reject"
        ),
        headers=admin_headers,
        json={
            "reason": (
                "Admin rejected Leave RBAC test"
            ),
        },
    )

    assert (
        admin_reject.status_code
        == 200
    )

    assert (
        admin_reject.json()["status"]
        == "rejected"
    )

def test_leave_management_flow(
    tmp_path,
    monkeypatch,
) -> None:
    # ============================================================
    # Database Setup
    # ============================================================

    Base.metadata.create_all(
        engine
    )

    # ------------------------------------------------------------
    # Certificate uploads must stay inside pytest's temporary
    # directory rather than creating files in the project.
    # ------------------------------------------------------------

    monkeypatch.setenv(
        "LEAVE_UPLOAD_DIR",
        str(
            tmp_path
            / "leave_certificates"
        ),
    )

    with SessionLocal() as db:
        # --------------------------------------------------------
        # Leave Administrator
        # --------------------------------------------------------

        admin = (
            db.query(User)
            .filter(
                User.username
                == "leave-integration-admin"
            )
            .first()
        )

        if admin is None:
            db.add(
                User(
                    employee_no=(
                        "LEAVE-INTEGRATION-ADMIN"
                    ),
                    username=(
                        "leave-integration-admin"
                    ),
                    full_name=(
                        "Leave Integration Admin"
                    ),
                    department="Management",
                    position="Administrator",
                    access_page="admin",
                    password_hash=hash_password(
                        "Leave-integration-admin-123"
                    ),
                    role="admin",
                    is_active=True,
                )
            )

        # --------------------------------------------------------
        # Leave Employee
        # --------------------------------------------------------

        employee = (
            db.query(User)
            .filter(
                User.username
                == "leave-integration-employee"
            )
            .first()
        )

        if employee is None:
            db.add(
                User(
                    employee_no=(
                        "LEAVE-INTEGRATION-E001"
                    ),
                    username=(
                        "leave-integration-employee"
                    ),
                    full_name=(
                        "Leave Integration Employee"
                    ),
                    department="Production",
                    position="Operator",
                    access_page="employee",
                    password_hash=hash_password(
                        "Leave-integration-employee-123"
                    ),
                    role="employee",
                    is_active=True,
                )
            )

        db.commit()

    client = TestClient(
        app
    )

    # ============================================================
    # Admin Login
    # ============================================================

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": (
                "leave-integration-admin"
            ),
            "password": (
                "Leave-integration-admin-123"
            ),
        },
    )

    assert (
        admin_login.status_code
        == 200
    )

    admin_headers = {
        "Authorization": (
            f"Bearer "
            f"{admin_login.json()['access_token']}"
        )
    }

    # ============================================================
    # Employee Login
    # ============================================================

    employee_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": (
                "leave-integration-employee"
            ),
            "password": (
                "Leave-integration-employee-123"
            ),
        },
    )

    assert (
        employee_login.status_code
        == 200
    )

    employee_headers = {
        "Authorization": (
            f"Bearer "
            f"{employee_login.json()['access_token']}"
        )
    }

    # ============================================================
    # Submit Annual Leave Including Weekend
    # ============================================================

    # Calendar:
    #
    # Friday     21 Aug 2026
    # Saturday   22 Aug 2026
    # Sunday     23 Aug 2026
    # Monday     24 Aug 2026
    #
    # Backend must store/count only:
    #
    # Friday
    # Monday
    #
    # total_days = 2
    # ------------------------------------------------------------

    annual_leave = client.post(
        "/api/v1/leave-requests",
        headers=employee_headers,
        json={
            "leave_type": "annual_leave",
            "dates": [
                "2026-08-21",
                "2026-08-22",
                "2026-08-23",
                "2026-08-24",
            ],
            "reason": (
                "Annual leave integration test"
            ),
        },
    )

    assert (
        annual_leave.status_code
        == 201
    )

    annual_body = (
        annual_leave.json()
    )

    annual_leave_id = (
        annual_body["id"]
    )

    assert (
        annual_body["leave_type"]
        == "annual_leave"
    )

    assert (
        annual_body["status"]
        == "pending"
    )

    assert (
        annual_body["certificate_status"]
        == "not_required"
    )

    assert (
        annual_body["start_date"]
        == "2026-08-21"
    )

    assert (
        annual_body["end_date"]
        == "2026-08-24"
    )

    assert (
        annual_body["total_days"]
        == 2
    )

    stored_dates = [
        item["leave_date"]
        for item in annual_body["dates"]
    ]

    assert stored_dates == [
        "2026-08-21",
        "2026-08-24",
    ]

    assert (
        "2026-08-22"
        not in stored_dates
    )

    assert (
        "2026-08-23"
        not in stored_dates
    )

    # ============================================================
    # Duplicate Active Leave Date Must Be Rejected
    # ============================================================

    duplicate_leave = client.post(
        "/api/v1/leave-requests",
        headers=employee_headers,
        json={
            "leave_type": "casual_leave",
            "dates": [
                "2026-08-21",
            ],
            "reason": (
                "This conflicts with the "
                "existing annual leave"
            ),
        },
    )

    assert (
        duplicate_leave.status_code
        == 409
    )

    # ============================================================
    # My Leave Requests
    # ============================================================

    my_leave_requests = client.get(
        "/api/v1/leave-requests",
        headers=employee_headers,
    )

    assert (
        my_leave_requests.status_code
        == 200
    )

    my_leave_body = (
        my_leave_requests.json()
    )

    assert "items" in my_leave_body

    assert "has_more" in my_leave_body

    assert "next_cursor_id" in my_leave_body

    assert any(
        item["id"]
        == annual_leave_id
        for item in my_leave_body["items"]
    )

    # ============================================================
    # My Leave Request Detail
    # ============================================================

    annual_detail = client.get(
        (
            "/api/v1/leave-requests/"
            f"{annual_leave_id}"
        ),
        headers=employee_headers,
    )

    assert (
        annual_detail.status_code
        == 200
    )

    assert (
        annual_detail.json()["id"]
        == annual_leave_id
    )

    assert (
        annual_detail.json()["total_days"]
        == 2
    )

    # ============================================================
    # Cancel Pending Leave
    # ============================================================

    cancel_annual = client.patch(
        (
            "/api/v1/leave-requests/"
            f"{annual_leave_id}/cancel"
        ),
        headers=employee_headers,
        json={
            "reason": (
                "Integration test cancellation"
            ),
        },
    )

    assert (
        cancel_annual.status_code
        == 200
    )

    assert (
        cancel_annual.json()["status"]
        == "cancelled"
    )

    assert (
        cancel_annual.json()["cancelled_at"]
        is not None
    )

    # ============================================================
    # Cancelled Leave Must No Longer Block The Date
    # ============================================================

    replacement_leave = client.post(
        "/api/v1/leave-requests",
        headers=employee_headers,
        json={
            "leave_type": "casual_leave",
            "dates": [
                "2026-08-21",
            ],
            "reason": (
                "Replacement request after "
                "cancellation"
            ),
        },
    )

    assert (
        replacement_leave.status_code
        == 201
    )

    replacement_leave_id = (
        replacement_leave.json()["id"]
    )

    assert (
        replacement_leave.json()["status"]
        == "pending"
    )

    assert (
        replacement_leave.json()["total_days"]
        == 1
    )

    # ============================================================
    # Submit Sick Leave
    # ============================================================

    sick_leave = client.post(
        "/api/v1/leave-requests",
        headers=employee_headers,
        json={
            "leave_type": "sick_leave",
            "dates": [
                "2026-08-25",
            ],
            "reason": (
                "Medical leave integration test"
            ),
        },
    )

    assert (
        sick_leave.status_code
        == 201
    )

    sick_leave_body = (
        sick_leave.json()
    )

    sick_leave_id = (
        sick_leave_body["id"]
    )

    assert (
        sick_leave_body["status"]
        == "pending"
    )

    assert (
        sick_leave_body[
            "certificate_status"
        ]
        == "pending"
    )

    assert (
        sick_leave_body["attachments"]
        == []
    )

    # ============================================================
    # Upload Doctor Certificate Later
    # ============================================================

    certificate_bytes = (
        b"\xff\xd8\xff"
        b"AMPEC-REGISTER-TEST-CERTIFICATE"
        b"\xff\xd9"
    )

    certificate_upload = client.post(
        (
            "/api/v1/leave-requests/"
            f"{sick_leave_id}/certificate"
        ),
        headers=employee_headers,
        files={
            "file": (
                "doctor-certificate.jpg",
                certificate_bytes,
                "image/jpeg",
            )
        },
    )

    assert (
        certificate_upload.status_code
        == 201
    )

    certificate_body = (
        certificate_upload.json()
    )

    assert (
        certificate_body["success"]
        is True
    )

    assert (
        certificate_body[
            "certificate_status"
        ]
        == "uploaded"
    )

    attachment = (
        certificate_body["attachment"]
    )

    attachment_id = (
        attachment["id"]
    )

    assert (
        attachment["leave_request_id"]
        == sick_leave_id
    )

    assert (
        attachment["attachment_type"]
        == "medical_certificate"
    )

    assert (
        attachment["original_file_name"]
        == "doctor-certificate.jpg"
    )

    assert (
        attachment["content_type"]
        == "image/jpeg"
    )

    assert (
        attachment["file_size_bytes"]
        == len(
            certificate_bytes
        )
    )

    # ============================================================
    # Sick Leave Detail Must Show Uploaded Certificate
    # ============================================================

    sick_detail = client.get(
        (
            "/api/v1/leave-requests/"
            f"{sick_leave_id}"
        ),
        headers=employee_headers,
    )

    assert (
        sick_detail.status_code
        == 200
    )

    assert (
        sick_detail.json()[
            "certificate_status"
        ]
        == "uploaded"
    )

    assert any(
        item["id"]
        == attachment_id
        for item in sick_detail.json()[
            "attachments"
        ]
    )

    # ============================================================
    # Employee Can Securely View Own Certificate
    # ============================================================

    employee_certificate = client.get(
        (
            "/api/v1/leave-requests/"
            f"{sick_leave_id}/attachments/"
            f"{attachment_id}"
        ),
        headers=employee_headers,
    )

    assert (
        employee_certificate.status_code
        == 200
    )

    assert (
        employee_certificate.content
        == certificate_bytes
    )

    assert (
        employee_certificate.headers[
            "content-type"
        ].startswith(
            "image/jpeg"
        )
    )

    # ============================================================
    # Employee Must Not Access Admin Leave Management
    # ============================================================

    employee_admin_attempt = client.get(
        "/api/v1/admin/leave-requests",
        headers=employee_headers,
    )

    assert (
        employee_admin_attempt.status_code
        == 403
    )

    # ============================================================
    # Employee Must Not Access Admin Leave Calendar
    # ============================================================

    employee_calendar_attempt = client.get(
        (
            "/api/v1/admin/leave-calendar"
            "?start_date=2026-08-01"
            "&end_date=2026-08-31"
        ),
        headers=employee_headers,
    )

    assert (
        employee_calendar_attempt.status_code
        == 403
    )

    # ============================================================
    # Dashboard Pending Leave Notification Count
    # ============================================================

    dashboard_before_review = client.get(
        "/api/v1/admin/dashboard",
        headers=admin_headers,
    )

    assert (
        dashboard_before_review.status_code
        == 200
    )

    pending_before_review = (
        dashboard_before_review.json()[
            "pending_leave_requests"
        ]
    )

    assert (
        pending_before_review
        >= 2
    )

    # ============================================================
    # Admin - List Pending Leave Requests
    # ============================================================

    admin_pending = client.get(
        (
            "/api/v1/admin/leave-requests"
            "?status=pending"
        ),
        headers=admin_headers,
    )

    assert (
        admin_pending.status_code
        == 200
    )

    admin_pending_body = (
        admin_pending.json()
    )

    assert any(
        item["id"]
        == sick_leave_id
        for item in admin_pending_body[
            "items"
        ]
    )

    assert any(
        item["id"]
        == replacement_leave_id
        for item in admin_pending_body[
            "items"
        ]
    )

    # ============================================================
    # Admin - Leave Request Detail
    # ============================================================

    admin_sick_detail = client.get(
        (
            "/api/v1/admin/leave-requests/"
            f"{sick_leave_id}"
        ),
        headers=admin_headers,
    )

    assert (
        admin_sick_detail.status_code
        == 200
    )

    assert (
        admin_sick_detail.json()["id"]
        == sick_leave_id
    )

    assert (
        admin_sick_detail.json()[
            "certificate_status"
        ]
        == "uploaded"
    )

    assert (
        admin_sick_detail.json()[
            "applicant"
        ]["username"]
        == "leave-integration-employee"
    )

    # ============================================================
    # Admin Can Securely View Doctor Certificate
    # ============================================================

    admin_certificate = client.get(
        (
            "/api/v1/admin/leave-requests/"
            f"{sick_leave_id}/attachments/"
            f"{attachment_id}"
        ),
        headers=admin_headers,
    )

    assert (
        admin_certificate.status_code
        == 200
    )

    assert (
        admin_certificate.content
        == certificate_bytes
    )

    # ============================================================
    # Admin Approves Sick Leave
    # ============================================================

    approve_sick = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{sick_leave_id}/approve"
        ),
        headers=admin_headers,
        json={
            "note": (
                "Certificate reviewed and "
                "leave approved"
            ),
        },
    )

    assert (
        approve_sick.status_code
        == 200
    )

    approved_body = (
        approve_sick.json()
    )

    assert (
        approved_body["status"]
        == "approved"
    )

    assert (
        approved_body[
            "approved_by_user_id"
        ]
        is not None
    )

    assert (
        approved_body["approved_at"]
        is not None
    )

    assert (
        approved_body[
            "certificate_status"
        ]
        == "uploaded"
    )

    # ============================================================
    # Approved Request Cannot Be Approved Again
    # ============================================================

    approve_again = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{sick_leave_id}/approve"
        ),
        headers=admin_headers,
        json={
            "note": "Duplicate approval attempt",
        },
    )

    assert (
        approve_again.status_code
        == 409
    )

    # ============================================================
    # Admin Rejects Another Pending Leave Request
    # ============================================================

    reject_replacement = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{replacement_leave_id}/reject"
        ),
        headers=admin_headers,
        json={
            "reason": (
                "Integration test rejection"
            ),
        },
    )

    assert (
        reject_replacement.status_code
        == 200
    )

    rejected_body = (
        reject_replacement.json()
    )

    assert (
        rejected_body["status"]
        == "rejected"
    )

    assert (
        rejected_body[
            "rejected_by_user_id"
        ]
        is not None
    )

    assert (
        rejected_body["rejected_at"]
        is not None
    )

    assert (
        rejected_body[
            "rejection_reason"
        ]
        == "Integration test rejection"
    )

    # ============================================================
    # Dashboard Pending Count Must Decrease After Review
    # ============================================================

    dashboard_after_review = client.get(
        "/api/v1/admin/dashboard",
        headers=admin_headers,
    )

    assert (
        dashboard_after_review.status_code
        == 200
    )

    pending_after_review = (
        dashboard_after_review.json()[
            "pending_leave_requests"
        ]
    )

    assert (
        pending_after_review
        == pending_before_review - 2
    )

    # ============================================================
    # Admin Leave Calendar - Approved Leave Only
    # ============================================================

    leave_calendar = client.get(
        (
            "/api/v1/admin/leave-calendar"
            "?start_date=2026-08-01"
            "&end_date=2026-08-31"
        ),
        headers=admin_headers,
    )

    assert (
        leave_calendar.status_code
        == 200
    )

    leave_calendar_body = (
        leave_calendar.json()
    )

    assert (
        leave_calendar_body["start_date"]
        == "2026-08-01"
    )

    assert (
        leave_calendar_body["end_date"]
        == "2026-08-31"
    )

    assert isinstance(
        leave_calendar_body["items"],
        list,
    )

    sick_calendar_items = [
        item
        for item
        in leave_calendar_body["items"]
        if (
            item["leave_request_id"]
            == sick_leave_id
        )
    ]

    assert len(
        sick_calendar_items
    ) == 1

    sick_calendar_item = (
        sick_calendar_items[0]
    )

    assert (
        sick_calendar_item["leave_date"]
        == "2026-08-25"
    )

    assert (
        sick_calendar_item["user_id"]
        == approved_body["user_id"]
    )

    assert (
        sick_calendar_item["employee_no"]
        == "LEAVE-INTEGRATION-E001"
    )

    assert (
        sick_calendar_item["username"]
        == "leave-integration-employee"
    )

    assert (
        sick_calendar_item["full_name"]
        == "Leave Integration Employee"
    )

    assert (
        sick_calendar_item["department"]
        == "Production"
    )

    assert (
        sick_calendar_item["position"]
        == "Operator"
    )

    assert (
        sick_calendar_item["leave_type"]
        == "sick_leave"
    )

    assert (
        sick_calendar_item["other_leave_type"]
        is None
    )

    assert (
        sick_calendar_item["start_date"]
        == "2026-08-25"
    )

    assert (
        sick_calendar_item["end_date"]
        == "2026-08-25"
    )

    assert (
        sick_calendar_item["total_days"]
        == 1
    )

    assert not any(
        item["leave_request_id"]
        == annual_leave_id
        for item
        in leave_calendar_body["items"]
    )

    assert not any(
        item["leave_request_id"]
        == replacement_leave_id
        for item
        in leave_calendar_body["items"]
    )

    # ============================================================
    # Leave Calendar - Invalid Date Order
    # ============================================================

    invalid_calendar_range = client.get(
        (
            "/api/v1/admin/leave-calendar"
            "?start_date=2026-08-31"
            "&end_date=2026-08-01"
        ),
        headers=admin_headers,
    )

    assert (
        invalid_calendar_range.status_code
        == 422
    )

    # ============================================================
    # Leave Calendar - Maximum 366 Days
    # ============================================================

    oversized_calendar_range = client.get(
        (
            "/api/v1/admin/leave-calendar"
            "?start_date=2026-01-01"
            "&end_date=2027-01-02"
        ),
        headers=admin_headers,
    )

    assert (
        oversized_calendar_range.status_code
        == 422
    )

    # ============================================================
    # Final Employee Leave History
    # ============================================================

    final_leave_list = client.get(
        "/api/v1/leave-requests",
        headers=employee_headers,
    )

    assert (
        final_leave_list.status_code
        == 200
    )

    final_items = (
        final_leave_list.json()["items"]
    )

    final_by_id = {
        item["id"]: item
        for item in final_items
    }

    assert (
        final_by_id[
            annual_leave_id
        ]["status"]
        == "cancelled"
    )

    assert (
        final_by_id[
            sick_leave_id
        ]["status"]
        == "approved"
    )

    assert (
        final_by_id[
            replacement_leave_id
        ]["status"]
        == "rejected"
    )




def test_admin_dashboard_leave_calendar_permissions() -> None:
    # ============================================================
    # Database Setup
    # ============================================================

    Base.metadata.create_all(
        engine
    )

    unique_suffix = (
        datetime.now(UTC)
        .strftime("%Y%m%d%H%M%S%f")
    )

    admin_username = (
        f"admin-view-rbac-admin-{unique_suffix}"
    )

    operator_username = (
        f"admin-view-rbac-operator-{unique_suffix}"
    )

    employee_username = (
        f"admin-view-rbac-employee-{unique_suffix}"
    )

    admin_password = (
        "Admin-view-rbac-admin-123"
    )

    operator_password = (
        "Admin-view-rbac-operator-123"
    )

    employee_password = (
        "Admin-view-rbac-employee-123"
    )

    with SessionLocal() as db:
        admin = User(
            employee_no=(
                f"ADMIN-VIEW-RBAC-A-{unique_suffix}"
            ),
            username=admin_username,
            full_name=(
                "Admin View RBAC Admin"
            ),
            department="Management",
            position="Administrator",
            access_page="admin",
            password_hash=hash_password(
                admin_password
            ),
            role="admin",
            is_active=True,
        )

        operator = User(
            employee_no=(
                f"ADMIN-VIEW-RBAC-O-{unique_suffix}"
            ),
            username=operator_username,
            full_name=(
                "Admin View RBAC Operator"
            ),
            department="Operations",
            position="Operator",
            access_page="employee",
            password_hash=hash_password(
                operator_password
            ),
            role="operator",
            is_active=True,
        )

        # --------------------------------------------------------
        # access_page=admin is deliberate.
        #
        # The employee must still be denied because access_page is
        # frontend/UI state only and is not backend authorization.
        # --------------------------------------------------------

        employee = User(
            employee_no=(
                f"ADMIN-VIEW-RBAC-E-{unique_suffix}"
            ),
            username=employee_username,
            full_name=(
                "Admin View RBAC Employee"
            ),
            department="Production",
            position="Technician",
            access_page="admin",
            password_hash=hash_password(
                employee_password
            ),
            role="employee",
            is_active=True,
        )

        db.add(admin)
        db.add(operator)
        db.add(employee)
        db.flush()

        # --------------------------------------------------------
        # SQLite create_all() does not apply Alembic seed rows.
        #
        # Deterministic permission model for this test:
        #
        # operator -> dashboard.view + leave.view
        # employee -> neither permission
        # --------------------------------------------------------

        permission_definitions = {
            "dashboard.view": (
                "View Dashboard",
                "View the administrator dashboard.",
            ),
            "leave.view": (
                "View Leave Management",
                "View administrative Leave Management records.",
            ),
        }

        permissions_by_code = {}

        for code, (
            name,
            description,
        ) in permission_definitions.items():
            permission = (
                db.query(Permission)
                .filter(
                    Permission.code == code
                )
                .first()
            )

            if permission is None:
                permission = Permission(
                    code=code,
                    name=name,
                    description=description,
                )

                db.add(permission)
                db.flush()

            permissions_by_code[code] = permission

        permission_ids = {
            permission.id
            for permission
            in permissions_by_code.values()
        }

        (
            db.query(RolePermission)
            .filter(
                RolePermission.role.in_(
                    {
                        "operator",
                        "employee",
                    }
                ),
                RolePermission.permission_id.in_(
                    permission_ids
                ),
            )
            .delete(
                synchronize_session=False
            )
        )

        for code in {
            "dashboard.view",
            "leave.view",
        }:
            db.add(
                RolePermission(
                    role="operator",
                    permission_id=(
                        permissions_by_code[
                            code
                        ].id
                    ),
                )
            )

        db.commit()

    client = TestClient(
        app
    )

    # ============================================================
    # Login
    # ============================================================

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": admin_username,
            "password": admin_password,
        },
    )

    assert (
        admin_login.status_code
        == 200
    )

    admin_headers = {
        "Authorization": (
            f"Bearer "
            f"{admin_login.json()['access_token']}"
        )
    }

    operator_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": operator_username,
            "password": operator_password,
        },
    )

    assert (
        operator_login.status_code
        == 200
    )

    operator_headers = {
        "Authorization": (
            f"Bearer "
            f"{operator_login.json()['access_token']}"
        )
    }

    employee_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": employee_username,
            "password": employee_password,
        },
    )

    assert (
        employee_login.status_code
        == 200
    )

    employee_headers = {
        "Authorization": (
            f"Bearer "
            f"{employee_login.json()['access_token']}"
        )
    }

    employee_me = client.get(
        "/api/v1/auth/me",
        headers=employee_headers,
    )

    assert (
        employee_me.status_code
        == 200
    )

    assert (
        employee_me.json()["role"]
        == "employee"
    )

    assert (
        employee_me.json()["access_page"]
        == "admin"
    )

    # ============================================================
    # Admin Can View Dashboard
    # ============================================================

    admin_dashboard = client.get(
        "/api/v1/admin/dashboard",
        headers=admin_headers,
    )

    assert (
        admin_dashboard.status_code
        == 200
    )

    assert (
        "business_date"
        in admin_dashboard.json()
    )

    # ============================================================
    # Operator With dashboard.view Can View Dashboard
    # ============================================================

    operator_dashboard = client.get(
        "/api/v1/admin/dashboard",
        headers=operator_headers,
    )

    assert (
        operator_dashboard.status_code
        == 200
    )

    assert (
        "today_attendance"
        in operator_dashboard.json()
    )

    # ============================================================
    # Employee Cannot View Dashboard
    #
    # access_page=admin must not bypass dashboard.view.
    # ============================================================

    employee_dashboard = client.get(
        "/api/v1/admin/dashboard",
        headers=employee_headers,
    )

    assert (
        employee_dashboard.status_code
        == 403
    )

    # ============================================================
    # Admin Can View Leave Calendar
    # ============================================================

    admin_leave_calendar = client.get(
        (
            "/api/v1/admin/leave-calendar"
            "?start_date=2099-12-01"
            "&end_date=2099-12-31"
        ),
        headers=admin_headers,
    )

    assert (
        admin_leave_calendar.status_code
        == 200
    )

    assert (
        admin_leave_calendar.json()[
            "start_date"
        ]
        == "2099-12-01"
    )

    assert (
        admin_leave_calendar.json()[
            "end_date"
        ]
        == "2099-12-31"
    )

    # ============================================================
    # Operator With leave.view Can View Leave Calendar
    # ============================================================

    operator_leave_calendar = client.get(
        (
            "/api/v1/admin/leave-calendar"
            "?start_date=2099-12-01"
            "&end_date=2099-12-31"
        ),
        headers=operator_headers,
    )

    assert (
        operator_leave_calendar.status_code
        == 200
    )

    assert isinstance(
        operator_leave_calendar.json()[
            "items"
        ],
        list,
    )

    # ============================================================
    # Employee Cannot View Leave Calendar
    #
    # access_page=admin must not bypass leave.view.
    # ============================================================

    employee_leave_calendar = client.get(
        (
            "/api/v1/admin/leave-calendar"
            "?start_date=2099-12-01"
            "&end_date=2099-12-31"
        ),
        headers=employee_headers,
    )

    assert (
        employee_leave_calendar.status_code
        == 403
    )

def test_admin_shift_management_permissions() -> None:
    # ============================================================
    # Database Setup
    # ============================================================

    Base.metadata.create_all(
        engine
    )

    unique_suffix = (
        datetime.now(UTC)
        .strftime("%Y%m%d%H%M%S%f")
    )

    admin_username = (
        f"shift-rbac-admin-{unique_suffix}"
    )

    operator_username = (
        f"shift-rbac-operator-{unique_suffix}"
    )

    employee_username = (
        f"shift-rbac-employee-{unique_suffix}"
    )

    admin_password = (
        "Shift-rbac-admin-123"
    )

    operator_password = (
        "Shift-rbac-operator-123"
    )

    employee_password = (
        "Shift-rbac-employee-123"
    )

    with SessionLocal() as db:
        admin = User(
            employee_no=(
                f"SHIFT-RBAC-ADMIN-{unique_suffix}"
            ),
            username=admin_username,
            full_name=(
                "Shift RBAC Admin"
            ),
            department="Management",
            position="Administrator",
            access_page="admin",
            password_hash=hash_password(
                admin_password
            ),
            role="admin",
            is_active=True,
        )

        # --------------------------------------------------------
        # access_page=admin is intentional.
        #
        # It must not grant any backend Shift manage permission.
        # --------------------------------------------------------

        operator = User(
            employee_no=(
                f"SHIFT-RBAC-OP-{unique_suffix}"
            ),
            username=operator_username,
            full_name=(
                "Shift RBAC Operator"
            ),
            department="Operations",
            position="Operator",
            access_page="admin",
            password_hash=hash_password(
                operator_password
            ),
            role="operator",
            is_active=True,
        )

        employee = User(
            employee_no=(
                f"SHIFT-RBAC-E-{unique_suffix}"
            ),
            username=employee_username,
            full_name=(
                "Shift RBAC Employee"
            ),
            department="Production",
            position="Technician",
            access_page="employee",
            password_hash=hash_password(
                employee_password
            ),
            role="employee",
            is_active=True,
        )

        db.add(admin)
        db.add(operator)
        db.add(employee)
        db.flush()

        employee_id = employee.id

        # --------------------------------------------------------
        # SQLite integration tests use Base.metadata.create_all(),
        # so Alembic seed rows are not guaranteed.
        #
        # Make the permission model deterministic:
        #
        # operator:
        #   shifts.view
        #   shift_assignments.view
        #   shift_overrides.view
        #   shift_roster.view
        #
        # operator has NO matching manage permissions.
        # employee has NO administrative Shift permissions.
        # --------------------------------------------------------

        permission_definitions = {
            "shifts.view": (
                "View Shifts",
                "View Shift definitions.",
            ),
            "shifts.manage": (
                "Manage Shifts",
                "Create, update and delete Shift definitions.",
            ),
            "shift_assignments.view": (
                "View Shift Assignments",
                "View Shift Assignments.",
            ),
            "shift_assignments.manage": (
                "Manage Shift Assignments",
                "Create, update and delete Shift Assignments.",
            ),
            "shift_overrides.view": (
                "View Shift Overrides",
                "View Shift Day Overrides.",
            ),
            "shift_overrides.manage": (
                "Manage Shift Overrides",
                "Create, update and delete Shift Day Overrides.",
            ),
            "shift_roster.view": (
                "View Shift Roster",
                "View the weekly Shift roster.",
            ),
        }

        permissions_by_code = {}

        for code, (
            name,
            description,
        ) in permission_definitions.items():
            permission = (
                db.query(Permission)
                .filter(
                    Permission.code == code
                )
                .first()
            )

            if permission is None:
                permission = Permission(
                    code=code,
                    name=name,
                    description=description,
                )

                db.add(permission)
                db.flush()

            permissions_by_code[code] = permission

        permission_ids = {
            permission.id
            for permission
            in permissions_by_code.values()
        }

        (
            db.query(RolePermission)
            .filter(
                RolePermission.role.in_(
                    {
                        "operator",
                        "employee",
                    }
                ),
                RolePermission.permission_id.in_(
                    permission_ids
                ),
            )
            .delete(
                synchronize_session=False
            )
        )

        operator_view_permissions = {
            "shifts.view",
            "shift_assignments.view",
            "shift_overrides.view",
            "shift_roster.view",
        }

        for code in operator_view_permissions:
            db.add(
                RolePermission(
                    role="operator",
                    permission_id=(
                        permissions_by_code[
                            code
                        ].id
                    ),
                )
            )

        db.commit()

    client = TestClient(
        app
    )

    # ============================================================
    # Login
    # ============================================================

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": admin_username,
            "password": admin_password,
        },
    )

    assert (
        admin_login.status_code
        == 200
    )

    admin_headers = {
        "Authorization": (
            f"Bearer "
            f"{admin_login.json()['access_token']}"
        )
    }

    operator_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": operator_username,
            "password": operator_password,
        },
    )

    assert (
        operator_login.status_code
        == 200
    )

    operator_headers = {
        "Authorization": (
            f"Bearer "
            f"{operator_login.json()['access_token']}"
        )
    }

    employee_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": employee_username,
            "password": employee_password,
        },
    )

    assert (
        employee_login.status_code
        == 200
    )

    employee_headers = {
        "Authorization": (
            f"Bearer "
            f"{employee_login.json()['access_token']}"
        )
    }

    # ============================================================
    # access_page=admin Must Not Change Backend Authorization
    # ============================================================

    operator_me = client.get(
        "/api/v1/auth/me",
        headers=operator_headers,
    )

    assert (
        operator_me.status_code
        == 200
    )

    assert (
        operator_me.json()["role"]
        == "operator"
    )

    assert (
        operator_me.json()["access_page"]
        == "admin"
    )

    # ============================================================
    # Admin Creates Shift
    # ============================================================

    admin_create_shift = client.post(
        "/api/v1/admin/shifts",
        headers=admin_headers,
        json={
            "start_time": "09:00:00",
            "end_time": "17:00:00",
            "break_minutes": 30,
            "description": (
                "Shift RBAC test shift"
            ),
        },
    )

    assert (
        admin_create_shift.status_code
        == 201
    )

    shift_id = (
        admin_create_shift.json()["id"]
    )

    # ============================================================
    # Admin Creates Assignment
    # ============================================================

    admin_create_assignment = client.post(
        "/api/v1/admin/shift-assignments",
        headers=admin_headers,
        json={
            "user_id": employee_id,
            "shift_id": shift_id,
            "effective_from": "2099-11-02",
            "effective_to": "2099-11-08",
            "monday_on": True,
            "tuesday_on": True,
            "wednesday_on": True,
            "thursday_on": True,
            "friday_on": True,
            "saturday_on": False,
            "sunday_on": False,
        },
    )

    assert (
        admin_create_assignment.status_code
        == 201
    )

    assignment_id = (
        admin_create_assignment.json()["id"]
    )

    # ============================================================
    # Admin Creates Day Override
    # ============================================================

    admin_create_override = client.post(
        "/api/v1/admin/shift-overrides",
        headers=admin_headers,
        json={
            "user_id": employee_id,
            "override_date": "2099-11-07",
            "override_type": "on",
            "shift_id": shift_id,
            "reason": (
                "Shift RBAC Saturday override"
            ),
        },
    )

    assert (
        admin_create_override.status_code
        == 201
    )

    override_id = (
        admin_create_override.json()["id"]
    )

    # ============================================================
    # Operator With shifts.view Can View Shifts
    # ============================================================

    operator_shift_list = client.get(
        "/api/v1/admin/shifts?limit=100",
        headers=operator_headers,
    )

    assert (
        operator_shift_list.status_code
        == 200
    )

    assert any(
        item["id"] == shift_id
        for item
        in operator_shift_list.json()["items"]
    )

    operator_shift_detail = client.get(
        (
            "/api/v1/admin/shifts/"
            f"{shift_id}"
        ),
        headers=operator_headers,
    )

    assert (
        operator_shift_detail.status_code
        == 200
    )

    # ============================================================
    # Operator With shift_assignments.view Can View Assignments
    # ============================================================

    operator_assignment_list = client.get(
        (
            "/api/v1/admin/shift-assignments"
            f"?user_id={employee_id}"
            "&limit=100"
        ),
        headers=operator_headers,
    )

    assert (
        operator_assignment_list.status_code
        == 200
    )

    assert any(
        item["id"] == assignment_id
        for item
        in operator_assignment_list
        .json()["items"]
    )

    operator_assignment_detail = client.get(
        (
            "/api/v1/admin/shift-assignments/"
            f"{assignment_id}"
        ),
        headers=operator_headers,
    )

    assert (
        operator_assignment_detail.status_code
        == 200
    )

    # ============================================================
    # Operator With shift_overrides.view Can View Overrides
    # ============================================================

    operator_override_list = client.get(
        (
            "/api/v1/admin/shift-overrides"
            f"?user_id={employee_id}"
            "&start_date=2099-11-02"
            "&end_date=2099-11-08"
            "&limit=100"
        ),
        headers=operator_headers,
    )

    assert (
        operator_override_list.status_code
        == 200
    )

    assert any(
        item["id"] == override_id
        for item
        in operator_override_list
        .json()["items"]
    )

    operator_override_detail = client.get(
        (
            "/api/v1/admin/shift-overrides/"
            f"{override_id}"
        ),
        headers=operator_headers,
    )

    assert (
        operator_override_detail.status_code
        == 200
    )

    # ============================================================
    # Operator With shift_roster.view Can View Weekly Roster
    # ============================================================

    operator_roster = client.get(
        (
            "/api/v1/admin/shift-roster"
            "?week_start=2099-11-05"
        ),
        headers=operator_headers,
    )

    assert (
        operator_roster.status_code
        == 200
    )

    assert (
        operator_roster.json()["week_start"]
        == "2099-11-02"
    )

    assert any(
        item["user_id"] == employee_id
        for item
        in operator_roster.json()["operators"]
    )

    # ============================================================
    # Employee Has No Shift View Permissions
    # ============================================================

    employee_shift_list = client.get(
        "/api/v1/admin/shifts",
        headers=employee_headers,
    )

    assert (
        employee_shift_list.status_code
        == 403
    )

    employee_assignment_list = client.get(
        "/api/v1/admin/shift-assignments",
        headers=employee_headers,
    )

    assert (
        employee_assignment_list.status_code
        == 403
    )

    employee_override_list = client.get(
        "/api/v1/admin/shift-overrides",
        headers=employee_headers,
    )

    assert (
        employee_override_list.status_code
        == 403
    )

    employee_roster = client.get(
        (
            "/api/v1/admin/shift-roster"
            "?week_start=2099-11-05"
        ),
        headers=employee_headers,
    )

    assert (
        employee_roster.status_code
        == 403
    )

    # ============================================================
    # Operator Cannot Manage Shifts Without shifts.manage
    #
    # access_page=admin must not bypass this permission.
    # ============================================================

    operator_create_shift = client.post(
        "/api/v1/admin/shifts",
        headers=operator_headers,
        json={
            "start_time": "10:00:00",
            "end_time": "18:00:00",
            "break_minutes": 30,
            "description": (
                "Unauthorized operator Shift create"
            ),
        },
    )

    assert (
        operator_create_shift.status_code
        == 403
    )

    operator_update_shift = client.patch(
        (
            "/api/v1/admin/shifts/"
            f"{shift_id}"
        ),
        headers=operator_headers,
        json={
            "break_minutes": 45,
        },
    )

    assert (
        operator_update_shift.status_code
        == 403
    )

    operator_delete_shift = client.delete(
        (
            "/api/v1/admin/shifts/"
            f"{shift_id}"
        ),
        headers=operator_headers,
    )

    assert (
        operator_delete_shift.status_code
        == 403
    )

    # ============================================================
    # Operator Cannot Manage Assignments Without
    # shift_assignments.manage
    # ============================================================

    operator_create_assignment = client.post(
        "/api/v1/admin/shift-assignments",
        headers=operator_headers,
        json={
            "user_id": employee_id,
            "shift_id": shift_id,
            "effective_from": "2100-01-04",
            "effective_to": "2100-01-10",
            "monday_on": True,
            "tuesday_on": True,
            "wednesday_on": True,
            "thursday_on": True,
            "friday_on": True,
            "saturday_on": False,
            "sunday_on": False,
        },
    )

    assert (
        operator_create_assignment.status_code
        == 403
    )

    operator_update_assignment = client.patch(
        (
            "/api/v1/admin/shift-assignments/"
            f"{assignment_id}"
        ),
        headers=operator_headers,
        json={
            "sunday_on": True,
        },
    )

    assert (
        operator_update_assignment.status_code
        == 403
    )

    operator_delete_assignment = client.delete(
        (
            "/api/v1/admin/shift-assignments/"
            f"{assignment_id}"
        ),
        headers=operator_headers,
    )

    assert (
        operator_delete_assignment.status_code
        == 403
    )

    # ============================================================
    # Operator Cannot Manage Overrides Without
    # shift_overrides.manage
    # ============================================================

    operator_create_override = client.post(
        "/api/v1/admin/shift-overrides",
        headers=operator_headers,
        json={
            "user_id": employee_id,
            "override_date": "2099-11-08",
            "override_type": "off",
            "shift_id": None,
            "reason": (
                "Unauthorized operator override create"
            ),
        },
    )

    assert (
        operator_create_override.status_code
        == 403
    )

    operator_update_override = client.patch(
        (
            "/api/v1/admin/shift-overrides/"
            f"{override_id}"
        ),
        headers=operator_headers,
        json={
            "reason": (
                "Unauthorized operator override update"
            ),
        },
    )

    assert (
        operator_update_override.status_code
        == 403
    )

    operator_delete_override = client.delete(
        (
            "/api/v1/admin/shift-overrides/"
            f"{override_id}"
        ),
        headers=operator_headers,
    )

    assert (
        operator_delete_override.status_code
        == 403
    )

    # ============================================================
    # Employee Cannot Manage Shift Administration
    # ============================================================

    employee_create_shift = client.post(
        "/api/v1/admin/shifts",
        headers=employee_headers,
        json={
            "start_time": "11:00:00",
            "end_time": "19:00:00",
            "break_minutes": 30,
        },
    )

    assert (
        employee_create_shift.status_code
        == 403
    )

    employee_update_assignment = client.patch(
        (
            "/api/v1/admin/shift-assignments/"
            f"{assignment_id}"
        ),
        headers=employee_headers,
        json={
            "friday_on": False,
        },
    )

    assert (
        employee_update_assignment.status_code
        == 403
    )

    employee_delete_override = client.delete(
        (
            "/api/v1/admin/shift-overrides/"
            f"{override_id}"
        ),
        headers=employee_headers,
    )

    assert (
        employee_delete_override.status_code
        == 403
    )

def test_shift_management_flow() -> None:
    # ============================================================
    # Database Setup
    # ============================================================

    Base.metadata.create_all(
        engine
    )

    # ------------------------------------------------------------
    # Use unique test identities on every run so this test is safe
    # even when the local integration database is persistent.
    # ------------------------------------------------------------

    unique_suffix = (
        datetime.now(UTC)
        .strftime("%Y%m%d%H%M%S%f")
    )

    admin_username = (
        f"shift-admin-{unique_suffix}"
    )

    employee_username = (
        f"shift-employee-{unique_suffix}"
    )

    admin_password = (
        "Shift-integration-admin-123"
    )

    employee_password = (
        "Shift-integration-employee-123"
    )

    with SessionLocal() as db:
        admin = User(
            employee_no=(
                f"SHIFT-ADMIN-{unique_suffix}"
            ),
            username=admin_username,
            full_name=(
                "Shift Integration Admin"
            ),
            department="Management",
            position="Administrator",
            access_page="admin",
            password_hash=hash_password(
                admin_password
            ),
            role="admin",
            is_active=True,
        )

        employee = User(
            employee_no=(
                f"SHIFT-E-{unique_suffix}"
            ),
            username=employee_username,
            full_name=(
                "Shift Integration Operator"
            ),
            department="Production",
            position="Operator",
            access_page="employee",
            password_hash=hash_password(
                employee_password
            ),
            role="employee",
            is_active=True,
        )

        db.add(
            admin
        )

        db.add(
            employee
        )

        db.commit()

    client = TestClient(
        app
    )

    # ============================================================
    # Admin Login
    # ============================================================

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": admin_username,
            "password": admin_password,
        },
    )

    assert (
        admin_login.status_code
        == 200
    )

    admin_headers = {
        "Authorization": (
            f"Bearer "
            f"{admin_login.json()['access_token']}"
        )
    }

    # ============================================================
    # Employee Login
    # ============================================================

    employee_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": employee_username,
            "password": employee_password,
        },
    )

    assert (
        employee_login.status_code
        == 200
    )

    employee_headers = {
        "Authorization": (
            f"Bearer "
            f"{employee_login.json()['access_token']}"
        )
    }

    employee_me = client.get(
        "/api/v1/auth/me",
        headers=employee_headers,
    )

    assert (
        employee_me.status_code
        == 200
    )

    employee_id = (
        employee_me.json()["id"]
    )

    # ============================================================
    # Employee Must Not Access Admin Shift Management
    # ============================================================

    employee_shift_attempt = client.get(
        "/api/v1/admin/shifts",
        headers=employee_headers,
    )

    assert (
        employee_shift_attempt.status_code
        == 403
    )

    employee_roster_attempt = client.get(
        (
            "/api/v1/admin/shift-roster"
            "?week_start=2099-09-10"
        ),
        headers=employee_headers,
    )

    assert (
        employee_roster_attempt.status_code
        == 403
    )

    # ============================================================
    # Create Temporary Unused Shift
    # ============================================================

    temporary_shift = client.post(
        "/api/v1/admin/shifts",
        headers=admin_headers,
        json={
            "start_time": "09:00:00",
            "end_time": "17:00:00",
            "break_minutes": 30,
            "description": (
                "Temporary unused shift"
            ),
        },
    )

    assert (
        temporary_shift.status_code
        == 201
    )

    temporary_shift_body = (
        temporary_shift.json()
    )

    temporary_shift_id = (
        temporary_shift_body["id"]
    )

    assert (
        temporary_shift_body["name"]
        == "9am - 5pm"
    )

    assert (
        "code"
        not in temporary_shift_body
    )

    # ============================================================
    # Unused Shift Can Be Deleted
    # ============================================================

    delete_temporary_shift = client.delete(
        (
            "/api/v1/admin/shifts/"
            f"{temporary_shift_id}"
        ),
        headers=admin_headers,
    )

    assert (
        delete_temporary_shift.status_code
        == 204
    )

    deleted_temporary_detail = client.get(
        (
            "/api/v1/admin/shifts/"
            f"{temporary_shift_id}"
        ),
        headers=admin_headers,
    )

    assert (
        deleted_temporary_detail.status_code
        == 404
    )

    # ============================================================
    # Create Day Shift
    #
    # Admin sends only the time/configuration fields.
    #
    # The backend automatically generates:
    #
    #     08:00 -> 17:00
    #     8am - 5pm
    #
    # Shift code is no longer part of the API contract.
    # ============================================================

    create_day_shift = client.post(
        "/api/v1/admin/shifts",
        headers=admin_headers,
        json={
            "start_time": "08:00:00",
            "end_time": "17:00:00",
            "break_minutes": 60,
            "description": (
                "Integration normal day shift"
            ),
        },
    )

    assert (
        create_day_shift.status_code
        == 201
    )

    day_shift_body = (
        create_day_shift.json()
    )

    day_shift_id = (
        day_shift_body["id"]
    )

    assert (
        day_shift_body["name"]
        == "8am - 5pm"
    )

    assert (
        "code"
        not in day_shift_body
    )

    assert (
        day_shift_body["start_time"]
        == "08:00:00"
    )

    assert (
        day_shift_body["end_time"]
        == "17:00:00"
    )

    assert (
        day_shift_body["is_active"]
        is True
    )

    # ============================================================
    # Create Overnight Night Shift
    #
    # An end time earlier than the start time means the Shift ends
    # on the following calendar day.
    #
    # The backend automatically generates:
    #
    #     18:00 -> 02:00
    #     6pm - 2am
    # ============================================================

    create_night_shift = client.post(
        "/api/v1/admin/shifts",
        headers=admin_headers,
        json={
            "start_time": "18:00:00",
            "end_time": "02:00:00",
            "break_minutes": 30,
            "description": (
                "Integration overnight shift"
            ),
        },
    )

    assert (
        create_night_shift.status_code
        == 201
    )

    night_shift_body = (
        create_night_shift.json()
    )

    night_shift_id = (
        night_shift_body["id"]
    )

    assert (
        night_shift_body["name"]
        == "6pm - 2am"
    )

    assert (
        "code"
        not in night_shift_body
    )

    assert (
        night_shift_body["start_time"]
        == "18:00:00"
    )

    assert (
        night_shift_body["end_time"]
        == "02:00:00"
    )

    # ============================================================
    # Admin Shift List
    # ============================================================

    shift_list = client.get(
        (
            "/api/v1/admin/shifts"
            "?active=true"
            "&limit=100"
        ),
        headers=admin_headers,
    )

    assert (
        shift_list.status_code
        == 200
    )

    shift_list_body = (
        shift_list.json()
    )

    assert (
        shift_list_body["limit"]
        == 100
    )

    assert any(
        item["id"] == day_shift_id
        for item
        in shift_list_body["items"]
    )

    assert any(
        item["id"] == night_shift_id
        for item
        in shift_list_body["items"]
    )

    # ============================================================
    # Admin Shift Detail
    # ============================================================

    day_shift_detail = client.get(
        (
            "/api/v1/admin/shifts/"
            f"{day_shift_id}"
        ),
        headers=admin_headers,
    )

    assert (
        day_shift_detail.status_code
        == 200
    )

    assert (
        day_shift_detail.json()["id"]
        == day_shift_id
    )

    assert (
        day_shift_detail.json()["name"]
        == "8am - 5pm"
    )

    assert (
        "code"
        not in day_shift_detail.json()
    )

    # ============================================================
    # Update Shift
    #
    # Change End Time only. The backend must preserve Start Time
    # and automatically regenerate:
    #
    #     08:00 -> 18:00
    #     8am - 6pm
    # ============================================================

    update_day_shift = client.patch(
        (
            "/api/v1/admin/shifts/"
            f"{day_shift_id}"
        ),
        headers=admin_headers,
        json={
            "end_time": "18:00:00",
            "break_minutes": 45,
        },
    )

    assert (
        update_day_shift.status_code
        == 200
    )

    updated_day_shift_body = (
        update_day_shift.json()
    )

    assert (
        updated_day_shift_body["name"]
        == "8am - 6pm"
    )

    assert (
        "code"
        not in updated_day_shift_body
    )

    assert (
        updated_day_shift_body["start_time"]
        == "08:00:00"
    )

    assert (
        updated_day_shift_body["end_time"]
        == "18:00:00"
    )

    assert (
        updated_day_shift_body[
            "break_minutes"
        ]
        == 45
    )

    # ============================================================
    # Create Normal Weekly Shift Assignment
    #
    # 2099-09-07 = Monday
    # 2099-09-08 = Tuesday
    # 2099-09-09 = Wednesday
    # 2099-09-10 = Thursday
    # 2099-09-11 = Friday
    # 2099-09-12 = Saturday
    # 2099-09-13 = Sunday
    # ============================================================

    assignment_create = client.post(
        "/api/v1/admin/shift-assignments",
        headers=admin_headers,
        json={
            "user_id": employee_id,
            "shift_id": day_shift_id,
            "effective_from": "2099-09-07",
            "effective_to": "2099-09-13",
            "monday_on": True,
            "tuesday_on": True,
            "wednesday_on": True,
            "thursday_on": True,
            "friday_on": True,
            "saturday_on": False,
            "sunday_on": False,
        },
    )

    assert (
        assignment_create.status_code
        == 201
    )

    assignment_body = (
        assignment_create.json()
    )

    assignment_id = (
        assignment_body["id"]
    )

    assert (
        assignment_body["user_id"]
        == employee_id
    )

    assert (
        assignment_body["shift_id"]
        == day_shift_id
    )

    assert (
        assignment_body["monday_on"]
        is True
    )

    assert (
        assignment_body["saturday_on"]
        is False
    )

    # ============================================================
    # Assignment Detail
    # ============================================================

    assignment_detail = client.get(
        (
            "/api/v1/admin/"
            "shift-assignments/"
            f"{assignment_id}"
        ),
        headers=admin_headers,
    )

    assert (
        assignment_detail.status_code
        == 200
    )

    assert (
        assignment_detail.json()["id"]
        == assignment_id
    )

    # ============================================================
    # Assignment List
    # ============================================================

    assignment_list = client.get(
        (
            "/api/v1/admin/"
            "shift-assignments"
            f"?user_id={employee_id}"
            "&active=true"
            "&limit=100"
        ),
        headers=admin_headers,
    )

    assert (
        assignment_list.status_code
        == 200
    )

    assert any(
        item["id"] == assignment_id
        for item
        in assignment_list.json()[
            "items"
        ]
    )

    # ============================================================
    # Overlapping Active Assignment Must Be Rejected
    # ============================================================

    overlapping_assignment = client.post(
        "/api/v1/admin/shift-assignments",
        headers=admin_headers,
        json={
            "user_id": employee_id,
            "shift_id": night_shift_id,
            "effective_from": "2099-09-09",
            "effective_to": "2099-09-20",
            "monday_on": True,
            "tuesday_on": True,
            "wednesday_on": True,
            "thursday_on": True,
            "friday_on": True,
            "saturday_on": False,
            "sunday_on": False,
        },
    )

    assert (
        overlapping_assignment.status_code
        == 409
    )

    # ============================================================
    # Helper - Get This Employee's Weekly Roster
    # ============================================================

    def get_employee_roster():
        roster_response = client.get(
            (
                "/api/v1/admin/shift-roster"
                "?week_start=2099-09-10"
            ),
            headers=admin_headers,
        )

        assert (
            roster_response.status_code
            == 200
        )

        roster_body = (
            roster_response.json()
        )

        assert (
            roster_body["week_start"]
            == "2099-09-07"
        )

        assert (
            roster_body["week_end"]
            == "2099-09-13"
        )

        operator = next(
            item
            for item
            in roster_body["operators"]
            if (
                item["user_id"]
                == employee_id
            )
        )

        assert (
            operator["full_name"]
            == "Shift Integration Operator"
        )

        assert (
            operator["position"]
            == "Operator"
        )

        return {
            item["date"]: item
            for item
            in operator["days"]
        }

    # ============================================================
    # Normal Weekly Roster
    # ============================================================

    normal_days = (
        get_employee_roster()
    )

    assert (
        normal_days[
            "2099-09-07"
        ]["status"]
        == "on"
    )

    assert (
        normal_days[
            "2099-09-07"
        ]["display"]
        == "On"
    )

    assert (
        normal_days[
            "2099-09-07"
        ]["shift_id"]
        == day_shift_id
    )

    assert (
        normal_days[
            "2099-09-07"
        ]["shift_name"]
        == "8am - 6pm"
    )

    assert (
        normal_days[
            "2099-09-07"
        ]["start_time"]
        == "08:00:00"
    )

    assert (
        normal_days[
            "2099-09-07"
        ]["end_time"]
        == "18:00:00"
    )

    assert (
        normal_days[
            "2099-09-12"
        ]["status"]
        == "off"
    )

    assert (
        normal_days[
            "2099-09-12"
        ]["display"]
        == "Off"
    )

    # ============================================================
    # Day Override - Normal On -> Off
    # ============================================================

    create_off_override = client.post(
        "/api/v1/admin/shift-overrides",
        headers=admin_headers,
        json={
            "user_id": employee_id,
            "override_date": "2099-09-09",
            "override_type": "off",
            "shift_id": None,
            "reason": (
                "Integration roster day off"
            ),
        },
    )

    assert (
        create_off_override.status_code
        == 201
    )

    off_override_id = (
        create_off_override.json()["id"]
    )

    assert (
        create_off_override.json()[
            "override_type"
        ]
        == "off"
    )

    assert (
        create_off_override.json()[
            "shift_id"
        ]
        is None
    )

    # ============================================================
    # Override List
    # ============================================================

    override_list = client.get(
        (
            "/api/v1/admin/shift-overrides"
            f"?user_id={employee_id}"
            "&start_date=2099-09-07"
            "&end_date=2099-09-13"
            "&limit=100"
        ),
        headers=admin_headers,
    )

    assert (
        override_list.status_code
        == 200
    )

    assert any(
        item["id"] == off_override_id
        for item
        in override_list.json()["items"]
    )

    # ============================================================
    # Override Detail
    # ============================================================

    override_detail = client.get(
        (
            "/api/v1/admin/"
            "shift-overrides/"
            f"{off_override_id}"
        ),
        headers=admin_headers,
    )

    assert (
        override_detail.status_code
        == 200
    )

    assert (
        override_detail.json()["id"]
        == off_override_id
    )

    overridden_off_days = (
        get_employee_roster()
    )

    assert (
        overridden_off_days[
            "2099-09-09"
        ]["status"]
        == "off"
    )

    assert (
        overridden_off_days[
            "2099-09-09"
        ]["override_id"]
        == off_override_id
    )

    # ============================================================
    # Update Override - One-Day Shift Change
    # ============================================================

    change_override_shift = client.patch(
        (
            "/api/v1/admin/"
            "shift-overrides/"
            f"{off_override_id}"
        ),
        headers=admin_headers,
        json={
            "override_type": (
                "shift_change"
            ),
            "shift_id": night_shift_id,
            "reason": (
                "Cover integration night shift"
            ),
        },
    )

    assert (
        change_override_shift.status_code
        == 200
    )

    assert (
        change_override_shift.json()[
            "override_type"
        ]
        == "shift_change"
    )

    assert (
        change_override_shift.json()[
            "shift_id"
        ]
        == night_shift_id
    )

    changed_shift_days = (
        get_employee_roster()
    )

    assert (
        changed_shift_days[
            "2099-09-09"
        ]["status"]
        == "on"
    )

    assert (
        changed_shift_days[
            "2099-09-09"
        ]["shift_id"]
        == night_shift_id
    )

    assert (
        changed_shift_days[
            "2099-09-09"
        ]["shift_name"]
        == "6pm - 2am"
    )

    assert (
        changed_shift_days[
            "2099-09-09"
        ]["start_time"]
        == "18:00:00"
    )

    assert (
        changed_shift_days[
            "2099-09-09"
        ]["end_time"]
        == "02:00:00"
    )

    # ============================================================
    # Delete Override - Reset To Normal Schedule
    # ============================================================

    delete_changed_override = client.delete(
        (
            "/api/v1/admin/"
            "shift-overrides/"
            f"{off_override_id}"
        ),
        headers=admin_headers,
    )

    assert (
        delete_changed_override.status_code
        == 204
    )

    reset_days = (
        get_employee_roster()
    )

    assert (
        reset_days[
            "2099-09-09"
        ]["status"]
        == "on"
    )

    assert (
        reset_days[
            "2099-09-09"
        ]["shift_id"]
        == day_shift_id
    )

    assert (
        reset_days[
            "2099-09-09"
        ]["shift_name"]
        == "8am - 6pm"
    )

    assert (
        reset_days[
            "2099-09-09"
        ]["override_id"]
        is None
    )

    # ============================================================
    # Day Override - Normal Off -> On
    # ============================================================

    saturday_on_override = client.post(
        "/api/v1/admin/shift-overrides",
        headers=admin_headers,
        json={
            "user_id": employee_id,
            "override_date": "2099-09-12",
            "override_type": "on",
            "shift_id": day_shift_id,
            "reason": (
                "Integration Saturday work"
            ),
        },
    )

    assert (
        saturday_on_override.status_code
        == 201
    )

    saturday_override_id = (
        saturday_on_override.json()["id"]
    )

    saturday_on_days = (
        get_employee_roster()
    )

    assert (
        saturday_on_days[
            "2099-09-12"
        ]["status"]
        == "on"
    )

    assert (
        saturday_on_days[
            "2099-09-12"
        ]["shift_id"]
        == day_shift_id
    )

    # ============================================================
    # Reset Saturday Override
    # ============================================================

    reset_saturday = client.delete(
        (
            "/api/v1/admin/"
            "shift-overrides/"
            f"{saturday_override_id}"
        ),
        headers=admin_headers,
    )

    assert (
        reset_saturday.status_code
        == 204
    )

    saturday_reset_days = (
        get_employee_roster()
    )

    assert (
        saturday_reset_days[
            "2099-09-12"
        ]["status"]
        == "off"
    )

    # ============================================================
    # Approved Annual Leave Must Override Shift -> A/L
    # ============================================================

    annual_leave = client.post(
        "/api/v1/leave-requests",
        headers=employee_headers,
        json={
            "leave_type": "annual_leave",
            "dates": [
                "2099-09-10",
            ],
            "reason": (
                "Shift roster annual leave test"
            ),
        },
    )

    assert (
        annual_leave.status_code
        == 201
    )

    annual_leave_id = (
        annual_leave.json()["id"]
    )

    approve_annual = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{annual_leave_id}/approve"
        ),
        headers=admin_headers,
        json={
            "note": (
                "Approved for shift roster test"
            ),
        },
    )

    assert (
        approve_annual.status_code
        == 200
    )

    assert (
        approve_annual.json()["status"]
        == "approved"
    )

    annual_leave_days = (
        get_employee_roster()
    )

    annual_roster_day = (
        annual_leave_days[
            "2099-09-10"
        ]
    )

    assert (
        annual_roster_day["status"]
        == "leave"
    )

    assert (
        annual_roster_day["display"]
        == "A/L"
    )

    assert (
        annual_roster_day[
            "leave_request_id"
        ]
        == annual_leave_id
    )

    assert (
        annual_roster_day["leave_type"]
        == "annual_leave"
    )

    # Normal Shift information remains available underneath Leave.
    assert (
        annual_roster_day["shift_id"]
        == day_shift_id
    )

    # ============================================================
    # Approved Sick Leave Must Override Shift -> S/L
    #
    # Certificate is intentionally not uploaded because current
    # backend rules allow Admin approval while certificate_status
    # remains pending.
    # ============================================================

    sick_leave = client.post(
        "/api/v1/leave-requests",
        headers=employee_headers,
        json={
            "leave_type": "sick_leave",
            "dates": [
                "2099-09-08",
            ],
            "reason": (
                "Shift roster sick leave test"
            ),
        },
    )

    assert (
        sick_leave.status_code
        == 201
    )

    sick_leave_id = (
        sick_leave.json()["id"]
    )

    assert (
        sick_leave.json()[
            "certificate_status"
        ]
        == "pending"
    )

    approve_sick = client.patch(
        (
            "/api/v1/admin/leave-requests/"
            f"{sick_leave_id}/approve"
        ),
        headers=admin_headers,
        json={
            "note": (
                "Approved for roster S/L test"
            ),
        },
    )

    assert (
        approve_sick.status_code
        == 200
    )

    sick_leave_days = (
        get_employee_roster()
    )

    sick_roster_day = (
        sick_leave_days[
            "2099-09-08"
        ]
    )

    assert (
        sick_roster_day["status"]
        == "leave"
    )

    assert (
        sick_roster_day["display"]
        == "S/L"
    )

    assert (
        sick_roster_day[
            "leave_request_id"
        ]
        == sick_leave_id
    )

    assert (
        sick_roster_day["leave_type"]
        == "sick_leave"
    )

    # ============================================================
    # Pending Leave Must NOT Override Shift
    # ============================================================

    pending_leave = client.post(
        "/api/v1/leave-requests",
        headers=employee_headers,
        json={
            "leave_type": "casual_leave",
            "dates": [
                "2099-09-11",
            ],
            "reason": (
                "Pending shift roster leave test"
            ),
        },
    )

    assert (
        pending_leave.status_code
        == 201
    )

    pending_leave_id = (
        pending_leave.json()["id"]
    )

    assert (
        pending_leave.json()["status"]
        == "pending"
    )

    pending_leave_days = (
        get_employee_roster()
    )

    pending_roster_day = (
        pending_leave_days[
            "2099-09-11"
        ]
    )

    assert (
        pending_roster_day["status"]
        == "on"
    )

    assert (
        pending_roster_day["display"]
        == "On"
    )

    assert (
        pending_roster_day[
            "leave_request_id"
        ]
        is None
    )

    assert (
        pending_roster_day["leave_type"]
        is None
    )

    # ============================================================
    # Update Assignment Weekly Pattern
    # ============================================================

    update_assignment = client.patch(
        (
            "/api/v1/admin/"
            "shift-assignments/"
            f"{assignment_id}"
        ),
        headers=admin_headers,
        json={
            "sunday_on": True,
        },
    )

    assert (
        update_assignment.status_code
        == 200
    )

    assert (
        update_assignment.json()[
            "sunday_on"
        ]
        is True
    )

    updated_assignment_days = (
        get_employee_roster()
    )

    assert (
        updated_assignment_days[
            "2099-09-13"
        ]["status"]
        == "on"
    )

    # ============================================================
    # Used Shift Must Not Be Permanently Deleted
    # ============================================================

    delete_used_shift = client.delete(
        (
            "/api/v1/admin/shifts/"
            f"{day_shift_id}"
        ),
        headers=admin_headers,
    )

    assert (
        delete_used_shift.status_code
        == 409
    )

    # ============================================================
    # Historical Assignment
    #
    # A past assignment can exist alongside the future 2099 one
    # because the date ranges do not overlap.
    # ============================================================

    historical_assignment = client.post(
        "/api/v1/admin/shift-assignments",
        headers=admin_headers,
        json={
            "user_id": employee_id,
            "shift_id": night_shift_id,
            "effective_from": "2020-01-01",
            "effective_to": "2020-01-31",
            "monday_on": True,
            "tuesday_on": True,
            "wednesday_on": True,
            "thursday_on": True,
            "friday_on": True,
            "saturday_on": False,
            "sunday_on": False,
        },
    )

    assert (
        historical_assignment.status_code
        == 201
    )

    historical_assignment_id = (
        historical_assignment.json()["id"]
    )

    # ============================================================
    # Historical Assignment Can Be Permanently Deleted
    #
    # Admin is intentionally allowed to permanently delete Shift
    # Assignments even after they have started or become historical.
    # ============================================================

    delete_historical_assignment = (
        client.delete(
            (
                "/api/v1/admin/"
                "shift-assignments/"
                f"{historical_assignment_id}"
            ),
            headers=admin_headers,
        )
    )

    assert (
        delete_historical_assignment
        .status_code
        == 204
    )

    assert (
        delete_historical_assignment.content
        == b""
    )

    # ============================================================
    # Deleted Historical Assignment Must No Longer Exist
    # ============================================================

    deleted_historical_detail = client.get(
        (
            "/api/v1/admin/"
            "shift-assignments/"
            f"{historical_assignment_id}"
        ),
        headers=admin_headers,
    )

    assert (
        deleted_historical_detail.status_code
        == 404
    )

    # ============================================================
    # Future Assignment Can Be Permanently Deleted
    # ============================================================

    delete_future_assignment = client.delete(
        (
            "/api/v1/admin/"
            "shift-assignments/"
            f"{assignment_id}"
        ),
        headers=admin_headers,
    )

    assert (
        delete_future_assignment.status_code
        == 204
    )

    deleted_assignment_detail = client.get(
        (
            "/api/v1/admin/"
            "shift-assignments/"
            f"{assignment_id}"
        ),
        headers=admin_headers,
    )

    assert (
        deleted_assignment_detail.status_code
        == 404
    )

    # ============================================================
    # Cancel Pending Leave Used By This Test
    # ============================================================

    cancel_pending_leave = client.patch(
        (
            "/api/v1/leave-requests/"
            f"{pending_leave_id}/cancel"
        ),
        headers=employee_headers,
        json={
            "reason": (
                "Shift integration test cleanup"
            ),
        },
    )

    assert (
        cancel_pending_leave.status_code
        == 200
    )

    assert (
        cancel_pending_leave.json()["status"]
        == "cancelled"
    )


def test_admin_guest_edit_delete_flow() -> None:
    # ============================================================
    # Database Setup
    # ============================================================

    Base.metadata.create_all(
        engine
    )

    # ------------------------------------------------------------
    # Use unique users/guest data on every run so the test remains
    # safe when the local integration database is persistent.
    # ------------------------------------------------------------

    unique_suffix = (
        datetime.now(UTC)
        .strftime("%Y%m%d%H%M%S%f")
    )

    admin_username = (
        f"guest-admin-{unique_suffix}"
    )

    employee_username = (
        f"guest-employee-{unique_suffix}"
    )

    operator_username = (
        f"guest-operator-{unique_suffix}"
    )

    admin_password = (
        "Guest-integration-admin-123"
    )

    employee_password = (
        "Guest-integration-employee-123"
    )

    operator_password = (
        "Guest-integration-operator-123"
    )

    with SessionLocal() as db:
        db.add(
            User(
                employee_no=(
                    f"GUEST-ADMIN-{unique_suffix}"
                ),
                username=admin_username,
                full_name=(
                    "Guest Management Admin"
                ),
                department="Management",
                position="Administrator",
                access_page="admin",
                password_hash=hash_password(
                    admin_password
                ),
                role="admin",
                is_active=True,
            )
        )

        db.add(
            User(
                employee_no=(
                    f"GUEST-E-{unique_suffix}"
                ),
                username=employee_username,
                full_name=(
                    "Guest Management Employee"
                ),
                department="Production",
                position="Operator",
                access_page="employee",
                password_hash=hash_password(
                    employee_password
                ),
                role="employee",
                is_active=True,
            )
        )

        # --------------------------------------------------------
        # Operator intentionally uses access_page=admin.
        #
        # This verifies that access_page controls frontend/page
        # experience only and does NOT grant backend permissions.
        # The operator receives only guests.view below.
        # --------------------------------------------------------

        db.add(
            User(
                employee_no=(
                    f"GUEST-OP-{unique_suffix}"
                ),
                username=operator_username,
                full_name=(
                    "Guest Management Operator"
                ),
                department="Reception",
                position="Operator",
                access_page="admin",
                password_hash=hash_password(
                    operator_password
                ),
                role="operator",
                is_active=True,
            )
        )

        # --------------------------------------------------------
        # SQLite integration tests use Base.metadata.create_all(),
        # so Alembic seed data is not automatically inserted.
        # Ensure the guests.view permission exists and map it to
        # the operator role for this permission integration test.
        # --------------------------------------------------------

        guests_view_permission = (
            db.query(Permission)
            .filter(
                Permission.code == "guests.view"
            )
            .first()
        )

        if guests_view_permission is None:
            guests_view_permission = Permission(
                code="guests.view",
                name="View Guests",
                description=(
                    "View guest activity and guest visit records."
                ),
            )
            db.add(guests_view_permission)
            db.flush()

        operator_guest_view = (
            db.query(RolePermission)
            .filter(
                RolePermission.role == "operator",
                RolePermission.permission_id
                == guests_view_permission.id,
            )
            .first()
        )

        if operator_guest_view is None:
            db.add(
                RolePermission(
                    role="operator",
                    permission_id=(
                        guests_view_permission.id
                    ),
                )
            )

        db.commit()

    client = TestClient(
        app
    )

    # ============================================================
    # Admin Login
    # ============================================================

    admin_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": admin_username,
            "password": admin_password,
        },
    )

    assert (
        admin_login.status_code
        == 200
    )

    admin_headers = {
        "Authorization": (
            f"Bearer "
            f"{admin_login.json()['access_token']}"
        )
    }

    # ============================================================
    # Employee Login
    # ============================================================

    employee_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": employee_username,
            "password": employee_password,
        },
    )

    assert (
        employee_login.status_code
        == 200
    )

    employee_headers = {
        "Authorization": (
            f"Bearer "
            f"{employee_login.json()['access_token']}"
        )
    }

    # ============================================================
    # Operator Login
    # ============================================================

    operator_login = client.post(
        "/api/v1/auth/login",
        json={
            "username": operator_username,
            "password": operator_password,
        },
    )

    assert (
        operator_login.status_code
        == 200
    )

    operator_headers = {
        "Authorization": (
            f"Bearer "
            f"{operator_login.json()['access_token']}"
        )
    }

    location = {
        "latitude": 0,
        "longitude": 0,
        "accuracy": 5,
    }

    # ============================================================
    # Register Guest 1
    #
    # This guest will complete the normal guest lifecycle and then
    # be edited by Admin. This proves Admin Edit does not break
    # registration/check-in/check-out behavior.
    # ============================================================

    guest_one_register = client.post(
        "/api/v1/guests/register",
        json={
            "full_name": (
                f"Guest One {unique_suffix}"
            ),
            "company_name": (
                "Original Company"
            ),
            "reason": (
                "Original Visit Reason"
            ),
            "host_name": (
                "Original Host"
            ),
        },
    )

    assert (
        guest_one_register.status_code
        == 200
    )

    guest_one_body = (
        guest_one_register.json()
    )

    guest_one_id = (
        guest_one_body["guest"]["id"]
    )

    guest_one_headers = {
        "Authorization": (
            f"Bearer "
            f"{guest_one_body['guest_token']}"
        )
    }

    # ============================================================
    # Existing Guest Check In Still Works
    # ============================================================

    guest_one_check_in = client.post(
        "/api/v1/guests/check-in",
        headers=guest_one_headers,
        json=location,
    )

    assert (
        guest_one_check_in.status_code
        == 200
    )

    assert (
        guest_one_check_in.json()[
            "guest"
        ]["status"]
        == "checked_in"
    )

    # ============================================================
    # Existing Guest Check Out Still Works
    # ============================================================

    guest_one_check_out = client.post(
        "/api/v1/guests/check-out",
        headers=guest_one_headers,
        json=location,
    )

    assert (
        guest_one_check_out.status_code
        == 200
    )

    checked_out_guest = (
        guest_one_check_out.json()[
            "guest"
        ]
    )

    assert (
        checked_out_guest["status"]
        == "checked_out"
    )

    assert (
        checked_out_guest["check_in_at"]
        is not None
    )

    assert (
        checked_out_guest["check_out_at"]
        is not None
    )

    original_company_name = (
        checked_out_guest[
            "company_name"
        ]
    )

    original_reason = (
        checked_out_guest["reason"]
    )

    original_host_name = (
        checked_out_guest[
            "host_name"
        ]
    )

    original_status = (
        checked_out_guest["status"]
    )

    original_check_in_at = (
        checked_out_guest[
            "check_in_at"
        ]
    )

    original_check_out_at = (
        checked_out_guest[
            "check_out_at"
        ]
    )

    original_check_in_latitude = (
        checked_out_guest[
            "check_in_latitude"
        ]
    )

    original_check_out_latitude = (
        checked_out_guest[
            "check_out_latitude"
        ]
    )

    # ============================================================
    # Register Guest 2 + Guest 3
    #
    # These remain REGISTERED and are used to verify:
    #
    # - status filtering
    # - cursor pagination
    # - delete behavior
    # ============================================================

    guest_two_register = client.post(
        "/api/v1/guests/register",
        json={
            "full_name": (
                f"Guest Two {unique_suffix}"
            ),
            "company_name": (
                "Second Company"
            ),
            "reason": (
                "Second Visit"
            ),
            "host_name": (
                "Second Host"
            ),
        },
    )

    assert (
        guest_two_register.status_code
        == 200
    )

    guest_two_id = (
        guest_two_register.json()[
            "guest"
        ]["id"]
    )

    guest_three_register = client.post(
        "/api/v1/guests/register",
        json={
            "full_name": (
                f"Guest Three {unique_suffix}"
            ),
            "company_name": (
                "Third Company"
            ),
            "reason": (
                "Third Visit"
            ),
            "host_name": (
                "Third Host"
            ),
        },
    )

    assert (
        guest_three_register.status_code
        == 200
    )

    guest_three_id = (
        guest_three_register.json()[
            "guest"
        ]["id"]
    )

    # ============================================================
    # Existing Admin Guest Cursor Pagination Still Works
    # ============================================================

    first_page = client.get(
        (
            "/api/v1/admin/guests"
            "?limit=1"
        ),
        headers=admin_headers,
    )

    assert (
        first_page.status_code
        == 200
    )

    first_page_body = (
        first_page.json()
    )

    assert len(
        first_page_body["items"]
    ) == 1

    # Guest 3 was the latest guest created by this test.
    assert (
        first_page_body["items"][0]["id"]
        == guest_three_id
    )

    assert (
        first_page_body["has_more"]
        is True
    )

    assert (
        first_page_body["next_cursor"]
        is not None
    )

    second_page = client.get(
        (
            "/api/v1/admin/guests"
            "?limit=1"
            f"&cursor={first_page_body['next_cursor']}"
        ),
        headers=admin_headers,
    )

    assert (
        second_page.status_code
        == 200
    )

    second_page_body = (
        second_page.json()
    )

    assert len(
        second_page_body["items"]
    ) == 1

    # Guest 2 is immediately before Guest 3 in descending ID order.
    assert (
        second_page_body["items"][0]["id"]
        == guest_two_id
    )

    # ============================================================
    # Existing Admin Guest Status Filter Still Works
    # ============================================================

    registered_filter = client.get(
        (
            "/api/v1/admin/guests"
            "?status=registered"
            "&limit=100"
        ),
        headers=admin_headers,
    )

    assert (
        registered_filter.status_code
        == 200
    )

    registered_ids = {
        item["id"]
        for item
        in registered_filter.json()[
            "items"
        ]
    }

    assert (
        guest_two_id
        in registered_ids
    )

    assert (
        guest_three_id
        in registered_ids
    )

    assert (
        guest_one_id
        not in registered_ids
    )

    checked_out_filter = client.get(
        (
            "/api/v1/admin/guests"
            "?status=checked_out"
            "&limit=100"
        ),
        headers=admin_headers,
    )

    assert (
        checked_out_filter.status_code
        == 200
    )

    checked_out_ids = {
        item["id"]
        for item
        in checked_out_filter.json()[
            "items"
        ]
    }

    assert (
        guest_one_id
        in checked_out_ids
    )

    # ============================================================
    # Operator With guests.view Can View Guest Monitoring
    # ============================================================

    operator_guest_list = client.get(
        (
            "/api/v1/admin/guests"
            "?limit=100"
        ),
        headers=operator_headers,
    )

    assert (
        operator_guest_list.status_code
        == 200
    )

    operator_guest_ids = {
        item["id"]
        for item
        in operator_guest_list.json()[
            "items"
        ]
    }

    assert (
        guest_one_id
        in operator_guest_ids
    )

    assert (
        guest_two_id
        in operator_guest_ids
    )

    assert (
        guest_three_id
        in operator_guest_ids
    )

    # ============================================================
    # Employee Without guests.view Cannot View Guest Monitoring
    # ============================================================

    employee_guest_list = client.get(
        "/api/v1/admin/guests",
        headers=employee_headers,
    )

    assert (
        employee_guest_list.status_code
        == 403
    )

    # ============================================================
    # Admin Can Partially Update Guest Name
    # ============================================================

    update_name = client.patch(
        (
            "/api/v1/admin/guests/"
            f"{guest_one_id}"
        ),
        headers=admin_headers,
        json={
            "full_name": (
                "  Jamil Chowdhury  "
            ),
        },
    )

    assert (
        update_name.status_code
        == 200
    )

    update_name_body = (
        update_name.json()
    )

    # Text is trimmed by the PATCH schema.
    assert (
        update_name_body["full_name"]
        == "Jamil Chowdhury"
    )

    # ============================================================
    # Partial PATCH Preserves Unchanged Fields
    # ============================================================

    assert (
        update_name_body[
            "company_name"
        ]
        == original_company_name
    )

    assert (
        update_name_body["reason"]
        == original_reason
    )

    assert (
        update_name_body["host_name"]
        == original_host_name
    )

    # ============================================================
    # System-Controlled Visit Fields Are Preserved
    # ============================================================

    assert (
        update_name_body["status"]
        == original_status
    )

    assert (
        update_name_body[
            "check_in_at"
        ]
        == original_check_in_at
    )

    assert (
        update_name_body[
            "check_out_at"
        ]
        == original_check_out_at
    )

    # ============================================================
    # GPS values are database Decimal fields.
    #
    # JSON representations may differ after a database refresh:
    #
    #     "0.0"
    #     "0E-7"
    #
    # These values are numerically identical. Compare them as
    # Decimal values instead of comparing serialized strings.
    # ============================================================

    assert Decimal(
        update_name_body[
            "check_in_latitude"
        ]
    ) == Decimal(
        original_check_in_latitude
    )

    assert Decimal(
        update_name_body[
            "check_out_latitude"
        ]
    ) == Decimal(
        original_check_out_latitude
    )

    # ============================================================
    # Admin Can Update Company / Reason / Host
    # ============================================================

    update_details = client.patch(
        (
            "/api/v1/admin/guests/"
            f"{guest_one_id}"
        ),
        headers=admin_headers,
        json={
            "company_name": (
                "  Ampec Technologies  "
            ),
            "reason": (
                "  Business Meeting  "
            ),
            "host_name": (
                "  Fayezur Rahman  "
            ),
        },
    )

    assert (
        update_details.status_code
        == 200
    )

    update_details_body = (
        update_details.json()
    )

    assert (
        update_details_body[
            "full_name"
        ]
        == "Jamil Chowdhury"
    )

    assert (
        update_details_body[
            "company_name"
        ]
        == "Ampec Technologies"
    )

    assert (
        update_details_body["reason"]
        == "Business Meeting"
    )

    assert (
        update_details_body[
            "host_name"
        ]
        == "Fayezur Rahman"
    )

    assert (
        update_details_body["status"]
        == "checked_out"
    )

    # ============================================================
    # Admin May Clear Optional Host Name
    # ============================================================

    clear_host = client.patch(
        (
            "/api/v1/admin/guests/"
            f"{guest_one_id}"
        ),
        headers=admin_headers,
        json={
            "host_name": None,
        },
    )

    assert (
        clear_host.status_code
        == 200
    )

    assert (
        clear_host.json()["host_name"]
        is None
    )

    assert (
        clear_host.json()[
            "company_name"
        ]
        == "Ampec Technologies"
    )

    # ============================================================
    # GET /admin/guests Immediately Shows Updated Information
    # ============================================================

    updated_guest_list = client.get(
        (
            "/api/v1/admin/guests"
            "?limit=100"
        ),
        headers=admin_headers,
    )

    assert (
        updated_guest_list.status_code
        == 200
    )

    updated_guest = next(
        item
        for item
        in updated_guest_list.json()[
            "items"
        ]
        if item["id"] == guest_one_id
    )

    assert (
        updated_guest["full_name"]
        == "Jamil Chowdhury"
    )

    assert (
        updated_guest["company_name"]
        == "Ampec Technologies"
    )

    assert (
        updated_guest["reason"]
        == "Business Meeting"
    )

    assert (
        updated_guest["host_name"]
        is None
    )

    assert (
        updated_guest["status"]
        == "checked_out"
    )

    # ============================================================
    # Invalid PATCH Data Returns 422
    # ============================================================

    invalid_short_name = client.patch(
        (
            "/api/v1/admin/guests/"
            f"{guest_one_id}"
        ),
        headers=admin_headers,
        json={
            "full_name": "J",
        },
    )

    assert (
        invalid_short_name.status_code
        == 422
    )

    invalid_null_company = client.patch(
        (
            "/api/v1/admin/guests/"
            f"{guest_one_id}"
        ),
        headers=admin_headers,
        json={
            "company_name": None,
        },
    )

    assert (
        invalid_null_company.status_code
        == 422
    )

    # Guest status is intentionally system controlled and therefore
    # is not a valid standalone Admin PATCH operation.
    status_edit_attempt = client.patch(
        (
            "/api/v1/admin/guests/"
            f"{guest_one_id}"
        ),
        headers=admin_headers,
        json={
            "status": "registered",
        },
    )

    assert (
        status_edit_attempt.status_code
        == 422
    )

    # ============================================================
    # Unknown Guest PATCH Returns 404
    # ============================================================

    unknown_guest_id = (
        9_999_999_999
    )

    unknown_update = client.patch(
        (
            "/api/v1/admin/guests/"
            f"{unknown_guest_id}"
        ),
        headers=admin_headers,
        json={
            "full_name": (
                "Unknown Guest"
            ),
        },
    )

    assert (
        unknown_update.status_code
        == 404
    )

    # ============================================================
    # Unauthenticated User Cannot Edit Guest
    # ============================================================

    unauthenticated_update = client.patch(
        (
            "/api/v1/admin/guests/"
            f"{guest_one_id}"
        ),
        json={
            "full_name": (
                "Unauthenticated Edit"
            ),
        },
    )

    assert (
        unauthenticated_update.status_code
        == 401
    )

    # ============================================================
    # Operator With access_page=admin Still Cannot Edit Guest
    # Without guests.edit Permission
    # ============================================================

    operator_update = client.patch(
        (
            "/api/v1/admin/guests/"
            f"{guest_one_id}"
        ),
        headers=operator_headers,
        json={
            "full_name": (
                "Operator Edit Attempt"
            ),
        },
    )

    assert (
        operator_update.status_code
        == 403
    )

    # ============================================================
    # Operator With access_page=admin Still Cannot Delete Guest
    # Without guests.delete Permission
    # ============================================================

    operator_delete = client.delete(
        (
            "/api/v1/admin/guests/"
            f"{guest_two_id}"
        ),
        headers=operator_headers,
    )

    assert (
        operator_delete.status_code
        == 403
    )

    # ============================================================
    # Employee Without Guest Permissions Cannot Edit Guest
    # ============================================================

    employee_update = client.patch(
        (
            "/api/v1/admin/guests/"
            f"{guest_one_id}"
        ),
        headers=employee_headers,
        json={
            "full_name": (
                "Employee Edit Attempt"
            ),
        },
    )

    assert (
        employee_update.status_code
        == 403
    )

    # ============================================================
    # Employee Without Guest Permissions Cannot Delete Guest
    # ============================================================

    employee_delete = client.delete(
        (
            "/api/v1/admin/guests/"
            f"{guest_two_id}"
        ),
        headers=employee_headers,
    )

    assert (
        employee_delete.status_code
        == 403
    )

    # ============================================================
    # Unauthenticated User Cannot Delete Guest
    # ============================================================

    unauthenticated_delete = client.delete(
        (
            "/api/v1/admin/guests/"
            f"{guest_two_id}"
        )
    )

    assert (
        unauthenticated_delete.status_code
        == 401
    )

    # ============================================================
    # Delete Unknown Guest Returns 404
    # ============================================================

    unknown_delete = client.delete(
        (
            "/api/v1/admin/guests/"
            f"{unknown_guest_id}"
        ),
        headers=admin_headers,
    )

    assert (
        unknown_delete.status_code
        == 404
    )

    # ============================================================
    # Admin Can Delete Correct Guest
    # ============================================================

    delete_guest_two = client.delete(
        (
            "/api/v1/admin/guests/"
            f"{guest_two_id}"
        ),
        headers=admin_headers,
    )

    assert (
        delete_guest_two.status_code
        == 204
    )

    assert (
        delete_guest_two.content
        == b""
    )

    # ============================================================
    # Deleted Guest No Longer Appears In GET /admin/guests
    # ============================================================

    list_after_delete = client.get(
        (
            "/api/v1/admin/guests"
            "?limit=100"
        ),
        headers=admin_headers,
    )

    assert (
        list_after_delete.status_code
        == 200
    )

    ids_after_delete = {
        item["id"]
        for item
        in list_after_delete.json()[
            "items"
        ]
    }

    assert (
        guest_two_id
        not in ids_after_delete
    )

    # Delete must affect only the requested guest.
    assert (
        guest_three_id
        in ids_after_delete
    )

    assert (
        guest_one_id
        in ids_after_delete
    )

    # ============================================================
    # Status Filter Continues Working After Delete
    # ============================================================

    registered_after_delete = client.get(
        (
            "/api/v1/admin/guests"
            "?status=registered"
            "&limit=100"
        ),
        headers=admin_headers,
    )

    assert (
        registered_after_delete.status_code
        == 200
    )

    registered_after_delete_ids = {
        item["id"]
        for item
        in registered_after_delete.json()[
            "items"
        ]
    }

    assert (
        guest_two_id
        not in registered_after_delete_ids
    )

    assert (
        guest_three_id
        in registered_after_delete_ids
    )

    # ============================================================
    # Checked-Out Guest Still Exists And Retains Lifecycle Data
    # ============================================================

    checked_out_after_edit = client.get(
        (
            "/api/v1/admin/guests"
            "?status=checked_out"
            "&limit=100"
        ),
        headers=admin_headers,
    )

    assert (
        checked_out_after_edit.status_code
        == 200
    )

    checked_out_after_edit_guest = next(
        item
        for item
        in checked_out_after_edit.json()[
            "items"
        ]
        if item["id"] == guest_one_id
    )

    assert (
        checked_out_after_edit_guest[
            "full_name"
        ]
        == "Jamil Chowdhury"
    )

    assert (
        checked_out_after_edit_guest[
            "status"
        ]
        == "checked_out"
    )

    assert (
        checked_out_after_edit_guest[
            "check_in_at"
        ]
        == original_check_in_at
    )

    assert (
        checked_out_after_edit_guest[
            "check_out_at"
        ]
        == original_check_out_at
    )


# ============================================================
# Permission Management API RBAC and Replacement
# ============================================================


def test_permission_management_api_flow() -> None:
    """Validate permission catalogue, role reads, grants and protections."""

    Base.metadata.create_all(engine)
    suffix = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")

    credentials = {
        "admin": (f"perm-admin-{suffix}", "Perm-admin-123"),
        "operator": (f"perm-operator-{suffix}", "Perm-operator-123"),
        "employee": (f"perm-employee-{suffix}", "Perm-employee-123"),
    }

    # Role grants are shared across all accounts of a role. Preserve
    # pre-existing grants to avoid contaminating other integration tests.
    original_grants: dict[str, list[int]] = {}
    with SessionLocal() as db:
        repo = PermissionRepository(db)
        for role, (username, password) in credentials.items():
            db.add(
                User(
                    employee_no=f"PM-{role.upper()}-{suffix}",
                    username=username,
                    full_name=f"Permission Management {role.title()}",
                    department="Operations",
                    position=role.title(),
                    # Deliberate: UI page access must not grant permissions.
                    access_page="admin",
                    password_hash=hash_password(password),
                    role=role,
                    is_active=True,
                )
            )
        db.flush()

        for code in (
            "permissions.view",
            "permissions.manage",
            "dashboard.view",
            "guests.view",
        ):
            if repo.get_by_code(code) is None:
                db.add(
                    Permission(
                        code=code,
                        name=code.replace(".", " ").title(),
                        description=f"Integration test permission: {code}",
                    )
                )
        db.flush()

        for role in ("operator", "employee"):
            original_grants[role] = [
                mapping.permission_id
                for mapping in db.query(RolePermission)
                .filter(RolePermission.role == role)
                .all()
            ]
            repo.replace_role_permissions(role=role, permission_ids=[])
        db.commit()

    try:
        client = TestClient(app)
        headers: dict[str, dict[str, str]] = {}
        for role, (username, password) in credentials.items():
            login = client.post(
                "/api/v1/auth/login",
                json={"username": username, "password": password},
            )
            assert login.status_code == 200
            headers[role] = {
                "Authorization": f"Bearer {login.json()['access_token']}"
            }
            assert login.json()["user"]["access_page"] == "admin"

        base = "/api/v1/admin/permissions"
        operator_url = f"{base}/roles/operator"

        # Find the registered SQLAlchemy audit table by its contract,
        # without coupling this integration test to a table name.
        audit_tables = [
            table for table in Base.metadata.tables.values()
            if {"event_type", "target_type", "target_id"}.issubset(
                table.c.keys()
            )
        ]
        assert len(audit_tables) == 1
        audit_table = audit_tables[0]

        def permission_change_audit_count() -> int:
            with SessionLocal() as db:
                return int(
                    db.scalar(
                        select(func.count()).select_from(audit_table).where(
                            audit_table.c.event_type == "role_permissions.updated",
                            audit_table.c.target_type == "role",
                            audit_table.c.target_id == "operator",
                        )
                    ) or 0
                )

        initial_audit_count = permission_change_audit_count()

        # Authentication and permission gates.
        assert client.get(base).status_code == 401
        for role in ("operator", "employee"):
            assert client.get(base, headers=headers[role]).status_code == 403
            assert (
                client.get(operator_url, headers=headers[role]).status_code
                == 403
            )
            assert (
                client.put(
                    operator_url,
                    headers=headers[role],
                    json={"permissions": ["dashboard.view"]},
                ).status_code
                == 403
            )

        # Admin can read all known definitions and role assignments.
        catalogue = client.get(base, headers=headers["admin"])
        assert catalogue.status_code == 200
        by_code = {item["code"]: item for item in catalogue.json()}
        for code in ("permissions.view", "permissions.manage", "dashboard.view"):
            assert code in by_code
            assert isinstance(by_code[code]["id"], int)
            assert "name" in by_code[code]
            assert "description" in by_code[code]

        admin_role = client.get(f"{base}/roles/admin", headers=headers["admin"])
        assert admin_role.status_code == 200
        assert admin_role.json()["role"] == "admin"
        assert set(admin_role.json()["permissions"]) == {
            code.value for code in PermissionCode
        }
        assert (
            client.get(f"{base}/roles/invalid", headers=headers["admin"])
            .status_code == 422
        )
        protected_admin = client.put(
            f"{base}/roles/admin",
            headers=headers["admin"],
            json={"permissions": []},
        )
        assert protected_admin.status_code == 409

        before = client.get(operator_url, headers=headers["admin"])
        assert before.status_code == 200
        assert before.json() == {"role": "operator", "permissions": []}

        # Unknown codes reject the entire replacement; nothing is saved.
        rejected = client.put(
            operator_url,
            headers=headers["admin"],
            json={"permissions": ["dashboard.view", "unknown.permission"]},
        )
        assert rejected.status_code == 422
        assert (
            client.get(operator_url, headers=headers["admin"])
            .json()["permissions"] == []
        )

        # Duplicate input codes are deduplicated and all old grants replaced.
        changed = client.put(
            operator_url,
            headers=headers["admin"],
            json={"permissions": ["guests.view", "dashboard.view", "guests.view"]},
        )
        assert changed.status_code == 200
        assert changed.json() == {
            "role": "operator",
            "permissions": ["dashboard.view", "guests.view"],
        }
        assert permission_change_audit_count() == initial_audit_count + 1
        operator_me = client.get("/api/v1/auth/me", headers=headers["operator"])
        assert operator_me.status_code == 200
        assert operator_me.json()["permissions"] == [
            "dashboard.view", "guests.view"
        ]
        assert (
            client.get("/api/v1/admin/dashboard", headers=headers["operator"])
            .status_code == 200
        )
        assert (
            client.get("/api/v1/admin/guests", headers=headers["operator"])
            .status_code == 200
        )
        assert client.get(base, headers=headers["operator"]).status_code == 403

        with SessionLocal() as db:
            first_ids = {
                row.id for row in db.query(RolePermission)
                .filter(RolePermission.role == "operator").all()
            }
        no_op = client.put(
            operator_url,
            headers=headers["admin"],
            json={"permissions": ["dashboard.view", "guests.view"]},
        )
        assert no_op.status_code == 200
        with SessionLocal() as db:
            next_ids = {
                row.id for row in db.query(RolePermission)
                .filter(RolePermission.role == "operator").all()
            }
        assert next_ids == first_ids
        assert permission_change_audit_count() == initial_audit_count + 1

        # A read-only Permission Manager cannot update any role.
        grant_read = client.put(
            operator_url,
            headers=headers["admin"],
            json={"permissions": ["permissions.view"]},
        )
        assert grant_read.status_code == 200
        assert permission_change_audit_count() == initial_audit_count + 2
        assert client.get(base, headers=headers["operator"]).status_code == 200
        assert (
            client.get(operator_url, headers=headers["operator"])
            .status_code == 200
        )
        assert (
            client.put(
                operator_url, headers=headers["operator"],
                json={"permissions": ["permissions.manage"]},
            ).status_code == 403
        )

        # Full replacement can also revoke every permission.
        cleared = client.put(
            operator_url,
            headers=headers["admin"],
            json={"permissions": []},
        )
        assert cleared.status_code == 200
        assert cleared.json()["permissions"] == []
        assert permission_change_audit_count() == initial_audit_count + 3
        assert client.get(base, headers=headers["operator"]).status_code == 403
        assert (
            client.get("/api/v1/auth/me", headers=headers["operator"])
            .json()["permissions"] == []
        )

    finally:
        # Keep this test independent of all other RBAC tests and of
        # permissions previously present in the persistent SQLite DB.
        with SessionLocal() as db:
            repo = PermissionRepository(db)
            for role, permission_ids in original_grants.items():
                repo.replace_role_permissions(
                    role=role,
                    permission_ids=permission_ids,
                )
            db.commit()


# ================================================================
# Weekly attendance / Wednesday-to-Tuesday pay-cycle integration
# ================================================================
# The existing tests above are intentionally left unchanged.
# These tests exercise the real FastAPI endpoints against SQLite,
# without mocking the report service or attendance repository.


def _weekly_test_user(db, *, suffix: str, name: str, role: str) -> User:
    """Create a uniquely identified test account for one isolated scenario."""
    person = User(
        employee_no=f"WEEK-{role.upper()}-{suffix}",
        username=f"week-{role}-{suffix}",
        full_name=name,
        department="Weekly Report QA",
        position="Tester",
        access_page="admin" if role != "employee" else "employee",
        password_hash=hash_password("Weekly-test-password-123"),
        role=role,
        is_active=True,
    )
    db.add(person)
    db.flush()
    return person


def _weekly_test_headers(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "Weekly-test-password-123"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _weekly_utc_naive(
    year: int, month: int, day: int, hour: int, minute: int = 0,
) -> datetime:
    """Convert Sydney wall-clock time into the database's naive UTC."""
    return (
        datetime(year, month, day, hour, minute, tzinfo=ZoneInfo("Australia/Sydney"))
        .astimezone(UTC)
        .replace(tzinfo=None)
    )


def _weekly_test_session(
    *, user_id: int, on: tuple[int, int, int, int, int],
    off: tuple[int, int, int, int, int] | None,
    in_distance: str = "42.50", out_distance: str | None = "36.25",
) -> Attendance:
    return Attendance(
        user_id=user_id,
        status="checked_out" if off is not None else "missing_clock_out",
        check_in_at=_weekly_utc_naive(*on),
        check_out_at=_weekly_utc_naive(*off) if off else None,
        check_in_latitude=Decimal("-33.8688000"),
        check_in_longitude=Decimal("151.2093000"),
        check_in_distance=Decimal(in_distance),
        check_out_latitude=Decimal("-33.8688000") if off else None,
        check_out_longitude=Decimal("151.2093000") if off else None,
        check_out_distance=Decimal(out_distance) if off and out_distance else None,
    )


def test_admin_weekly_attendance_report_and_date_filters() -> None:
    """Verify full pay week, times, GPS distances, totals and pagination."""
    Base.metadata.create_all(engine)
    suffix = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    with SessionLocal() as db:
        manager = _weekly_test_user(
            db, suffix=f"manager-{suffix}", name="Weekly Timesheet Admin", role="admin",
        )
        worker = _weekly_test_user(
            db, suffix=f"worker-{suffix}", name="Weekly Timesheet Employee", role="employee",
        )
        former = _weekly_test_user(
            db, suffix=f"former-{suffix}", name="Former Timesheet Employee", role="employee",
        )
        former.is_active = False
        manager_username = manager.username
        worker_username = worker.username
        worker_id, former_id = worker.id, former.id

        sessions = [
            # A session from before the pay week must NOT be returned.
            _weekly_test_session(
                user_id=worker_id,
                on=(2026, 11, 17, 10, 0), off=(2026, 11, 17, 11, 0),
            ),
            # Sydney Wednesday midnight (UTC is still Tuesday).
            _weekly_test_session(
                user_id=worker_id,
                on=(2026, 11, 18, 0, 5), off=(2026, 11, 18, 0, 35),
                in_distance="13.20", out_distance="15.70",
            ),
            # Multiple completed sessions on the same business day.
            _weekly_test_session(
                user_id=worker_id,
                on=(2026, 11, 18, 8, 0), off=(2026, 11, 18, 10, 0),
                in_distance="75.50", out_distance="65.25",
            ),
            _weekly_test_session(
                user_id=worker_id,
                on=(2026, 11, 18, 11, 0), off=(2026, 11, 18, 12, 30),
            ),
            _weekly_test_session(
                user_id=worker_id,
                on=(2026, 11, 19, 8, 0), off=None,
                in_distance="24.00", out_distance=None,
            ),
            _weekly_test_session(
                user_id=worker_id,
                on=(2026, 11, 20, 9, 0), off=(2026, 11, 20, 17, 0),
            ),
            _weekly_test_session(
                user_id=worker_id,
                on=(2026, 11, 21, 9, 0), off=(2026, 11, 21, 12, 0),
            ),
            _weekly_test_session(
                user_id=worker_id,
                on=(2026, 11, 24, 8, 0), off=(2026, 11, 24, 9, 0),
            ),
            # Next week's first day is exclusive from this pay week.
            _weekly_test_session(
                user_id=worker_id,
                on=(2026, 11, 25, 0, 0), off=(2026, 11, 25, 1, 0),
            ),
            # Historical staff remain visible even when marked inactive.
            _weekly_test_session(
                user_id=former_id,
                on=(2026, 11, 20, 8, 0), off=(2026, 11, 20, 9, 0),
            ),
        ]
        db.add_all(sessions)
        db.commit()
        row_ids = [row.id for row in sessions]

    client = TestClient(app)
    manager_headers = _weekly_test_headers(client, manager_username)
    worker_headers = _weekly_test_headers(client, worker_username)
    endpoint = "/api/v1/admin/attendance/weekly-report"

    # Any day in the requested pay week resolves to Wednesday 18 Nov.
    response = client.get(endpoint, headers=manager_headers, params={
        "week_start": "2026-11-23",  # Monday
    })
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["start_date"] == "2026-11-18"
    assert body["end_date"] == "2026-11-24"
    assert body["timezone"] == "Australia/Sydney"
    assert body["workdays"] == [
        "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24",
    ]
    assert body["weekend_dates"] == ["2026-11-21", "2026-11-22"]
    assert datetime.fromisoformat(body["generated_at"].replace("Z", "+00:00")).tzinfo

    by_id = {item["user_id"]: item for item in body["employees"]}
    assert worker_id in by_id
    assert former_id in by_id
    employee = by_id[worker_id]
    wed = employee["days"]["2026-11-18"]
    thu = employee["days"]["2026-11-19"]
    sat = employee["days"]["2026-11-21"]
    tue = employee["days"]["2026-11-24"]

    assert len(wed["sessions"]) == 3
    assert wed["completed_seconds"] == (30 + 120 + 90) * 60
    assert wed["sessions"][0]["id"] == row_ids[1]
    assert wed["sessions"][0]["check_in_distance"] == 13.2
    assert wed["sessions"][0]["check_out_distance"] == 15.7
    assert wed["sessions"][1]["check_in_distance"] == 75.5
    assert wed["sessions"][1]["check_out_distance"] == 65.25
    assert len(thu["sessions"]) == 1
    assert thu["sessions"][0]["status"] == "missing_clock_out"
    assert thu["sessions"][0]["check_out_at"] is None
    assert thu["sessions"][0]["check_out_distance"] is None
    assert thu["sessions"][0]["duration_seconds"] == 0
    assert thu["completed_seconds"] == 0
    assert thu["incomplete_count"] == 1
    assert sat["completed_seconds"] == 3 * 3600
    assert tue["completed_seconds"] == 3600
    assert employee["workday_seconds"] == (4 + 8 + 1) * 3600
    assert employee["weekend_seconds"] == 3 * 3600
    assert employee["period_seconds"] == 16 * 3600
    assert employee["incomplete_count"] == 1
    assert row_ids[0] not in {
        session["id"] for day in employee["days"].values() for session in day["sessions"]
    }
    assert row_ids[8] not in {
        session["id"] for day in employee["days"].values() for session in day["sessions"]
    }
    assert by_id[former_id]["period_seconds"] == 3600
    assert body["completed_seconds"] >= 17 * 3600
    assert body["incomplete_count"] >= 1

    # The employee must not see organization-wide payroll/attendance data.
    denied = client.get(endpoint, headers=worker_headers, params={
        "week_start": "2026-11-18",
    })
    assert denied.status_code == 403

    # Existing admin list keeps its pagination/response format, now filtered
    # by the requested Sydney business dates before pagination.
    listing = client.get("/api/v1/admin/attendance", headers=manager_headers, params={
        "start_date": "2026-11-18", "end_date": "2026-11-24", "limit": 100,
    })
    assert listing.status_code == 200, listing.text
    assert {"items", "has_more", "next_cursor", "limit"} <= set(listing.json())
    listed = {item["id"] for item in listing.json()["items"]}
    assert set(row_ids[1:8]).issubset(listed)
    assert row_ids[0] not in listed
    assert row_ids[8] not in listed

    missing_only = client.get(
        "/api/v1/admin/attendance",
        headers=manager_headers,
        params={"start_date": "2026-11-18", "end_date": "2026-11-24",
                "status": "missing_clock_out", "limit": 100},
    )
    assert missing_only.status_code == 200, missing_only.text
    assert row_ids[4] in {item["id"] for item in missing_only.json()["items"]}
    assert all(item["status"] == "missing_clock_out" for item in missing_only.json()["items"])

    # Invalid ranges are errors, not silently returned unfiltered.
    for params in (
        {"start_date": "2026-11-24", "end_date": "2026-11-18"},
        {"start_date": "2026-01-01", "end_date": "2027-02-01"},
    ):
        invalid = client.get("/api/v1/admin/attendance", headers=manager_headers, params=params)
        assert invalid.status_code == 422, invalid.text


def test_admin_weekly_remarks_crud_audit_permissions_and_isolation() -> None:
    """A remark belongs to one employee/week and is permission protected."""
    from app.models.attendance import AttendanceWeeklyRemark
    from app.models.audit_event import AuditEvent

    Base.metadata.create_all(engine)
    suffix = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    week = "2026-11-18"
    next_week = "2026-11-25"
    with SessionLocal() as db:
        manager = _weekly_test_user(
            db, suffix=f"manager-remarks-{suffix}", name="Remarks Manager", role="admin",
        )
        operator = _weekly_test_user(
            db, suffix=f"operator-remarks-{suffix}", name="Remarks Viewer", role="operator",
        )
        worker = _weekly_test_user(
            db, suffix=f"worker-remarks-{suffix}", name="Remarks Employee", role="employee",
        )
        manager_name, operator_name, worker_name = (
            manager.username, operator.username, worker.username,
        )
        manager_id, worker_id = manager.id, worker.id

        # The test-only operator is read-only. Preserve previous grants so
        # other integration tests receive their original role permissions.
        permission_ids: list[int] = []
        for code in ("attendance.view", "attendance.manage"):
            permission = db.scalar(select(Permission).where(Permission.code == code))
            if permission is None:
                permission = Permission(
                    code=code,
                    name=code.replace(".", " ").title(),
                    description="Weekly attendance test permission",
                )
                db.add(permission)
                db.flush()
            permission_ids.append(permission.id)

        previous_grants = [
            row.permission_id for row in db.scalars(
                select(RolePermission).where(
                    RolePermission.role == "operator",
                    RolePermission.permission_id.in_(permission_ids),
                )
            )
        ]
        for row in db.scalars(select(RolePermission).where(
            RolePermission.role == "operator",
            RolePermission.permission_id.in_(permission_ids),
        )):
            db.delete(row)
        db.flush()
        db.add(RolePermission(role="operator", permission_id=permission_ids[0]))
        db.commit()

    try:
        client = TestClient(app)
        manager_headers = _weekly_test_headers(client, manager_name)
        operator_headers = _weekly_test_headers(client, operator_name)
        worker_headers = _weekly_test_headers(client, worker_name)
        base = "/api/v1/admin/attendance/weekly-remarks"
        payload = {
            "user_id": worker_id,
            "week_start_date": week,
            "remarks": "  1 SL, 2h AL on 20/11  ",
        }

        assert client.get(base, headers=worker_headers, params={
            "week_start_date": week,
        }).status_code == 403
        assert client.put(base, headers=worker_headers, json=payload).status_code == 403
        assert client.get(base, headers=operator_headers, params={
            "week_start_date": week,
        }).status_code == 200
        assert client.put(base, headers=operator_headers, json=payload).status_code == 403

        saved = client.put(base, headers=manager_headers, json=payload)
        assert saved.status_code == 200, saved.text
        created = saved.json()
        assert created["user_id"] == worker_id
        assert created["week_start_date"] == week
        assert created["remarks"] == "1 SL, 2h AL on 20/11"
        assert created["created_by"] == manager_id
        assert created["updated_by"] == manager_id
        assert datetime.fromisoformat(created["created_at"].replace("Z", "+00:00")).tzinfo
        assert datetime.fromisoformat(created["updated_at"].replace("Z", "+00:00")).tzinfo

        read = client.get(base, headers=manager_headers, params={"week_start_date": week})
        assert read.status_code == 200, read.text
        assert read.json()["week_start_date"] == week
        assert any(item["id"] == created["id"] for item in read.json()["items"])

        with SessionLocal() as db:
            initial_audit = db.scalar(select(func.count(AuditEvent.id)).where(
                AuditEvent.actor_user_id == manager_id,
                AuditEvent.target_type == "attendance_weekly_remark",
            )) or 0
            assert initial_audit == 1

        # The same value must not create a duplicate row or audit event.
        repeat = client.put(base, headers=manager_headers, json={
            **payload, "remarks": "1 SL, 2h AL on 20/11",
        })
        assert repeat.status_code == 200, repeat.text
        assert repeat.json()["id"] == created["id"]
        assert repeat.json()["updated_at"] == created["updated_at"]

        updated = client.put(base, headers=manager_headers, json={
            **payload, "remarks": "Additional Saturday shift and rate review",
        })
        assert updated.status_code == 200, updated.text
        assert updated.json()["id"] == created["id"]
        assert updated.json()["remarks"] == "Additional Saturday shift and rate review"

        # A separate pay week must have an independent note.
        other_week = client.put(base, headers=manager_headers, json={
            **payload, "week_start_date": next_week, "remarks": "2 AL",
        })
        assert other_week.status_code == 200, other_week.text
        assert other_week.json()["id"] != created["id"]
        other_week_read = client.get(base, headers=manager_headers, params={
            "week_start_date": next_week,
        })
        assert other_week_read.status_code == 200
        assert any(
            item["id"] == other_week.json()["id"]
            for item in other_week_read.json()["items"]
        )

        # Remarks also show up in the printable report, without changing hours.
        report = client.get("/api/v1/admin/attendance/weekly-report", headers=manager_headers,
                            params={"week_start": week})
        assert report.status_code == 200, report.text
        person = next(item for item in report.json()["employees"] if item["user_id"] == worker_id)
        assert person["remarks"] == "Additional Saturday shift and rate review"
        assert person["period_seconds"] == 0  # no attendance was entered for this worker

        # Invalid dates, empty input, unknown user, oversized notes.
        invalid_payloads = [
            ({**payload, "week_start_date": "2026-11-19"}, 422),
            ({**payload, "remarks": "   "}, 422),
            ({**payload, "remarks": "x" * 5001}, 422),
            ({**payload, "user_id": 0}, 422),
            ({**payload, "user_id": 2147483647}, 404),
        ]
        for invalid_payload, expected_status in invalid_payloads:
            result = client.put(base, headers=manager_headers, json=invalid_payload)
            assert result.status_code == expected_status, (invalid_payload.keys(), result.text)
        assert client.get(base, headers=manager_headers, params={
            "week_start_date": "2026-11-19",
        }).status_code == 422

        denied_delete = client.delete(f"{base}/{worker_id}", headers=operator_headers,
                                      params={"week_start_date": week})
        assert denied_delete.status_code == 403
        invalid_delete = client.delete(f"{base}/{worker_id}", headers=manager_headers,
                                       params={"week_start_date": "2026-11-19"})
        assert invalid_delete.status_code == 422

        erased = client.delete(f"{base}/{worker_id}", headers=manager_headers,
                               params={"week_start_date": week})
        assert erased.status_code == 204, erased.text
        repeated_delete = client.delete(f"{base}/{worker_id}", headers=manager_headers,
                                        params={"week_start_date": week})
        assert repeated_delete.status_code == 204, repeated_delete.text

        after = client.get(base, headers=manager_headers, params={"week_start_date": week})
        assert after.status_code == 200
        assert not any(item["user_id"] == worker_id for item in after.json()["items"])
        other_after = client.get(base, headers=manager_headers, params={
            "week_start_date": next_week,
        })
        assert any(item["id"] == other_week.json()["id"] for item in other_after.json()["items"])

        with SessionLocal() as db:
            saved_rows = db.scalars(select(AttendanceWeeklyRemark).where(
                AttendanceWeeklyRemark.user_id == worker_id,
            )).all()
            assert len(saved_rows) == 1  # only the next week's remark survives
            audit_rows = db.scalars(select(AuditEvent).where(
                AuditEvent.actor_user_id == manager_id,
                AuditEvent.target_type == "attendance_weekly_remark",
            )).all()
            assert len(audit_rows) == 4  # create, edit, next week create, delete
            assert {a.event_type for a in audit_rows} == {
                "attendance.weekly_remark.created",
                "attendance.weekly_remark.updated",
                "attendance.weekly_remark.deleted",
            }
            # Free-text payroll notes must NOT be copied into the audit log.
            assert all("Additional Saturday shift" not in str(a.metadata_json) for a in audit_rows)
    finally:
        # Restore operator grants even when an assertion fails.
        with SessionLocal() as db:
            for row in db.scalars(select(RolePermission).where(
                RolePermission.role == "operator",
                RolePermission.permission_id.in_(permission_ids),
            )):
                db.delete(row)
            db.flush()
            for permission_id in previous_grants:
                db.add(RolePermission(role="operator", permission_id=permission_id))
            db.commit()


def test_admin_pay_week_handles_sydney_daylight_saving_boundaries() -> None:
    """Sydney DST hour changes must not shift attendance into other weeks."""
    Base.metadata.create_all(engine)
    suffix = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")
    with SessionLocal() as db:
        manager = _weekly_test_user(
            db, suffix=f"dst-manager-{suffix}", name="DST Test Manager", role="admin",
        )
        worker = _weekly_test_user(
            db, suffix=f"dst-worker-{suffix}", name="DST Test Worker", role="employee",
        )
        manager_username, worker_id = manager.username, worker.id
        before = _weekly_test_session(
            user_id=worker_id,
            on=(2026, 9, 29, 23, 30), off=(2026, 9, 29, 23, 50),
        )
        # Sydney jumps 02:00 -> 03:00 on Sunday 4 October 2026;
        # 01:50 AEST to 03:10 AEDT equals 20 minutes, not 80.
        transition = _weekly_test_session(
            user_id=worker_id,
            on=(2026, 10, 4, 1, 50), off=(2026, 10, 4, 3, 10),
        )
        after = _weekly_test_session(
            user_id=worker_id,
            on=(2026, 10, 7, 0, 0), off=(2026, 10, 7, 0, 20),
        )
        db.add_all([before, transition, after])
        db.commit()
        before_id, transition_id, after_id = before.id, transition.id, after.id

    client = TestClient(app)
    headers = _weekly_test_headers(client, manager_username)
    response = client.get(
        "/api/v1/admin/attendance/weekly-report",
        headers=headers,
        params={"week_start": "2026-10-04"},
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["start_date"] == "2026-09-30"
    assert report["end_date"] == "2026-10-06"
    person = next(item for item in report["employees"] if item["user_id"] == worker_id)
    sunday = person["days"]["2026-10-04"]
    assert len(sunday["sessions"]) == 1
    assert sunday["sessions"][0]["id"] == transition_id
    assert sunday["sessions"][0]["duration_seconds"] == 1200
    assert sunday["completed_seconds"] == 1200
    assert person["workday_seconds"] == 0
    assert person["weekend_seconds"] == 1200
    ids_in_period = {
        item["id"] for day in person["days"].values() for item in day["sessions"]
    }
    assert before_id not in ids_in_period
    assert after_id not in ids_in_period
