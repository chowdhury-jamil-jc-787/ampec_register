"""Create attendance weekly remarks table.

Revision ID: 0008_attendance_weekly_remarks
Revises: 0007_role_permissions
"""

import sqlalchemy as sa
from alembic import op

from app.db.types import BIGINT, DATETIME_UTC

revision = "0008_attendance_weekly_remarks"
down_revision = "0007_role_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "attendance_weekly_remarks",
        sa.Column("id", BIGINT, autoincrement=True, nullable=False),
        sa.Column("user_id", BIGINT, nullable=False),
        sa.Column("week_start_date", sa.Date(), nullable=False),
        sa.Column("remarks", sa.Text(), nullable=False),
        sa.Column("created_by", BIGINT, nullable=True),
        sa.Column("updated_by", BIGINT, nullable=True),
        sa.Column("created_at", DATETIME_UTC, nullable=False),
        sa.Column("updated_at", DATETIME_UTC, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name="fk_attendance_weekly_remarks_user_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"],
            name="fk_attendance_weekly_remarks_created_by",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"],
            name="fk_attendance_weekly_remarks_updated_by",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "user_id", "week_start_date",
            name="uq_attendance_weekly_remarks_user_week",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_attendance_weekly_remarks_week_user",
        "attendance_weekly_remarks",
        ["week_start_date", "user_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_attendance_weekly_remarks_week_user",
        table_name="attendance_weekly_remarks",
    )
    op.drop_table("attendance_weekly_remarks")