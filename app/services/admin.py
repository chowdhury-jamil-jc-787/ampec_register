"""Administrator account-management operations."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.security import hash_password
from app.domain.enums import AuditEventType
from app.models.user import User
from app.repositories.users import UserRepository
from app.schemas.admin import UserCreateRequest, UserUpdateRequest
from app.services.audit import AuditContext, record_event


def create_user(
    db: Session,
    *,
    payload: UserCreateRequest,
    actor: User,
    context: AuditContext,
) -> User:
    repository = UserRepository(db)
    if repository.find_conflict(username=payload.username, employee_no=payload.employee_no, email=str(payload.email) if payload.email else None):
        db.rollback()
        raise AppError(409, "user_conflict", "Username, employee number, or email already exists")

    user = User(
        employee_no=payload.employee_no,
        username=payload.username,
        email=str(payload.email) if payload.email else None,
        full_name=payload.full_name,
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
            metadata={"role": user.role, "employee_no": user.employee_no},
        )
        db.commit()
        return user
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "user_conflict", "Username, employee number, or email already exists") from exc


def update_user(
    db: Session,
    *,
    user_id: int,
    payload: UserUpdateRequest,
    actor: User,
    context: AuditContext,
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
            metadata={"role": user.role, "is_active": user.is_active},
        )
        db.commit()
        return user
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "user_conflict", "Updated user data conflicts with another account") from exc
