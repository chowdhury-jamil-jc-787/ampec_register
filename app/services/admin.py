
<<<<<<< Updated upstream
"""Administrator account management, attendance corrections, and weekly remarks."""

=======
>>>>>>> Stashed changes
from datetime import date, datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.security import hash_password
from app.core.time import utc_now
from app.domain.enums import AttendanceStatus, AuditEventType, PermissionCode, UserRole
from app.models.attendance import Attendance, AttendanceWeeklyRemark
from app.models.user import User
from app.repositories.attendance import AttendanceRepository
from app.repositories.permissions import PermissionRepository
from app.repositories.users import UserRepository
from app.schemas.admin import (
    AdminAttendanceClockOutRequest,
    AdminAttendanceWeeklyRemarkResponse,
    AdminAttendanceWeeklyRemarkUpsertRequest,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.services.audit import AuditContext, record_event


def _as_utc_aware(value: datetime) -> datetime:
    """Treat naive database timestamps as UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _to_database_utc(value: datetime) -> datetime:
    """Convert an aware timestamp to the database's UTC-naive format."""
    if value.tzinfo is None:
        raise AppError(422, "clock_out_timezone_required", "Clock Out time must include a timezone offset")
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _datetime_for_audit(value: datetime | None) -> str | None:
    return _as_utc_aware(value).isoformat() if value is not None else None


def create_user(
    db: Session, *, payload: UserCreateRequest, actor: User, context: AuditContext,
) -> User:
    repository = UserRepository(db)
    if repository.find_conflict(
        username=payload.username,
        employee_no=payload.employee_no,
        email=str(payload.email) if payload.email else None,
    ):
        db.rollback()
        raise AppError(409, "user_conflict", "Username, employee number, or email already exists")

    user = User(
        employee_no=payload.employee_no,
        username=payload.username,
        email=str(payload.email) if payload.email else None,
        full_name=payload.full_name,
        department=payload.department,
        position=payload.position,
        access_page=payload.access_page,
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
    )
    try:
        repository.add(user)
        record_event(
            db,
            event_type=AuditEventType.USER_CREATED.value,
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
        raise AppError(409, "user_conflict", "Username, employee number, or email already exists") from exc


def update_user(
    db: Session, *, user_id: int, payload: UserUpdateRequest, actor: User, context: AuditContext,
) -> User:
    repository = UserRepository(db)
    user = repository.get_by_id_for_update(user_id)
    if user is None:
        db.rollback()
        raise AppError(404, "user_not_found", "User was not found")

    if payload.email is not None:
        user.email = str(payload.email)
    if payload.full_name is not None:
        user.full_name = payload.full_name
    if payload.department is not None:
        user.department = payload.department
    if payload.position is not None:
        user.position = payload.position
    if payload.access_page is not None:
        user.access_page = payload.access_page
    if payload.role is not None:
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.password is not None:
        user.password_hash = hash_password(payload.password)

    try:
        record_event(
            db,
            event_type=AuditEventType.USER_UPDATED.value,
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
        raise AppError(409, "user_conflict", "Updated user data conflicts with another account") from exc


def admin_clock_out_attendance(
    db: Session, *, attendance_id: int, payload: AdminAttendanceClockOutRequest,
    actor: User, context: AuditContext,
) -> Attendance:
    """Correct missing OUT or clock out an active session; repeat requests are idempotent."""
    repository = AttendanceRepository(db)
    try:
        attendance = repository.get_attendance(attendance_id, for_update=True)
        if attendance is None:
            raise AppError(404, "attendance_not_found", "Attendance record was not found")

        employee = UserRepository(db).get_by_id_for_update(attendance.user_id)
        if employee is None:
            raise AppError(404, "attendance_user_not_found", "Employee associated with this attendance record was not found")

        active_link = repository.get_active_link_by_attendance_id(attendance.id, for_update=True)
        is_currently_active = active_link is not None
        original_status = attendance.status
        original_check_out_at = attendance.check_out_at

        if attendance.status == AttendanceStatus.CHECKED_OUT.value and attendance.check_out_at is not None:
            # Do not overwrite completed sessions. Repair a stale active link if present.
            if active_link is not None:
                repository.delete_active_link(active_link)
                record_event(
                    db,
                    event_type=AuditEventType.ATTENDANCE_ADMIN_CLOCK_OUT.value,
                    context=context,
                    actor_user_id=actor.id,
                    actor_type="user",
                    target_type="attendance",
                    target_id=str(attendance.id),
                    metadata={
                        "employee_user_id": attendance.user_id,
                        "employee_no": employee.employee_no,
                        "original_status": attendance.status,
                        "new_status": attendance.status,
                        "original_check_out_at": _datetime_for_audit(attendance.check_out_at),
                        "new_check_out_at": _datetime_for_audit(attendance.check_out_at),
                        "reason": payload.reason,
                        "was_currently_active": True,
                        "active_attendance_removed": True,
                        "already_checked_out": True,
                        "performed_by_admin_user_id": actor.id,
                    },
                )
            db.commit()
            db.refresh(attendance)
            return attendance

        if payload.clock_out_at is not None:
            clock_out_at = _to_database_utc(payload.clock_out_at)
        elif is_currently_active:
            clock_out_at = _as_utc_aware(utc_now()).replace(tzinfo=None)
        else:
            raise AppError(
                422, "clock_out_time_required",
                "Clock Out time is required for a missing historical attendance session",
            )

        if attendance.check_in_at is None:
            raise AppError(409, "attendance_state_invalid", "Attendance record does not have a Clock In time")

        check_in_at = _as_utc_aware(attendance.check_in_at).replace(tzinfo=None)
        if clock_out_at <= check_in_at:
            raise AppError(422, "invalid_clock_out_time", "Clock Out time must be after the original Clock In time")
        if clock_out_at > _as_utc_aware(utc_now()).replace(tzinfo=None):
            raise AppError(422, "future_clock_out_not_allowed", "Clock Out time cannot be in the future")

        next_session = repository.get_next_session(
            user_id=attendance.user_id,
            after_check_in_at=attendance.check_in_at,
            exclude_attendance_id=attendance.id,
        )
        if next_session is not None and next_session.check_in_at is not None:
            next_check_in_at = _as_utc_aware(next_session.check_in_at).replace(tzinfo=None)
            if clock_out_at > next_check_in_at:
                raise AppError(409, "attendance_overlap", "Clock Out time overlaps the employee's next attendance session")

        if repository.has_overlapping_session(
            user_id=attendance.user_id,
            start_at=check_in_at,
            end_at=clock_out_at,
            exclude_attendance_id=attendance.id,
        ):
            raise AppError(409, "attendance_overlap", "The supplied Clock Out time overlaps another attendance session")

        attendance.check_out_at = clock_out_at
        attendance.status = AttendanceStatus.CHECKED_OUT.value
        # An administrator does not supply an employee GPS reading.
        attendance.check_out_latitude = None
        attendance.check_out_longitude = None
        attendance.check_out_accuracy = None
        attendance.check_out_distance = None
        if active_link is not None:
            repository.delete_active_link(active_link)

        record_event(
            db,
            event_type=AuditEventType.ATTENDANCE_ADMIN_CLOCK_OUT.value,
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="attendance",
            target_id=str(attendance.id),
            metadata={
                "employee_user_id": attendance.user_id,
                "employee_no": employee.employee_no,
                "original_status": original_status,
                "new_status": AttendanceStatus.CHECKED_OUT.value,
                "original_check_out_at": _datetime_for_audit(original_check_out_at),
                "new_check_out_at": _datetime_for_audit(clock_out_at),
                "reason": payload.reason,
                "was_currently_active": is_currently_active,
                "active_attendance_removed": active_link is not None,
                "already_checked_out": False,
                "performed_by_admin_user_id": actor.id,
            },
        )
        db.commit()
        db.refresh(attendance)
        return attendance
    except AppError:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            409, "attendance_update_conflict",
            "Attendance could not be updated because of a database conflict",
        ) from exc
    except Exception:
        db.rollback()
        raise

<<<<<<< Updated upstream

# Weekly remarks use string audit types; audit_events.event_type is String(80).
=======
# ============================================================
# Weekly Attendance Remarks and Report Access
# ============================================================

# The audit_events.event_type column is a String(80), so the new event
# identifiers can be introduced without a database enum migration or
# changes to existing AuditEventType values.
>>>>>>> Stashed changes
_WEEKLY_REMARK_CREATED = "attendance.weekly_remark.created"
_WEEKLY_REMARK_UPDATED = "attendance.weekly_remark.updated"
_WEEKLY_REMARK_DELETED = "attendance.weekly_remark.deleted"


def _validate_pay_week_start(week_start_date: date) -> None:
<<<<<<< Updated upstream
    if (
        not isinstance(week_start_date, date)
        or isinstance(week_start_date, datetime)
        or week_start_date.weekday() != 2
    ):
        raise AppError(422, "invalid_pay_week", "week_start_date must be a Wednesday (Sydney local date)")


def _require_attendance_permission(
    db: Session, *, actor: User, permission: PermissionCode,
) -> None:
    """Use the same role-based policy as the endpoint permission dependency."""
    if actor is None or not actor.is_active:
        raise AppError(403, "insufficient_permissions", "Access denied")
    if actor.role == UserRole.ADMIN.value:
        return
    allowed = PermissionRepository(db).role_has_permission(
        role=actor.role, permission_code=permission.value,
    )
    if not allowed:
        raise AppError(403, "insufficient_permissions", "You do not have permission to perform this action")


def weekly_remark_to_response(remark: AttendanceWeeklyRemark) -> AdminAttendanceWeeklyRemarkResponse:
    """Convert UTC-naive MySQL timestamps to aware UTC API values."""
=======
    """Require the Wednesday beginning a Sydney pay cycle."""
    if not isinstance(week_start_date, date) or isinstance(
        week_start_date, datetime
    ) or week_start_date.weekday() != 2:
        raise AppError(
            422,
            "invalid_pay_week",
            "week_start_date must be a Wednesday (Sydney local date)",
        )


def _require_attendance_permission(
    db: Session,
    *,
    actor: User,
    permission: PermissionCode,
) -> None:
    """Apply the same role-permission policy as require_permission().

    Admin is a protected full-access role; other roles use the live
    role_permissions mapping. The endpoint must ALSO use the standard
    authentication and require_permission() dependencies.
    """
    if actor is None or not actor.is_active:
        raise AppError(403, "insufficient_permissions", "Access denied")

    if actor.role == UserRole.ADMIN.value:
        return

    allowed = PermissionRepository(db).role_has_permission(
        role=actor.role,
        permission_code=permission.value,
    )
    if not allowed:
        raise AppError(
            403,
            "insufficient_permissions",
            "You do not have permission to perform this action",
        )


def weekly_remark_to_response(
    remark: AttendanceWeeklyRemark,
) -> AdminAttendanceWeeklyRemarkResponse:
    """Convert UTC-naive database timestamps to aware UTC API values.

    AdminAttendanceWeeklyRemarkResponse requires AwareDatetime; returning
    naive MySQL DATETIME values directly would cause a response 500.
    """
>>>>>>> Stashed changes
    return AdminAttendanceWeeklyRemarkResponse(
        id=remark.id,
        user_id=remark.user_id,
        week_start_date=remark.week_start_date,
        remarks=remark.remarks,
        created_by=remark.created_by,
        updated_by=remark.updated_by,
        created_at=_as_utc_aware(remark.created_at),
        updated_at=_as_utc_aware(remark.updated_at),
    )


def list_weekly_attendance_remarks(
<<<<<<< Updated upstream
    db: Session, *, week_start_date: date, actor: User,
) -> list[AdminAttendanceWeeklyRemarkResponse]:
    _require_attendance_permission(db, actor=actor, permission=PermissionCode.ATTENDANCE_VIEW)
    _validate_pay_week_start(week_start_date)
    entries = AttendanceRepository(db).list_weekly_remarks(week_start_date=week_start_date)
=======
    db: Session,
    *,
    week_start_date: date,
    actor: User,
) -> list[AdminAttendanceWeeklyRemarkResponse]:
    """List all manually entered remarks for a Wednesday-Tuesday week."""
    _require_attendance_permission(
        db, actor=actor, permission=PermissionCode.ATTENDANCE_VIEW
    )
    _validate_pay_week_start(week_start_date)

    entries = AttendanceRepository(db).list_weekly_remarks(
        week_start_date=week_start_date
    )
>>>>>>> Stashed changes
    return [weekly_remark_to_response(entry) for entry in entries]


def list_weekly_attendance_sessions(
<<<<<<< Updated upstream
    db: Session, *, week_start_date: date, actor: User, user_id: int | None = None,
) -> list[Attendance]:
    """Read the seven Sydney pay-week dates without modifying attendance."""
    _require_attendance_permission(db, actor=actor, permission=PermissionCode.ATTENDANCE_VIEW)
    _validate_pay_week_start(week_start_date)
    if user_id is not None and user_id < 1:
        raise AppError(422, "invalid_user_id", "user_id must be positive")
    return AttendanceRepository(db).list_for_pay_week(
        week_start_date=week_start_date, user_id=user_id,
=======
    db: Session,
    *,
    week_start_date: date,
    actor: User,
    user_id: int | None = None,
) -> list[Attendance]:
    """Fetch all sessions for the selected seven-day pay week.

    The endpoint/report layer can group by employee and Sydney date to
    produce the five workday columns and a separate weekend breakdown.
    Incomplete sessions remain incomplete; no hours or GPS data are
    fabricated. This method does not alter existing attendance rows.
    """
    _require_attendance_permission(
        db, actor=actor, permission=PermissionCode.ATTENDANCE_VIEW
    )
    _validate_pay_week_start(week_start_date)
    if user_id is not None and user_id < 1:
        raise AppError(422, "invalid_user_id", "user_id must be positive")

    return AttendanceRepository(db).list_for_pay_week(
        week_start_date=week_start_date,
        user_id=user_id,
>>>>>>> Stashed changes
    )


def save_weekly_attendance_remark(
<<<<<<< Updated upstream
    db: Session, *, payload: AdminAttendanceWeeklyRemarkUpsertRequest,
    actor: User, context: AuditContext,
) -> AdminAttendanceWeeklyRemarkResponse:
    """Upsert a weekly remark and audit only actual changes."""
    _require_attendance_permission(db, actor=actor, permission=PermissionCode.ATTENDANCE_MANAGE)
    _validate_pay_week_start(payload.week_start_date)
    normalized = payload.remarks.strip()
    if not normalized or len(normalized) > 5000:
        raise AppError(422, "invalid_weekly_remark", "remarks must contain between 1 and 5000 characters")

    try:
        # Locking the user row serializes concurrent remarks updates per employee.
        employee = UserRepository(db).get_by_id_for_update(payload.user_id)
        if employee is None:
            raise AppError(404, "user_not_found", "Employee was not found")
=======
    db: Session,
    *,
    payload: AdminAttendanceWeeklyRemarkUpsertRequest,
    actor: User,
    context: AuditContext,
) -> AdminAttendanceWeeklyRemarkResponse:
    """Create/update a weekly remark atomically with its audit entry.

    Locking the employee row serializes concurrent writes for a given
    employee in InnoDB; a unique key also prevents duplicate week rows.
    An unchanged remark is a no-op and does not create a false audit event.
    """
    _require_attendance_permission(
        db, actor=actor, permission=PermissionCode.ATTENDANCE_MANAGE
    )
    _validate_pay_week_start(payload.week_start_date)

    normalized = payload.remarks.strip()
    if not normalized or len(normalized) > 5000:
        raise AppError(
            422,
            "invalid_weekly_remark",
            "remarks must contain between 1 and 5000 characters",
        )

    try:
        employee = UserRepository(db).get_by_id_for_update(payload.user_id)
        if employee is None:
            raise AppError(
                404,
                "user_not_found",
                "Employee was not found",
            )

