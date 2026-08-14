"""End-to-end API flow using SQLite.

Production uses the same service layer on MySQL.

This integration test covers:

- Admin login
- Employee creation
- Employee login
- Normal Clock In / Clock Out
- Forgotten previous-day Clock Out
- Automatic missing_clock_out transition
- New-day Clock In after a forgotten Clock Out
- Admin historical missing Clock Out correction
- Admin Clock Out of a currently active employee
- Attendance status updates
- Guest registration
- Guest Clock In / Clock Out
"""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.core.security import hash_password
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.main import app
from app.models.attendance import Attendance
from app.models.user import User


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