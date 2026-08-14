"""Reusable model columns shared across tables."""

from datetime import datetime

from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utc_now
from app.db.types import BIGINT, DATETIME_UTC


class BigIntPrimaryKeyMixin:
    """
    Reusable BIGINT auto-increment primary key.

    Production:
        MySQL BIGINT

    Local/test:
        SQLite INTEGER variant
    """

    id: Mapped[int] = mapped_column(
        BIGINT,
        primary_key=True,
        autoincrement=True,
    )


class TimestampMixin:
    """
    Reusable UTC creation/update timestamps.

    created_at:
        Set automatically when the row is created.

    updated_at:
        Set when created and automatically refreshed whenever
        SQLAlchemy updates the row.

    Attendance timestamps such as check_in_at and check_out_at are
    handled separately by the attendance model/service.
    """

    created_at: Mapped[datetime] = mapped_column(
        DATETIME_UTC,
        default=utc_now,
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DATETIME_UTC,
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )