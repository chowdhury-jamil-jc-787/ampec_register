"""User account response contracts."""

from datetime import datetime

from pydantic import Field

from app.schemas.common import APIModel


class UserPublic(APIModel):
    id: int

    employee_no: str

    username: str

    email: str | None

    full_name: str

    department: str | None

    position: str | None

    access_page: str

    role: str

    permissions: list[str] = Field(
        default_factory=list
    )

    is_active: bool

    last_login_at: datetime | None

    created_at: datetime