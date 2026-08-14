"""Single-row pointer to each employee's currently open attendance session.

This table represents only the employee's CURRENT active attendance.

Important:

- Normal Clock In creates one ActiveAttendance row.
- Normal Clock Out removes it.
- If an employee forgets to Clock Out and returns on a later business
  day, the previous Attendance row becomes ``missing_clock_out`` and
  this ActiveAttendance pointer is removed.
- A new ActiveAttendance row can then be created for the employee's
  new business-day Clock In.
- If an administrator manually Clocks Out a currently active employee,
  this pointer is also removed immediately.

The permanent attendance history remains in the ``attendance`` table.
"""

from datetime import datetime

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utc_now
from app.db.base import Base
from app.db.types import BIGINT, DATETIME_UTC


class ActiveAttendance(Base):
    __tablename__ = "active_attendance"

    __table_args__ = {
        "mysql_engine": "InnoDB",
        "mysql_charset": "utf8mb4",
    }

    # user_id is the primary key.
    #
    # Therefore the database guarantees that an employee can have
    # at most ONE currently active attendance session, even if two
    # Clock In requests arrive at almost exactly the same time.
    user_id: Mapped[int] = mapped_column(
        BIGINT,
        ForeignKey(
            "users.id",
            ondelete="CASCADE",
        ),
        primary_key=True,
    )

    # attendance_id points to the permanent Attendance row that is
    # currently open.
    #
    # unique=True also guarantees that one Attendance row cannot be
    # linked as the active session for multiple employees.
    attendance_id: Mapped[int] = mapped_column(
        BIGINT,
        ForeignKey(
            "attendance.id",
            ondelete="CASCADE",
        ),
        unique=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DATETIME_UTC,
        default=utc_now,
        nullable=False,
    )