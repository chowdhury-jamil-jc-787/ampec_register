"""Shift assignment model.

Defines an operator's normal weekly work schedule.

A ShiftAssignment connects:

- one user/operator
- one reusable Shift
- an effective date range
- Monday-Sunday working-day rules

Example:

    John Smith
    Day Shift
    Effective from: 2026-08-24
    Effective to:   NULL

    Monday:    On
    Tuesday:   On
    Wednesday: On
    Thursday:  On
    Friday:    On
    Saturday:  Off
    Sunday:    Off

Historical assignments should be preserved.

When an operator permanently changes shift, the previous assignment
should normally receive an effective_to date and a new assignment
should be created from the new effective_from date.

Date-range overlap validation is handled by the Shift Management
service layer.
"""

from datetime import date

from sqlalchemy import Boolean, Date, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin


class ShiftAssignment(
    BigIntPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "shift_assignments"

    __table_args__ = (
        Index(
            "ix_shift_assignments_user_dates_id",
            "user_id",
            "effective_from",
            "effective_to",
            "id",
        ),
        Index(
            "ix_shift_assignments_shift_from_id",
            "shift_id",
            "effective_from",
            "id",
        ),
        Index(
            "ix_shift_assignments_active_user_id",
            "is_active",
            "user_id",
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
    # Shift
    # ============================================================

    shift_id: Mapped[int] = mapped_column(
        ForeignKey(
            "shifts.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    # ============================================================
    # Effective Date Range
    #
    # effective_to = NULL means the assignment continues until it
    # is explicitly ended or replaced.
    #
    # Example:
    #
    #     effective_from = 2026-08-24
    #     effective_to   = NULL
    #
    # means:
    #
    #     24 Aug 2026 -> ongoing
    # ============================================================

    effective_from: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    effective_to: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    # ============================================================
    # Normal Weekly Working Pattern
    #
    # These values define whether the operator is normally
    # scheduled On or Off for each weekday.
    #
    # Specific-date changes are NOT stored here.
    # They are stored in ShiftDayOverride.
    # ============================================================

    monday_on: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    tuesday_on: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    wednesday_on: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    thursday_on: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    friday_on: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    saturday_on: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    sunday_on: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    # ============================================================
    # Assignment Status
    #
    # is_active allows an assignment to be disabled without
    # destroying historical roster information.
    #
    # Date-range rules still apply independently.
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

    user = relationship(
        "User",
        foreign_keys=[
            user_id,
        ],
        lazy="joined",
    )

    shift = relationship(
        "Shift",
        back_populates="assignments",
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