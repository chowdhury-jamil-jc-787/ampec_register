"""Role-based Permission Management service."""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.domain.enums import (
    AuditEventType,
    PermissionCode,
    UserRole,
)
from app.models.permission import Permission
from app.models.user import User
from app.repositories.permissions import PermissionRepository
from app.services.audit import AuditContext, record_event


# ============================================================
# Role Validation
# ============================================================


def _normalize_role(
    role: str | UserRole,
) -> str:
    """
    Validate and normalize a backend authorization role.

    User.access_page is deliberately not involved in Permission
    Management.
    """

    role_value = (
        role.value
        if isinstance(role, UserRole)
        else str(role).strip()
    )

    valid_roles = {
        item.value
        for item in UserRole
    }

    if role_value not in valid_roles:
        raise AppError(
            422,
            "invalid_role",
            "The supplied backend role is invalid",
        )

    return role_value


# ============================================================
# Permission Catalogue
# ============================================================


def list_permissions(
    db: Session,
) -> list[Permission]:
    """
    Return the complete backend permission catalogue.

    Permission definitions are read-only through Permission Management.
    Only role-to-permission assignments are changed.
    """

    return PermissionRepository(
        db
    ).list_all()


# ============================================================
# Role Permission Listing
# ============================================================


def get_role_permission_codes(
    db: Session,
    *,
    role: str | UserRole,
) -> list[str]:
    """
    Return the effective permission codes for one backend role.

    Admin is intentionally special.

    The backend's require_permission() dependency gives the Admin role
    a hard authorization bypass to prevent administrative lockout.
    Therefore the effective Admin permission response must always
    contain every known PermissionCode regardless of role_permissions
    table contents.

    Operator and Employee permissions come directly from
    role_permissions.

    User.access_page is never considered.
    """

    role_value = _normalize_role(
        role
    )

    if role_value == UserRole.ADMIN.value:
        return sorted(
            permission.value
            for permission in PermissionCode
        )

    return PermissionRepository(
        db
    ).list_codes_for_role(
        role=role_value
    )


# ============================================================
# Role Permission Update
# ============================================================


def update_role_permissions(
    db: Session,
    *,
    role: str | UserRole,
    permission_codes: Iterable[str],
    actor: User,
    context: AuditContext,
) -> list[str]:
    """
    Replace all permissions assigned to one backend role.

    Rules
    ------------------------------------------------------------

    1. Only valid backend roles are accepted.

    2. Admin permissions cannot be modified.

       Admin has a hard backend authorization bypass and therefore
       always has every PermissionCode. Allowing the stored Admin
       mapping to be reduced would make the database/UI representation
       disagree with the real authorization behavior.

    3. Every supplied permission code must exist.

    4. Duplicate permission codes are ignored.

    5. The replacement and audit event are committed together.

    6. User.access_page is not used for authorization.

    7. A no-op update does not rewrite the database or create a
       misleading audit event.
    """

    role_value = _normalize_role(
        role
    )

    # ------------------------------------------------------------
    # Protect the built-in administrator role.
    # ------------------------------------------------------------

    if role_value == UserRole.ADMIN.value:
        raise AppError(
            409,
            "admin_permissions_protected",
            (
                "Administrator permissions are protected "
                "and cannot be modified"
            ),
        )

    repository = PermissionRepository(
        db
    )

    # ------------------------------------------------------------
    # Normalize requested permission codes.
    # ------------------------------------------------------------

    requested_codes = sorted(
        {
            str(code).strip()
            for code in permission_codes
            if str(code).strip()
        }
    )

    # ------------------------------------------------------------
    # Validate every requested permission.
    # ------------------------------------------------------------

    permissions = repository.list_by_codes(
        codes=requested_codes
    )

    found_codes = {
        permission.code
        for permission in permissions
    }

    invalid_codes = sorted(
        set(requested_codes)
        - found_codes
    )

    if invalid_codes:
        raise AppError(
            422,
            "invalid_permission_codes",
            (
                "Unknown permission code(s): "
                + ", ".join(
                    invalid_codes
                )
            ),
        )

    # ------------------------------------------------------------
    # Current state.
    # ------------------------------------------------------------

    previous_codes = (
        repository.list_codes_for_role(
            role=role_value
        )
    )

    previous_set = set(
        previous_codes
    )

    requested_set = set(
        requested_codes
    )

    # ------------------------------------------------------------
    # No change.
    # ------------------------------------------------------------

    if previous_set == requested_set:
        return sorted(
            previous_codes
        )

    added_codes = sorted(
        requested_set
        - previous_set
    )

    removed_codes = sorted(
        previous_set
        - requested_set
    )

    permission_ids = [
        permission.id
        for permission in permissions
    ]

    # ------------------------------------------------------------
    # Replace + Audit + Commit
    # ------------------------------------------------------------

    try:
        repository.replace_role_permissions(
            role=role_value,
            permission_ids=permission_ids,
        )

        record_event(
            db,
            event_type=(
                AuditEventType
                .ROLE_PERMISSIONS_UPDATED
                .value
            ),
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="role",
            target_id=role_value,
            metadata={
                "role": role_value,
                "previous_permissions": sorted(
                    previous_set
                ),
                "permissions": requested_codes,
                "added_permissions": added_codes,
                "removed_permissions": removed_codes,
            },
        )

        db.commit()

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "role_permissions_update_conflict",
            (
                "Role permissions could not be updated "
                "because of a database conflict"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise

    return repository.list_codes_for_role(
        role=role_value
    )