"""Administrator request, dashboard, and weekly attendance contracts."""

from datetime import date

from pydantic import AwareDatetime, EmailStr, Field, field_validator

from app.domain.leave_enums import LeaveType
from app.schemas.common import APIModel


# User Management
class UserCreateRequest(APIModel):
    employee_no: str = Field(min_length=1, max_length=50)
    username: str = Field(min_length=3, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")
    email: EmailStr | None = None
    full_name: str = Field(min_length=2, max_length=200)
    department: str | None = Field(default=None, min_length=1, max_length=100)
    position: str | None = Field(default=None, min_length=1, max_length=150)
    access_page: str = Field(default="employee", pattern=r"^(admin|employee)$")
    password: str = Field(min_length=12, max_length=256)
    role: str = Field(default="employee", pattern=r"^(admin|operator|employee)$")


class UserUpdateRequest(APIModel):
    email: EmailStr | None = None
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    department: str | None = Field(default=None, min_length=1, max_length=100)
    position: str | None = Field(default=None, min_length=1, max_length=150)
    access_page: str | None = Field(default=None, pattern=r"^(admin|employee)$")
    role: str | None = Field(default=None, pattern=r"^(admin|operator|employee)$")
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)


# Administrator Attendance Correction
class AdminAttendanceClockOutRequest(APIModel):
    """Manual clock-out or historical missing clock-out correction."""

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


<<<<<<< Updated upstream
# Legacy Dashboard Active Attendance
=======
# ============================================================
# Weekly Attendance Remarks (Wednesday-Tuesday Pay Cycle)
# ============================================================


class AdminAttendanceWeeklyRemarkUpsertRequest(APIModel):
    """Create or update one employee's manual remarks for a pay week.

    Pass the Wednesday of the pay cycle in Australia/Sydney local dates.
    Send a DELETE request to the remarks endpoint to remove an existing note;
    a blank remarks string is not treated as a valid save.

    Remarks are informational and never alter calculated attendance hours.
    """

    user_id: int = Field(
        ge=1,
        description="Employee receiving the weekly remark.",
    )

    week_start_date: date = Field(
        description="Wednesday (Sydney local date) starting the pay week.",
    )

    remarks: str = Field(
        min_length=1,
        max_length=5000,
        description="Administrator-entered weekly payroll/attendance notes.",
    )

    @field_validator("week_start_date")
    @classmethod
    def validate_week_start_is_wednesday(cls, value: date) -> date:
        if value.weekday() != 2:
            raise ValueError(
                "week_start_date must be a Wednesday "
                "(Australia/Sydney local calendar date)."
            )
        return value


class AdminAttendanceWeeklyRemarkResponse(APIModel):
    """One saved weekly remark with its creator/editor audit references."""

    id: int = Field(ge=1)
    user_id: int = Field(ge=1)
    week_start_date: date
    remarks: str
    created_by: int | None = Field(default=None, ge=1)
    updated_by: int | None = Field(default=None, ge=1)
    created_at: AwareDatetime
    updated_at: AwareDatetime


class AdminAttendanceWeeklyRemarksResponse(APIModel):
    """All employee remarks for a selected Wednesday-Tuesday pay week."""

    week_start_date: date
    items: list[AdminAttendanceWeeklyRemarkResponse] = Field(
        default_factory=list,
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


>>>>>>> Stashed changes
class AdminDashboardActiveAttendance(APIModel):
    """Retained for backwards compatibility."""

    attendance_id: int = Field(ge=1)
    user_id: int = Field(ge=1)
    employee_no: str = Field(min_length=1, max_length=50)
    username: str = Field(min_length=1, max_length=100)
    full_name: str = Field(min_length=1, max_length=200)
    check_in_at: AwareDatetime
    elapsed_seconds: int = Field(ge=0)


# Dashboard Today's Attendance
class AdminDashboardAttendanceSession(APIModel):
    """One attendance session belonging to the current business date."""

    attendance_id: int = Field(ge=1)
    user_id: int = Field(ge=1)
    employee_no: str = Field(min_length=1, max_length=50)
    username: str = Field(min_length=1, max_length=100)
    full_name: str = Field(min_length=1, max_length=200)
    department: str | None = Field(default=None, max_length=100)
    position: str | None = Field(default=None, max_length=150)
    check_in_at: AwareDatetime
    check_out_at: AwareDatetime | None = None
    status: str = Field(pattern=r"^(checked_in|checked_out|missing_clock_out)$")
    duration_seconds: int = Field(
        ge=0,
        description=(
            "Completed sessions return their final duration. "
            "Currently active sessions return elapsed duration "
            "calculated against AdminDashboardResponse.server_now."
        ),
    )


# Dashboard Approved Leave Today
class AdminDashboardLeaveToday(APIModel):
    """Employee with approved leave on the current business date."""

    leave_request_id: int = Field(ge=1)
    user_id: int = Field(ge=1)
    employee_no: str = Field(min_length=1, max_length=50)
    username: str = Field(min_length=1, max_length=100)
    full_name: str = Field(min_length=1, max_length=200)
    department: str | None = Field(default=None, max_length=100)
    position: str | None = Field(default=None, max_length=150)
    leave_type: LeaveType
    other_leave_type: str | None = Field(default=None, max_length=150)
    start_date: date
    end_date: date
    total_days: int = Field(ge=1)


# Administrator Dashboard Response
class AdminDashboardResponse(APIModel):
    """Business-date KPIs, attendance sessions, and approved leave."""

    business_date: date
    server_now: AwareDatetime

    # Session-based attendance KPIs.
    total_clock_in_today: int = Field(ge=0)
    total_clock_out_today: int = Field(ge=0)
    guests_today: int = Field(ge=0)
    leave_today: int = Field(ge=0)

    # Pending leave notification count.
    pending_leave_requests: int = Field(
        ge=0,
        description=(
            "Exact number of pending Leave Requests. "
            "Android should hide the bell badge when this value is 0."
        ),
    )

    today_attendance: list[AdminDashboardAttendanceSession] = Field(default_factory=list)
    leave_today_users: list[AdminDashboardLeaveToday] = Field(default_factory=list)


# Weekly Attendance Remarks
class AdminAttendanceWeeklyRemarkUpsertRequest(APIModel):
    """Create or update an employee's remark for a Sydney payroll week."""

    user_id: int = Field(ge=1)
    week_start_date: date = Field(
        description="Wednesday starting the Wednesday-Tuesday Sydney payroll week.",
    )
    remarks: str = Field(
        min_length=1,
        max_length=5000,
        description="Administrator remarks for the selected employee and payroll week.",
    )


class AdminAttendanceWeeklyRemarkResponse(APIModel):
    """Stored weekly remark with creator and last-update information."""

    id: int = Field(ge=1)
    user_id: int = Field(ge=1)
    week_start_date: date
    remarks: str = Field(min_length=1, max_length=5000)
    created_by: int | None = Field(default=None, ge=1)
    updated_by: int | None = Field(default=None, ge=1)
    created_at: AwareDatetime
    updated_at: AwareDatetime


class AdminAttendanceWeeklyRemarksResponse(APIModel):
    """All stored employee remarks for the selected payroll week."""

    week_start_date: date
    items: list[AdminAttendanceWeeklyRemarkResponse] = Field(default_factory=list)