>>>>>>> Stashed changes
        repository = AttendanceRepository(db)
        previous = repository.get_weekly_remark(
            user_id=payload.user_id,
            week_start_date=payload.week_start_date,
            for_update=True,
        )
<<<<<<< Updated upstream
        if previous is not None and previous.remarks == normalized:
=======

        if previous is not None and previous.remarks == normalized:
            # Release the row lock and preserve the existing editor details.
>>>>>>> Stashed changes
            result = weekly_remark_to_response(previous)
            db.rollback()
            return result

        was_created = previous is None
        remark = repository.save_weekly_remark(
            user_id=payload.user_id,
            week_start_date=payload.week_start_date,
            remarks=normalized,
            actor_id=actor.id,
        )
<<<<<<< Updated upstream
        record_event(
            db,
            event_type=_WEEKLY_REMARK_CREATED if was_created else _WEEKLY_REMARK_UPDATED,
=======

        record_event(
            db,
            event_type=(
                _WEEKLY_REMARK_CREATED if was_created else _WEEKLY_REMARK_UPDATED
            ),
>>>>>>> Stashed changes
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="attendance_weekly_remark",
            target_id=str(remark.id),
            metadata={
                "employee_user_id": employee.id,
                "employee_no": employee.employee_no,
                "week_start_date": payload.week_start_date.isoformat(),
                "action": "created" if was_created else "updated",
                "remark_length": len(normalized),
<<<<<<< Updated upstream
            },
        )
        db.commit()
        db.refresh(remark)
        return weekly_remark_to_response(remark)
=======
                # The remark text may contain private payroll/leave information.
                # Do not duplicate sensitive free text in the permanent audit log.
            },
        )

        db.commit()
        db.refresh(remark)
        return weekly_remark_to_response(remark)

