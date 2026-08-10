"""Reusable model columns shared across tables."""

from datetime import datetime

from sqlalchemy.orm import Mapped, mapped_column

from app.core.time import utc_now
from app.db.types import BIGINT, DATETIME_UTC


class BigIntPrimaryKeyMixin:
    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DATETIME_UTC, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DATETIME_UTC, default=utc_now, onupdate=utc_now, nullable=False)
