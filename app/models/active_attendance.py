"""Single-row pointer to each employee's currently open attendance session."""

from datetime import datetime

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utc_now
from app.db.base import Base
from app.db.types import BIGINT, DATETIME_UTC


class ActiveAttendance(Base):
    __tablename__ = "active_attendance"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    # user_id is the primary key, so the database itself guarantees at most one
    # active session per employee even if two check-in requests race.
    user_id: Mapped[int] = mapped_column(BIGINT, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    attendance_id: Mapped[int] = mapped_column(
        BIGINT,
        ForeignKey("attendance.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DATETIME_UTC, default=utc_now, nullable=False)
