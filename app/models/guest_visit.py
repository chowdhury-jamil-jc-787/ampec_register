"""Guest registration and visit lifecycle."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin, TimestampMixin
from app.db.types import DATETIME_UTC


class GuestVisit(BigIntPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "guest_visits"
    __table_args__ = (
        Index("ix_guest_status_id", "status", "id"),
        Index("ix_guest_check_in_id", "check_in_at", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    host_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)

    # A guest token is tied to one registration record and cannot be reused for
    # a different visit.
    token_jti: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)

    check_in_at: Mapped[datetime | None] = mapped_column(DATETIME_UTC, nullable=True)
    check_out_at: Mapped[datetime | None] = mapped_column(DATETIME_UTC, nullable=True)

    check_in_latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7), nullable=True)
    check_in_longitude: Mapped[Decimal | None] = mapped_column(Numeric(11, 7), nullable=True)
    check_in_accuracy: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    check_in_distance: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)

    check_out_latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7), nullable=True)
    check_out_longitude: Mapped[Decimal | None] = mapped_column(Numeric(11, 7), nullable=True)
    check_out_accuracy: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    check_out_distance: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
