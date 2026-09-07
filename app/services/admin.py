"""Administrator account-management and attendance-management operations."""

from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.security import hash_password
from app.core.time import utc_now
from app.domain.enums import AttendanceStatus, AuditEventType
from app.models.attendance import Attendance
from app.models.user import User
from app.repositories.attendance import AttendanceRepository
from app.repositories.users import UserRepository
from app.schemas.admin import (
    AdminAttendanceClockOutRequest,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.services.audit import AuditContext, record_event


# ============================================================
# Internal Attendance Helpers
# ============================================================


def _as_utc_aware(value: datetime) -> datetime:
    """
    Normalize a datetime to timezone-aware UTC.

    MySQL DATETIME values may be returned without timezone
    information. Ampec Register stores attendance timestamps as UTC,
    so naive database values are interpreted as UTC.
    """

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def _to_database_utc(value: datetime) -> datetime:
    """
    Convert a timezone-aware datetime supplied by the administrator
    into the UTC-naive format used by the MySQL attendance table.
    """

    if value.tzinfo is None:
        raise AppError(
            422,
            "clock_out_timezone_required",
            "Clock Out time must include a timezone offset",
        )

    return (
        value.astimezone(timezone.utc)
        .replace(tzinfo=None)
    )


def _datetime_for_audit(
    value: datetime | None,
) -> str | None:
    """
    Return an ISO-formatted UTC datetime for audit metadata.
    """

    if value is None:
        return None

    return _as_utc_aware(value).isoformat()


# ============================================================
# User Management
# ============================================================


def create_user(
    db: Session,
    *,
    payload: UserCreateRequest,
    actor: User,
    context: AuditContext,
) -> User:
    """
    Create a new Ampec Register user.
    """

    repository = UserRepository(db)

    if repository.find_conflict(
        username=payload.username,
        employee_no=payload.employee_no,
        email=(
            str(payload.email)
            if payload.email
            else None
        ),
    ):
        db.rollback()

        raise AppError(
            409,
            "user_conflict",
            (
                "Username, employee number, "
                "or email already exists"
            ),
        )

    user = User(
        employee_no=payload.employee_no,
        username=payload.username,
        email=(
            str(payload.email)
            if payload.email
            else None
        ),
        full_name=payload.full_name,
        department=payload.department,
        position=payload.position,
        access_page=payload.access_page,
        password_hash=hash_password(
            payload.password
        ),
        role=payload.role,
        is_active=True,
    )

    try:
        repository.add(user)

        record_event(
            db,
            event_type=(
                AuditEventType.USER_CREATED.value
            ),
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="user",
            target_id=str(user.id),
            metadata={
                "role": user.role,
                "employee_no": user.employee_no,
                "department": user.department,
                "position": user.position,
                "access_page": user.access_page,
            },
        )

        db.commit()

        return user

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "user_conflict",
            (
                "Username, employee number, "
                "or email already exists"
            ),
        ) from exc


def update_user(
    db: Session,
    *,
    user_id: int,
    payload: UserUpdateRequest,
    actor: User,
    context: AuditContext,
) -> User:
    """
    Update an existing Ampec Register user.
    """

    repository = UserRepository(db)

    user = repository.get_by_id_for_update(
        user_id
    )

    if user is None:
        db.rollback()

        raise AppError(
            404,
            "user_not_found",
            "User was not found",
        )

    if payload.email is not None:
        user.email = str(
            payload.email
        )

    if payload.full_name is not None:
        user.full_name = (
            payload.full_name
        )

    if payload.department is not None:
        user.department = (
            payload.department
        )

    if payload.position is not None:
        user.position = (
            payload.position
        )

    if payload.access_page is not None:
        user.access_page = (
            payload.access_page
        )

    if payload.role is not None:
        user.role = payload.role

    if payload.is_active is not None:
        user.is_active = (
            payload.is_active
        )

    if payload.password is not None:
        user.password_hash = (
            hash_password(
                payload.password
            )
        )

    try:
        record_event(
            db,
            event_type=(
                AuditEventType.USER_UPDATED.value
            ),
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="user",
            target_id=str(user.id),
            metadata={
                "role": user.role,
                "is_active": user.is_active,
                "department": user.department,
                "position": user.position,
                "access_page": user.access_page,
            },
        )

        db.commit()

        return user

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "user_conflict",
            (
                "Updated user data conflicts "
                "with another account"
            ),
        ) from exc


# ============================================================
# Administrator Attendance Clock Out / Correction
# ============================================================


