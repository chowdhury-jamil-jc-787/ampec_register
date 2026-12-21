"""Reusable FastAPI dependencies for authentication, roles and pagination."""

from dataclasses import dataclass
from typing import Annotated, Callable, NoReturn

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.security import decode_token
from app.db.session import get_db
from app.domain.enums import PermissionCode, TokenType, UserRole
from app.models.user import User
from app.repositories.permissions import PermissionRepository
from app.repositories.users import UserRepository


bearer_scheme = HTTPBearer(
    auto_error=False
)

DBSession = Annotated[
    Session,
    Depends(get_db),
]


@dataclass(
    frozen=True,
    slots=True,
)
class GuestPrincipal:
    guest_id: int
    token_jti: str


# ============================================================
# Current Authenticated User
# ============================================================


def get_current_user(
    db: DBSession,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
) -> User:
    if (
        credentials is None
        or credentials.scheme.lower()
        != "bearer"
    ):
        raise AppError(
            401,
            "authentication_required",
            "Bearer authentication is required",
        )

    payload = decode_token(
        credentials.credentials,
        TokenType.ACCESS,
    )

    try:
        user_id = int(
            payload["sub"]
        )
    except (
        TypeError,
        ValueError,
    ) as exc:
        raise AppError(
            401,
            "invalid_token_subject",
            "Access token subject is invalid",
        ) from exc

    user = UserRepository(
        db
    ).get_by_id(
        user_id
    )

    if (
        user is None
        or not user.is_active
    ):
        raise AppError(
            401,
            "inactive_user",
            "User account is inactive",
        )

    return user


CurrentUser = Annotated[
    User,
    Depends(get_current_user),
]


# ============================================================
# Role authorization
# ============================================================


def _deny_permission() -> NoReturn:
    raise AppError(
        403,
        "insufficient_permissions",
        "You do not have permission to perform this action",
    )


def require_roles(*roles: UserRole) -> Callable[..., User]:
    """Require a current database role, including for administrators."""
    allowed = frozenset(role.value for role in roles)

    def dependency(user: CurrentUser) -> User:
        if user.role not in allowed:
            _deny_permission()
        return user

    return dependency


# Personal attendance and roster endpoints use the authenticated operator.
# Shift timing and workplace checks belong in the attendance service.
OperatorUser = Annotated[User, Depends(require_roles(UserRole.OPERATOR))]


# ============================================================
# Permission authorization
# ============================================================


# These permissions cover administrative views of multiple people.
# Employee queries must also filter records to their assigned team.
_MONITORING_PERMISSIONS = frozenset(
    {
        PermissionCode.DASHBOARD_VIEW.value,
        PermissionCode.TEAMS_VIEW.value,
        PermissionCode.ATTENDANCE_VIEW.value,
        PermissionCode.SHIFTS_VIEW.value,
        PermissionCode.SHIFT_ASSIGNMENTS_VIEW.value,
        PermissionCode.SHIFT_OVERRIDES_VIEW.value,
        PermissionCode.SHIFT_ROSTER_VIEW.value,
    }
)

# ATTENDANCE_MANAGE is used for weekly remarks, not for personal punches.
_EMPLOYEE_WRITE_PERMISSIONS = frozenset(
    {
        PermissionCode.ATTENDANCE_MANAGE.value,
        PermissionCode.SHIFTS_MANAGE.value,
        PermissionCode.SHIFT_ASSIGNMENTS_MANAGE.value,
        PermissionCode.SHIFT_OVERRIDES_MANAGE.value,
    }
)


def role_allows_permission(role: str, permission_code: str) -> bool:
    """Apply mandatory role limits before any database grant or admin bypass."""
    if permission_code in (PermissionCode.LEAVE_APPROVE.value, PermissionCode.LEAVE_REJECT.value):
        return role in (UserRole.ADMIN.value, UserRole.EMPLOYEE.value)
    if permission_code == PermissionCode.TEAMS_MANAGE.value:
        # Supervisors must not be able to expand their own scheduling scope.
        return role == UserRole.ADMIN.value
    if permission_code == PermissionCode.ATTENDANCE_CLOCK_OUT.value:
        # This is the legacy action for clocking out another person.
        # Operators clock themselves out via the personal attendance route.
        return False
    if permission_code in _EMPLOYEE_WRITE_PERMISSIONS:
        return role == UserRole.EMPLOYEE.value
    if permission_code in _MONITORING_PERMISSIONS:
        return role in (UserRole.ADMIN.value, UserRole.EMPLOYEE.value)

    # Preserve existing grants for unrelated features.
    return role in (UserRole.ADMIN.value, UserRole.EMPLOYEE.value, UserRole.OPERATOR.value)


def effective_permission_codes(db: Session, user: User) -> list[str]:
    """Return the same filtered permissions for login, refresh and profile."""
    if user.role == UserRole.ADMIN.value:
        codes = [permission.value for permission in PermissionCode]
    else:
        codes = PermissionRepository(db).list_codes_for_role(role=user.role)

    return [code for code in codes if role_allows_permission(user.role, code)]


def require_permission(permission: PermissionCode | str) -> Callable[..., User]:
    """Require an eligible role and, for non-admins, an explicit database grant."""
    permission_code = str(permission).strip()
    if not permission_code:
        raise ValueError("Permission code cannot be empty")

    def dependency(db: DBSession, user: CurrentUser) -> User:
        if not role_allows_permission(user.role, permission_code):
            _deny_permission()

        if user.role != UserRole.ADMIN.value:
            if not PermissionRepository(db).role_has_permission(
                role=user.role,
                permission_code=permission_code,
            ):
                _deny_permission()

        return user

    return dependency


# ============================================================
# Guest Authentication
# ============================================================


def get_guest_principal(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
) -> GuestPrincipal:
    if (
        credentials is None
        or credentials.scheme.lower()
        != "bearer"
    ):
        raise AppError(
            401,
            "guest_authentication_required",
            "Guest bearer token is required",
        )

    payload = decode_token(
        credentials.credentials,
        TokenType.GUEST,
    )

    subject = str(
        payload.get(
            "sub",
            "",
        )
    )

    if not subject.startswith(
        "guest:"
    ):
        raise AppError(
            401,
            "invalid_guest_token",
            "Guest token subject is invalid",
        )

    try:
        guest_id = int(
            subject.split(
                ":",
                maxsplit=1,
            )[1]
        )
    except (
        IndexError,
        ValueError,
    ) as exc:
        raise AppError(
            401,
            "invalid_guest_token",
            "Guest token subject is invalid",
        ) from exc

    return GuestPrincipal(
        guest_id=guest_id,
        token_jti=str(
            payload["jti"]
        ),
    )


GuestAuth = Annotated[
    GuestPrincipal,
    Depends(get_guest_principal),
]


# ============================================================
# Pagination
# ============================================================


def page_limit(
    limit: Annotated[
        int | None,
        Query(ge=1),
    ] = None,
) -> int:
    resolved = (
        limit
        or settings.default_page_size
    )

    return min(
        resolved,
        settings.max_page_size,
    )


PageLimit = Annotated[
    int,
    Depends(page_limit),
]