>>>>>>> Stashed changes
    except AppError:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
<<<<<<< Updated upstream
            409, "weekly_remark_conflict",
=======
            409,
            "weekly_remark_conflict",
>>>>>>> Stashed changes
            "A concurrent remark update was detected; reload and retry",
        ) from exc
    except Exception:
        db.rollback()
        raise


def delete_weekly_attendance_remark(
<<<<<<< Updated upstream
    db: Session, *, user_id: int, week_start_date: date, actor: User,
    context: AuditContext,
) -> bool:
    """Delete a weekly remark idempotently without changing attendance."""
    _require_attendance_permission(db, actor=actor, permission=PermissionCode.ATTENDANCE_MANAGE)
=======
    db: Session,
    *,
    user_id: int,
    week_start_date: date,
    actor: User,
    context: AuditContext,
) -> bool:
    """Remove one employee's saved weekly remark and audit the deletion.

    Returns False when no remark exists (idempotent); this never changes
    clock-in/out data or other employees' notes.
    """
    _require_attendance_permission(
        db, actor=actor, permission=PermissionCode.ATTENDANCE_MANAGE
    )
>>>>>>> Stashed changes
    _validate_pay_week_start(week_start_date)
    if user_id < 1:
        raise AppError(422, "invalid_user_id", "user_id must be positive")

    try:
        employee = UserRepository(db).get_by_id_for_update(user_id)
        if employee is None:
            raise AppError(404, "user_not_found", "Employee was not found")
