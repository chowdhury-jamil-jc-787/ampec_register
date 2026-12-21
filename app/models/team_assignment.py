"""Membership links between supervisors (including team leaders) and operators.

Each pair has one row. Removing a membership deactivates that row and adding
the same pair again reactivates it. Separate links let an operator report to
both a team leader and a supervisor.

Membership is independent of shift dates. The service must validate active
accounts and current roles when assigning members and checking team access.
"""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin
from app.db.types import BIGINT
from app.models.user import User


class TeamAssignment(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "team_assignments"

    __table_args__ = (
        UniqueConstraint(
            "supervisor_id",
            "operator_id",
            name="uq_team_assignments_supervisor_operator",
        ),
        CheckConstraint(
            "supervisor_id <> operator_id",
            name="distinct_users",
        ),
        Index(
            "ix_team_assignments_supervisor_active_id",
            "supervisor_id",
            "is_active",
            "id",
        ),
        Index(
            "ix_team_assignments_operator_active_id",
            "operator_id",
            "is_active",
            "id",
        ),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    supervisor_id: Mapped[int] = mapped_column(
        BIGINT,
        ForeignKey("users.id"),
        nullable=False,
    )
    operator_id: Mapped[int] = mapped_column(
        BIGINT,
        ForeignKey("users.id"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    created_by_user_id: Mapped[int | None] = mapped_column(
        BIGINT,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(
        BIGINT,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    supervisor: Mapped[User] = relationship(foreign_keys=[supervisor_id])
    operator: Mapped[User] = relationship(foreign_keys=[operator_id])
    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_user_id])
    updated_by: Mapped[User | None] = relationship(foreign_keys=[updated_by_user_id])
