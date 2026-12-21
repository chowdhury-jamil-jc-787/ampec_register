"""Manage role permissions using the same rules as login and API access."""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import role_allows_permission
from app.core.exceptions import AppError
from app.domain.enums import AuditEventType, PermissionCode, UserRole
from app.models.permission import Permission
from app.models.user import User
from app.repositories.permissions import PermissionRepository
from app.services.audit import AuditContext, record_event


def _normalize_role(role: str | UserRole) -> str:
    """Validate the backend role independently of the user's access page."""
    try:
        return UserRole(str(role).strip()).value
    except ValueError as exc:
        raise AppError(
            422,
            "invalid_role",
            "The supplied backend role is invalid",
        ) from exc


def list_permissions(db: Session) -> list[Permission]:
    """Return the complete read-only catalogue, including role-specific codes."""
    return PermissionRepository(db).list_all()


def get_role_permission_codes(
    db: Session,
    *,
    role: str | UserRole,
) -> list[str]:
    """Return effective permissions without changing existing role mappings."""
    role_value = _normalize_role(role)
    if role_value == UserRole.ADMIN.value:
        codes = [permission.value for permission in PermissionCode]
    else:
        codes = PermissionRepository(db).list_codes_for_role(role=role_value)

    return sorted(
        code for code in codes if role_allows_permission(role_value, code)
    )


def update_role_permissions(
    db: Session,
    *,
    role: str | UserRole,
    permission_codes: Iterable[str],
    actor: User,
    context: AuditContext,
) -> list[str]:
    """Replace a role's grants and audit the change in one transaction.

    The endpoint requires permissions.manage. Validate the complete request
    against both the catalogue and the target role before writing any rows.
    """
    role_value = _normalize_role(role)
    if role_value == UserRole.ADMIN.value:
        raise AppError(
            409,
            "admin_permissions_protected",
            "Administrator permissions are protected and cannot be modified",
        )

    repository = PermissionRepository(db)
    normalized = (str(code).strip() for code in permission_codes)
    requested_set = {code for code in normalized if code}
    requested_codes = sorted(requested_set)
    permissions = repository.list_by_codes(codes=requested_codes)

    invalid_codes = sorted(requested_set - {item.code for item in permissions})
    if invalid_codes:
        raise AppError(
            422,
            "invalid_permission_codes",
            "Unknown permission code(s): " + ", ".join(invalid_codes),
        )

    blocked_codes = [
        code for code in requested_codes
        if not role_allows_permission(role_value, code)
    ]
    if blocked_codes:
        raise AppError(
            422,
            "permissions_not_allowed_for_role",
            f"The {role_value} role cannot receive these permissions: "
            + ", ".join(blocked_codes),
            {"role": role_value, "blocked_permissions": blocked_codes},
        )

    # Compare against stored grants so a replacement also removes obsolete
    # assignments that are hidden from the role's effective permission list.
    previous_set = set(repository.list_codes_for_role(role=role_value))
    if previous_set == requested_set:
        return requested_codes

    try:
        repository.replace_role_permissions(
            role=role_value,
            permission_ids=[item.id for item in permissions],
        )
        record_event(
            db,
            event_type=AuditEventType.ROLE_PERMISSIONS_UPDATED.value,
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="role",
            target_id=role_value,
            metadata={
                "role": role_value,
                "previous_permissions": sorted(previous_set),
                "permissions": requested_codes,
                "added_permissions": sorted(requested_set - previous_set),
                "removed_permissions": sorted(previous_set - requested_set),
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            409,
            "role_permissions_update_conflict",
            "Role permissions could not be updated because of a database conflict",
        ) from exc
    except Exception:
        db.rollback()
        raise

    return requested_codes
