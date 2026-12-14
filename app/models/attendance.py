<<<<<<< Updated upstream
=======

"""Immutable-ish employee attendance history.
>>>>>>> Stashed changes

"""Permanent employee attendance history and weekly administrator remarks."""

<<<<<<< Updated upstream
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, ForeignKey, Index, Numeric, String, Text, UniqueConstraint
=======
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

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Date,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
>>>>>>> Stashed changes
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin
from app.db.types import BIGINT, DATETIME_UTC


class Attendance(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    """Each clock-in/out pair remains a separate permanent attendance record."""

    __tablename__ = "attendance"
    __table_args__ = (
        Index("ix_attendance_user_id_id", "user_id", "id"),
        Index("ix_attendance_user_check_in", "user_id", "check_in_at", "id"),
        Index("ix_attendance_status_check_in", "status", "check_in_at"),
        Index("ix_attendance_check_in_id", "check_in_at", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    user_id: Mapped[int] = mapped_column(
        BIGINT, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False,
    )

    # checked_in, checked_out, or missing_clock_out.
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    check_in_at: Mapped[datetime] = mapped_column(DATETIME_UTC, nullable=False)

    # NULL represents an active or unresolved missing clock-out session.
    check_out_at: Mapped[datetime | None] = mapped_column(DATETIME_UTC, nullable=True)

    # Clock In GPS
    check_in_latitude: Mapped[Decimal] = mapped_column(Numeric(10, 7), nullable=False)
    check_in_longitude: Mapped[Decimal] = mapped_column(Numeric(11, 7), nullable=False)
    check_in_accuracy: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    check_in_distance: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    # Clock Out GPS stays NULL for missing or administrator-provided clock-outs.
    check_out_latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7), nullable=True)
    check_out_longitude: Mapped[Decimal | None] = mapped_column(Numeric(11, 7), nullable=True)
    check_out_accuracy: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    check_out_distance: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)


class AttendanceWeeklyRemark(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    """One manual remark per employee per Wednesday-Tuesday Sydney pay week."""

    __tablename__ = "attendance_weekly_remarks"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "week_start_date",
            name="uq_attendance_weekly_remarks_user_week",
        ),
        Index(
            "ix_attendance_weekly_remarks_week_user",
            "week_start_date", "user_id",
        ),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    user_id: Mapped[int] = mapped_column(
        BIGINT,
        ForeignKey(
            "users.id",
            name="fk_attendance_weekly_remarks_user_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    # Wednesday validation is performed by the API/service layer.
    week_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    remarks: Mapped[str] = mapped_column(Text, nullable=False)

    created_by: Mapped[int | None] = mapped_column(
        BIGINT,
        ForeignKey(
            "users.id",
            name="fk_attendance_weekly_remarks_created_by",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    updated_by: Mapped[int | None] = mapped_column(
        BIGINT,
        ForeignKey(
            "users.id",
            name="fk_attendance_weekly_remarks_updated_by",
            ondelete="SET NULL",
        ),
        nullable=True,
    )
<<<<<<< Updated upstream
=======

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


# ================================================================
# Weekly Attendance Remarks
# ================================================================

class AttendanceWeeklyRemark(
    BigIntPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    """One administrator-entered remark per employee and pay week.

    The week starts on Wednesday and ends on Tuesday (Sydney calendar).
    Date validation belongs in the API/service layer.
    Remarks are informational and do not change attendance or payroll hours.
    """

    __tablename__ = "attendance_weekly_remarks"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "week_start_date",
            name="uq_attendance_weekly_remarks_user_week",
        ),
        Index(
            "ix_attendance_weekly_remarks_week_user",
            "week_start_date",
            "user_id",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
        },
    )

    user_id: Mapped[int] = mapped_column(
        BIGINT,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    week_start_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    remarks: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    created_by: Mapped[int | None] = mapped_column(
        BIGINT,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    updated_by: Mapped[int | None] = mapped_column(
        BIGINT,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
>>>>>>> Stashed changes
