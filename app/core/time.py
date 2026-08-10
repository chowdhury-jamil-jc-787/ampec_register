"""Time helpers.

MySQL DATETIME values are stored as UTC without timezone metadata. Conversion
to Australia/Sydney is performed only for user-facing messages.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.core.config import settings


def utc_now() -> datetime:
    """Return timezone-naive UTC for consistent MySQL DATETIME storage."""
    return datetime.now(UTC).replace(tzinfo=None)


def as_utc_aware(value: datetime) -> datetime:
    """Attach UTC to a database datetime that is intentionally stored naive."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def business_now() -> datetime:
    return datetime.now(ZoneInfo(settings.business_timezone))
