"""Shift model.

Defines reusable work shifts such as:

- Day Shift
- Night Shift
- Morning Shift
- Afternoon Shift

A Shift defines the working time configuration only.

Which operator uses the shift, and on which days, is handled by
ShiftAssignment.
"""

from datetime import time

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin


class Shift(
    BigIntPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "shifts"

    __table_args__ = (
        Index(
            "ix_shifts_active_id",
            "is_active",
            "id",
        ),
        Index(
            "ix_shifts_code",
            "code",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
        },
    )

    # ============================================================
    # Shift Identity
    # ============================================================

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    code: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
    )

    # ============================================================
    # Working Time
    #
    # Important:
    #
    # end_time may be earlier than start_time.
    #
    # Example:
    #
    # Night Shift:
    #     start_time = 18:00
    #     end_time   = 02:00
    #
    # This means the shift finishes on the next calendar day.
    # ============================================================

    start_time: Mapped[time] = mapped_column(
        nullable=False,
    )

    end_time: Mapped[time] = mapped_column(
        nullable=False,
    )

    # ============================================================
    # Break
    # ============================================================

    break_minutes: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    # ============================================================
    # Description
    # ============================================================

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # ============================================================
    # Status
    #
    # Do not permanently delete a Shift once it has historical
    # assignments.
    #
    # Historical shifts should normally be deactivated instead.
    # ============================================================

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
    )

    # ============================================================
    # Audit Ownership
    # ============================================================

    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    updated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    # ============================================================
    # Relationships
    # ============================================================

    created_by = relationship(
        "User",
        foreign_keys=[
            created_by_user_id,
        ],
        lazy="joined",
    )

    updated_by = relationship(
        "User",
        foreign_keys=[
            updated_by_user_id,
        ],
        lazy="joined",
    )

    assignments = relationship(
        "ShiftAssignment",
        back_populates="shift",
    )

    day_overrides = relationship(
        "ShiftDayOverride",
        back_populates="shift",
    )