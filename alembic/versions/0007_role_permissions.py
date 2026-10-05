"""Add role-based permission system.

Revision ID: 0007_role_permissions
Revises: 0006_shift_time_name
Create Date: 2026-10-05

Creates:

- permissions
- role_permissions

The permissions table contains the master permission catalogue.

The role_permissions table maps the existing backend roles:

    admin
    operator
    employee

to individual permissions.

Important:

- User.role remains the backend authorization identity.
- User.access_page is NOT used for authorization.
- No existing users are modified.
- Existing application endpoints are not changed by this migration.
- The permission system only becomes active when endpoint authorization
  is migrated to require_permission(...).
"""

from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME as MYSQL_DATETIME


# revision identifiers, used by Alembic.
revision: str = "0007_role_permissions"
down_revision: str | None = "0006_shift_time_name"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# ============================================================
# Cross-database Types
# ============================================================

BIGINT = sa.BigInteger().with_variant(
    sa.Integer(),
    "sqlite",
)

DATETIME_UTC = sa.DateTime().with_variant(
    MYSQL_DATETIME(fsp=6),
    "mysql",
)


# ============================================================
# Permission Catalogue
# ============================================================

PERMISSIONS: tuple[
    tuple[str, str, str],
    ...,
] = (
    # --------------------------------------------------------
    # Dashboard
    # --------------------------------------------------------
    (
        "dashboard.view",
        "View Dashboard",
        "View the administration dashboard.",
    ),

    # --------------------------------------------------------
    # User Management
    # --------------------------------------------------------
    (
        "users.view",
        "View Users",
        "View employee, operator, and administrator accounts.",
    ),
    (
        "users.create",
        "Create Users",
        "Create employee, operator, and administrator accounts.",
    ),
    (
        "users.edit",
        "Edit Users",
        "Edit existing user accounts.",
    ),
    (
        "users.delete",
        "Delete Users",
        "Delete user accounts where supported.",
    ),

    # --------------------------------------------------------
    # Attendance
    # --------------------------------------------------------
    (
        "attendance.view",
        "View Attendance",
        "View administrative attendance records.",
    ),
    (
        "attendance.manage",
        "Manage Attendance",
        "Manage administrative attendance information.",
    ),
    (
        "attendance.clock_out",
        "Admin Clock Out",
        "Clock Out an employee attendance session as an administrator.",
    ),

    # --------------------------------------------------------
    # Guest Management
    # --------------------------------------------------------
    (
        "guests.view",
        "View Guests",
        "View guest activity and guest visit records.",
    ),
    (
        "guests.edit",
        "Edit Guests",
        "Edit guest descriptive information.",
    ),
    (
        "guests.delete",
        "Delete Guests",
        "Permanently delete guest records where supported.",
    ),

    # --------------------------------------------------------
    # Leave Management
    # --------------------------------------------------------
    (
        "leave.view",
        "View Leave",
        "View administrative leave requests and leave information.",
    ),
    (
        "leave.manage",
        "Manage Leave",
        "Manage administrative leave requests.",
    ),
    (
        "leave.approve",
        "Approve Leave",
        "Approve employee leave requests.",
    ),
    (
        "leave.reject",
        "Reject Leave",
        "Reject employee leave requests.",
    ),

    # --------------------------------------------------------
    # Shift Management
    # --------------------------------------------------------
    (
        "shifts.view",
        "View Shifts",
        "View Shift definitions.",
    ),
    (
        "shifts.manage",
        "Manage Shifts",
        "Create, edit, and delete Shift definitions.",
    ),
    (
        "shift_assignments.view",
        "View Shift Assignments",
        "View employee Shift assignments.",
    ),
    (
        "shift_assignments.manage",
        "Manage Shift Assignments",
        "Create, edit, and delete employee Shift assignments.",
    ),
    (
        "shift_overrides.view",
        "View Shift Overrides",
        "View employee day-specific Shift overrides.",
    ),
    (
        "shift_overrides.manage",
        "Manage Shift Overrides",
        "Create, edit, and delete day-specific Shift overrides.",
    ),
    (
        "shift_roster.view",
        "View Shift Roster",
        "View the weekly employee Shift roster.",
    ),

    # --------------------------------------------------------
    # Permission Management
    # --------------------------------------------------------
    (
        "permissions.view",
        "View Permissions",
        "View roles and their assigned permissions.",
    ),
    (
        "permissions.manage",
        "Manage Permissions",
        "Change permissions assigned to backend roles.",
    ),
)


# ============================================================
# Initial Role Permissions
# ============================================================

# Administrator receives every permission.
#
# This makes the existing Admin role the full-access role and prevents
# introducing accidental restrictions when permission checks are added.
ADMIN_PERMISSION_CODES: tuple[str, ...] = tuple(
    permission[0]
    for permission in PERMISSIONS
)


# Operator starts with read-oriented permissions only.
#
# Endpoint-by-endpoint authorization will still be reviewed before each
# existing role check is replaced with require_permission(...).
OPERATOR_PERMISSION_CODES: tuple[str, ...] = (
    "dashboard.view",
    "attendance.view",
    "guests.view",
    "leave.view",
    "shifts.view",
    "shift_assignments.view",
    "shift_overrides.view",
    "shift_roster.view",
)


# Employee self-service APIs continue to use authenticated-user ownership
# rules. Employees do not initially receive administrative permissions.
EMPLOYEE_PERMISSION_CODES: tuple[str, ...] = ()


# ============================================================
# Helpers
# ============================================================


