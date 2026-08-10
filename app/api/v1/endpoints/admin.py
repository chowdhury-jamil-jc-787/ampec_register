"""Admin user management and staff monitoring endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import DBSession, PageLimit, require_roles
from app.domain.enums import AttendanceStatus, GuestStatus, UserRole
from app.models.user import User
from app.repositories.attendance import AttendanceRepository
from app.repositories.guests import GuestRepository
from app.repositories.users import UserRepository
from app.schemas.admin import UserCreateRequest, UserUpdateRequest
from app.schemas.attendance import AttendancePublic
from app.schemas.common import CursorPage
from app.schemas.guest import GuestPublic
from app.schemas.user import UserPublic
from app.services.admin import create_user, update_user
from app.services.audit import audit_context_from_request
from app.utils.pagination import decode_cursor, encode_cursor

router = APIRouter()
AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
StaffUser = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.OPERATOR))]


@router.post("/users", response_model=UserPublic, status_code=201)
def create_user_endpoint(payload: UserCreateRequest, request: Request, actor: AdminUser, db: DBSession) -> UserPublic:
    user = create_user(db, payload=payload, actor=actor, context=audit_context_from_request(request))
    return UserPublic.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserPublic)
def update_user_endpoint(user_id: int, payload: UserUpdateRequest, request: Request, actor: AdminUser, db: DBSession) -> UserPublic:
    user = update_user(db, user_id=user_id, payload=payload, actor=actor, context=audit_context_from_request(request))
    return UserPublic.model_validate(user)


@router.get("/users", response_model=CursorPage[UserPublic])
def list_users(
    _: AdminUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[str | None, Query()] = None,
    active: Annotated[bool | None, Query()] = None,
) -> CursorPage[UserPublic]:
    rows = UserRepository(db).list(cursor_id=decode_cursor(cursor), limit=limit + 1, active_only=active)
    has_more = len(rows) > limit
    items = rows[:limit]
    return CursorPage[UserPublic](
        items=[UserPublic.model_validate(item) for item in items],
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        has_more=has_more,
        limit=limit,
    )


@router.get("/attendance", response_model=CursorPage[AttendancePublic])
def list_attendance(
    _: StaffUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[str | None, Query()] = None,
    status: Annotated[AttendanceStatus | None, Query()] = None,
) -> CursorPage[AttendancePublic]:
    rows = AttendanceRepository(db).list_all(
        cursor_id=decode_cursor(cursor),
        limit=limit + 1,
        status=status.value if status else None,
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    return CursorPage[AttendancePublic](
        items=[AttendancePublic.model_validate(item) for item in items],
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        has_more=has_more,
        limit=limit,
    )


@router.get("/guests", response_model=CursorPage[GuestPublic])
def list_guests(
    _: StaffUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[str | None, Query()] = None,
    status: Annotated[GuestStatus | None, Query()] = None,
) -> CursorPage[GuestPublic]:
    rows = GuestRepository(db).list(cursor_id=decode_cursor(cursor), limit=limit + 1, status=status.value if status else None)
    has_more = len(rows) > limit
    items = rows[:limit]
    return CursorPage[GuestPublic](
        items=[GuestPublic.model_validate(item) for item in items],
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        has_more=has_more,
        limit=limit,
    )
