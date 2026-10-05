"""Permission persistence operations."""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.permission import Permission, RolePermission


class PermissionRepository:
    def __init__(
        self,
        db: Session,
    ) -> None:
        self.db = db

    # ============================================================
    # Permission Lookup
    # ============================================================

    def get_by_id(
        self,
        permission_id: int,
    ) -> Permission | None:
        return self.db.get(
            Permission,
            permission_id,
        )

    def get_by_code(
        self,
        code: str,
    ) -> Permission | None:
        return self.db.scalar(
            select(
                Permission
            )
            .where(
                Permission.code
                == code
            )
            .limit(
                1
            )
        )

    # ============================================================
    # Permission Listing
    # ============================================================

    def list_all(
        self,
    ) -> list[Permission]:
        """
        Return the complete permission catalogue.

        Permissions are ordered by their stable backend code so API
        responses and administration screens remain predictable.
        """

        stmt = (
            select(
                Permission
            )
            .order_by(
                Permission.code.asc(),
                Permission.id.asc(),
            )
        )

        return list(
            self.db.scalars(
                stmt
            ).all()
        )

    def list_by_codes(
        self,
        *,
        codes: Iterable[str],
    ) -> list[Permission]:
        """
        Return permissions matching the supplied permission codes.

        Duplicate input codes are ignored.

        An empty input returns an empty list without executing an
        unnecessary IN query.
        """

        unique_codes = sorted(
            {
                str(code)
                for code in codes
                if str(code).strip()
            }
        )

        if not unique_codes:
            return []

        stmt = (
            select(
                Permission
            )
            .where(
                Permission.code.in_(
                    unique_codes
                )
            )
            .order_by(
                Permission.code.asc(),
                Permission.id.asc(),
            )
        )

        return list(
            self.db.scalars(
                stmt
            ).all()
        )

    # ============================================================
    # Role Permission Listing
    # ============================================================

    def list_for_role(
        self,
        *,
        role: str,
    ) -> list[Permission]:
        """
        Return Permission models assigned to a backend role.

        access_page is deliberately not used here.

        Authorization is based on:

            User.role
                ->
            role_permissions
                ->
            permissions
        """

        stmt = (
            select(
                Permission
            )
            .join(
                RolePermission,
                RolePermission.permission_id
                == Permission.id,
            )
            .where(
                RolePermission.role
                == role
            )
            .order_by(
                Permission.code.asc(),
                Permission.id.asc(),
            )
        )

        return list(
            self.db.scalars(
                stmt
            ).all()
        )

    def list_codes_for_role(
        self,
        *,
        role: str,
    ) -> list[str]:
        """
        Return permission codes assigned to a backend role.

        Example:

            [
                "attendance.view",
                "dashboard.view",
                "guests.view",
            ]
        """

        stmt = (
            select(
                Permission.code
            )
            .join(
                RolePermission,
                RolePermission.permission_id
                == Permission.id,
            )
            .where(
                RolePermission.role
                == role
            )
            .order_by(
                Permission.code.asc(),
                Permission.id.asc(),
            )
        )

        return [
            str(code)
            for code in self.db.scalars(
                stmt
            ).all()
        ]

    # ============================================================
    # Permission Check
    # ============================================================

    def role_has_permission(
        self,
        *,
        role: str,
        permission_code: str,
    ) -> bool:
        """
        Return True when the backend role has the requested permission.

        This method does not inspect User.access_page.
        """

        stmt = (
            select(
                RolePermission.id
            )
            .join(
                Permission,
                Permission.id
                == RolePermission.permission_id,
            )
            .where(
                RolePermission.role
                == role,
                Permission.code
                == permission_code,
            )
            .limit(
                1
            )
        )

        return (
            self.db.scalar(
                stmt
            )
            is not None
        )

    # ============================================================
    # Role Permission Replacement
    # ============================================================

    def replace_role_permissions(
        self,
        *,
        role: str,
        permission_ids: Iterable[int],
    ) -> list[RolePermission]:
        """
        Replace all permissions assigned to a backend role.

        Transaction commit is intentionally NOT performed here.

        The service layer is responsible for:

        - validating the role
        - validating permission IDs/codes
        - protecting administrator access
        - creating audit events
        - committing or rolling back the transaction
        """

        unique_permission_ids = sorted(
            {
                int(permission_id)
                for permission_id
                in permission_ids
            }
        )

        self.db.execute(
            delete(
                RolePermission
            ).where(
                RolePermission.role
                == role
            )
        )

        role_permissions = [
            RolePermission(
                role=role,
                permission_id=permission_id,
            )
            for permission_id
            in unique_permission_ids
        ]

        if role_permissions:
            self.db.add_all(
                role_permissions
            )

        self.db.flush()

        return role_permissions