"""Administrator account management, attendance reporting, and weekly remarks."""

from datetime import date, datetime, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import role_allows_permission
from app.core.exceptions import AppError
from app.core.security import hash_password
from app.domain.enums import AuditEventType, PermissionCode, UserRole
from app.models.attendance import Attendance, AttendanceWeeklyRemark
from app.models.user import User
from app.models.team_assignment import TeamAssignment
from app.models.active_attendance import ActiveAttendance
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

    changing_role = payload.role is not None and payload.role != user.role
    leaving = changing_role or payload.is_active is False
    if leaving and db.get(ActiveAttendance, user_id) is not None:
        raise AppError(409, "active_attendance", "The operator must clock out before this change")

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
        removed_links = 0
        if leaving:
            removed_links = db.execute(
                update(TeamAssignment).where(
                    TeamAssignment.is_active.is_(True),
                    or_(TeamAssignment.supervisor_id == user_id, TeamAssignment.operator_id == user_id),
                ).values(is_active=False, updated_by_user_id=actor.id)
            ).rowcount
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
                "team_links_disabled": removed_links,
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
    """Keep the legacy route callable while blocking all proxy clock-outs."""
    raise AppError(
        403,
        "insufficient_permissions",
        "Only operators can clock out of their own sessions through personal attendance",
    )


# Weekly remarks use string audit types; audit_events.event_type is String(80).
_WEEKLY_REMARK_CREATED = "attendance.weekly_remark.created"
_WEEKLY_REMARK_UPDATED = "attendance.weekly_remark.updated"
_WEEKLY_REMARK_DELETED = "attendance.weekly_remark.deleted"


def _validate_pay_week_start(week_start_date: date) -> None:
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
    if (
        actor is None
        or not actor.is_active
        or not role_allows_permission(actor.role, permission.value)
    ):
        raise AppError(403, "insufficient_permissions", "Access denied")
    if actor.role == UserRole.ADMIN.value:
        return
    allowed = PermissionRepository(db).role_has_permission(
        role=actor.role, permission_code=permission.value,
    )
    if not allowed:
        raise AppError(403, "insufficient_permissions", "You do not have permission to perform this action")


def _lock_remark_operator(db: Session, *, actor: User, user_id: int) -> User:
    """Serialize edits per operator, including first inserts and unchanged notes."""
    visible_ids = UserRepository(db).active_operator_ids_query(actor=actor)
    operator = db.scalar(
        select(User)
        .where(User.id == user_id, User.id.in_(visible_ids))
        .with_for_update()
    )
    if operator is None:
        # Missing and out-of-team targets must have the same response.
        raise AppError(404, "user_not_found", "Operator was not found")
    return operator


def weekly_remark_to_response(remark: AttendanceWeeklyRemark) -> AdminAttendanceWeeklyRemarkResponse:
    """Convert UTC-naive MySQL timestamps to aware UTC API values."""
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
    db: Session, *, week_start_date: date, actor: User,
) -> list[AdminAttendanceWeeklyRemarkResponse]:
    _require_attendance_permission(db, actor=actor, permission=PermissionCode.ATTENDANCE_VIEW)
    _validate_pay_week_start(week_start_date)
    entries = AttendanceRepository(db, actor=actor).list_weekly_remarks(week_start_date=week_start_date)
    return [weekly_remark_to_response(entry) for entry in entries]


def list_weekly_attendance_sessions(
    db: Session, *, week_start_date: date, actor: User, user_id: int | None = None,
) -> list[Attendance]:
    """Read the seven Sydney pay-week dates without modifying attendance."""
    _require_attendance_permission(db, actor=actor, permission=PermissionCode.ATTENDANCE_VIEW)
    _validate_pay_week_start(week_start_date)
    if user_id is not None and user_id < 1:
        raise AppError(422, "invalid_user_id", "user_id must be positive")
    return AttendanceRepository(db, actor=actor).list_for_pay_week(
        week_start_date=week_start_date, user_id=user_id,
    )


def save_weekly_attendance_remark(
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
        operator = _lock_remark_operator(db, actor=actor, user_id=payload.user_id)
        repository = AttendanceRepository(db, actor=actor)
        previous = repository.get_weekly_remark(
            user_id=payload.user_id,
            week_start_date=payload.week_start_date,
            for_update=True,
        )
        if previous is not None and previous.remarks == normalized:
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
        record_event(
            db,
            event_type=_WEEKLY_REMARK_CREATED if was_created else _WEEKLY_REMARK_UPDATED,
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="attendance_weekly_remark",
            target_id=str(remark.id),
            metadata={
                "employee_user_id": operator.id,
                "employee_no": operator.employee_no,
                "week_start_date": payload.week_start_date.isoformat(),
                "action": "created" if was_created else "updated",
                "remark_length": len(normalized),
            },
        )
        db.commit()
        db.refresh(remark)
        return weekly_remark_to_response(remark)
    except AppError:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            409, "weekly_remark_conflict",
            "A concurrent remark update was detected; reload and retry",
        ) from exc
    except Exception:
        db.rollback()
        raise


def delete_weekly_attendance_remark(
    db: Session, *, user_id: int, week_start_date: date, actor: User,
    context: AuditContext,
) -> bool:
    """Delete a weekly remark idempotently without changing attendance."""
    _require_attendance_permission(db, actor=actor, permission=PermissionCode.ATTENDANCE_MANAGE)
    _validate_pay_week_start(week_start_date)
    if user_id < 1:
        raise AppError(422, "invalid_user_id", "user_id must be positive")

    try:
        operator = _lock_remark_operator(db, actor=actor, user_id=user_id)
        repository = AttendanceRepository(db, actor=actor)
        existing = repository.get_weekly_remark(
            user_id=user_id, week_start_date=week_start_date, for_update=True,
        )
        if existing is None:
            db.rollback()
            return False
        remark_id = existing.id
        repository.delete_weekly_remark(user_id=user_id, week_start_date=week_start_date)
        record_event(
            db,
            event_type=_WEEKLY_REMARK_DELETED,
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="attendance_weekly_remark",
            target_id=str(remark_id),
            metadata={
                "employee_user_id": operator.id,
                "employee_no": operator.employee_no,
                "week_start_date": week_start_date.isoformat(),
                "action": "deleted",
            },
        )
        db.commit()
        return True
    except AppError:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            409, "weekly_remark_conflict",
            "The remark could not be deleted due to a database conflict",
        ) from exc
    except Exception:
        db.rollback()
        raise