<<<<<<< Updated upstream
        repository = AttendanceRepository(db)
        existing = repository.get_weekly_remark(
            user_id=user_id, week_start_date=week_start_date, for_update=True,
=======

        repository = AttendanceRepository(db)
        existing = repository.get_weekly_remark(
            user_id=user_id,
            week_start_date=week_start_date,
            for_update=True,
>>>>>>> Stashed changes
        )
        if existing is None:
            db.rollback()
            return False
<<<<<<< Updated upstream
        remark_id = existing.id
        repository.delete_weekly_remark(user_id=user_id, week_start_date=week_start_date)
=======

        remark_id = existing.id
        repository.delete_weekly_remark(
            user_id=user_id,
            week_start_date=week_start_date,
        )

>>>>>>> Stashed changes
        record_event(
            db,
            event_type=_WEEKLY_REMARK_DELETED,
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="attendance_weekly_remark",
            target_id=str(remark_id),
            metadata={
                "employee_user_id": employee.id,
                "employee_no": employee.employee_no,
                "week_start_date": week_start_date.isoformat(),
                "action": "deleted",
            },
        )
        db.commit()
        return True
<<<<<<< Updated upstream
=======

>>>>>>> Stashed changes
    except AppError:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
<<<<<<< Updated upstream
            409, "weekly_remark_conflict",
=======
            409,
            "weekly_remark_conflict",
>>>>>>> Stashed changes
            "The remark could not be deleted due to a database conflict",
        ) from exc
    except Exception:
        db.rollback()
        raise
<<<<<<< Updated upstream
=======

>>>>>>> Stashed changes
