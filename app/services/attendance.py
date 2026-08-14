"""Employee attendance transaction and history logic."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.time import utc_now
from app.domain.enums import AttendanceStatus, AuditEventType
from app.models.attendance import Attendance
from app.models.user import User
from app.repositories.attendance import AttendanceRepository
from app.repositories.users import UserRepository
from app.schemas.attendance import LocationPayload
from app.services.audit import AuditContext, record_event
from app.services.geofence import GeofenceResult, verify_location


# ============================================================
# Timezone Helpers
# ============================================================


def _business_timezone() -> ZoneInfo:
    """
    Return the configured Ampec business timezone.

    Example:
        Australia/Sydney

    ZoneInfo automatically handles daylight-saving transitions.
    """

    try:
        return ZoneInfo(settings.business_timezone)
    except Exception as exc:
        raise RuntimeError(
            f"Invalid BUSINESS_TIMEZONE: {settings.business_timezone}"
        ) from exc


def _as_utc_aware(value: datetime) -> datetime:
    """
    Convert a database datetime into an aware UTC datetime.

    MySQL commonly returns DATETIME values without tzinfo even when
    the application stores those values as UTC.

    If the value is already timezone-aware, it is normalized to UTC.
    """

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def _to_business_time(value: datetime | None) -> datetime | None:
    """
    Convert a UTC database datetime into BUSINESS_TIMEZONE.
    """

    if value is None:
        return None

    return _as_utc_aware(value).astimezone(
        _business_timezone()
    )


def _to_database_utc(value: datetime) -> datetime:
    """
    Convert a timezone-aware datetime to UTC for database comparison.

    Ampec Register stores attendance timestamps in UTC.

    MySQL DATETIME values are normally timezone-naive, therefore the
    timezone information is removed after converting to UTC.
    """

    if value.tzinfo is None:
        value = value.replace(
            tzinfo=_business_timezone()
        )

    utc_value = value.astimezone(timezone.utc)

    return utc_value.replace(tzinfo=None)


def _day_utc_boundaries(
    attendance_date: date,
) -> tuple[datetime, datetime]:
    """
    Return UTC database boundaries for one Ampec business day.

    Example:

        BUSINESS_TIMEZONE=Australia/Sydney
        attendance_date=2026-08-14

    The function creates:

        2026-08-14 00:00 Sydney
            through
        2026-08-15 00:00 Sydney

    and converts both boundaries to UTC.

    This correctly handles AEST/AEDT daylight-saving changes.
    """

    business_tz = _business_timezone()

    start_local = datetime.combine(
        attendance_date,
        time.min,
        tzinfo=business_tz,
    )

    end_local = datetime.combine(
        attendance_date + timedelta(days=1),
        time.min,
        tzinfo=business_tz,
    )

    return (
        _to_database_utc(start_local),
        _to_database_utc(end_local),
    )


# ============================================================
# Duration Helpers
# ============================================================


def _session_duration_seconds(
    attendance: Attendance,
    *,
    current_time: datetime | None = None,
) -> int:
    """
    Calculate duration of one attendance session in seconds.

    Completed session:
        check_out_at - check_in_at

    Active/open session:
        current UTC time - check_in_at

    Negative durations are protected against and returned as zero.
    """

    if attendance.check_in_at is None:
        return 0

    check_in = _as_utc_aware(
        attendance.check_in_at
    )

    if attendance.check_out_at is not None:
        end_time = _as_utc_aware(
            attendance.check_out_at
        )
    else:
        now = current_time or utc_now()
        end_time = _as_utc_aware(now)

    seconds = int(
        (end_time - check_in).total_seconds()
    )

    return max(seconds, 0)


def _format_duration(total_seconds: int) -> str:
    """
    Convert duration into a compact human-readable representation.

    Examples:
        1800  -> 30m
        3600  -> 1h 00m
        27720 -> 7h 42m
    """

    total_seconds = max(
        int(total_seconds),
        0,
    )

    total_minutes = total_seconds // 60

    hours, minutes = divmod(
        total_minutes,
        60,
    )

    if hours > 0:
        return f"{hours}h {minutes:02d}m"

    return f"{minutes}m"


# ============================================================
# Attendance Serialization Helpers
# ============================================================


def _attendance_session_to_dict(
    attendance: Attendance,
    *,
    current_time: datetime | None = None,
) -> dict:
    """
    Convert one Attendance database record into a history-session
    dictionary suitable for response-schema conversion.
    """

    duration_seconds = _session_duration_seconds(
        attendance,
        current_time=current_time,
    )

    check_in_local = _to_business_time(
        attendance.check_in_at
    )

    check_out_local = _to_business_time(
        attendance.check_out_at
    )

    return {
        "id": attendance.id,
        "status": attendance.status,
        "check_in_at": check_in_local,
        "check_out_at": check_out_local,
        "duration_seconds": duration_seconds,
        "duration_minutes": duration_seconds // 60,
        "duration_display": _format_duration(
            duration_seconds
        ),
        "is_active": attendance.check_out_at is None,
        "check_in_latitude": (
            float(attendance.check_in_latitude)
            if attendance.check_in_latitude is not None
            else None
        ),
        "check_in_longitude": (
            float(attendance.check_in_longitude)
            if attendance.check_in_longitude is not None
            else None
        ),
        "check_in_accuracy": (
            float(attendance.check_in_accuracy)
            if attendance.check_in_accuracy is not None
            else None
        ),
        "check_in_distance": (
            float(attendance.check_in_distance)
            if attendance.check_in_distance is not None
            else None
        ),
        "check_out_latitude": (
            float(attendance.check_out_latitude)
            if attendance.check_out_latitude is not None
            else None
        ),
        "check_out_longitude": (
            float(attendance.check_out_longitude)
            if attendance.check_out_longitude is not None
            else None
        ),
        "check_out_accuracy": (
            float(attendance.check_out_accuracy)
            if attendance.check_out_accuracy is not None
            else None
        ),
        "check_out_distance": (
            float(attendance.check_out_distance)
            if attendance.check_out_distance is not None
            else None
        ),
    }


def _build_day_summary(
    attendance_date: date,
    sessions: list[Attendance],
    *,
    include_sessions: bool,
) -> dict:
    """
    Build the professional attendance summary for one business day.

    Total worked time is calculated by adding every individual
    Clock In -> Clock Out session.

    Example:

        08:00 -> 09:00 = 1 hour
        10:00 -> 12:00 = 2 hours
        14:00 -> 17:00 = 3 hours

        Total worked = 6 hours

    We intentionally DO NOT calculate:

        last clock-out - first clock-in

    because that would incorrectly include breaks.
    """

    current_time = utc_now()

    session_items = [
        _attendance_session_to_dict(
            attendance,
            current_time=current_time,
        )
        for attendance in sessions
    ]

    total_seconds = sum(
        item["duration_seconds"]
        for item in session_items
    )

    first_check_in = None
    last_check_out = None

    if session_items:
        first_check_in = min(
            (
                item["check_in_at"]
                for item in session_items
                if item["check_in_at"] is not None
            ),
            default=None,
        )

        last_check_out = max(
            (
                item["check_out_at"]
                for item in session_items
                if item["check_out_at"] is not None
            ),
            default=None,
        )

    currently_checked_in = any(
        item["is_active"]
        for item in session_items
    )

    completed_session_count = sum(
        1
        for item in session_items
        if not item["is_active"]
    )

    open_session_count = sum(
        1
        for item in session_items
        if item["is_active"]
    )

    result = {
        "date": attendance_date,
        "session_count": len(session_items),
        "completed_session_count": completed_session_count,
        "open_session_count": open_session_count,
        "currently_checked_in": currently_checked_in,
        "total_worked_seconds": total_seconds,
        "total_worked_minutes": total_seconds // 60,
        "total_worked_display": _format_duration(
            total_seconds
        ),
        "first_check_in": first_check_in,
        "last_check_out": last_check_out,
    }

    if include_sessions:
        result["sessions"] = session_items

    return result


# ============================================================
# Current Active Attendance
# ============================================================


def get_active_attendance(
    db: Session,
    user_id: int,
) -> Attendance | None:
    """
    Return the user's currently active attendance session.
    """

    repository = AttendanceRepository(db)

    link = repository.get_active_link(
        user_id
    )

    return (
        repository.get_attendance(
            link.attendance_id
        )
        if link
        else None
    )


# ============================================================
# Clock In
# ============================================================


def check_in(
    db: Session,
    *,
    user: User,
    location: LocationPayload,
    context: AuditContext,
) -> tuple[Attendance, GeofenceResult]:
    """
    Clock an employee in.

    Existing behaviour preserved:
    - Geofence verification
    - User account validation
    - Duplicate active-session protection
    - Database concurrency locking
    - Permanent attendance record creation
    - Active-attendance creation
    - Audit logging
    """

    geofence = verify_location(
        location.latitude,
        location.longitude,
        location.accuracy,
    )

    repository = AttendanceRepository(db)

    try:
        locked_user = UserRepository(
            db
        ).get_by_id_for_update(
            user.id
        )

        if (
            locked_user is None
            or not locked_user.is_active
        ):
            raise AppError(
                401,
                "inactive_user",
                "User account is inactive",
            )

        if (
            repository.get_active_link(
                user.id,
                for_update=True,
            )
            is not None
        ):
            raise AppError(
                409,
                "already_checked_in",
                "You are already checked in",
            )

        attendance = Attendance(
            user_id=user.id,
            status=AttendanceStatus.CHECKED_IN.value,
            check_in_at=utc_now(),
            check_in_latitude=Decimal(
                str(location.latitude)
            ),
            check_in_longitude=Decimal(
                str(location.longitude)
            ),
            check_in_accuracy=(
                Decimal(
                    str(location.accuracy)
                )
                if location.accuracy is not None
                else None
            ),
            check_in_distance=Decimal(
                str(
                    round(
                        geofence.distance_meters,
                        2,
                    )
                )
            ),
        )

        repository.create_session(
            attendance
        )

        record_event(
            db,
            event_type=(
                AuditEventType
                .ATTENDANCE_CHECK_IN
                .value
            ),
            context=context,
            actor_user_id=user.id,
            actor_type="user",
            target_type="attendance",
            target_id=str(
                attendance.id
            ),
            metadata={
                "distance_meters": round(
                    geofence.distance_meters,
                    2,
                ),
                "gps_accuracy_meters": (
                    location.accuracy
                ),
            },
        )

        db.commit()

        return attendance, geofence

    except IntegrityError as exc:
        db.rollback()

        # ActiveAttendance user uniqueness is the final
        # database-level concurrency guard.
        raise AppError(
            409,
            "already_checked_in",
            "You are already checked in",
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Clock Out
# ============================================================


def check_out(
    db: Session,
    *,
    user: User,
    location: LocationPayload,
    context: AuditContext,
) -> tuple[Attendance, GeofenceResult]:
    """
    Clock an employee out.

    Existing behaviour preserved:
    - Geofence verification
    - User account validation
    - Active attendance lookup
    - Row locking
    - Clock-out location recording
    - Active-attendance removal
    - Permanent session retention
    - Audit logging

    After Clock Out, the employee may Clock In again and a NEW
    Attendance row will be created.
    """

    geofence = verify_location(
        location.latitude,
        location.longitude,
        location.accuracy,
    )

    repository = AttendanceRepository(db)

    try:
        locked_user = UserRepository(
            db
        ).get_by_id_for_update(
            user.id
        )

        if (
            locked_user is None
            or not locked_user.is_active
        ):
            raise AppError(
                401,
                "inactive_user",
                "User account is inactive",
            )

        link = repository.get_active_link(
            user.id,
            for_update=True,
        )

        if link is None:
            raise AppError(
                409,
                "not_checked_in",
                "You are not currently checked in",
            )

        attendance = (
            repository.get_attendance(
                link.attendance_id,
                for_update=True,
            )
        )

        if attendance is None:
            raise AppError(
                409,
                "attendance_state_invalid",
                (
                    "Active attendance record "
                    "is unavailable"
                ),
            )

        attendance.status = (
            AttendanceStatus.CHECKED_OUT.value
        )

        attendance.check_out_at = utc_now()

        attendance.check_out_latitude = Decimal(
            str(location.latitude)
        )

        attendance.check_out_longitude = Decimal(
            str(location.longitude)
        )

        attendance.check_out_accuracy = (
            Decimal(
                str(location.accuracy)
            )
            if location.accuracy is not None
            else None
        )

        attendance.check_out_distance = Decimal(
            str(
                round(
                    geofence.distance_meters,
                    2,
                )
            )
        )

        repository.delete_active_link(
            link
        )

        record_event(
            db,
            event_type=(
                AuditEventType
                .ATTENDANCE_CHECK_OUT
                .value
            ),
            context=context,
            actor_user_id=user.id,
            actor_type="user",
            target_type="attendance",
            target_id=str(
                attendance.id
            ),
            metadata={
                "distance_meters": round(
                    geofence.distance_meters,
                    2,
                ),
                "gps_accuracy_meters": (
                    location.accuracy
                ),
            },
        )

        db.commit()

        return attendance, geofence

    except Exception:
        db.rollback()
        raise


# ============================================================
# Attendance History - Daily Summaries
# ============================================================


def get_attendance_history(
    db: Session,
    *,
    user_id: int,
    before_date: date | None = None,
    limit: int = 10,
) -> dict:
    """
    Return attendance history grouped by business day.

    Pagination is by DAY rather than by raw attendance row.

    Example:

        limit=10

    means:

        return up to 10 attendance days

    even if one of those days contains 15 or 20 individual
    Clock In / Clock Out sessions.

    Response concept:

        {
            "items": [
                {
                    "date": "2026-08-14",
                    "session_count": 15,
                    "total_worked_minutes": 462,
                    "total_worked_display": "7h 42m",
                    ...
                }
            ],
            "next_before_date": "2026-08-04",
            "has_more": true
        }

    We request limit + 1 dates so we can determine whether another
    page is available without performing COUNT(*).
    """

    if limit < 1:
        limit = 1

    max_limit = min(
        getattr(
            settings,
            "max_page_size",
            200,
        ),
        100,
    )

    limit = min(
        limit,
        max_limit,
    )

    repository = AttendanceRepository(db)

    # Request one extra day to determine has_more.
    history_dates = repository.list_history_days(
        user_id=user_id,
        before_date=before_date,
        limit=limit + 1,
    )

    has_more = len(
        history_dates
    ) > limit

    visible_dates = history_dates[
        :limit
    ]

    items: list[dict] = []

    for attendance_date in visible_dates:
        start_at, end_at = (
            _day_utc_boundaries(
                attendance_date
            )
        )

        sessions = (
            repository.get_sessions_for_day(
                user_id=user_id,
                start_at=start_at,
                end_at=end_at,
            )
        )

        items.append(
            _build_day_summary(
                attendance_date,
                sessions,
                include_sessions=False,
            )
        )

    next_before_date = None

    if has_more and visible_dates:
        next_before_date = (
            visible_dates[-1]
        )

    return {
        "items": items,
        "limit": limit,
        "has_more": has_more,
        "next_before_date": next_before_date,
    }


# ============================================================
# Attendance History - One Day Details
# ============================================================


def get_attendance_day(
    db: Session,
    *,
    user_id: int,
    attendance_date: date,
) -> dict:
    """
    Return every Clock In / Clock Out session for one business day.

    Example endpoint:

        GET /api/v1/attendance/history/2026-08-14

    Example result:

        {
            "date": "2026-08-14",
            "session_count": 15,
            "total_worked_display": "7h 42m",
            "sessions": [
                {
                    "id": 101,
                    "check_in_at": "...",
                    "check_out_at": "...",
                    "duration_minutes": 34
                },
                ...
            ]
        }
    """

    repository = AttendanceRepository(db)

    start_at, end_at = (
        _day_utc_boundaries(
            attendance_date
        )
    )

    sessions = (
        repository.get_sessions_for_day(
            user_id=user_id,
            start_at=start_at,
            end_at=end_at,
        )
    )

    return _build_day_summary(
        attendance_date,
        sessions,
        include_sessions=True,
    )