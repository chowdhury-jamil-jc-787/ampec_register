"""Employee/admin/operator authentication endpoints."""

from fastapi import APIRouter, Request

from app.api.deps import CurrentUser, DBSession
from app.core.config import settings
from app.core.rate_limit import enforce_login_rate_limit
from app.schemas.auth import LoginRequest, LogoutRequest, RefreshRequest, TokenPairResponse
from app.schemas.common import MessageResponse
from app.schemas.user import UserPublic
from app.services import auth as auth_service
from app.services.audit import audit_context_from_request

router = APIRouter()


def _token_response(result: auth_service.TokenPairResult) -> TokenPairResponse:
    return TokenPairResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        access_expires_in_seconds=settings.access_token_minutes * 60,
        refresh_expires_in_seconds=settings.refresh_token_days * 24 * 60 * 60,
        user=UserPublic.model_validate(result.user),
    )


@router.post("/login", response_model=TokenPairResponse)
def login(payload: LoginRequest, request: Request, db: DBSession) -> TokenPairResponse:
    enforce_login_rate_limit(request)
    result = auth_service.login(
        db,
        username=payload.username,
        password=payload.password,
        context=audit_context_from_request(request),
    )
    return _token_response(result)


@router.post("/refresh", response_model=TokenPairResponse)
def refresh(payload: RefreshRequest, request: Request, db: DBSession) -> TokenPairResponse:
    result = auth_service.refresh(db, raw_refresh_token=payload.refresh_token, context=audit_context_from_request(request))
    return _token_response(result)


@router.post("/logout", response_model=MessageResponse)
def logout(payload: LogoutRequest, request: Request, db: DBSession) -> MessageResponse:
    auth_service.logout(db, raw_refresh_token=payload.refresh_token, context=audit_context_from_request(request))
    return MessageResponse(message="Logged out successfully")


@router.get("/me", response_model=UserPublic)
def me(user: CurrentUser) -> UserPublic:
    return UserPublic.model_validate(user)
