"""Employee check-in/check-out and personal attendance history."""

from datetime import date, datetime, timezone
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, Request

from app.api.deps import CurrentUser, DBSession
from app.core.config import settings
from app.schemas.attendance import (
    AttendanceActionResponse,
    AttendanceDayDetailResponse,
    AttendanceHistoryResponse,
    AttendancePublic,
    AttendanceStatusResponse,
    LocationPayload,
)
from app.services import attendance as attendance_service
from app.services.audit import audit_context_from_request
from app.services.messages import employee_outro_message


router = APIRouter()


# ============================================================
# Internal Helpers
# ============================================================


def _is_previous_business_day(check_in_at: datetime) -> bool:
    """
    Return True when the attendance Clock In belongs to an older
    business day.

    This is important for forgotten Clock Outs.

    Example:

        13 Aug
        08:00 -> Clock In
        Employee forgets Clock Out

        14 Aug
        Employee opens app

    /attendance/status must report the employee as available to
    Clock In again instead of forcing the Android app to continue
    showing the Clock Out button.

    The actual database transition to:

        missing_clock_out

    is performed atomically by the attendance service when the
    employee submits the new Clock In request.
    """

    business_timezone = ZoneInfo(
        settings.business_timezone
    )

    if check_in_at.tzinfo is None:
        check_in_utc = check_in_at.replace(
            tzinfo=timezone.utc
        )
    else:
        check_in_utc = check_in_at.astimezone(
            timezone.utc
        )

    check_in_business_date = (
        check_in_utc
        .astimezone(business_timezone)
        .date()
    )

    current_business_date = (
        datetime.now(timezone.utc)
        .astimezone(business_timezone)
        .date()
    )

    return (
        check_in_business_date
        < current_business_date
    )


# ============================================================
# Current Attendance Status
# ============================================================


@router.get(
    "/status",
    response_model=AttendanceStatusResponse,
)
def status(
    user: CurrentUser,
    db: DBSession,
) -> AttendanceStatusResponse:
    """
    Return the employee's current Clock In / Clock Out status.

    Normal Clocked Out response:

        {
            "checked_in": false,
            "active_attendance": null
        }

    Normal Clocked In response:

        {
            "checked_in": true,
            "active_attendance": {...}
        }

    Forgotten Clock Out behavior:

        13 Aug:
            Employee Clocked In but forgot to Clock Out.

        14 Aug:
            /status returns checked_in=false so Android displays
            the Clock In button.

        When the employee performs the new Clock In, the backend:

            1. Marks the previous attendance as missing_clock_out.
            2. Keeps the previous check_out_at as NULL.
            3. Removes the old active_attendance record.
            4. Creates the new day's attendance session.

    This allows employees to continue working without losing the
    unresolved attendance record that requires admin review.
    """

    attendance = (
        attendance_service.get_active_attendance(
            db,
            user.id,
        )
    )

    if attendance is None:
        return AttendanceStatusResponse(
            checked_in=False,
            active_attendance=None,
        )

    # --------------------------------------------------------
    # Previous-day active attendance means the employee forgot
    # to Clock Out.
    #
    # Do not present this stale session as the employee's
    # current Clock In state.
    #
    # Database cleanup happens during the new Clock In request
    # so the change and creation of the new session occur in
    # one transaction.
    # --------------------------------------------------------

    if _is_previous_business_day(
        attendance.check_in_at
    ):
        return AttendanceStatusResponse(
            checked_in=False,
            active_attendance=None,
        )

    return AttendanceStatusResponse(
        checked_in=True,
        active_attendance=(
            AttendancePublic.model_validate(
                attendance
            )
        ),
    )


# ============================================================
# Clock In
# ============================================================


@router.post(
    "/check-in",
    response_model=AttendanceActionResponse,
)
def check_in(
    payload: LocationPayload,
    request: Request,
    user: CurrentUser,
    db: DBSession,
) -> AttendanceActionResponse:
    """
    Clock the currently authenticated employee in.

    Backend processing:

    1. Validate employee account.
    2. Validate GPS coordinates.
    3. Validate GPS accuracy.
    4. Validate geofence.
    5. Lock attendance state.
    6. Check existing active attendance.

    Existing attendance from TODAY:

        Reject with:

            409 already_checked_in

    Existing attendance from a PREVIOUS BUSINESS DAY:

        Previous attendance:
            status = missing_clock_out
            check_out_at = NULL

        Old active_attendance:
            removed

        New attendance:
            created normally

    This allows:

        13 Aug
        08:00 -> Clock In
        Forgot Clock Out

        14 Aug
        08:05 -> Clock In successfully

    while preserving the missing 13 August attendance for
    administrator review.

    Every successful new Clock In creates a separate Attendance row.
    """

    attendance, geofence = (
        attendance_service.check_in(
            db,
            user=user,
            location=payload,
            context=audit_context_from_request(
                request
            ),
        )
    )

    return AttendanceActionResponse(
        message=employee_outro_message(
            user.full_name,
            "check_in",
        ),
        distance_from_site_meters=round(
            geofence.distance_meters,
            2,
        ),
        attendance=(
            AttendancePublic.model_validate(
                attendance
            )
        ),
    )


