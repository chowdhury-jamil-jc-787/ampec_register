"""Reusable FastAPI dependencies for authentication, roles and pagination."""

from dataclasses import dataclass
from typing import Annotated, Callable

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.security import decode_token
from app.db.session import get_db
from app.domain.enums import TokenType, UserRole
from app.models.user import User
from app.repositories.users import UserRepository

bearer_scheme = HTTPBearer(auto_error=False)
DBSession = Annotated[Session, Depends(get_db)]


@dataclass(frozen=True, slots=True)
class GuestPrincipal:
    guest_id: int
    token_jti: str


def get_current_user(
    db: DBSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError(401, "authentication_required", "Bearer authentication is required")

    payload = decode_token(credentials.credentials, TokenType.ACCESS)
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise AppError(401, "invalid_token_subject", "Access token subject is invalid") from exc

    user = UserRepository(db).get_by_id(user_id)
    if user is None or not user.is_active:
        raise AppError(401, "inactive_user", "User account is inactive")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: UserRole) -> Callable[[User], User]:
    allowed = {role.value for role in roles}

    def dependency(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise AppError(403, "insufficient_permissions", "You do not have permission to perform this action")
        return user

    return dependency


def get_guest_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> GuestPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError(401, "guest_authentication_required", "Guest bearer token is required")
    payload = decode_token(credentials.credentials, TokenType.GUEST)
    subject = str(payload.get("sub", ""))
    if not subject.startswith("guest:"):
        raise AppError(401, "invalid_guest_token", "Guest token subject is invalid")
    try:
        guest_id = int(subject.split(":", maxsplit=1)[1])
    except (IndexError, ValueError) as exc:
        raise AppError(401, "invalid_guest_token", "Guest token subject is invalid") from exc
    return GuestPrincipal(guest_id=guest_id, token_jti=str(payload["jti"]))


GuestAuth = Annotated[GuestPrincipal, Depends(get_guest_principal)]


def page_limit(limit: Annotated[int | None, Query(ge=1)] = None) -> int:
    resolved = limit or settings.default_page_size
    return min(resolved, settings.max_page_size)


PageLimit = Annotated[int, Depends(page_limit)]
