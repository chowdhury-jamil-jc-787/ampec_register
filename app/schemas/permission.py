"""Permission Management API contracts."""

from app.domain.enums import UserRole
from app.schemas.common import APIModel


class PermissionPublic(APIModel):
    """
    One backend permission definition.
    """

    id: int

    code: str

    name: str

    description: str | None


class RolePermissionResponse(APIModel):
    """
    Current permission codes assigned to one backend role.
    """

    role: UserRole

    permissions: list[str]


class RolePermissionUpdateRequest(APIModel):
    """
    Replace all permission codes assigned to one backend role.

    The backend validates every supplied permission code before
    replacing the existing role mapping.
    """

    permissions: list[str]