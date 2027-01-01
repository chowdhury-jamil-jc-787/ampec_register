"""Operator attendance transactions, roster eligibility and personal history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, lazyload

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.time import utc_now
from app.domain.enums import AttendanceStatus, AuditEventType, UserRole
from app.domain.leave_enums import LeaveRequestStatus
from app.domain.shift_enums import ShiftOverrideType
from app.models.attendance import Attendance
from app.models.audit_event import AuditEvent
from app.models.leave_request import LeaveRequest
from app.models.leave_request_date import LeaveRequestDate
from app.models.shift import Shift
from app.models.shift_assignment import ShiftAssignment
from app.models.shift_day_override import ShiftDayOverride
from app.models.user import User
from app.repositories.attendance import AttendanceRepository
from app.schemas.attendance import LocationPayload
from app.services.audit import AuditContext, record_event
from app.services.geofence import GeofenceResult, verify_location
from app.services.shifts import _assignment_weekday_enabled, _find_assignment_for_date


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
# Operator and shift eligibility
# ============================================================


def _early_clock_in_window() -> timedelta:
    return timedelta(minutes=settings.early_clock_in_minutes)


@dataclass(frozen=True, slots=True)
class _ShiftWindow:
    roster_date: date
    shift_id: int
    assignment_id: int | None
    override_id: int | None
    start_utc: datetime
    end_utc: datetime

    @property
    def opens_utc(self) -> datetime:
        return self.start_utc - _early_clock_in_window()


def _lock_operator(db: Session, user_id: int) -> User:
    """Re-read the role under the lock, even if authentication cached the user."""
    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None or not user.is_active:
        raise AppError(401, "inactive_user", "User account is inactive")
    if user.role != UserRole.OPERATOR.value:
        raise AppError(403, "insufficient_permissions", "Only operators can record attendance.")
    return user


def _shift_window(
    day: date,
    shift: Shift,
    assignment_id: int | None,
    override_id: int | None,
) -> _ShiftWindow | None:
    """Build local endpoints separately so DST changes do not shift the finish."""
    if not shift.is_active or shift.start_time == shift.end_time:
        return None

    tz = _business_timezone()
    end_day = day + timedelta(days=1) if shift.end_time < shift.start_time else day
    start = datetime.combine(day, shift.start_time, tzinfo=tz).astimezone(timezone.utc)
    end = datetime.combine(end_day, shift.end_time, tzinfo=tz).astimezone(timezone.utc)
    if end <= start:
        return None
    return _ShiftWindow(day, shift.id, assignment_id, override_id, start, end)


def _require_scheduled_shift(db: Session, user_id: int, now: datetime) -> _ShiftWindow:
    """Check one operator's roster using the server clock and business timezone.

    A shift belongs to its start date. Yesterday may run past midnight and
    tomorrow may open for early clock-in today. Approved leave takes priority
    over a day override, which takes priority over the recurring assignment.
    """
    instant = _as_utc_aware(now)
    tz = _business_timezone()
    today = instant.astimezone(tz).date()
    # An overnight shift can start two dates ago if its grace period
    # crosses a second midnight. Only widen the lookup when necessary.
    grace = timedelta(minutes=settings.late_clock_in_minutes)
    first = (instant - grace).astimezone(tz).date() - timedelta(days=1)
    last = (instant + _early_clock_in_window()).astimezone(tz).date()

    # Bound the work to the operator and nearby roster dates. Current
    # reads avoid reusing an older MySQL snapshot taken during authentication.
    assignments = list(db.scalars(
        select(ShiftAssignment)
        .where(
            ShiftAssignment.user_id == user_id,
            ShiftAssignment.is_active.is_(True),
            ShiftAssignment.effective_from <= last,
            or_(ShiftAssignment.effective_to.is_(None), ShiftAssignment.effective_to >= first),
        )
        .options(lazyload("*"), joinedload(ShiftAssignment.shift).lazyload("*"))
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ))
    overrides = {
        row.override_date: row
        for row in db.scalars(
            select(ShiftDayOverride)
            .where(
                ShiftDayOverride.user_id == user_id,
                ShiftDayOverride.override_date.between(first, last),
            )
            .options(lazyload("*"), joinedload(ShiftDayOverride.shift).lazyload("*"))
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    }
    leave_dates = set(db.scalars(
        select(LeaveRequestDate.leave_date)
        .join(LeaveRequest, LeaveRequest.id == LeaveRequestDate.leave_request_id)
        .where(
            LeaveRequest.user_id == user_id,
            LeaveRequest.status == LeaveRequestStatus.APPROVED.value,
            LeaveRequestDate.leave_date.between(first, last),
        )
        .with_for_update(read=True)
    ))

    eligible: list[_ShiftWindow] = []
    late_window: _ShiftWindow | None = None
    today_window = None
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        if day in leave_dates:
            continue
        override = overrides.get(day)
        assignment = _find_assignment_for_date(assignments, day)
        if override is not None:
            if override.override_type not in (ShiftOverrideType.ON, ShiftOverrideType.SHIFT_CHANGE):
                continue
            shift = override.shift
        elif assignment is not None and _assignment_weekday_enabled(assignment, day):
            shift = assignment.shift
        else:
            continue
        if shift is None:
            continue

        window = _shift_window(
            day, shift,
            assignment.id if assignment is not None else None,
            override.id if override is not None else None,
        )
        if window is None:
            continue
        if day == today:
            today_window = window
        if window.opens_utc <= instant < window.end_utc:
            eligible.append(window)
        elif (
            grace > timedelta(0)
            and window.end_utc <= instant <= window.end_utc + grace
            and (late_window is None or window.end_utc > late_window.end_utc)
        ):
            late_window = window

    if eligible:
        # Prefer a shift already in progress over the next early-entry window.
        return max(eligible, key=lambda w: (w.start_utc <= instant, w.start_utc))
    if today in leave_dates:
        raise AppError(403, "approved_leave", "You are on approved leave today.")
    # An existing on-time or early match always beats a previous shift's grace.
    # Return the original window so the audit log keeps the real scheduled end.
    if late_window is not None:
        return late_window
    if today_window is None:
        raise AppError(403, "no_scheduled_shift", "No shift is scheduled for you today.")
    if instant < today_window.opens_utc:
        opens = today_window.opens_utc.astimezone(tz)
        raise AppError(
            403,
            "too_early_to_clock_in",
            f"Clock in from {opens:%H:%M}.",
            {"earliest_clock_in": opens.isoformat()},
        )
    raise AppError(403, "shift_ended", "Your scheduled shift has ended.")


def _scheduled_end(db: Session, attendance: Attendance, now: datetime) -> datetime | None:
    """Read the original finish only for open sessions that crossed midnight.

    The check-in audit event preserves the scheduled finish even when a
    supervisor later edits the roster. Legacy sessions retain daily rollover.
    """
    if (
        attendance.status != AttendanceStatus.CHECKED_IN.value
        or attendance.check_out_at is not None
        or attendance.check_in_at is None
        or _business_date(attendance.check_in_at) >= _business_date(now)
    ):
        return None
    metadata = db.scalar(
        select(AuditEvent.metadata_json)
        .where(
            AuditEvent.target_type == "attendance",
            AuditEvent.target_id == str(attendance.id),
            AuditEvent.actor_user_id == attendance.user_id,
            AuditEvent.event_type == AuditEventType.ATTENDANCE_CHECK_IN.value,
        )
        .order_by(AuditEvent.id.desc())
        .limit(1)
    )
    value = metadata.get("scheduled_end_utc") if isinstance(metadata, dict) else None
    if not isinstance(value, str):
        return None
    try:
        return _as_utc_aware(datetime.fromisoformat(value))
    except ValueError:
        return None


# ============================================================
# Attendance State Helpers
# ============================================================


def _is_missing_clock_out(
    attendance: Attendance,
    *,
    current_time: datetime | None = None,
    scheduled_end: datetime | None = None,
) -> bool:
    """
    Return True when an attendance session should be treated as
    Missing Clock Out.

    A session is missing when:

    1. It has explicitly been marked missing_clock_out, OR
    2. It still has no Clock Out and its Clock In belongs to an
       earlier business day with no ongoing scheduled shift.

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

    now = current_time or utc_now()
    if _business_date(attendance.check_in_at) >= _business_date(now):
        return False
    return scheduled_end is None or _as_utc_aware(now) > _as_utc_aware(scheduled_end)