# ============================================================
# Clock Out
# ============================================================


@router.post(
    "/check-out",
    response_model=AttendanceActionResponse,
)
def check_out(
    payload: LocationPayload,
    request: Request,
    user: CurrentUser,
    db: DBSession,
) -> AttendanceActionResponse:
    """
    Clock the currently authenticated employee out.

    Backend processing:

    - Validate employee account.
    - Validate GPS/geofence.
    - Find current active attendance.
    - Lock attendance state.
    - Save Clock Out timestamp.
    - Save Clock Out GPS information.
    - Set status to checked_out.
    - Remove active_attendance.
    - Preserve permanent attendance history.
    - Record audit event.

    After Clock Out, the employee may immediately Clock In again.
    The next Clock In creates a new attendance session.
    """

    attendance, geofence = (
        attendance_service.check_out(
            db,
            user=user,
            location=payload,
            context=audit_context_from_request(
                request
            ),
        )
    )

    return AttendanceActionResponse(
        message=employee_outro_message(
            user.full_name,
            "check_out",
        ),
        distance_from_site_meters=round(
            geofence.distance_meters,
            2,
        ),
        attendance=(
            AttendancePublic.model_validate(
                attendance
            )
        ),
    )


# ============================================================
# Attendance History - Daily Summary
# ============================================================


@router.get(
    "/history",
    response_model=AttendanceHistoryResponse,
)
def history(
    user: CurrentUser,
    db: DBSession,
    limit: Annotated[
        int,
        Query(
            ge=1,
            le=100,
            description=(
                "Maximum number of attendance DAYS to return. "
                "This is not the number of individual sessions."
            ),
        ),
    ] = 10,
    before_date: Annotated[
        date | None,
        Query(
            description=(
                "Date cursor for older attendance history. "
                "Returns attendance days before this date. "
                "Format: YYYY-MM-DD."
            ),
        ),
    ] = None,
) -> AttendanceHistoryResponse:
    """
    Return employee attendance grouped by business day.

    Example:

        GET /api/v1/attendance/history?limit=10

    limit=10 means:

        10 attendance DAYS

    not:

        10 attendance rows.

    If one day has 15 Clock In / Clock Out sessions, that date
    still appears as one daily summary.

    Daily response supports:

        session_count
        completed_session_count
        open_session_count
        missing_clock_out_count
        has_missing_clock_out
        currently_checked_in
        total_worked_seconds
        total_worked_minutes
        total_worked_display
        first_check_in
        last_check_out

    Missing Clock Out example:

        {
            "date": "2026-08-13",
            "session_count": 5,
            "completed_session_count": 4,
            "open_session_count": 0,
            "missing_clock_out_count": 1,
            "has_missing_clock_out": true,
            "currently_checked_in": false,
            "total_worked_minutes": 385,
            "total_worked_display": "6h 25m"
        }

    An unresolved Missing Clock Out contributes zero duration until
    the administrator provides the correct Clock Out time.

    Pagination:

        First request:

            GET /api/v1/attendance/history?limit=10

        Example response:

            {
                "items": [...],
                "limit": 10,
                "has_more": true,
                "next_before_date": "2026-08-05"
            }

        Next request:

            GET /api/v1/attendance/history
                ?limit=10
                &before_date=2026-08-05
    """

    result = (
        attendance_service.get_attendance_history(
            db,
            user_id=user.id,
            before_date=before_date,
            limit=limit,
        )
    )

    return (
        AttendanceHistoryResponse.model_validate(
            result
        )
    )


# ============================================================
# Attendance History - One Day Details
# ============================================================


@router.get(
    "/history/{attendance_date}",
    response_model=AttendanceDayDetailResponse,
)
def history_day(
    attendance_date: date,
    user: CurrentUser,
    db: DBSession,
) -> AttendanceDayDetailResponse:
    """
    Return every attendance session for one business day.

    Example:

        GET /api/v1/attendance/history/2026-08-13

    Normal completed session:

        {
            "status": "checked_out",
            "check_in_at": "...",
            "check_out_at": "...",
            "duration_minutes": 60,
            "is_active": false,
            "is_missing_clock_out": false
        }

    Missing Clock Out session:

        {
            "status": "missing_clock_out",
            "check_in_at": "...",
            "check_out_at": null,
            "duration_seconds": 0,
            "duration_minutes": 0,
            "duration_display": "0m",
            "is_active": false,
            "is_missing_clock_out": true
        }

    This allows Android to display something such as:

        08:05 AM -> Missing Clock Out

    rather than incorrectly displaying a continuously increasing
    working duration.

    Once an administrator supplies a valid Clock Out time, that same
    attendance record becomes:

        status = checked_out

    and its duration automatically contributes to the daily total.
    """

    result = (
        attendance_service.get_attendance_day(
            db,
            user_id=user.id,
            attendance_date=attendance_date,
        )
    )

    return (
        AttendanceDayDetailResponse.model_validate(
            result
        )
    )