"""Administrator role-based Permission Management endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import DBSession, require_permission
from app.domain.enums import PermissionCode, UserRole
from app.models.user import User
from app.schemas.permission import (
    PermissionPublic,
    RolePermissionResponse,
    RolePermissionUpdateRequest,
)
from app.services.audit import audit_context_from_request
from app.services.permissions import (
    get_role_permission_codes,
    list_permissions,
    update_role_permissions,
)


router = APIRouter()


# ============================================================
# Permission Dependencies
# ============================================================


PermissionViewUser = Annotated[
    User,
    Depends(
        require_permission(
            PermissionCode.PERMISSIONS_VIEW
        )
    ),
]


PermissionManageUser = Annotated[
    User,
    Depends(
        require_permission(
            PermissionCode.PERMISSIONS_MANAGE
        )
    ),
]


# ============================================================
# Permission Catalogue
# ============================================================


@router.get(
    "/permissions",
    response_model=list[PermissionPublic],
)
def get_permissions(
    _: PermissionViewUser,
    db: DBSession,
) -> list[PermissionPublic]:
    """
    Return the complete backend permission catalogue.

    Requires:

        permissions.view

    The catalogue itself is read-only.

    Permission definitions come from the backend and database.
    This endpoint does not create, rename, or delete permission
    definitions.

    User.access_page is not used for authorization.
    """

    permissions = list_permissions(
        db
    )

    return [
        PermissionPublic.model_validate(
            permission
        )
        for permission in permissions
    ]


# ============================================================
# Role Permission Detail
# ============================================================


@router.get(
    "/permissions/roles/{role}",
    response_model=RolePermissionResponse,
)
def get_role_permissions(
    role: UserRole,
    _: PermissionViewUser,
    db: DBSession,
) -> RolePermissionResponse:
    """
    Return the effective permissions for one backend role.

    Requires:

        permissions.view

    Supported backend roles:

        admin
        operator
        employee

    Admin is special.

    The Admin backend role has the same permanent authorization
    bypass used by require_permission(), therefore Admin always
    receives every defined PermissionCode.

    Operator and Employee permissions come from role_permissions.

    User.access_page is never used for backend authorization.
    """

    permission_codes = (
        get_role_permission_codes(
            db,
            role=role,
        )
    )

    return RolePermissionResponse(
        role=role,
        permissions=permission_codes,
    )


# ============================================================
# Role Permission Replacement
# ============================================================


@router.put(
    "/permissions/roles/{role}",
    response_model=RolePermissionResponse,
)
def replace_role_permissions(
    role: UserRole,
    payload: RolePermissionUpdateRequest,
    request: Request,
    actor: PermissionManageUser,
    db: DBSession,
) -> RolePermissionResponse:
    """
    Replace all permissions assigned to one backend role.

    Requires:

        permissions.manage

    Example:

        PUT /api/v1/admin/permissions/roles/operator

    Body:

        {
            "permissions": [
                "dashboard.view",
                "attendance.view",
                "guests.view",
                "leave.view"
            ]
        }

    This is replacement semantics.

    Any previously assigned permission omitted from the request is
    removed from the selected role.

    Duplicate permission codes are ignored.

    Unknown permission codes are rejected.

    Admin permissions are protected and cannot be modified because
    Admin has a permanent backend authorization bypass.

    Every actual role-permission change is written to the audit log
    using:

        role_permissions.updated

    User.access_page is not used for authorization.
    """

    permission_codes = (
        update_role_permissions(
            db,
            role=role,
            permission_codes=(
                payload.permissions
            ),
            actor=actor,
            context=(
                audit_context_from_request(
                    request
                )
            ),
        )
    )

    return RolePermissionResponse(
        role=role,
        permissions=permission_codes,
    )