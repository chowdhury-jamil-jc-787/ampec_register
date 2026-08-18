"""Individual requested working dates for Leave Management."""

from datetime import date

from sqlalchemy import Date, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin


class LeaveRequestDate(
    BigIntPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "leave_request_dates"

    __table_args__ = (
        # A leave request must never contain the same date twice.
        UniqueConstraint(
            "leave_request_id",
            "leave_date",
            name="uq_leave_request_dates_request_date",
        ),
        Index(
            "ix_leave_request_dates_request_date",
            "leave_request_id",
            "leave_date",
            "id",
        ),
        Index(
            "ix_leave_request_dates_leave_date",
            "leave_date",
            "id",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
        },
    )

    # ============================================================
    # Leave Request
    # ============================================================

    leave_request_id: Mapped[int] = mapped_column(
        ForeignKey(
            "leave_requests.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    # ============================================================
    # Requested Working Date
    #
    # Only valid working dates are stored here.
    #
    # Saturday and Sunday must be removed by the Leave Management
    # service before records are inserted.
    #
    # Example:
    #
    # Employee selects:
    #
    #     Friday     21 Aug
    #     Saturday   22 Aug
    #     Sunday     23 Aug
    #     Monday     24 Aug
    #
    # Stored:
    #
    #     21 Aug
    #     24 Aug
    #
    # The weekend dates are not stored and therefore do not
    # contribute to total_days.
    # ============================================================

    leave_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    # ============================================================
    # Relationship
    # ============================================================

    leave_request = relationship(
        "LeaveRequest",
        back_populates="dates",
    )