def _is_current_active_session(
    attendance: Attendance,
    *,
    current_time: datetime | None = None,
    scheduled_end: datetime | None = None,
) -> bool:
    """
    Include open overnight sessions through their scheduled finish.
    """

    if attendance.check_out_at is not None:
        return False

    if _is_missing_clock_out(
        attendance,
        current_time=current_time,
        scheduled_end=scheduled_end,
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
    scheduled_end: datetime | None = None,
) -> int:
    """
    Calculate one attendance session duration in seconds.

    Completed session:
        check_out_at - check_in_at

    Active session:
        current UTC time - check_in_at

    Missing Clock Out:
        0 seconds until corrected.

    This prevents an unresolved missing attendance from incorrectly
    showing 20, 30, 40+ hours of worked time.
    """

    if attendance.check_in_at is None:
        return 0

    if _is_missing_clock_out(
        attendance,
        current_time=current_time,
        scheduled_end=scheduled_end,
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
    scheduled_end: datetime | None = None,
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
        scheduled_end=scheduled_end,
    )

    active = _is_current_active_session(
        attendance,
        current_time=now,
        scheduled_end=scheduled_end,
    )

    duration_seconds = (
        _session_duration_seconds(
            attendance,
            current_time=now,
            scheduled_end=scheduled_end,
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
    db: Session | None = None,
) -> dict:
    """
    Build attendance summary for one business day.

    Worked time is calculated by summing each valid session.

    Unresolved missing clock-outs contribute zero minutes.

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
            scheduled_end=_scheduled_end(db, attendance, current_time) if db is not None else None,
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

    Previous business day after the scheduled finish:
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

    if attendance is None or attendance.user_id != user.id:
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
    # A valid overnight session also blocks a duplicate Clock In.
    # --------------------------------------------------------

    if active_business_date >= today_business_date or not _is_missing_clock_out(
        attendance,
        current_time=current_time,
        scheduled_end=_scheduled_end(repository.db, attendance, current_time),
    ):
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
    Return the current session, including shifts that cross midnight.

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

    if link is None:
        return None
    attendance = repository.get_attendance(link.attendance_id)
    if attendance is None or attendance.user_id != user_id:
        return None
    now = utc_now()
    if not _is_current_active_session(
        attendance,
        current_time=now,
        scheduled_end=_scheduled_end(db, attendance, now),
    ):
        return None
    return attendance


# ============================================================
# Clock In
# ============================================================


def _verify_attendance_location(location: LocationPayload) -> GeofenceResult:
    """Older clients omit captured_at. New clients should send the fix timestamp."""
    if settings.geofence_enabled and location.captured_at is not None:
        age = _as_utc_aware(utc_now()) - location.captured_at
        if age > timedelta(seconds=60) or age < -timedelta(seconds=15):
            raise AppError(422, "stale_location", "Refresh your location and try again.")
    return verify_location(location.latitude, location.longitude, location.accuracy)


def check_in(
    db: Session,
    *,
    user: User,
    location: LocationPayload,
    context: AuditContext,
) -> tuple[Attendance, GeofenceResult]:
    """Clock an active operator in during a valid roster window.

    Clock-in uses the configured early window and post-shift grace period.
    Duplicate prevention, rollover, session creation
    and the audit event use the same transaction."""

    geofence = _verify_attendance_location(location)

    repository = AttendanceRepository(
        db
    )

    try:
        user = _lock_operator(db, user.id)

        now = utc_now()

        # Validate eligibility before changing any unresolved attendance.
        window = _require_scheduled_shift(db, user.id, now)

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
                "shift_id": window.shift_id,
                "assignment_id": window.assignment_id,
                "override_id": window.override_id,
                "roster_date": window.roster_date.isoformat(),
                "scheduled_start_utc": window.start_utc.isoformat(),
                "scheduled_end_utc": window.end_utc.isoformat(),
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
    """Close the operator's current session after geofence validation.

    A shift ending or a roster edit must never prevent clock-out."""

    geofence = _verify_attendance_location(location)

    repository = AttendanceRepository(
        db
    )

    try:
        user = _lock_operator(db, user.id)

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

        if attendance is None or attendance.user_id != user.id:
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
                db=db,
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

    Once a missing Clock Out time is corrected,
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
        db=db,
    )
