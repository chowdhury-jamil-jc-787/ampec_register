"""Administrator request contracts."""

from pydantic import EmailStr, Field

from app.schemas.common import APIModel


class UserCreateRequest(APIModel):
    employee_no: str = Field(min_length=1, max_length=50)
    username: str = Field(min_length=3, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")
    email: EmailStr | None = None
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=12, max_length=256)
    role: str = Field(default="employee", pattern=r"^(admin|operator|employee)$")


class UserUpdateRequest(APIModel):
    email: EmailStr | None = None
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    role: str | None = Field(default=None, pattern=r"^(admin|operator|employee)$")
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)
