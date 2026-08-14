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


def _business_date(value: datetime) -> date:
    """
    Return the Ampec business date for a UTC/database datetime.

    Example:
        UTC datetime -> Australia/Sydney -> YYYY-MM-DD
    """

    business_time = _to_business_time(value)

    if business_time is None:
        raise ValueError(
            "Attendance datetime cannot be None"
        )

    return business_time.date()


def _current_business_date(
    current_time: datetime | None = None,
) -> date:
    """
    Return the current date in BUSINESS_TIMEZONE.
    """

    now = current_time or utc_now()

    return _business_date(now)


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

    utc_value = value.astimezone(
        timezone.utc
    )

    return utc_value.replace(
        tzinfo=None
    )


def _day_utc_boundaries(
    attendance_date: date,
) -> tuple[datetime, datetime]:
    """
    Return UTC database boundaries for one Ampec business day.

    Example:

        BUSINESS_TIMEZONE=Australia/Sydney
        attendance_date=2026-08-14

    Creates:

        2026-08-14 00:00 Sydney
            through
        2026-08-15 00:00 Sydney

    and converts both boundaries to UTC.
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
# Attendance State Helpers
# ============================================================


def _is_missing_clock_out(
    attendance: Attendance,
    *,
    current_time: datetime | None = None,
) -> bool:
    """
    Return True when an attendance session should be treated as
    Missing Clock Out.

    A session is missing when:

    1. It has explicitly been marked missing_clock_out, OR
    2. It still has no Clock Out and its Clock In belongs to an
       earlier business day.

    The second condition protects history from displaying an
    unrealistic running duration before the next Clock In has had
    a chance to persist the missing_clock_out status.
    """

    if (
        attendance.status
        == AttendanceStatus.MISSING_CLOCK_OUT.value
    ):
        return True

    if attendance.check_out_at is not None:
        return False

    if attendance.check_in_at is None:
        return False

    return (
        _business_date(attendance.check_in_at)
        < _current_business_date(current_time)
    )


def _is_current_active_session(
    attendance: Attendance,
    *,
    current_time: datetime | None = None,
) -> bool:
    """
    Return True only when this is a valid active attendance session
    for the current business day.
    """

    if attendance.check_out_at is not None:
        return False

    if _is_missing_clock_out(
        attendance,
        current_time=current_time,
    ):
        return False

    return (
        attendance.status
        == AttendanceStatus.CHECKED_IN.value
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
    Calculate one attendance session duration in seconds.

    Completed session:
        check_out_at - check_in_at

    Current-day active session:
        current UTC time - check_in_at

    Missing Clock Out:
        0 seconds until administrator corrects the Clock Out.

    This prevents an unresolved missing attendance from incorrectly
    showing 20, 30, 40+ hours of worked time.
    """

    if attendance.check_in_at is None:
        return 0

    if _is_missing_clock_out(
        attendance,
        current_time=current_time,
    ):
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

        end_time = _as_utc_aware(
            now
        )

    seconds = int(
        (end_time - check_in).total_seconds()
    )

    return max(
        seconds,
        0,
    )


