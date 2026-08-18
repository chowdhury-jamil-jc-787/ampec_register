"""Leave Request database model."""

from datetime import date, datetime

from sqlalchemy import Date, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin
from app.db.types import DATETIME_UTC
from app.domain.leave_enums import (
    LeaveCertificateStatus,
    LeaveRequestStatus,
    LeaveType,
)


class LeaveRequest(
    BigIntPrimaryKeyMixin,
    TimestampMixin,
    Base,
):
    __tablename__ = "leave_requests"

    __table_args__ = (
        Index(
            "ix_leave_requests_user_status_id",
            "user_id",
            "status",
            "id",
        ),
        Index(
            "ix_leave_requests_status_created_id",
            "status",
            "created_at",
            "id",
        ),
        Index(
            "ix_leave_requests_user_start_date",
            "user_id",
            "start_date",
            "id",
        ),
        {
            "mysql_engine": "InnoDB",
            "mysql_charset": "utf8mb4",
        },
    )

    # ============================================================
    # Applicant
    # ============================================================

    user_id: Mapped[int] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    # ============================================================
    # Leave Information
    # ============================================================

    leave_type: Mapped[str] = mapped_column(
        String(30),
        default=LeaveType.ANNUAL_LEAVE.value,
        nullable=False,
    )

    other_leave_type: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
    )

    reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # ============================================================
    # Leave Dates
    #
    # start_date / end_date represent the selected date boundaries.
    #
    # total_days is calculated by the backend after excluding
    # Saturdays and Sundays.
    #
    # Individual valid working dates will be stored separately in
    # leave_request_dates.
    # ============================================================

    start_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    end_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    total_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    # ============================================================
    # Approval Status
    # ============================================================

    status: Mapped[str] = mapped_column(
        String(20),
        default=LeaveRequestStatus.PENDING.value,
        nullable=False,
    )

    submitted_at: Mapped[datetime] = mapped_column(
        DATETIME_UTC,
        nullable=False,
    )

    approved_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    approved_at: Mapped[datetime | None] = mapped_column(
        DATETIME_UTC,
        nullable=True,
    )

    rejected_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id",
            ondelete="SET NULL",
        ),
        nullable=True,
    )

    rejected_at: Mapped[datetime | None] = mapped_column(
        DATETIME_UTC,
        nullable=True,
    )

    rejection_reason: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )

    cancelled_at: Mapped[datetime | None] = mapped_column(
        DATETIME_UTC,
        nullable=True,
    )

    # ============================================================
    # Medical / Doctor Certificate
    #
    # Sick Leave starts with:
    #
    #     certificate_status = pending
    #
    # Other leave types normally use:
    #
    #     certificate_status = not_required
    #
    # The actual uploaded image/file belongs to the independent
    # leave_attachments table.
    # ============================================================

    certificate_status: Mapped[str] = mapped_column(
        String(20),
        default=LeaveCertificateStatus.NOT_REQUIRED.value,
        nullable=False,
    )

    # ============================================================
    # Relationships
    # ============================================================

    applicant = relationship(
        "User",
        foreign_keys=[
            user_id,
        ],
        lazy="joined",
    )

    approved_by = relationship(
        "User",
        foreign_keys=[
            approved_by_user_id,
        ],
        lazy="joined",
    )

    rejected_by = relationship(
        "User",
        foreign_keys=[
            rejected_by_user_id,
        ],
        lazy="joined",
    )

    dates = relationship(
        "LeaveRequestDate",
        back_populates="leave_request",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="LeaveRequestDate.leave_date.asc()",
    )

    attachments = relationship(
        "LeaveAttachment",
        back_populates="leave_request",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="LeaveAttachment.id.asc()",
    )