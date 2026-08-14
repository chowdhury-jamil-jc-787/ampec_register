"""Immutable-ish employee attendance history.

Rows are append-oriented: check-in creates a row and check-out completes it.
The separate ``active_attendance`` table provides a database-enforced single
open session per employee without relying on a MySQL partial unique index. 
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin
from app.db.types import BIGINT, DATETIME_UTC


class Attendance(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "attendance"
    __table_args__ = (
        Index("ix_attendance_user_id_id", "user_id", "id"),
        Index("ix_attendance_status_check_in", "status", "check_in_at"),
        Index("ix_attendance_check_in_id", "check_in_at", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    user_id: Mapped[int] = mapped_column(BIGINT, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)

    check_in_at: Mapped[datetime] = mapped_column(DATETIME_UTC, nullable=False)
    check_out_at: Mapped[datetime | None] = mapped_column(DATETIME_UTC, nullable=True)

    check_in_latitude: Mapped[Decimal] = mapped_column(Numeric(10, 7), nullable=False)
    check_in_longitude: Mapped[Decimal] = mapped_column(Numeric(11, 7), nullable=False)
    check_in_accuracy: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    check_in_distance: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    check_out_latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7), nullable=True)
    check_out_longitude: Mapped[Decimal | None] = mapped_column(Numeric(11, 7), nullable=True)
    check_out_accuracy: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    check_out_distance: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
