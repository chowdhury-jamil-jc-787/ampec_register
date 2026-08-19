"""Administrator request and dashboard contracts."""

from datetime import date

from pydantic import AwareDatetime, EmailStr, Field

from app.domain.leave_enums import LeaveType
from app.schemas.common import APIModel


# ============================================================
# User Management
# ============================================================


class UserCreateRequest(APIModel):
    employee_no: str = Field(
        min_length=1,
        max_length=50,
    )

    username: str = Field(
        min_length=3,
        max_length=100,
        pattern=r"^[A-Za-z0-9._-]+$",
    )

    email: EmailStr | None = None

    full_name: str = Field(
        min_length=2,
        max_length=200,
    )

    department: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )

    position: str | None = Field(
        default=None,
        min_length=1,
        max_length=150,
    )

    access_page: str = Field(
        default="employee",
        pattern=r"^(admin|employee)$",
    )

    password: str = Field(
        min_length=12,
        max_length=256,
    )

    role: str = Field(
        default="employee",
        pattern=r"^(admin|operator|employee)$",
    )


class UserUpdateRequest(APIModel):
    email: EmailStr | None = None

    full_name: str | None = Field(
        default=None,
        min_length=2,
        max_length=200,
    )

    department: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )

    position: str | None = Field(
        default=None,
        min_length=1,
        max_length=150,
    )

    access_page: str | None = Field(
        default=None,
        pattern=r"^(admin|employee)$",
    )

    role: str | None = Field(
        default=None,
        pattern=r"^(admin|operator|employee)$",
    )

    is_active: bool | None = None

    password: str | None = Field(
        default=None,
        min_length=12,
        max_length=256,
    )


# ============================================================
# Administrator Attendance Correction
# ============================================================


class AdminAttendanceClockOutRequest(APIModel):
    """
    Administrator Clock Out / missing-attendance correction request.

    Supports:

    1. Historical Missing Clock Out correction.
    2. Administrator Clock Out of a currently active employee.

    Historical correction requires a timezone-aware clock_out_at.

    For a currently active attendance session, clock_out_at may be
    omitted and the backend will use the current server time.

    A reason is always required and is stored in the audit log.
    """

    clock_out_at: AwareDatetime | None = Field(
        default=None,
        description=(
            "Manual Clock Out datetime including timezone. "
            "May be omitted when an administrator is Clocking Out "
            "a currently active employee, in which case the backend "
            "uses the current server time."
        ),
    )

    reason: str = Field(
        min_length=3,
        max_length=500,
        description=(
            "Required administrator reason for the attendance "
            "Clock Out or correction. This reason is stored in "
            "the audit log."
        ),
    )


# ============================================================
# Legacy Dashboard Active Attendance Item
#
# Temporarily retained because the existing admin endpoint still
# imports this class.
#
# The endpoint will be updated next to use:
#
#     AdminDashboardAttendanceSession
#
# instead.
# ============================================================


class AdminDashboardActiveAttendance(APIModel):
    attendance_id: int = Field(
        ge=1,
    )

    user_id: int = Field(
        ge=1,
    )

    employee_no: str = Field(
        min_length=1,
        max_length=50,
    )

    username: str = Field(
        min_length=1,
        max_length=100,
    )

    full_name: str = Field(
        min_length=1,
        max_length=200,
    )

    check_in_at: AwareDatetime

    elapsed_seconds: int = Field(
        ge=0,
    )


# ============================================================
# New Admin Dashboard - Today's Attendance Session
# ============================================================


class AdminDashboardAttendanceSession(APIModel):
    """
    One attendance session whose Clock In belongs to the current
    configured business date.

    The dashboard intentionally returns attendance SESSIONS rather
    than unique employees because Ampec Register allows multiple
    Clock In / Clock Out pairs per employee per day.

    Completed session:

        check_in_at     = timestamp
        check_out_at    = timestamp
        status          = checked_out
        duration_seconds = final duration

    Active session:

        check_in_at     = timestamp
        check_out_at    = null
        status          = checked_in
        duration_seconds = elapsed duration at server_now

    Android may increase duration_seconds locally once per second
    while check_out_at is null, until the next dashboard refresh.
    """

    attendance_id: int = Field(
        ge=1,
    )

    user_id: int = Field(
        ge=1,
    )

    employee_no: str = Field(
        min_length=1,
        max_length=50,
    )

    username: str = Field(
        min_length=1,
        max_length=100,
    )

    full_name: str = Field(
        min_length=1,
        max_length=200,
    )

    department: str | None = Field(
        default=None,
        max_length=100,
    )

    position: str | None = Field(
        default=None,
        max_length=150,
    )

    check_in_at: AwareDatetime

    check_out_at: AwareDatetime | None = None

    status: str = Field(
        pattern=r"^(checked_in|checked_out|missing_clock_out)$",
    )

    duration_seconds: int = Field(
        ge=0,
        description=(
            "Completed sessions return their final duration. "
            "Currently active sessions return elapsed duration "
            "calculated against AdminDashboardResponse.server_now."
        ),
    )


