"""Authentication and refresh-token rotation business logic."""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_token,
    verify_password,
)
from app.core.time import utc_now
from app.domain.enums import AuditEventType, TokenType
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.repositories.tokens import RefreshTokenRepository
from app.repositories.users import UserRepository
from app.services.audit import AuditContext, record_event


@dataclass(slots=True)
class TokenPairResult:
    access_token: str
    refresh_token: str
    user: User


def _persist_refresh_token(db: Session, *, user_id: int, token: str, jti: str, family_id: str) -> RefreshToken:
    record = RefreshToken(
        user_id=user_id,
        jti=jti,
        family_id=family_id,
        token_hash=hash_token(token),
        expires_at=utc_now() + timedelta(days=settings.refresh_token_days),
        revoked_at=None,
        replaced_by_jti=None,
        created_at=utc_now(),
    )
    return RefreshTokenRepository(db).add(record)


def login(db: Session, *, username: str, password: str, context: AuditContext) -> TokenPairResult:
    users = UserRepository(db)
    user = users.get_by_username(username)

    if user is None or not verify_password(password, user.password_hash) or not user.is_active:
        # Failed logins are intentionally audited even though authentication is
        # rejected. Do not store the submitted password or raw token values.
        record_event(
            db,
            event_type=AuditEventType.LOGIN_FAILED.value,
            context=context,
            actor_type="anonymous",
            target_type="username",
            target_id=username[:100],
        )
        db.commit()
        raise AppError(401, "invalid_credentials", "Username or password is incorrect")

    family_id = uuid.uuid4().hex
    access_token, _ = create_access_token(user.id, user.role)
    refresh_token, refresh_jti = create_refresh_token(user.id, family_id)

    user.last_login_at = utc_now()
    _persist_refresh_token(db, user_id=user.id, token=refresh_token, jti=refresh_jti, family_id=family_id)
    record_event(
        db,
        event_type=AuditEventType.LOGIN_SUCCEEDED.value,
        context=context,
        actor_user_id=user.id,
        actor_type="user",
        target_type="user",
        target_id=str(user.id),
    )
    db.commit()
    return TokenPairResult(access_token=access_token, refresh_token=refresh_token, user=user)


def refresh(db: Session, *, raw_refresh_token: str, context: AuditContext) -> TokenPairResult:
    payload = decode_token(raw_refresh_token, TokenType.REFRESH)
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise AppError(401, "invalid_token_subject", "Refresh token subject is invalid") from exc

    jti = str(payload["jti"])
    family_id = str(payload.get("family") or "")
    tokens = RefreshTokenRepository(db)
    record = tokens.get_by_jti(jti, for_update=True)

    if record is None or record.user_id != user_id or record.token_hash != hash_token(raw_refresh_token):
        db.rollback()
        raise AppError(401, "invalid_refresh_token", "Refresh token is invalid")

    if record.revoked_at is not None:
        # Reuse of a rotated refresh token can indicate token theft. Revoke all
        # descendants in the same family before rejecting the request.
        tokens.revoke_family(record.family_id, utc_now())
        db.commit()
        raise AppError(401, "refresh_token_reused", "Refresh token has already been used")

    if record.expires_at <= utc_now():
        record.revoked_at = utc_now()
        db.commit()
        raise AppError(401, "refresh_token_expired", "Refresh token has expired")

    user = UserRepository(db).get_by_id_for_update(user_id)
    if user is None or not user.is_active:
        record.revoked_at = utc_now()
        db.commit()
        raise AppError(401, "inactive_user", "User account is inactive")

    if not family_id or family_id != record.family_id:
        db.rollback()
        raise AppError(401, "invalid_refresh_family", "Refresh token family is invalid")

    access_token, _ = create_access_token(user.id, user.role)
    new_refresh_token, new_jti = create_refresh_token(user.id, record.family_id)
    _persist_refresh_token(db, user_id=user.id, token=new_refresh_token, jti=new_jti, family_id=record.family_id)

    record.revoked_at = utc_now()
    record.replaced_by_jti = new_jti
    record_event(
        db,
        event_type=AuditEventType.TOKEN_REFRESHED.value,
        context=context,
        actor_user_id=user.id,
        actor_type="user",
        target_type="user",
        target_id=str(user.id),
    )
    db.commit()
    return TokenPairResult(access_token=access_token, refresh_token=new_refresh_token, user=user)


def logout(db: Session, *, raw_refresh_token: str, context: AuditContext) -> None:
    payload = decode_token(raw_refresh_token, TokenType.REFRESH)
    jti = str(payload["jti"])
    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise AppError(401, "invalid_token_subject", "Refresh token subject is invalid") from exc

    record = RefreshTokenRepository(db).get_by_jti(jti, for_update=True)
    if record is not None and record.user_id == user_id and record.revoked_at is None:
        record.revoked_at = utc_now()
    record_event(
        db,
        event_type=AuditEventType.LOGOUT.value,
        context=context,
        actor_user_id=user_id,
        actor_type="user",
        target_type="user",
        target_id=str(user_id),
    )
    db.commit()
