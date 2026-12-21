"""An operator's private inbox. Keep notifications after a schedule is deleted."""

from datetime import date, datetime

from sqlalchemy import Date, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utc_now
from app.db.base import Base
from app.db.model_mixins import BigIntPrimaryKeyMixin
from app.db.types import BIGINT, DATETIME_UTC


class ScheduleNotification(BigIntPrimaryKeyMixin, Base):
    __tablename__ = "schedule_notifications"
    __table_args__ = (
        Index("ix_schedule_inbox", "user_id", "id"),
        Index("ix_schedule_unread", "user_id", "read_at", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    user_id: Mapped[int] = mapped_column(BIGINT, ForeignKey("users.id", ondelete="CASCADE"))
    event_type: Mapped[str] = mapped_column(String(80))
    target_id: Mapped[int] = mapped_column(BIGINT)
    roster_date: Mapped[date] = mapped_column(Date)
    message: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DATETIME_UTC, default=utc_now)
    read_at: Mapped[datetime | None] = mapped_column(DATETIME_UTC)
