"""Add Shift Management.

Revision ID: 0005_shift_management
Revises: 0004_leave_management
Create Date: 2026-08-28

Creates:

- shifts
- shift_assignments
- shift_day_overrides

Shift Management provides the source of truth for whether an operator
is normally scheduled On or Off.

Approved Leave will later override the shift result when the weekly
roster is calculated.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = "0005_shift_management"
down_revision: str | None = "0004_leave_management"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ============================================================
    # Shifts
    # ============================================================

    op.create_table(
        "shifts",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column(
            "name",
            sa.String(length=100),
            nullable=False,
        ),
        sa.Column(
            "code",
            sa.String(length=50),
            nullable=False,
        ),
        sa.Column(
            "start_time",
            sa.Time(),
            nullable=False,
        ),
        sa.Column(
            "end_time",
            sa.Time(),
            nullable=False,
        ),
        sa.Column(
            "break_minutes",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "description",
            sa.Text(),
            nullable=True,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "created_by_user_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "updated_by_user_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_shifts_created_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name="fk_shifts_updated_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name="pk_shifts",
        ),
        sa.UniqueConstraint(
            "code",
            name="uq_shifts_code",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )

    op.create_index(
        "ix_shifts_active_id",
        "shifts",
        [
            "is_active",
            "id",
        ],
        unique=False,
    )

    op.create_index(
        "ix_shifts_code",
        "shifts",
        [
            "code",
        ],
        unique=False,
    )

    # ============================================================
    # Shift Assignments
    #
    # Defines the normal weekly schedule for an operator.
    # ============================================================

    op.create_table(
        "shift_assignments",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "shift_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "effective_from",
            sa.Date(),
            nullable=False,
        ),
        sa.Column(
            "effective_to",
            sa.Date(),
            nullable=True,
        ),
        sa.Column(
            "monday_on",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "tuesday_on",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "wednesday_on",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "thursday_on",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "friday_on",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "saturday_on",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "sunday_on",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
        ),
        sa.Column(
            "created_by_user_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "updated_by_user_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_shift_assignments_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["shift_id"],
            ["shifts.id"],
            name="fk_shift_assignments_shift_id_shifts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=(
                "fk_shift_assignments_"
                "created_by_user_id_users"
            ),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name=(
                "fk_shift_assignments_"
                "updated_by_user_id_users"
            ),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name="pk_shift_assignments",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )

    op.create_index(
        "ix_shift_assignments_user_dates_id",
        "shift_assignments",
        [
            "user_id",
            "effective_from",
            "effective_to",
            "id",
        ],
        unique=False,
    )

    op.create_index(
        "ix_shift_assignments_shift_from_id",
        "shift_assignments",
        [
            "shift_id",
            "effective_from",
            "id",
        ],
        unique=False,
    )

    op.create_index(
        "ix_shift_assignments_active_user_id",
        "shift_assignments",
        [
            "is_active",
            "user_id",
            "id",
        ],
        unique=False,
    )

    # ============================================================
    # Shift Day Overrides
    #
    # Used for one specific operator/date exception.
    #
    # Examples:
    #
    # On  -> Off
    # Off -> On
    # Day Shift -> Night Shift for one day
    # ============================================================

    op.create_table(
        "shift_day_overrides",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "override_date",
            sa.Date(),
            nullable=False,
        ),
        sa.Column(
            "override_type",
            sa.String(length=30),
            nullable=False,
        ),
        sa.Column(
            "shift_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "reason",
            sa.String(length=500),
            nullable=True,
        ),
        sa.Column(
            "created_by_user_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "updated_by_user_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_shift_day_overrides_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["shift_id"],
            ["shifts.id"],
            name="fk_shift_day_overrides_shift_id_shifts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=(
                "fk_shift_day_overrides_"
                "created_by_user_id_users"
            ),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name=(
                "fk_shift_day_overrides_"
                "updated_by_user_id_users"
            ),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name="pk_shift_day_overrides",
        ),
        sa.UniqueConstraint(
            "user_id",
            "override_date",
            name="uq_shift_day_overrides_user_date",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )

    op.create_index(
        "ix_shift_day_overrides_user_date_id",
        "shift_day_overrides",
        [
            "user_id",
            "override_date",
            "id",
        ],
        unique=False,
    )

    op.create_index(
        "ix_shift_day_overrides_date_user_id",
        "shift_day_overrides",
        [
            "override_date",
            "user_id",
            "id",
        ],
        unique=False,
    )

    op.create_index(
        "ix_shift_day_overrides_shift_date_id",
        "shift_day_overrides",
        [
            "shift_id",
            "override_date",
            "id",
        ],
        unique=False,
    )


def downgrade() -> None:
    # ============================================================
    # Remove Shift Day Overrides
    # ============================================================

    op.drop_index(
        "ix_shift_day_overrides_shift_date_id",
        table_name="shift_day_overrides",
    )

    op.drop_index(
        "ix_shift_day_overrides_date_user_id",
        table_name="shift_day_overrides",
    )

    op.drop_index(
        "ix_shift_day_overrides_user_date_id",
        table_name="shift_day_overrides",
    )

    op.drop_table(
        "shift_day_overrides"
    )

    # ============================================================
    # Remove Shift Assignments
    # ============================================================

    op.drop_index(
        "ix_shift_assignments_active_user_id",
        table_name="shift_assignments",
    )

    op.drop_index(
        "ix_shift_assignments_shift_from_id",
        table_name="shift_assignments",
    )

    op.drop_index(
        "ix_shift_assignments_user_dates_id",
        table_name="shift_assignments",
    )

    op.drop_table(
        "shift_assignments"
    )

    # ============================================================
    # Remove Shifts
    # ============================================================

    op.drop_index(
        "ix_shifts_code",
        table_name="shifts",
    )

    op.drop_index(
        "ix_shifts_active_id",
        table_name="shifts",
    )

    op.drop_table(
        "shifts"
    )