# ============================================================
# New Admin Dashboard - Approved Leave Today
# ============================================================


class AdminDashboardLeaveToday(APIModel):
    """
    One employee with APPROVED leave covering the current configured
    business date.

    Pending, rejected and cancelled Leave Requests must never appear
    in this collection.

    The backend uses leave_request_dates as the source of truth so
    skipped weekend dates do not accidentally appear as leave days.
    """

    leave_request_id: int = Field(
        ge=1,
    )

    user_id: int = Field(
        ge=1,
    )

    employee_no: str = Field(
        min_length=1,
        max_length=50,
    )

    username: str = Field(
        min_length=1,
        max_length=100,
    )

    full_name: str = Field(
        min_length=1,
        max_length=200,
    )

    department: str | None = Field(
        default=None,
        max_length=100,
    )

    position: str | None = Field(
        default=None,
        max_length=150,
    )

    leave_type: LeaveType

    other_leave_type: str | None = Field(
        default=None,
        max_length=150,
    )

    start_date: date

    end_date: date

    total_days: int = Field(
        ge=1,
    )


# ============================================================
# New Administrator Dashboard Response
# ============================================================


class AdminDashboardResponse(APIModel):
    """
    New Ampec Register administrator dashboard response.

    ============================================================
    KPI Definitions
    ============================================================

    total_clock_in_today
    ------------------------------------------------------------

    Number of ATTENDANCE SESSIONS whose check_in_at belongs to the
    current configured BUSINESS date.

    This is deliberately session-based.

    Example:

        Employee clocks in/out 3 times today.

    Contribution:

        total_clock_in_today += 3


    total_clock_out_today
    ------------------------------------------------------------

    Number of ATTENDANCE SESSIONS whose check_out_at belongs to the
    current configured BUSINESS date.

    Only successfully completed Clock Out sessions are counted.


    guests_today
    ------------------------------------------------------------

    Number of guest visits whose actual check_in_at belongs to the
    current configured BUSINESS date.

    Registered-only guests are not counted.


    leave_today
    ------------------------------------------------------------

    Number of employees with APPROVED Leave covering the current
    configured BUSINESS date.

    Only leave_request_dates belonging to:

        status = approved

    are counted.

    Pending, rejected and cancelled requests are excluded.


    pending_leave_requests
    ------------------------------------------------------------

    Exact number of Leave Requests waiting for administrator review.

    Used by the Admin Dashboard notification bell.

    Examples:

        0 -> no badge
        1 -> badge "1"
        5 -> badge "5"


    ============================================================
    Today's Attendance
    ============================================================

    today_attendance contains every attendance session that Clocked In
    during the current business date.

    It includes both:

        checked_in
        checked_out

    and is therefore different from the previous Active Attendance
    list, which returned only currently Clocked In sessions.


    ============================================================
    Leave Today
    ============================================================

    leave_today_users contains employees whose approved Leave includes
    the current business date.

    This list is used below the Microsoft/Outlook-style calendar and
    can also power a Leave Today dashboard preview.


    ============================================================
    Time Handling
    ============================================================

    business_date is determined using BUSINESS_TIMEZONE.

    Normally:

        Australia/Sydney

    server_now is one timezone-aware UTC snapshot captured by the
    backend.

    Active attendance duration_seconds values are calculated from that
    same server_now snapshot.

    Android may increase an active session's duration locally once per
    second until the dashboard is refreshed.
    """

    business_date: date

    server_now: AwareDatetime

    # ========================================================
    # KPI Cards
    # ========================================================

    total_clock_in_today: int = Field(
        ge=0,
    )

    total_clock_out_today: int = Field(
        ge=0,
    )

    guests_today: int = Field(
        ge=0,
    )

    leave_today: int = Field(
        ge=0,
    )

    # ========================================================
    # Notification Bell
    # ========================================================

    pending_leave_requests: int = Field(
        ge=0,
        description=(
            "Exact number of pending Leave Requests. "
            "Android should hide the bell badge when this value is 0."
        ),
    )

    # ========================================================
    # Today's Attendance Table
    # ========================================================

    today_attendance: list[
        AdminDashboardAttendanceSession
    ] = Field(
        default_factory=list,
    )

    # ========================================================
    # Approved Leave Today
    # ========================================================

    leave_today_users: list[
        AdminDashboardLeaveToday
    ] = Field(
        default_factory=list,
    )