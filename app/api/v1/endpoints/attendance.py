"""Operator check-in/check-out and personal attendance history."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.deps import DBSession, OperatorUser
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
# Current Attendance Status
# ============================================================


@router.get(
    "/status",
    response_model=AttendanceStatusResponse,
)
def status(
    user: OperatorUser,
    db: DBSession,
) -> AttendanceStatusResponse:
    """Return this operator's active attendance, including overnight shifts.

    The service checks the scheduled finish and handles forgotten clock-outs.
    This read-only endpoint leaves any rollover to the next valid clock-in.
    """
    attendance = attendance_service.get_active_attendance(db, user.id)
    return AttendanceStatusResponse(
        checked_in=attendance is not None,
        active_attendance=(
            AttendancePublic.model_validate(attendance)
            if attendance is not None
            else None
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
    user: OperatorUser,
    db: DBSession,
) -> AttendanceActionResponse:
    """
    Clock the currently authenticated operator in.

    Backend processing:

    1. Validate operator account.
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
    user: OperatorUser,
    db: DBSession,
) -> AttendanceActionResponse:
    """
    Clock the currently authenticated operator out.

    Backend processing:

    - Validate operator account.
    - Validate GPS/geofence.
    - Find current active attendance.
    - Lock attendance state.
    - Save Clock Out timestamp.
    - Save Clock Out GPS information.
    - Set status to checked_out.
    - Remove active_attendance.
    - Preserve permanent attendance history.
    - Record audit event.

    The next successful Clock In creates a new attendance session.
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
    user: OperatorUser,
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
    Return the signed-in operator's attendance grouped by business day.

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

    An unresolved Missing Clock Out contributes zero duration to the
    daily total.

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
    user: OperatorUser,
    db: DBSession,
) -> AttendanceDayDetailResponse:
    """
    Return the signed-in operator's sessions for one business day.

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

    Missing clock-outs contribute zero duration to the daily total.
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
