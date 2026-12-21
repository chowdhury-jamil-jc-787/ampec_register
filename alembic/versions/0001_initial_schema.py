"""Initial production schema for Ampec Register.

Revision ID: 0001_initial_schema
Revises:
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

DT = mysql.DATETIME(fsp=6)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("employee_no", sa.String(length=50), nullable=False),
        sa.Column("username", sa.String(length=100), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=True),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_login_at", DT, nullable=True),
        sa.Column("created_at", DT, nullable=False),
        sa.Column("updated_at", DT, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("employee_no", name="uq_users_employee_no"),
        sa.UniqueConstraint("username", name="uq_users_username"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_users_role_active_id", "users", ["role", "is_active", "id"])

    op.create_table(
        "attendance",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("check_in_at", DT, nullable=False),
        sa.Column("check_out_at", DT, nullable=True),
        sa.Column("check_in_latitude", sa.Numeric(10, 7), nullable=False),
        sa.Column("check_in_longitude", sa.Numeric(11, 7), nullable=False),
        sa.Column("check_in_accuracy", sa.Numeric(10, 2), nullable=True),
        sa.Column("check_in_distance", sa.Numeric(10, 2), nullable=False),
        sa.Column("check_out_latitude", sa.Numeric(10, 7), nullable=True),
        sa.Column("check_out_longitude", sa.Numeric(11, 7), nullable=True),
        sa.Column("check_out_accuracy", sa.Numeric(10, 2), nullable=True),
        sa.Column("check_out_distance", sa.Numeric(10, 2), nullable=True),
        sa.Column("created_at", DT, nullable=False),
        sa.Column("updated_at", DT, nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_attendance_user_id_users", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_attendance"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_attendance_user_id_id", "attendance", ["user_id", "id"])
    op.create_index("ix_attendance_status_check_in", "attendance", ["status", "check_in_at"])
    op.create_index("ix_attendance_check_in_id", "attendance", ["check_in_at", "id"])

    op.create_table(
        "active_attendance",
        sa.Column("user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("attendance_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("created_at", DT, nullable=False),
        sa.ForeignKeyConstraint(["attendance_id"], ["attendance.id"], name="fk_active_attendance_attendance_id_attendance", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_active_attendance_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", name="pk_active_attendance"),
        sa.UniqueConstraint("attendance_id", name="uq_active_attendance_attendance_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )

    op.create_table(
        "guest_visits",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("full_name", sa.String(length=200), nullable=False),
        sa.Column("company_name", sa.String(length=200), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("host_name", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("token_jti", sa.String(length=64), nullable=False),
        sa.Column("check_in_at", DT, nullable=True),
        sa.Column("check_out_at", DT, nullable=True),
        sa.Column("check_in_latitude", sa.Numeric(10, 7), nullable=True),
        sa.Column("check_in_longitude", sa.Numeric(11, 7), nullable=True),
        sa.Column("check_in_accuracy", sa.Numeric(10, 2), nullable=True),
        sa.Column("check_in_distance", sa.Numeric(10, 2), nullable=True),
        sa.Column("check_out_latitude", sa.Numeric(10, 7), nullable=True),
        sa.Column("check_out_longitude", sa.Numeric(11, 7), nullable=True),
        sa.Column("check_out_accuracy", sa.Numeric(10, 2), nullable=True),
        sa.Column("check_out_distance", sa.Numeric(10, 2), nullable=True),
        sa.Column("created_at", DT, nullable=False),
        sa.Column("updated_at", DT, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_guest_visits"),
        sa.UniqueConstraint("token_jti", name="uq_guest_visits_token_jti"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_guest_status_id", "guest_visits", ["status", "id"])
    op.create_index("ix_guest_check_in_id", "guest_visits", ["check_in_at", "id"])

    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("family_id", sa.String(length=64), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", DT, nullable=False),
        sa.Column("revoked_at", DT, nullable=True),
        sa.Column("replaced_by_jti", sa.String(length=64), nullable=True),
        sa.Column("created_at", DT, nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_refresh_tokens_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_refresh_tokens"),
        sa.UniqueConstraint("jti", name="uq_refresh_tokens_jti"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_refresh_user_family", "refresh_tokens", ["user_id", "family_id"])
    op.create_index("ix_refresh_expires", "refresh_tokens", ["expires_at"])

    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("actor_user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=True),
        sa.Column("actor_type", sa.String(length=20), nullable=False),
        sa.Column("target_type", sa.String(length=50), nullable=True),
        sa.Column("target_id", sa.String(length=100), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=500), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("created_at", DT, nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], name="fk_audit_events_actor_user_id_users", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_audit_events"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_audit_event_created_id", "audit_events", ["event_type", "created_at", "id"])
    op.create_index("ix_audit_actor_id", "audit_events", ["actor_user_id", "id"])
    op.create_index("ix_audit_target_id", "audit_events", ["target_type", "target_id", "id"])


def downgrade() -> None:
    op.drop_table("audit_events")
    op.drop_table("refresh_tokens")
    op.drop_table("guest_visits")
    op.drop_table("active_attendance")
    op.drop_table("attendance")
    op.drop_table("users")