def admin_clock_out_attendance(
    db: Session,
    *,
    attendance_id: int,
    payload: AdminAttendanceClockOutRequest,
    actor: User,
    context: AuditContext,
) -> Attendance:
    """
    Allow an administrator to Clock Out an attendance session.

    This supports both:

    1. Historical Missing Clock Out correction.

       Example:

           13 Aug 08:00 -> Missing Clock Out

       Administrator supplies:

           13 Aug 17:15

       Result:

           13 Aug 08:00 -> 17:15
           status = checked_out


    2. Administrator Clock Out of a currently active employee.

       Example:

           Employee currently:
               14 Aug 08:00 -> active

       Administrator submits Clock Out.

       Result:
           attendance.status = checked_out
           attendance.check_out_at = supplied/current time
           active_attendance row is deleted

       /attendance/status then reports:
           checked_in = false


    3. Repeated Admin Clock Out request.

       If the attendance session is already checked out, the
       existing completed attendance is returned successfully.

       The existing Clock Out time is NOT overwritten.


    Validation:

    - Attendance must exist.
    - Already completed attendance is returned unchanged.
    - Clock Out must be after Clock In.
    - Clock Out cannot be in the future.
    - Corrected period cannot overlap another attendance session.
    - Missing historical attendance requires an explicit Clock Out.
    - Admin reason is required by schema.
    - Every actual admin attendance change is recorded in the audit log.
    """

    repository = AttendanceRepository(
        db
    )

    try:
        # ----------------------------------------------------
        # Lock attendance record
        # ----------------------------------------------------

        attendance = repository.get_attendance(
            attendance_id,
            for_update=True,
        )

        if attendance is None:
            raise AppError(
                404,
                "attendance_not_found",
                "Attendance record was not found",
            )

        # ----------------------------------------------------
        # Lock employee record as an additional concurrency
        # guard while attendance state is modified.
        # ----------------------------------------------------

        employee = UserRepository(
            db
        ).get_by_id_for_update(
            attendance.user_id
        )

        if employee is None:
            raise AppError(
                404,
                "attendance_user_not_found",
                (
                    "Employee associated with this "
                    "attendance record was not found"
                ),
            )

        # ----------------------------------------------------
        # Determine whether this attendance currently owns
        # active_attendance.
        # ----------------------------------------------------

        active_link = (
            repository
            .get_active_link_by_attendance_id(
                attendance.id,
                for_update=True,
            )
        )

        is_currently_active = (
            active_link is not None
        )

        original_status = (
            attendance.status
        )

        original_check_out_at = (
            attendance.check_out_at
        )

        # ----------------------------------------------------
        # Already completed attendance
        #
        # Admin Clock Out is intentionally idempotent.
        #
        # Example:
        #
        # First request:
        #     PATCH /admin/attendance/43/clock-out
        #     -> 200
        #
        # A stale UI or repeated tap sends the same Clock Out
        # request again:
        #
        #     PATCH /admin/attendance/43/clock-out
        #
        # Previously:
        #     -> 409 attendance_already_checked_out
        #
        # Now:
        #     -> 200
        #
        # The already stored Clock Out time is preserved.
        #
        # This endpoint still does NOT edit or overwrite an
        # existing completed attendance period.
        # ----------------------------------------------------

        if (
            attendance.status
            == AttendanceStatus.CHECKED_OUT.value
            and attendance.check_out_at is not None
        ):
            # ------------------------------------------------
            # Defensive cleanup.
            #
            # A completed attendance should not still own an
            # ActiveAttendance row. If malformed/legacy data
            # contains one, remove it so employee status is
            # immediately consistent.
            # ------------------------------------------------

            if active_link is not None:
                repository.delete_active_link(
                    active_link
                )

                record_event(
                    db,
                    event_type=(
                        AuditEventType
                        .ATTENDANCE_ADMIN_CLOCK_OUT
                        .value
                    ),
                    context=context,
                    actor_user_id=actor.id,
                    actor_type="user",
                    target_type="attendance",
                    target_id=str(
                        attendance.id
                    ),
                    metadata={
                        "employee_user_id": (
                            attendance.user_id
                        ),
                        "employee_no": (
                            employee.employee_no
                        ),
                        "original_status": (
                            attendance.status
                        ),
                        "new_status": (
                            attendance.status
                        ),
                        "original_check_out_at": (
                            _datetime_for_audit(
                                attendance.check_out_at
                            )
                        ),
                        "new_check_out_at": (
                            _datetime_for_audit(
                                attendance.check_out_at
                            )
                        ),
                        "reason": payload.reason,
                        "was_currently_active": True,
                        "active_attendance_removed": True,
                        "already_checked_out": True,
                        "performed_by_admin_user_id": (
                            actor.id
                        ),
                    },
                )

            db.commit()

            db.refresh(
                attendance
            )

            return attendance

        # ----------------------------------------------------
        # Determine Clock Out time
        # ----------------------------------------------------

        if payload.clock_out_at is not None:
            clock_out_at = _to_database_utc(
                payload.clock_out_at
            )

        else:
            # Current active employee:
            # admin may Clock Out using current server time.
            if is_currently_active:
                now = utc_now()

                clock_out_at = (
                    _as_utc_aware(now)
                    .replace(tzinfo=None)
                )

            else:
                # Historical missing attendance must have a
                # specific admin-provided Clock Out time.
                raise AppError(
                    422,
                    "clock_out_time_required",
                    (
                        "Clock Out time is required "
                        "for a missing historical "
                        "attendance session"
                    ),
                )

        # ----------------------------------------------------
        # Clock In validation
        # ----------------------------------------------------

        if attendance.check_in_at is None:
            raise AppError(
                409,
                "attendance_state_invalid",
                (
                    "Attendance record does not "
                    "have a Clock In time"
                ),
            )

        check_in_at = (
            _as_utc_aware(
                attendance.check_in_at
            )
            .replace(tzinfo=None)
        )

        if clock_out_at <= check_in_at:
            raise AppError(
                422,
                "invalid_clock_out_time",
                (
                    "Clock Out time must be after "
                    "the original Clock In time"
                ),
            )

        # ----------------------------------------------------
        # Prevent future attendance
        # ----------------------------------------------------

        now_utc = (
            _as_utc_aware(
                utc_now()
            )
            .replace(tzinfo=None)
        )

        if clock_out_at > now_utc:
            raise AppError(
                422,
                "future_clock_out_not_allowed",
                (
                    "Clock Out time cannot be "
                    "in the future"
                ),
            )

        # ----------------------------------------------------
        # Check next attendance explicitly.
        #
        # Example:
        #
        # Missing:
        #   13 Aug 08:00 -> ?
        #
        # Next attendance:
        #   14 Aug 08:05 -> ...
        #
        # Admin cannot enter:
        #   14 Aug 09:00
        #
        # because that would overlap the next session.
        # ----------------------------------------------------

        next_session = (
            repository.get_next_session(
                user_id=attendance.user_id,
                after_check_in_at=(
                    attendance.check_in_at
                ),
                exclude_attendance_id=(
                    attendance.id
                ),
            )
        )

        if (
            next_session is not None
            and next_session.check_in_at is not None
        ):
            next_check_in_at = (
                _as_utc_aware(
                    next_session.check_in_at
                )
                .replace(tzinfo=None)
            )

            if clock_out_at > next_check_in_at:
                raise AppError(
                    409,
                    "attendance_overlap",
                    (
                        "Clock Out time overlaps "
                        "the employee's next "
                        "attendance session"
                    ),
                )

        # ----------------------------------------------------
        # Full overlap validation
        # ----------------------------------------------------

        if repository.has_overlapping_session(
            user_id=attendance.user_id,
            start_at=check_in_at,
            end_at=clock_out_at,
            exclude_attendance_id=attendance.id,
        ):
            raise AppError(
                409,
                "attendance_overlap",
                (
                    "The supplied Clock Out time "
                    "overlaps another attendance "
                    "session"
                ),
            )

        # ----------------------------------------------------
        # Apply administrator Clock Out
        # ----------------------------------------------------

        attendance.check_out_at = (
            clock_out_at
        )

        attendance.status = (
            AttendanceStatus
            .CHECKED_OUT
            .value
        )

        # ----------------------------------------------------
        # Administrator Clock Out has no employee GPS reading.
        #
        # We intentionally leave these values NULL rather than
        # inventing a location.
        # ----------------------------------------------------

        attendance.check_out_latitude = None
        attendance.check_out_longitude = None
        attendance.check_out_accuracy = None
        attendance.check_out_distance = None

        # ----------------------------------------------------
        # If employee is currently Clocked In, remove their
        # ActiveAttendance row automatically.
        # ----------------------------------------------------

        if active_link is not None:
            repository.delete_active_link(
                active_link
            )

        # ----------------------------------------------------
        # Audit administrator action
        # ----------------------------------------------------

        record_event(
            db,
            event_type=(
                AuditEventType
                .ATTENDANCE_ADMIN_CLOCK_OUT
                .value
            ),
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="attendance",
            target_id=str(
                attendance.id
            ),
            metadata={
                "employee_user_id": (
                    attendance.user_id
                ),
                "employee_no": (
                    employee.employee_no
                ),
                "original_status": (
                    original_status
                ),
                "new_status": (
                    AttendanceStatus
                    .CHECKED_OUT
                    .value
                ),
                "original_check_out_at": (
                    _datetime_for_audit(
                        original_check_out_at
                    )
                ),
                "new_check_out_at": (
                    _datetime_for_audit(
                        clock_out_at
                    )
                ),
                "reason": payload.reason,
                "was_currently_active": (
                    is_currently_active
                ),
                "active_attendance_removed": (
                    active_link is not None
                ),
                "already_checked_out": False,
                "performed_by_admin_user_id": (
                    actor.id
                ),
            },
        )

        db.commit()

        db.refresh(
            attendance
        )

        return attendance

    except AppError:
        db.rollback()
        raise

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "attendance_update_conflict",
            (
                "Attendance could not be updated "
                "because of a database conflict"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise