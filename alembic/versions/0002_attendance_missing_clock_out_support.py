"""Add attendance support indexes for missing Clock Out workflow.

Revision ID: 0002_missing_clock_out
Revises: 0001_initial_schema

This migration adds the composite attendance index required for:

- employee business-day attendance history
- attendance range queries
- next/previous attendance lookup
- administrator Clock Out correction validation
- attendance overlap detection

The attendance.status column is already VARCHAR(20), so no database
column or ENUM modification is required for:

    missing_clock_out

This migration is intentionally idempotent because MySQL DDL is
non-transactional. If an earlier migration attempt created the index
but failed before updating alembic_version, rerunning this migration
will safely detect and preserve the existing index.
"""

from alembic import op
import sqlalchemy as sa


revision = "0002_missing_clock_out"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


INDEX_NAME = "ix_attendance_user_check_in"
TABLE_NAME = "attendance"


def _index_exists() -> bool:
    """
    Return True when the attendance composite index already exists.

    This protects against a previous partially completed MySQL
    migration where CREATE INDEX succeeded but the Alembic version
    update failed.
    """

    connection = op.get_bind()

    inspector = sa.inspect(
        connection
    )

    indexes = inspector.get_indexes(
        TABLE_NAME
    )

    return any(
        index.get("name") == INDEX_NAME
        for index in indexes
    )


def upgrade() -> None:
    """
    Add employee + Clock In composite index when it does not
    already exist.

    Supports queries such as:

        WHERE user_id = ?
          AND check_in_at >= ?
          AND check_in_at < ?

    and:

        WHERE user_id = ?
          AND check_in_at > ?

    The additional id column provides deterministic ordering when
    multiple attendance rows have the same Clock In timestamp.
    """

    if _index_exists():
        return

    op.create_index(
        INDEX_NAME,
        TABLE_NAME,
        [
            "user_id",
            "check_in_at",
            "id",
        ],
        unique=False,
    )


def downgrade() -> None:
    """
    Remove the attendance composite index if it exists.
    """

    if not _index_exists():
        return

    op.drop_index(
        INDEX_NAME,
        table_name=TABLE_NAME,
    )