def _utc_now() -> datetime:
    """Return a naive UTC datetime suitable for DATETIME_UTC storage."""

    return (
        datetime.now(timezone.utc)
        .replace(tzinfo=None)
    )


def _seed_permissions() -> None:
    """Insert the master permission catalogue."""

    bind = op.get_bind()
    now = _utc_now()

    permissions_table = sa.table(
        "permissions",
        sa.column(
            "id",
            BIGINT,
        ),
        sa.column(
            "code",
            sa.String(length=100),
        ),
        sa.column(
            "name",
            sa.String(length=150),
        ),
        sa.column(
            "description",
            sa.Text(),
        ),
        sa.column(
            "created_at",
            DATETIME_UTC,
        ),
        sa.column(
            "updated_at",
            DATETIME_UTC,
        ),
    )

    rows = [
        {
            "code": code,
            "name": name,
            "description": description,
            "created_at": now,
            "updated_at": now,
        }
        for (
            code,
            name,
            description,
        ) in PERMISSIONS
    ]

    if rows:
        bind.execute(
            permissions_table.insert(),
            rows,
        )


def _seed_role_permissions() -> None:
    """Assign the initial permissions to existing backend roles."""

    bind = op.get_bind()
    now = _utc_now()

    permissions_table = sa.table(
        "permissions",
        sa.column(
            "id",
            BIGINT,
        ),
        sa.column(
            "code",
            sa.String(length=100),
        ),
    )

    role_permissions_table = sa.table(
        "role_permissions",
        sa.column(
            "role",
            sa.String(length=20),
        ),
        sa.column(
            "permission_id",
            BIGINT,
        ),
        sa.column(
            "created_at",
            DATETIME_UTC,
        ),
        sa.column(
            "updated_at",
            DATETIME_UTC,
        ),
    )

    permission_rows = (
        bind.execute(
            sa.select(
                permissions_table.c.id,
                permissions_table.c.code,
            )
        )
        .mappings()
        .all()
    )

    permission_ids = {
        row["code"]: row["id"]
        for row in permission_rows
    }

    role_permission_map: dict[
        str,
        tuple[str, ...],
    ] = {
        "admin": ADMIN_PERMISSION_CODES,
        "operator": OPERATOR_PERMISSION_CODES,
        "employee": EMPLOYEE_PERMISSION_CODES,
    }

    rows: list[dict[str, object]] = []

    for (
        role,
        permission_codes,
    ) in role_permission_map.items():
        for permission_code in permission_codes:
            permission_id = permission_ids.get(
                permission_code
            )

            if permission_id is None:
                raise RuntimeError(
                    "Permission was not created before role mapping: "
                    f"{permission_code}"
                )

            rows.append(
                {
                    "role": role,
                    "permission_id": permission_id,
                    "created_at": now,
                    "updated_at": now,
                }
            )

    if rows:
        bind.execute(
            role_permissions_table.insert(),
            rows,
        )


# ============================================================
# Upgrade
# ============================================================


def upgrade() -> None:
    # ========================================================
    # permissions
    # ========================================================

    op.create_table(
        "permissions",
        sa.Column(
            "id",
            BIGINT,
            primary_key=True,
            autoincrement=True,
            nullable=False,
        ),
        sa.Column(
            "code",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column(
            "name",
            sa.String(length=150),
            nullable=False,
        ),
        sa.Column(
            "description",
            sa.Text(),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            DATETIME_UTC,
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            DATETIME_UTC,
            nullable=False,
        ),
        sa.UniqueConstraint(
            "code",
            name="uq_permissions_code",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )

    op.create_index(
        "ix_permissions_code",
        "permissions",
        [
            "code",
        ],
        unique=False,
    )

    # ========================================================
    # role_permissions
    # ========================================================

    op.create_table(
        "role_permissions",
        sa.Column(
            "id",
            BIGINT,
            primary_key=True,
            autoincrement=True,
            nullable=False,
        ),
        sa.Column(
            "role",
            sa.String(length=20),
            nullable=False,
        ),
        sa.Column(
            "permission_id",
            BIGINT,
            nullable=False,
        ),
        sa.Column(
            "created_at",
            DATETIME_UTC,
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            DATETIME_UTC,
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            [
                "permission_id",
            ],
            [
                "permissions.id",
            ],
            name="fk_role_permissions_permission_id",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "role",
            "permission_id",
            name="uq_role_permissions_role_permission",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )

    op.create_index(
        "ix_role_permissions_role_id",
        "role_permissions",
        [
            "role",
            "id",
        ],
        unique=False,
    )

    op.create_index(
        "ix_role_permissions_permission_id",
        "role_permissions",
        [
            "permission_id",
            "id",
        ],
        unique=False,
    )

    # ========================================================
    # Seed Permission Catalogue
    # ========================================================

    _seed_permissions()

    # ========================================================
    # Seed Initial Role Permissions
    # ========================================================

    _seed_role_permissions()


# ============================================================
# Downgrade
# ============================================================


def downgrade() -> None:
    # role_permissions must be removed first because it references
    # permissions through a foreign key.

    op.drop_index(
        "ix_role_permissions_permission_id",
        table_name="role_permissions",
    )

    op.drop_index(
        "ix_role_permissions_role_id",
        table_name="role_permissions",
    )

    op.drop_table(
        "role_permissions"
    )

    op.drop_index(
        "ix_permissions_code",
        table_name="permissions",
    )

    op.drop_table(
        "permissions"
    )