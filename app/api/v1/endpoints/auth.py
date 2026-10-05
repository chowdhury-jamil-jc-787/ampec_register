"""Employee/admin/operator authentication endpoints."""

from fastapi import APIRouter, Request
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DBSession
from app.core.config import settings
from app.core.rate_limit import enforce_login_rate_limit
from app.domain.enums import PermissionCode, UserRole
from app.models.user import User
from app.repositories.permissions import PermissionRepository
from app.schemas.auth import (
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    TokenPairResponse,
)
from app.schemas.common import MessageResponse
from app.schemas.user import UserPublic
from app.services import auth as auth_service
from app.services.audit import audit_context_from_request


router = APIRouter()


def _permission_codes_for_user(
    db: Session,
    user: User,
) -> list[str]:
    """
    Return the backend permission codes available to a user.

    User.role is the backend authorization identity.

    User.access_page is intentionally not used for authorization.

    Administrators have the same hard backend-role bypass used by
    require_permission(), so the frontend receives all known permission
    codes for an administrator even if a role_permissions row is missing.
    """

    if user.role == UserRole.ADMIN.value:
        return [
            permission.value
            for permission in PermissionCode
        ]

    return PermissionRepository(
        db
    ).list_codes_for_role(
        role=user.role
    )


def _user_response(
    db: Session,
    user: User,
) -> UserPublic:
    """
    Build the public authenticated-user response including permissions.
    """

    permissions = _permission_codes_for_user(
        db,
        user,
    )

    user_public = UserPublic.model_validate(
        user
    )

    return user_public.model_copy(
        update={
            "permissions": permissions,
        }
    )


def _token_response(
    db: Session,
    result: auth_service.TokenPairResult,
) -> TokenPairResponse:
    return TokenPairResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        access_expires_in_seconds=(
            settings.access_token_minutes
            * 60
        ),
        refresh_expires_in_seconds=(
            settings.refresh_token_days
            * 24
            * 60
            * 60
        ),
        user=_user_response(
            db,
            result.user,
        ),
    )


@router.post(
    "/login",
    response_model=TokenPairResponse,
)
def login(
    payload: LoginRequest,
    request: Request,
    db: DBSession,
) -> TokenPairResponse:
    enforce_login_rate_limit(
        request
    )

    result = auth_service.login(
        db,
        username=payload.username,
        password=payload.password,
        context=audit_context_from_request(
            request
        ),
    )

    return _token_response(
        db,
        result,
    )


@router.post(
    "/refresh",
    response_model=TokenPairResponse,
)
def refresh(
    payload: RefreshRequest,
    request: Request,
    db: DBSession,
) -> TokenPairResponse:
    result = auth_service.refresh(
        db,
        raw_refresh_token=(
            payload.refresh_token
        ),
        context=audit_context_from_request(
            request
        ),
    )

    return _token_response(
        db,
        result,
    )


@router.post(
    "/logout",
    response_model=MessageResponse,
)
def logout(
    payload: LogoutRequest,
    request: Request,
    db: DBSession,
) -> MessageResponse:
    auth_service.logout(
        db,
        raw_refresh_token=(
            payload.refresh_token
        ),
        context=audit_context_from_request(
            request
        ),
    )

    return MessageResponse(
        message="Logged out successfully"
    )


@router.get(
    "/me",
    response_model=UserPublic,
)
def me(
    user: CurrentUser,
    db: DBSession,
) -> UserPublic:
    return _user_response(
        db,
        user,
    )