def _format_duration(
    total_seconds: int,
) -> str:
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

    total_minutes = (
        total_seconds // 60
    )

    hours, minutes = divmod(
        total_minutes,
        60,
    )

    if hours > 0:
        return (
            f"{hours}h "
            f"{minutes:02d}m"
        )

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
    Convert one Attendance record into a history-session dictionary.

    Missing Clock Out sessions are represented as:

        status = missing_clock_out
        check_out_at = null
        duration = 0
        is_active = false
        is_missing_clock_out = true
    """

    now = current_time or utc_now()

    missing_clock_out = _is_missing_clock_out(
        attendance,
        current_time=now,
    )

    active = _is_current_active_session(
        attendance,
        current_time=now,
    )

    duration_seconds = (
        _session_duration_seconds(
            attendance,
            current_time=now,
        )
    )

    check_in_local = _to_business_time(
        attendance.check_in_at
    )

    check_out_local = _to_business_time(
        attendance.check_out_at
    )

    effective_status = (
        AttendanceStatus.MISSING_CLOCK_OUT.value
        if missing_clock_out
        else attendance.status
    )

    return {
        "id": attendance.id,
        "status": effective_status,
        "check_in_at": check_in_local,
        "check_out_at": check_out_local,
        "duration_seconds": duration_seconds,
        "duration_minutes": (
            duration_seconds // 60
        ),
        "duration_display": _format_duration(
            duration_seconds
        ),
        "is_active": active,
        "is_missing_clock_out": (
            missing_clock_out
        ),
        "check_in_latitude": (
            float(
                attendance.check_in_latitude
            )
            if attendance.check_in_latitude is not None
            else None
        ),
        "check_in_longitude": (
            float(
                attendance.check_in_longitude
            )
            if attendance.check_in_longitude is not None
            else None
        ),
        "check_in_accuracy": (
            float(
                attendance.check_in_accuracy
            )
            if attendance.check_in_accuracy is not None
            else None
        ),
        "check_in_distance": (
            float(
                attendance.check_in_distance
            )
            if attendance.check_in_distance is not None
            else None
        ),
        "check_out_latitude": (
            float(
                attendance.check_out_latitude
            )
            if attendance.check_out_latitude is not None
            else None
        ),
        "check_out_longitude": (
            float(
                attendance.check_out_longitude
            )
            if attendance.check_out_longitude is not None
            else None
        ),
        "check_out_accuracy": (
            float(
                attendance.check_out_accuracy
            )
            if attendance.check_out_accuracy is not None
            else None
        ),
        "check_out_distance": (
            float(
                attendance.check_out_distance
            )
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
    Build attendance summary for one business day.

    Worked time is calculated by summing each valid session.

    Missing Clock Out sessions contribute 0 minutes until an admin
    enters the correct Clock Out time.

    Example:

        08:00 -> 09:00 = 1 hour
        10:00 -> Missing = 0 until corrected
        14:00 -> 17:00 = 3 hours

        Current calculated total = 4 hours
        Missing Clock Out count = 1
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

    completed_session_count = sum(
        1
        for item in session_items
        if item["check_out_at"] is not None
    )

    missing_clock_out_count = sum(
        1
        for item in session_items
        if item["is_missing_clock_out"]
    )

    open_session_count = sum(
        1
        for item in session_items
        if item["is_active"]
    )

    currently_checked_in = any(
        item["is_active"]
        for item in session_items
    )

    result = {
        "date": attendance_date,
        "session_count": len(
            session_items
        ),
        "completed_session_count": (
            completed_session_count
        ),
        "open_session_count": (
            open_session_count
        ),
        "missing_clock_out_count": (
            missing_clock_out_count
        ),
        "has_missing_clock_out": (
            missing_clock_out_count > 0
        ),
        "currently_checked_in": (
            currently_checked_in
        ),
        "total_worked_seconds": (
            total_seconds
        ),
        "total_worked_minutes": (
            total_seconds // 60
        ),
        "total_worked_display": (
            _format_duration(
                total_seconds
            )
        ),
        "first_check_in": (
            first_check_in
        ),
        "last_check_out": (
            last_check_out
        ),
    }

    if include_sessions:
        result["sessions"] = (
            session_items
        )

    return result


# ============================================================
# Missing Clock Out Rollover
# ============================================================


def _resolve_previous_day_active_session(
    *,
    repository: AttendanceRepository,
    user: User,
    context: AuditContext,
    current_time: datetime,
) -> bool:
    """
    Handle a forgotten previous-day Clock Out before a new Clock In.

    Rules:

    Same business day:
        Existing active session remains active and the new Clock In
        must be rejected.

    Previous business day:
        Existing attendance becomes missing_clock_out.
        check_out_at remains NULL.
        ActiveAttendance link is removed.
        Audit event is created.
        New Clock In is allowed.

    Returns:
        True if a previous-day active session was converted to
        missing_clock_out.

        False if no active session exists.

    Raises:
        AppError when an active session exists for the current
        business day.
    """

    link = repository.get_active_link(
        user.id,
        for_update=True,
    )

    if link is None:
        return False

    attendance = repository.get_attendance(
        link.attendance_id,
        for_update=True,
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

    if attendance.check_in_at is None:
        raise AppError(
            409,
            "attendance_state_invalid",
            (
                "Active attendance record "
                "has no Clock In time"
            ),
        )

    active_business_date = (
        _business_date(
            attendance.check_in_at
        )
    )

    today_business_date = (
        _current_business_date(
            current_time
        )
    )

    # --------------------------------------------------------
    # Same-day active attendance:
    # employee is genuinely already Clocked In.
    # --------------------------------------------------------

    if active_business_date >= today_business_date:
        raise AppError(
            409,
            "already_checked_in",
            "You are already checked in",
        )

    # --------------------------------------------------------
    # Previous-day attendance:
    # Clock Out was forgotten.
    # --------------------------------------------------------

    attendance.status = (
        AttendanceStatus
        .MISSING_CLOCK_OUT
        .value
    )

    # No artificial Clock Out time is created.
    attendance.check_out_at = None
    attendance.check_out_latitude = None
    attendance.check_out_longitude = None
    attendance.check_out_accuracy = None
    attendance.check_out_distance = None

    repository.delete_active_link(
        link
    )

    check_in_business_time = (
        _to_business_time(
            attendance.check_in_at
        )
    )

    record_event(
        repository.db,
        event_type=(
            AuditEventType
            .ATTENDANCE_MISSING_CLOCK_OUT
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
            "reason": (
                "Previous business day "
                "attendance had no Clock Out"
            ),
            "original_check_in_at": (
                check_in_business_time.isoformat()
                if check_in_business_time
                else None
            ),
            "original_business_date": (
                active_business_date.isoformat()
            ),
            "new_business_date": (
                today_business_date.isoformat()
            ),
            "requires_admin_review": True,
        },
    )

    return True


# ============================================================
# Current Active Attendance
# ============================================================


def get_active_attendance(
    db: Session,
    user_id: int,
) -> Attendance | None:
    """
    Return the user's currently linked active attendance.

    This is a read-only operation.

    Previous-day cleanup is performed during the next Clock In,
    not during this GET/status request.
    """

    repository = AttendanceRepository(
        db
    )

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

    Rules:

    1. Validate geofence.
    2. Lock and validate the employee.
    3. Check ActiveAttendance.
    4. If active session is from TODAY:
           reject as already_checked_in.
    5. If active session is from a PREVIOUS business day:
           mark old attendance as missing_clock_out,
           leave check_out_at NULL,
           remove old ActiveAttendance,
           record audit event.
    6. Create today's new attendance session.
    7. Create new ActiveAttendance.
    8. Record Clock In audit event.
    9. Commit everything atomically.

    Example:

        13 Aug 08:00 Clock In
        Employee forgets Clock Out

        14 Aug 08:05 Clock In

        Backend automatically changes:

            13 Aug:
                status = missing_clock_out
                check_out_at = NULL

            14 Aug:
                new attendance
                status = checked_in
    """

    geofence = verify_location(
        location.latitude,
        location.longitude,
        location.accuracy,
    )

    repository = AttendanceRepository(
        db
    )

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

        now = utc_now()

        # ----------------------------------------------------
        # Handle any currently linked attendance.
        #
        # Same day:
        #   reject duplicate Clock In.
        #
        # Previous day:
        #   mark Missing Clock Out and allow new Clock In.
        # ----------------------------------------------------

        _resolve_previous_day_active_session(
            repository=repository,
            user=user,
            context=context,
            current_time=now,
        )

        # ----------------------------------------------------
        # Create today's new attendance session.
        # ----------------------------------------------------

        attendance = Attendance(
            user_id=user.id,
            status=(
                AttendanceStatus
                .CHECKED_IN
                .value
            ),
            check_in_at=now,
            check_in_latitude=Decimal(
                str(
                    location.latitude
                )
            ),
            check_in_longitude=Decimal(
                str(
                    location.longitude
                )
            ),
            check_in_accuracy=(
                Decimal(
                    str(
                        location.accuracy
                    )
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
                "distance_meters": (
                    round(
                        geofence.distance_meters,
                        2,
                    )
                ),
                "gps_accuracy_meters": (
                    location.accuracy
                ),
            },
        )

        db.commit()

        return (
            attendance,
            geofence,
        )

    except IntegrityError as exc:
        db.rollback()

        # ActiveAttendance user uniqueness remains the final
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
    Clock the employee out normally.

    Existing behavior remains:
    - Geofence verification
    - User validation
    - Active attendance lookup
    - Row locking
    - Clock Out GPS recording
    - ActiveAttendance deletion
    - Audit logging

    After normal Clock Out, the employee may Clock In again and
    a new Attendance row will be created.
    """

    geofence = verify_location(
        location.latitude,
        location.longitude,
        location.accuracy,
    )

    repository = AttendanceRepository(
        db
    )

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
                (
                    "You are not currently "
                    "checked in"
                ),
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
            AttendanceStatus
            .CHECKED_OUT
            .value
        )

        attendance.check_out_at = (
            utc_now()
        )

        attendance.check_out_latitude = (
            Decimal(
                str(
                    location.latitude
                )
            )
        )

        attendance.check_out_longitude = (
            Decimal(
                str(
                    location.longitude
                )
            )
        )

        attendance.check_out_accuracy = (
            Decimal(
                str(
                    location.accuracy
                )
            )
            if location.accuracy is not None
            else None
        )

        attendance.check_out_distance = (
            Decimal(
                str(
                    round(
                        geofence.distance_meters,
                        2,
                    )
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
                "distance_meters": (
                    round(
                        geofence.distance_meters,
                        2,
                    )
                ),
                "gps_accuracy_meters": (
                    location.accuracy
                ),
            },
        )

        db.commit()

        return (
            attendance,
            geofence,
        )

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

    Pagination is by DAY rather than raw attendance rows.

    Missing Clock Out behavior:

    - Missing sessions remain visible.
    - They contribute 0 worked minutes until corrected.
    - Daily summary exposes:
        missing_clock_out_count
        has_missing_clock_out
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

    repository = AttendanceRepository(
        db
    )

    history_dates = (
        repository.list_history_days(
            user_id=user_id,
            before_date=before_date,
            limit=limit + 1,
        )
    )

    has_more = (
        len(history_dates) > limit
    )

    visible_dates = (
        history_dates[:limit]
    )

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

    if (
        has_more
        and visible_dates
    ):
        next_before_date = (
            visible_dates[-1]
        )

    return {
        "items": items,
        "limit": limit,
        "has_more": has_more,
        "next_before_date": (
            next_before_date
        ),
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

    Missing Clock Out sessions appear with:

        status = missing_clock_out
        check_out_at = null
        duration_seconds = 0
        duration_minutes = 0
        is_active = false
        is_missing_clock_out = true

    Once an administrator supplies the correct Clock Out time,
    the same attendance record will become checked_out and its
    duration will automatically be included in the daily total.
    """

    repository = AttendanceRepository(
        db
    )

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