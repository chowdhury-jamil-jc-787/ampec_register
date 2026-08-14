"""Administrator request contracts."""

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