"""Employee check-in/check-out and personal attendance history."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.deps import CurrentUser, DBSession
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
    user: CurrentUser,
    db: DBSession,
) -> AttendanceStatusResponse:
    """
    Return the employee's current attendance status.

    This endpoint tells the mobile application whether the
    employee is currently Clocked In.

    Example response when Clocked Out:

        {
            "checked_in": false,
            "active_attendance": null
        }

    Example response when Clocked In:

        {
            "checked_in": true,
            "active_attendance": {...}
        }
    """

    attendance = attendance_service.get_active_attendance(
        db,
        user.id,
    )

    return AttendanceStatusResponse(
        checked_in=attendance is not None,
        active_attendance=(
            AttendancePublic.model_validate(attendance)
            if attendance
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
    user: CurrentUser,
    db: DBSession,
) -> AttendanceActionResponse:
    """
    Clock the currently authenticated employee in.

    The backend:
    - Validates the employee account.
    - Validates GPS coordinates.
    - Validates GPS accuracy.
    - Validates the configured geofence.
    - Prevents duplicate active Clock In sessions.
    - Creates a permanent attendance record.
    - Creates the active_attendance record.
    - Records the audit event.

    Every successful Clock In creates a NEW attendance session.
    """

    attendance, geofence = attendance_service.check_in(
        db,
        user=user,
        location=payload,
        context=audit_context_from_request(request),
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
        attendance=AttendancePublic.model_validate(
            attendance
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

    The backend:
    - Validates the employee account.
    - Validates GPS/geofence.
    - Finds the employee's active attendance.
    - Updates that attendance session with Clock Out information.
    - Removes the active_attendance marker.
    - Keeps the completed attendance record permanently.
    - Records the audit event.

    After Clock Out, the employee may Clock In again and a new
    Attendance record will be created.
    """

    attendance, geofence = attendance_service.check_out(
        db,
        user=user,
        location=payload,
        context=audit_context_from_request(request),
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
        attendance=AttendancePublic.model_validate(
            attendance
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
    Return the employee's attendance history grouped by business day.

    IMPORTANT:
    Pagination is by DAY rather than by individual Clock In /
    Clock Out rows.

    Example:

        GET /api/v1/attendance/history?limit=10

    returns up to 10 attendance days.

    If 14 August contains 15 Clock In / Clock Out sessions,
    it still counts as ONE history item.

    Example:

        14 Aug 2026
        Sessions: 15
        Total Worked: 7h 42m
        First In: 08:01
        Last Out: 17:18

        13 Aug 2026
        Sessions: 8
        Total Worked: 8h 05m

    Pagination example:

        First request:

            GET /api/v1/attendance/history?limit=10

        Response:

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

    result = attendance_service.get_attendance_history(
        db,
        user_id=user.id,
        before_date=before_date,
        limit=limit,
    )

    return AttendanceHistoryResponse.model_validate(
        result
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
    Return all Clock In / Clock Out sessions for one business day.

    Example:

        GET /api/v1/attendance/history/2026-08-14

    If the employee Clocked In and Out 15 times on that date,
    all 15 sessions are returned.

    Example response concept:

        {
            "date": "2026-08-14",
            "session_count": 15,
            "completed_session_count": 15,
            "open_session_count": 0,
            "currently_checked_in": false,
            "total_worked_seconds": 27720,
            "total_worked_minutes": 462,
            "total_worked_display": "7h 42m",
            "first_check_in": "...",
            "last_check_out": "...",
            "sessions": [
                {
                    "id": 101,
                    "status": "checked_out",
                    "check_in_at": "...",
                    "check_out_at": "...",
                    "duration_seconds": 2040,
                    "duration_minutes": 34,
                    "duration_display": "34m",
                    "is_active": false,
                    ...
                }
            ]
        }

    The business-day boundaries are calculated by the service
    using BUSINESS_TIMEZONE, which for Ampec Register is normally:

        Australia/Sydney
    """

    result = attendance_service.get_attendance_day(
        db,
        user_id=user.id,
        attendance_date=attendance_date,
    )

    return AttendanceDayDetailResponse.model_validate(
        result
    )