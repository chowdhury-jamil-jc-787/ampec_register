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
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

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