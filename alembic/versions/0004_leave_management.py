"""Add standalone Leave Management tables.

Revision ID: 0004_leave_management
Revises: 0003_user_profile_fields

Creates:

- leave_requests
- leave_request_dates
- leave_attachments

Leave Management remains independent from Attendance, Guests and User
Management. The users table is referenced only to identify:

- the employee who submitted the Leave Request
- the administrator who approved/rejected it
- the user who uploaded an attachment

Weekend handling is application-level business logic. Only valid
working dates are stored in leave_request_dates.

This migration is defensive because MySQL DDL is non-transactional.
Tables and indexes are checked before creation so a partially completed
migration can safely be rerun.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "0004_leave_management"
down_revision = "0003_user_profile_fields"
branch_labels = None
depends_on = None


# ============================================================
# Table Names
# ============================================================

LEAVE_REQUESTS_TABLE = "leave_requests"
LEAVE_REQUEST_DATES_TABLE = "leave_request_dates"
LEAVE_ATTACHMENTS_TABLE = "leave_attachments"


# ============================================================
# Schema Inspection Helpers
# ============================================================


def _inspector() -> sa.Inspector:
    return sa.inspect(
        op.get_bind()
    )


def _table_exists(
    table_name: str,
) -> bool:
    return _inspector().has_table(
        table_name
    )


def _index_exists(
    table_name: str,
    index_name: str,
) -> bool:
    if not _table_exists(
        table_name
    ):
        return False

    indexes = _inspector().get_indexes(
        table_name
    )

    return any(
        index.get("name") == index_name
        for index in indexes
    )


# ============================================================
# Upgrade
# ============================================================


def upgrade() -> None:
    # ========================================================
    # Leave Requests
    # ========================================================

    if not _table_exists(
        LEAVE_REQUESTS_TABLE
    ):
        op.create_table(
            LEAVE_REQUESTS_TABLE,

            # ------------------------------------------------
            # Primary Key
            # ------------------------------------------------

            sa.Column(
                "id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                autoincrement=True,
                nullable=False,
            ),

            # ------------------------------------------------
            # Applicant
            # ------------------------------------------------

            sa.Column(
                "user_id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                nullable=False,
            ),

            # ------------------------------------------------
            # Leave Information
            # ------------------------------------------------

            sa.Column(
                "leave_type",
                sa.String(
                    length=30
                ),
                nullable=False,
            ),

            sa.Column(
                "other_leave_type",
                sa.String(
                    length=150
                ),
                nullable=True,
            ),

            sa.Column(
                "reason",
                sa.Text(),
                nullable=True,
            ),

            # ------------------------------------------------
            # Requested Date Boundaries
            # ------------------------------------------------

            sa.Column(
                "start_date",
                sa.Date(),
                nullable=False,
            ),

            sa.Column(
                "end_date",
                sa.Date(),
                nullable=False,
            ),

            sa.Column(
                "total_days",
                sa.Integer(),
                nullable=False,
            ),

            # ------------------------------------------------
            # Workflow Status
            # ------------------------------------------------

            sa.Column(
                "status",
                sa.String(
                    length=20
                ),
                nullable=False,
            ),

            sa.Column(
                "submitted_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=False,
            ),

            # ------------------------------------------------
            # Approval
            # ------------------------------------------------

            sa.Column(
                "approved_by_user_id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                nullable=True,
            ),

            sa.Column(
                "approved_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=True,
            ),

            # ------------------------------------------------
            # Rejection
            # ------------------------------------------------

            sa.Column(
                "rejected_by_user_id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                nullable=True,
            ),

            sa.Column(
                "rejected_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=True,
            ),

            sa.Column(
                "rejection_reason",
                sa.String(
                    length=500
                ),
                nullable=True,
            ),

            # ------------------------------------------------
            # Cancellation
            # ------------------------------------------------

            sa.Column(
                "cancelled_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=True,
            ),

            # ------------------------------------------------
            # Doctor / Medical Certificate Status
            # ------------------------------------------------

            sa.Column(
                "certificate_status",
                sa.String(
                    length=20
                ),
                nullable=False,
            ),

            # ------------------------------------------------
            # Shared TimestampMixin Fields
            # ------------------------------------------------

            sa.Column(
                "created_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=False,
            ),

            sa.Column(
                "updated_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=False,
            ),

            # ------------------------------------------------
            # Constraints
            # ------------------------------------------------

            sa.PrimaryKeyConstraint(
                "id",
                name="pk_leave_requests",
            ),

            sa.ForeignKeyConstraint(
                [
                    "user_id",
                ],
                [
                    "users.id",
                ],
                name=(
                    "fk_leave_requests_"
                    "user_id_users"
                ),
                ondelete="RESTRICT",
            ),

            sa.ForeignKeyConstraint(
                [
                    "approved_by_user_id",
                ],
                [
                    "users.id",
                ],
                name=(
                    "fk_leave_requests_"
                    "approved_by_user_id_users"
                ),
                ondelete="SET NULL",
            ),

            sa.ForeignKeyConstraint(
                [
                    "rejected_by_user_id",
                ],
                [
                    "users.id",
                ],
                name=(
                    "fk_leave_requests_"
                    "rejected_by_user_id_users"
                ),
                ondelete="SET NULL",
            ),

            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )

    # --------------------------------------------------------
    # Leave Request indexes
    # --------------------------------------------------------

    if not _index_exists(
        LEAVE_REQUESTS_TABLE,
        "ix_leave_requests_user_id",
    ):
        op.create_index(
            "ix_leave_requests_user_id",
            LEAVE_REQUESTS_TABLE,
            [
                "user_id",
            ],
            unique=False,
        )

    if not _index_exists(
        LEAVE_REQUESTS_TABLE,
        "ix_leave_requests_user_status_id",
    ):
        op.create_index(
            "ix_leave_requests_user_status_id",
            LEAVE_REQUESTS_TABLE,
            [
                "user_id",
                "status",
                "id",
            ],
            unique=False,
        )

    if not _index_exists(
        LEAVE_REQUESTS_TABLE,
        "ix_leave_requests_status_created_id",
    ):
        op.create_index(
            "ix_leave_requests_status_created_id",
            LEAVE_REQUESTS_TABLE,
            [
                "status",
                "created_at",
                "id",
            ],
            unique=False,
        )

    if not _index_exists(
        LEAVE_REQUESTS_TABLE,
        "ix_leave_requests_user_start_date",
    ):
        op.create_index(
            "ix_leave_requests_user_start_date",
            LEAVE_REQUESTS_TABLE,
            [
                "user_id",
                "start_date",
                "id",
            ],
            unique=False,
        )

    # ========================================================
    # Individual Leave Request Dates
    # ========================================================

    if not _table_exists(
        LEAVE_REQUEST_DATES_TABLE
    ):
        op.create_table(
            LEAVE_REQUEST_DATES_TABLE,

            sa.Column(
                "id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                autoincrement=True,
                nullable=False,
            ),

            sa.Column(
                "leave_request_id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                nullable=False,
            ),

            sa.Column(
                "leave_date",
                sa.Date(),
                nullable=False,
            ),

            sa.Column(
                "created_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=False,
            ),

            sa.Column(
                "updated_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=False,
            ),

            sa.PrimaryKeyConstraint(
                "id",
                name="pk_leave_request_dates",
            ),

            sa.ForeignKeyConstraint(
                [
                    "leave_request_id",
                ],
                [
                    "leave_requests.id",
                ],
                name=(
                    "fk_leave_request_dates_"
                    "leave_request_id_leave_requests"
                ),
                ondelete="CASCADE",
            ),

            sa.UniqueConstraint(
                "leave_request_id",
                "leave_date",
                name=(
                    "uq_leave_request_dates_"
                    "request_date"
                ),
            ),

            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )

    # --------------------------------------------------------
    # Leave date indexes
    # --------------------------------------------------------

    if not _index_exists(
        LEAVE_REQUEST_DATES_TABLE,
        "ix_leave_request_dates_request_date",
    ):
        op.create_index(
            "ix_leave_request_dates_request_date",
            LEAVE_REQUEST_DATES_TABLE,
            [
                "leave_request_id",
                "leave_date",
                "id",
            ],
            unique=False,
        )

    if not _index_exists(
        LEAVE_REQUEST_DATES_TABLE,
        "ix_leave_request_dates_leave_date",
    ):
        op.create_index(
            "ix_leave_request_dates_leave_date",
            LEAVE_REQUEST_DATES_TABLE,
            [
                "leave_date",
                "id",
            ],
            unique=False,
        )

    # ========================================================
    # Leave Attachments / Doctor Certificates
    # ========================================================

    if not _table_exists(
        LEAVE_ATTACHMENTS_TABLE
    ):
        op.create_table(
            LEAVE_ATTACHMENTS_TABLE,

            sa.Column(
                "id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                autoincrement=True,
                nullable=False,
            ),

            sa.Column(
                "leave_request_id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                nullable=False,
            ),

            sa.Column(
                "uploaded_by_user_id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                nullable=True,
            ),

            sa.Column(
                "attachment_type",
                sa.String(
                    length=50
                ),
                nullable=False,
            ),

            sa.Column(
                "original_file_name",
                sa.String(
                    length=255
                ),
                nullable=False,
            ),

            sa.Column(
                "content_type",
                sa.String(
                    length=100
                ),
                nullable=False,
            ),

            sa.Column(
                "file_size_bytes",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                nullable=False,
            ),

            sa.Column(
                "stored_file_name",
                sa.String(
                    length=255
                ),
                nullable=False,
            ),

            sa.Column(
                "storage_path",
                sa.String(
                    length=500
                ),
                nullable=False,
            ),

            sa.Column(
                "uploaded_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=False,
            ),

            sa.Column(
                "created_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=False,
            ),

            sa.Column(
                "updated_at",
                mysql.DATETIME(
                    fsp=6
                ),
                nullable=False,
            ),

            sa.PrimaryKeyConstraint(
                "id",
                name="pk_leave_attachments",
            ),

            sa.ForeignKeyConstraint(
                [
                    "leave_request_id",
                ],
                [
                    "leave_requests.id",
                ],
                name=(
                    "fk_leave_attachments_"
                    "leave_request_id_leave_requests"
                ),
                ondelete="CASCADE",
            ),

            sa.ForeignKeyConstraint(
                [
                    "uploaded_by_user_id",
                ],
                [
                    "users.id",
                ],
                name=(
                    "fk_leave_attachments_"
                    "uploaded_by_user_id_users"
                ),
                ondelete="SET NULL",
            ),

            sa.UniqueConstraint(
                "stored_file_name",
                name=(
                    "uq_leave_attachments_"
                    "stored_file_name"
                ),
            ),

            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )

    # --------------------------------------------------------
    # Attachment indexes
    # --------------------------------------------------------

    if not _index_exists(
        LEAVE_ATTACHMENTS_TABLE,
        "ix_leave_attachments_request_id",
    ):
        op.create_index(
            "ix_leave_attachments_request_id",
            LEAVE_ATTACHMENTS_TABLE,
            [
                "leave_request_id",
                "id",
            ],
            unique=False,
        )

    if not _index_exists(
        LEAVE_ATTACHMENTS_TABLE,
        "ix_leave_attachments_uploaded_by_id",
    ):
        op.create_index(
            "ix_leave_attachments_uploaded_by_id",
            LEAVE_ATTACHMENTS_TABLE,
            [
                "uploaded_by_user_id",
                "id",
            ],
            unique=False,
        )


# ============================================================
# Downgrade
# ============================================================


def downgrade() -> None:
    """
    Drop Leave Management tables in reverse dependency order.

    No existing User, Attendance, Guest or Audit tables are changed.
    """

    if _table_exists(
        LEAVE_ATTACHMENTS_TABLE
    ):
        op.drop_table(
            LEAVE_ATTACHMENTS_TABLE
        )

    if _table_exists(
        LEAVE_REQUEST_DATES_TABLE
    ):
        op.drop_table(
            LEAVE_REQUEST_DATES_TABLE
        )

    if _table_exists(
        LEAVE_REQUESTS_TABLE
    ):
        op.drop_table(
            LEAVE_REQUESTS_TABLE
        )