"""Password hashing, JWT creation/validation and token hashing."""

import hashlib
import uuid
from datetime import timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.time import as_utc_aware, utc_now
from app.domain.enums import TokenType

password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def hash_token(token: str) -> str:
    """Store only a SHA-256 digest of refresh tokens in MySQL."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _encode_token(*, subject: str, token_type: TokenType, expires_delta: timedelta, extra: dict[str, Any] | None = None) -> tuple[str, str]:
    now = as_utc_aware(utc_now())
    jti = uuid.uuid4().hex
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type.value,
        "jti": jti,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "exp": now + expires_delta,
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm), jti


def create_access_token(user_id: int, role: str) -> tuple[str, str]:
    return _encode_token(
        subject=str(user_id),
        token_type=TokenType.ACCESS,
        expires_delta=timedelta(minutes=settings.access_token_minutes),
        extra={"role": role},
    )


def create_refresh_token(user_id: int, family_id: str) -> tuple[str, str]:
    return _encode_token(
        subject=str(user_id),
        token_type=TokenType.REFRESH,
        expires_delta=timedelta(days=settings.refresh_token_days),
        extra={"family": family_id},
    )


def create_guest_token(guest_visit_id: int) -> tuple[str, str]:
    return _encode_token(
        subject=f"guest:{guest_visit_id}",
        token_type=TokenType.GUEST,
        expires_delta=timedelta(hours=settings.guest_token_hours),
        extra={"role": "guest"},
    )


def decode_token(token: str, expected_type: TokenType) -> dict[str, Any]:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["exp", "iat", "jti", "sub", "type"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(401, "token_expired", "Authentication token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AppError(401, "invalid_token", "Authentication token is invalid") from exc

    if payload.get("type") != expected_type.value:
        raise AppError(401, "invalid_token_type", "Authentication token type is invalid")
    return payload
