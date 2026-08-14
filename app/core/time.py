"""Time helpers.

MySQL DATETIME values are stored as UTC without timezone metadata.

Business-date calculations and user-facing attendance times use the
configured BUSINESS_TIMEZONE, normally:

    Australia/Sydney
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.core.config import settings


def utc_now() -> datetime:
    """
    Return timezone-naive UTC for consistent MySQL DATETIME storage.

    Example:

        2026-08-14 01:30:00

    The returned value intentionally has no tzinfo because MySQL DATETIME
    does not retain timezone information.
    """

    return datetime.now(UTC).replace(
        tzinfo=None
    )


def as_utc_aware(
    value: datetime,
) -> datetime:
    """
    Convert a stored database datetime into timezone-aware UTC.

    Database values are normally timezone-naive because they are stored
    in MySQL DATETIME columns.

    If the datetime already contains timezone information, it is
    normalized to UTC.
    """

    if value.tzinfo is None:
        return value.replace(
            tzinfo=UTC
        )

    return value.astimezone(
        UTC
    )


def business_now() -> datetime:
    """
    Return the current datetime in the configured business timezone.

    Attendance business-day decisions must use this timezone rather
    than the employee's device timezone.

    Example configuration:

        BUSINESS_TIMEZONE=Australia/Sydney
    """

    return datetime.now(
        ZoneInfo(
            settings.business_timezone
        )
    )