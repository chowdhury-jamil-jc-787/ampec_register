"""Attendance and GPS request/response contracts."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import Field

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

    The service layer performs the final geofence validation.
    """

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

    Example:

        08:00 -> 08:30 = attendance row #1
        08:45 -> 09:20 = attendance row #2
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

    This is intentionally separate from AttendancePublic because
    history also includes calculated duration information.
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

    # True when the employee has Clocked In but has not yet
    # Clocked Out from this session.
    is_active: bool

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

    This is used by:

        GET /api/v1/attendance/history

    Example:

        14 Aug 2026
        ---------------------------
        Sessions:      15
        Total Worked:  7h 42m
        First In:      08:01
        Last Out:      17:18
    """

    date: date

    # Total number of Clock In sessions recorded for the day.
    session_count: int = Field(
        ge=0,
    )

    # Number of sessions that already have a Clock Out.
    completed_session_count: int = Field(
        ge=0,
    )

    # Normally 0 or 1 because active_attendance prevents
    # multiple simultaneous active sessions.
    open_session_count: int = Field(
        ge=0,
    )

    # Indicates whether the employee currently has an open
    # session belonging to this business day.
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
    # Daily Boundaries
    # --------------------------------------------------------

    first_check_in: datetime | None = None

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

    This keeps the mobile history page compact even when an
    employee Clocks In / Out many times during one day.
    """

    items: list[AttendanceDaySummary]

    limit: int = Field(
        ge=1,
    )

    has_more: bool

    # Cursor for the next history request.

    # Example:
    #
    #     GET /attendance/history
    #
    # returns:
    #
    #     next_before_date = 2026-08-05
    #
    # next request:
    #
    #     GET /attendance/history?before_date=2026-08-05
    #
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

        GET /api/v1/attendance/history/2026-08-14

    The response contains the day's summary plus every individual
    Clock In -> Clock Out session.
    """

    date: date

    session_count: int = Field(
        ge=0,
    )

    completed_session_count: int = Field(
        ge=0,
    )

    open_session_count: int = Field(
        ge=0,
    )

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