"""Add operator teams and an in-app schedule inbox. Existing accounts retain their roles."""

from datetime import datetime, timezone
from alembic import op
import sqlalchemy as sa
from app.db.types import BIGINT, DATETIME_UTC

revision = "0009_teams_and_notifications"
down_revision = "0008_attendance_weekly_remarks"
branch_labels = None
depends_on = None

TEAM_CODES = {
    "teams.view": "View assigned operators",
    "teams.manage": "Manage operator team membership",
}
EMPLOYEE_CODES = (
    "teams.view",
    "dashboard.view",
    "attendance.view",
    "shifts.view",
    "shifts.manage",
    "shift_assignments.view",
    "shift_assignments.manage",
    "shift_overrides.view",
    "shift_overrides.manage",
    "shift_roster.view",
)


def upgrade():
    db = op.get_bind()
    inspector = sa.inspect(db)
    # MySQL commits DDL separately. Allow a retry following a failed seed.
    if not inspector.has_table("team_assignments"):
        op.create_table(
            "team_assignments",
            sa.Column("id", BIGINT, primary_key=True, autoincrement=True),
            sa.Column("supervisor_id", BIGINT, sa.ForeignKey("users.id"), nullable=False),
            sa.Column("operator_id", BIGINT, sa.ForeignKey("users.id"), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_by_user_id", BIGINT, sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("updated_by_user_id", BIGINT, sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("created_at", DATETIME_UTC, nullable=False),
            sa.Column("updated_at", DATETIME_UTC, nullable=False),
            sa.UniqueConstraint("supervisor_id", "operator_id", name="uq_team_assignments_supervisor_operator"),
            sa.CheckConstraint("supervisor_id <> operator_id", name="distinct_users"),
            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )
    if not inspector.has_table("schedule_notifications"):
        op.create_table(
            "schedule_notifications",
            sa.Column("id", BIGINT, primary_key=True, autoincrement=True),
            sa.Column("user_id", BIGINT, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("event_type", sa.String(80), nullable=False),
            sa.Column("target_id", BIGINT, nullable=False),
            sa.Column("roster_date", sa.Date(), nullable=False),
            sa.Column("message", sa.String(255), nullable=False),
            sa.Column("created_at", DATETIME_UTC, nullable=False),
            sa.Column("read_at", DATETIME_UTC),
            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )
    for table, indexes in {
        "team_assignments": {
            "ix_team_assignments_supervisor_active_id": ["supervisor_id", "is_active", "id"],
            "ix_team_assignments_operator_active_id": ["operator_id", "is_active", "id"],
        },
        "schedule_notifications": {
            "ix_schedule_inbox": ["user_id", "id"],
            "ix_schedule_unread": ["user_id", "read_at", "id"],
        },
    }.items():
        existing = {idx["name"] for idx in sa.inspect(db).get_indexes(table)}
        for name, columns in indexes.items():
            if name not in existing:
                op.create_index(name, table, columns)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    metadata = sa.MetaData()
    permissions = sa.Table("permissions", metadata, autoload_with=db)
    grants = sa.Table("role_permissions", metadata, autoload_with=db)
    codes = dict(db.execute(sa.select(permissions.c.code, permissions.c.id)).all())
    for code, name in TEAM_CODES.items():
        if code not in codes:
            result = db.execute(
                permissions.insert().values(
                    code=code,
                    name=name,
                    description=name,
                    created_at=now,
                    updated_at=now,
                )
            )
            codes[code] = result.inserted_primary_key[0]
    for role, wanted in (("admin", TEAM_CODES), ("employee", EMPLOYEE_CODES)):
        existing = set(db.scalars(sa.select(grants.c.permission_id).where(grants.c.role == role)))
        for code in wanted:
            if codes[code] not in existing:
                db.execute(grants.insert().values(role=role, permission_id=codes[code], created_at=now, updated_at=now))


def downgrade():
    # A downgrade cannot infer which non-team grants predated the upgrade.
    # Retain those grants. Restore the pre-upgrade DB backup for exact rollback.
    db = op.get_bind()
    metadata = sa.MetaData()
    permissions = sa.Table("permissions", metadata, autoload_with=db)
    grants = sa.Table("role_permissions", metadata, autoload_with=db)
    team = permissions.c.code.in_(list(TEAM_CODES))
    db.execute(grants.delete().where(grants.c.permission_id.in_(sa.select(permissions.c.id).where(team))))
    db.execute(permissions.delete().where(team))
    op.drop_table("schedule_notifications")
    op.drop_table("team_assignments")
