"""Authentication request/response contracts."""

from pydantic import Field

from app.schemas.common import APIModel
from app.schemas.user import UserPublic


class LoginRequest(APIModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class RefreshRequest(APIModel):
    refresh_token: str = Field(min_length=20)


class LogoutRequest(APIModel):
    refresh_token: str = Field(min_length=20)


class TokenPairResponse(APIModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    access_expires_in_seconds: int
    refresh_expires_in_seconds: int
    user: UserPublic
