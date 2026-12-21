"""Attendance and GPS request/response contracts."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import AwareDatetime, Field

from app.schemas.common import APIModel


# ============================================================
# GPS / Location
# ============================================================


class LocationPayload(APIModel):
    """
    GPS coordinates submitted by the mobile application.

    latitude:
        Device latitude.

    longitude:
        Device longitude.

    accuracy:
        GPS accuracy reported by the device in metres.

    The backend performs the final geofence validation.
    """

    captured_at: AwareDatetime | None = Field(
        default=None, description="Time of the device location fix, with UTC offset.",
    )

    latitude: float = Field(
        ge=-90,
        le=90,
    )

    longitude: float = Field(
        ge=-180,
        le=180,
    )

    accuracy: float | None = Field(
        default=None,
        ge=0,
        le=10000,
    )


# ============================================================
# Attendance Public Model
# ============================================================


class AttendancePublic(APIModel):
    """
    Public representation of one attendance session.

    Every Clock In -> Clock Out pair creates one Attendance row.

    A forgotten previous-day Clock Out may have:

        status = missing_clock_out
        check_out_at = null

    until an administrator corrects the attendance.
    """

    id: int
    user_id: int

    status: str

    check_in_at: datetime
    check_out_at: datetime | None

    check_in_latitude: Decimal
    check_in_longitude: Decimal
    check_in_accuracy: Decimal | None
    check_in_distance: Decimal

    check_out_latitude: Decimal | None
    check_out_longitude: Decimal | None
    check_out_accuracy: Decimal | None
    check_out_distance: Decimal | None


# ============================================================
# Current Attendance Status
# ============================================================


class AttendanceStatusResponse(APIModel):
    """
    Current Clock In / Clock Out state for the logged-in employee.

    checked_in:
        True only when the employee has a valid current active
        attendance session.

    active_attendance:
        Current active attendance session when available.
    """

    checked_in: bool

    active_attendance: AttendancePublic | None


# ============================================================
# Clock In / Clock Out Response
# ============================================================


class AttendanceActionResponse(APIModel):
    """
    Response returned after a successful Clock In or Clock Out.
    """

    success: bool = True

    message: str

    distance_from_site_meters: float

    attendance: AttendancePublic


# ============================================================
# Attendance History Session
# ============================================================


class AttendanceHistorySession(APIModel):
    """
    One Clock In -> Clock Out session displayed inside a day's
    attendance history.

    Missing Clock Out example:

        {
            "status": "missing_clock_out",
            "check_out_at": null,
            "duration_minutes": 0,
            "is_active": false,
            "is_missing_clock_out": true
        }

    Missing sessions contribute zero worked time until an
    administrator provides the correct Clock Out time.
    """

    id: int

    status: str

    check_in_at: datetime | None
    check_out_at: datetime | None

    # --------------------------------------------------------
    # Calculated duration
    # --------------------------------------------------------

    duration_seconds: int = Field(
        ge=0,
    )

    duration_minutes: int = Field(
        ge=0,
    )

    duration_display: str

    # True only when this is the employee's valid current
    # business-day active attendance session.
    is_active: bool

    # True when the employee forgot to Clock Out and the
    # attendance requires administrator review/correction.
    is_missing_clock_out: bool = False

    # --------------------------------------------------------
    # Clock In GPS
    # --------------------------------------------------------

    check_in_latitude: float | None = None
    check_in_longitude: float | None = None
    check_in_accuracy: float | None = None
    check_in_distance: float | None = None

    # --------------------------------------------------------
    # Clock Out GPS
    # --------------------------------------------------------

    check_out_latitude: float | None = None
    check_out_longitude: float | None = None
    check_out_accuracy: float | None = None
    check_out_distance: float | None = None


# ============================================================
# Daily Attendance Summary
# ============================================================


class AttendanceDaySummary(APIModel):
    """
    Compact attendance summary for one business day.

    Used by:

        GET /api/v1/attendance/history

    Example:

        13 Aug 2026
        --------------------------------
        Sessions:              5
        Completed:             4
        Missing Clock Out:     1
        Total Worked:          6h 25m
        First In:              08:01
        Last Valid Out:        16:55
        Needs Review:          Yes

    A missing Clock Out does not contribute unlimited working time.
    Its duration remains zero until corrected by an administrator.
    """

    date: date

    # Total number of Clock In sessions created on this date.
    session_count: int = Field(
        ge=0,
    )

    # Number of sessions that have a valid Clock Out.
    completed_session_count: int = Field(
        ge=0,
    )

    # Number of currently active sessions.
    #
    # Normally:
    #     0 or 1
    #
    # Previous-day missing sessions are NOT counted as open.
    open_session_count: int = Field(
        ge=0,
    )

    # Number of attendance sessions requiring administrator
    # review because Clock Out was forgotten.
    missing_clock_out_count: int = Field(
        ge=0,
    )

    # Convenient flag for Android UI.
    #
    # Example:
    #     true -> show "Missing Clock Out" warning/badge.
    has_missing_clock_out: bool

    # True only when the employee has a valid active session
    # belonging to the current business day.
    currently_checked_in: bool

    # --------------------------------------------------------
    # Worked Duration
    # --------------------------------------------------------

    # Sum of valid attendance-session durations.
    #
    # Missing Clock Out sessions contribute 0 until corrected.
    total_worked_seconds: int = Field(
        ge=0,
    )

    total_worked_minutes: int = Field(
        ge=0,
    )

    total_worked_display: str

    # --------------------------------------------------------
    # Daily Boundaries
    # --------------------------------------------------------

    # Earliest Clock In recorded for the day.
    first_check_in: datetime | None = None

    # Latest valid completed Clock Out.
    #
    # Missing Clock Out rows have check_out_at=null and therefore
    # do not affect this field.
    last_check_out: datetime | None = None


# ============================================================
# Attendance History Pagination
# ============================================================


class AttendanceHistoryResponse(APIModel):
    """
    Paginated employee attendance history grouped by business date.

    IMPORTANT:

        limit=10

    means:

        10 attendance DAYS

    not:

        10 attendance session rows.

    Example request:

        GET /api/v1/attendance/history?limit=10

    Example next page:

        GET /api/v1/attendance/history
            ?limit=10
            &before_date=2026-08-05
    """

    items: list[AttendanceDaySummary]

    limit: int = Field(
        ge=1,
    )

    has_more: bool

    # Date cursor supplied by the backend for loading older days.
    next_before_date: date | None = None


# ============================================================
# One-Day Attendance Detail
# ============================================================


class AttendanceDayDetailResponse(APIModel):
    """
    Full attendance details for one business date.

    Used by:

        GET /api/v1/attendance/history/{attendance_date}

    Example:

        GET /api/v1/attendance/history/2026-08-13

    If an employee forgot to Clock Out, the response may contain:

        {
            "missing_clock_out_count": 1,
            "has_missing_clock_out": true,
            "sessions": [
                {
                    "status": "missing_clock_out",
                    "check_out_at": null,
                    "duration_minutes": 0,
                    "is_missing_clock_out": true
                }
            ]
        }

    After the administrator provides a valid Clock Out time, that
    same attendance record becomes checked_out and its duration is
    included automatically in the daily totals.
    """

    date: date

    # --------------------------------------------------------
    # Session Counts
    # --------------------------------------------------------

    session_count: int = Field(
        ge=0,
    )

    completed_session_count: int = Field(
        ge=0,
    )

    open_session_count: int = Field(
        ge=0,
    )

    missing_clock_out_count: int = Field(
        ge=0,
    )

    has_missing_clock_out: bool

    currently_checked_in: bool

    # --------------------------------------------------------
    # Worked Duration
    # --------------------------------------------------------

    total_worked_seconds: int = Field(
        ge=0,
    )

    total_worked_minutes: int = Field(
        ge=0,
    )

    total_worked_display: str

    # --------------------------------------------------------
    # Daily First / Last Attendance
    # --------------------------------------------------------

    first_check_in: datetime | None = None

    last_check_out: datetime | None = None

    # --------------------------------------------------------
    # Individual Attendance Sessions
    # --------------------------------------------------------

    sessions: list[AttendanceHistorySession]