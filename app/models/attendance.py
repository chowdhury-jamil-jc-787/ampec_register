"""Immutable-ish employee attendance history.

Rows are append-oriented:

- Clock In creates a new attendance row.
- Normal Clock Out completes that same row.
- If the employee forgets to Clock Out and returns on a later business
  day, the row remains incomplete and its status becomes
  ``missing_clock_out``.
- An administrator can later provide the correct Clock Out time and
  change the status to ``checked_out``.
- An administrator may also Clock Out a currently active employee.
- The separate ``active_attendance`` table provides a database-enforced
  single current session per employee without relying on a MySQL partial
  unique index.

Attendance history rows are never deleted or merged.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin
from app.db.types import BIGINT, DATETIME_UTC


class Attendance(
    BigIntPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "attendance"

    __table_args__ = (
        # Existing cursor-based employee attendance listing.
        Index(
            "ix_attendance_user_id_id",
            "user_id",
            "id",
        ),

        # Optimizes:
        # - daily employee history
        # - date-range attendance queries
        # - next/previous session validation
        # - admin attendance correction overlap checks
        Index(
            "ix_attendance_user_check_in",
            "user_id",
            "check_in_at",
            "id",
        ),

        # Optimizes admin status filtering, including:
        # - checked_in
        # - checked_out
        # - missing_clock_out
        Index(
            "ix_attendance_status_check_in",
            "status",
            "check_in_at",
        ),

        # General chronological attendance queries.
        Index(
            "ix_attendance_check_in_id",
            "check_in_at",
            "id",
        ),

        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
        },
    )

    # ============================================================
    # Employee
    # ============================================================

    user_id: Mapped[int] = mapped_column(
        BIGINT,
        ForeignKey(
            "users.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    # Supported application values:
    #
    # checked_in
    # checked_out
    # missing_clock_out
    #
    # String(20) is intentionally used instead of a database ENUM,
    # allowing new workflow statuses without vendor-specific ENUM
    # migrations.
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    # ============================================================
    # Clock In / Clock Out Time
    # ============================================================

    check_in_at: Mapped[datetime] = mapped_column(
        DATETIME_UTC,
        nullable=False,
    )

    # NULL means either:
    #
    # 1. Employee is currently Clocked In.
    #
    # OR
    #
    # 2. status == "missing_clock_out" and administrator action is
    #    required.
    #
    # active_attendance determines whether the employee is actually
    # still Clocked In.
    check_out_at: Mapped[datetime | None] = mapped_column(
        DATETIME_UTC,
        nullable=True,
    )

    # ============================================================
    # Clock In GPS
    # ============================================================

    check_in_latitude: Mapped[Decimal] = mapped_column(
        Numeric(10, 7),
        nullable=False,
    )

    check_in_longitude: Mapped[Decimal] = mapped_column(
        Numeric(11, 7),
        nullable=False,
    )

    check_in_accuracy: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2),
        nullable=True,
    )

    check_in_distance: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
    )

    # ============================================================
    # Clock Out GPS
    # ============================================================

    # These fields may remain NULL when:
    #
    # - employee forgot to Clock Out, or
    # - administrator manually Clocked Out/corrected attendance.
    #
    # We intentionally do not invent GPS coordinates for an
    # administrator action.

    check_out_latitude: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 7),
        nullable=True,
    )

    check_out_longitude: Mapped[Decimal | None] = mapped_column(
        Numeric(11, 7),
        nullable=True,
    )

    check_out_accuracy: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2),
        nullable=True,
    )

    check_out_distance: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2),
        nullable=True,
    )