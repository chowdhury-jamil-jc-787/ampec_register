"""Administrator request and dashboard contracts."""

from datetime import date

from pydantic import AwareDatetime, EmailStr, Field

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

    This request supports two scenarios.

    ------------------------------------------------------------
    1. Missing Clock Out
    ------------------------------------------------------------

    Example:

        Employee:
            13 Aug 08:00 -> Clock In
            Forgot to Clock Out

        Backend:
            status = missing_clock_out
            check_out_at = NULL

        Administrator later provides:

            {
                "clock_out_at": "2026-08-13T17:15:00+10:00",
                "reason": "Employee forgot to clock out"
            }

    The backend will validate that the supplied Clock Out time:

    - Is after the original Clock In.
    - Does not overlap another attendance session.
    - Does not extend into the employee's next attendance session.

    After successful correction:

        status = checked_out


    ------------------------------------------------------------
    2. Administrator Clock Out of Current Active Session
    ------------------------------------------------------------

    If an employee is currently Clocked In, an administrator may
    Clock Out that employee.

    The administrator may either:

    A. Supply a specific Clock Out time:

        {
            "clock_out_at": "2026-08-14T16:30:00+10:00",
            "reason": "Supervisor ended employee shift"
        }

    OR

    B. Omit clock_out_at:

        {
            "reason": "Supervisor clocked employee out"
        }

    When clock_out_at is omitted for a currently active session,
    the service layer will use the current server time.

    The backend must also remove the employee's active_attendance
    record so /attendance/status immediately reports:

        checked_in = false


    ------------------------------------------------------------
    Timezone requirement
    ------------------------------------------------------------

    clock_out_at must include a timezone offset.

    Valid:

        2026-08-13T17:15:00+10:00

    Valid UTC:

        2026-08-13T07:15:00Z

    Invalid:

        2026-08-13T17:15:00

    Using AwareDatetime prevents ambiguous administrator corrections.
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
# Administrator Dashboard - Live Attendance Item
# ============================================================


class AdminDashboardActiveAttendance(APIModel):
    """
    One employee who is CURRENTLY Clocked In.

    This object is used by the Admin Dashboard live attendance table.

    Important:

    This represents only the employee's current active attendance
    session.

    It is not an attendance-history summary.

    elapsed_seconds is calculated by the backend using the same
    server snapshot represented by AdminDashboardResponse.server_now.

    Flutter can then increase elapsed_seconds locally once per second
    until the dashboard is refreshed.

    This means the mobile application does not need to use the phone's
    current clock as the source of truth for the starting duration.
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

    check_in_at: AwareDatetime = Field(
        description=(
            "Current active attendance Clock In datetime returned "
            "with timezone information."
        ),
    )

    elapsed_seconds: int = Field(
        ge=0,
        description=(
            "Authoritative elapsed duration at the dashboard response "
            "snapshot. Flutter may increase this locally once per "
            "second until the next server refresh."
        ),
    )


# ============================================================
# Administrator Dashboard Response
# ============================================================


class AdminDashboardResponse(APIModel):
    """
    Administrator dashboard summary.

    KPI definitions
    ------------------------------------------------------------

    total_employees

        Total ACTIVE users whose role is employee.

        Admin and Operator accounts are excluded.


    clocked_in_today

        Number of ACTIVE employee accounts that recorded at least one
        successful Clock In during the current configured BUSINESS
        date.

        An employee remains counted even if they later Clocked Out.


    not_clocked_in_today

        Number of ACTIVE employee accounts that have not recorded any
        Clock In during the current configured BUSINESS date.

        Formula:

            total_employees - clocked_in_today


    guests_today

        Number of guest visits whose check_in_at belongs to the
        current configured BUSINESS date.

        Merely registered guests are not counted.


    active_now

        Number of employee attendance sessions that are CURRENTLY
        Clocked In.

        This should normally match the number of rows returned in:

            active_attendance


    Time handling
    ------------------------------------------------------------

    business_date is calculated using BUSINESS_TIMEZONE.

    Normally:

        Australia/Sydney

    server_now is returned as a timezone-aware UTC datetime.

    The Flutter application should use the server-provided
    elapsed_seconds as the starting point for each live timer.
    """

    business_date: date

    server_now: AwareDatetime

    total_employees: int = Field(
        ge=0,
    )

    clocked_in_today: int = Field(
        ge=0,
    )

    not_clocked_in_today: int = Field(
        ge=0,
    )

    guests_today: int = Field(
        ge=0,
    )

    active_now: int = Field(
        ge=0,
    )

    active_attendance: list[
        AdminDashboardActiveAttendance
    ] = Field(
        default_factory=list,
    )