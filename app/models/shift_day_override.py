"""Shift day override model.

Stores one-off schedule changes for a specific operator and date.

Normal weekly working patterns are stored in ShiftAssignment.

This model is used only when an administrator needs to override that
normal schedule for one particular date.

Examples:

1. Normally On -> make Off

    user_id       = 25
    override_date = 2026-09-02
    override_type = "off"
    shift_id      = NULL

2. Normally Off -> make On using Day Shift

    user_id       = 25
    override_date = 2026-09-05
    override_type = "on"
    shift_id      = 1

3. Change only one day's shift

    user_id       = 25
    override_date = 2026-09-08
    override_type = "shift_change"
    shift_id      = 2

Only one override may exist for the same user and date.

Approved Leave is handled separately by Leave Management and will
have higher display priority than a shift override when the weekly
roster is calculated.
"""

from datetime import date

from sqlalchemy import (
    Date,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin


class ShiftDayOverride(
    BigIntPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "shift_day_overrides"

    __table_args__ = (
        # --------------------------------------------------------
        # Only one override is allowed for one operator on one
        # specific calendar date.
        #
        # If Admin changes the same date again, the existing
        # override should be updated rather than creating another
        # row.
        # --------------------------------------------------------
        UniqueConstraint(
            "user_id",
            "override_date",
            name="uq_shift_day_overrides_user_date",
        ),
        Index(
            "ix_shift_day_overrides_user_date_id",
            "user_id",
            "override_date",
            "id",
        ),
        Index(
            "ix_shift_day_overrides_date_user_id",
            "override_date",
            "user_id",
            "id",
        ),
        Index(
            "ix_shift_day_overrides_shift_date_id",
            "shift_id",
            "override_date",
            "id",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
        },
    )

    # ============================================================
    # Operator / User
    # ============================================================

    user_id: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    # ============================================================
    # Override Date
    #
    # This affects exactly one business/calendar date.
    # ============================================================

    override_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    # ============================================================
    # Override Type
    #
    # Supported values:
    #
    #     on
    #     off
    #     shift_change
    #
    # Validation against ShiftOverrideType from shift_enums.py will
    # be handled in the schema/service layer.
    #
    # We intentionally store the value as a string so the database
    # remains easy to extend if another override type is introduced
    # later.
    # ============================================================

    override_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    # ============================================================
    # Override Shift
    #
    # Nullable because an "off" override does not require a shift.
    #
    # Examples:
    #
    # off:
    #     shift_id = NULL
    #
    # on:
    #     shift_id = 1
    #
    # shift_change:
    #     shift_id = 2
    #
    # Service validation will ensure a shift is provided whenever
    # the selected override type requires one.
    # ============================================================

    shift_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "shifts.id",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    # ============================================================
    # Reason
    #
    # Optional explanation entered by Admin.
    #
    # Example:
    #
    #     "Saturday overtime"
    #     "Roster change"
    #     "Cover night shift"
    # ============================================================

    reason: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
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

    user = relationship(
        "User",
        foreign_keys=[
            user_id,
        ],
        lazy="joined",
    )

    shift = relationship(
        "Shift",
        back_populates="day_overrides",
        foreign_keys=[
            shift_id,
        ],
        lazy="joined",
    )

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