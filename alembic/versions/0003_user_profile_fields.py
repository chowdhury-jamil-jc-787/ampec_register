"""Add employee profile fields to users.

Revision ID: 0003_user_profile_fields
Revises: 0002_missing_clock_out

Adds:

- users.department
- users.position
- users.access_page
- ix_users_department_active_id

Existing users are preserved.

Existing access_page values are initialized using the current
Ampec Register role:

    admin     -> admin
    operator  -> admin
    employee  -> employee

This migration is intentionally defensive because MySQL DDL is
non-transactional. Each schema object is checked before it is
created or removed so a partially completed migration can be
rerun safely.
"""

from alembic import op
import sqlalchemy as sa


revision = "0003_user_profile_fields"
down_revision = "0002_missing_clock_out"
branch_labels = None
depends_on = None


TABLE_NAME = "users"
INDEX_NAME = "ix_users_department_active_id"


# ============================================================
# Schema Inspection Helpers
# ============================================================


def _inspector() -> sa.Inspector:
    return sa.inspect(
        op.get_bind()
    )


def _column_exists(
    column_name: str,
) -> bool:
    columns = _inspector().get_columns(
        TABLE_NAME
    )

    return any(
        column.get("name") == column_name
        for column in columns
    )


def _index_exists(
    index_name: str,
) -> bool:
    indexes = _inspector().get_indexes(
        TABLE_NAME
    )

    return any(
        index.get("name") == index_name
        for index in indexes
    )


# ============================================================
# Upgrade
# ============================================================


def upgrade() -> None:
    # --------------------------------------------------------
    # Department
    # --------------------------------------------------------

    if not _column_exists(
        "department"
    ):
        op.add_column(
            TABLE_NAME,
            sa.Column(
                "department",
                sa.String(
                    length=100
                ),
                nullable=True,
            ),
        )

    # --------------------------------------------------------
    # Position
    # --------------------------------------------------------

    if not _column_exists(
        "position"
    ):
        op.add_column(
            TABLE_NAME,
            sa.Column(
                "position",
                sa.String(
                    length=150
                ),
                nullable=True,
            ),
        )

    # --------------------------------------------------------
    # Access Page
    #
    # Add nullable first so existing rows remain valid.
    # --------------------------------------------------------

    if not _column_exists(
        "access_page"
    ):
        op.add_column(
            TABLE_NAME,
            sa.Column(
                "access_page",
                sa.String(
                    length=20
                ),
                nullable=True,
            ),
        )

    # --------------------------------------------------------
    # Backfill existing users.
    #
    # Current authorization mapping:
    #
    # admin     -> admin page
    # operator  -> admin page
    # employee  -> employee page
    #
    # Do not overwrite access_page if a previous partial
    # migration/import already supplied a value.
    # --------------------------------------------------------

    op.execute(
        sa.text(
            """
            UPDATE users
            SET access_page =
                CASE
                    WHEN role IN ('admin', 'operator')
                        THEN 'admin'
                    ELSE 'employee'
                END
            WHERE access_page IS NULL
               OR TRIM(access_page) = ''
            """
        )
    )

    # --------------------------------------------------------
    # Make access_page required after existing rows have been
    # populated.
    # --------------------------------------------------------

    # SQLite cannot change nullability or defaults using ALTER COLUMN.
    with op.batch_alter_table(TABLE_NAME) as batch:
        batch.alter_column(
            "access_page", existing_type=sa.String(length=20),
            nullable=False, server_default="employee",
        )

    # --------------------------------------------------------
    # Department dashboard/filter index
    # --------------------------------------------------------

    if not _index_exists(
        INDEX_NAME
    ):
        op.create_index(
            INDEX_NAME,
            TABLE_NAME,
            [
                "department",
                "is_active",
                "id",
            ],
            unique=False,
        )


# ============================================================
# Downgrade
# ============================================================


def downgrade() -> None:
    # --------------------------------------------------------
    # Remove index first because it depends on department.
    # --------------------------------------------------------

    if _index_exists(
        INDEX_NAME
    ):
        op.drop_index(
            INDEX_NAME,
            table_name=TABLE_NAME,
        )

    # --------------------------------------------------------
    # Remove profile columns in reverse order.
    # --------------------------------------------------------

    if _column_exists(
        "access_page"
    ):
        op.drop_column(
            TABLE_NAME,
            "access_page",
        )

    if _column_exists(
        "position"
    ):
        op.drop_column(
            TABLE_NAME,
            "position",
        )

    if _column_exists(
        "department"
    ):
        op.drop_column(
            TABLE_NAME,
            "department",
        )