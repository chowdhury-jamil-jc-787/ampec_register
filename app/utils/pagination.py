"""Opaque cursor pagination helpers.

Cursor pagination avoids increasingly expensive OFFSET scans on very large
attendance/audit tables.
"""

import base64

from app.core.exceptions import AppError


def encode_cursor(last_id: int | None) -> str | None:
    if last_id is None:
        return None
    raw = f"id:{last_id}".encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None) -> int | None:
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii")
        prefix, value = raw.split(":", maxsplit=1)
        if prefix != "id":
            raise ValueError
        parsed = int(value)
        if parsed <= 0:
            raise ValueError
        return parsed
    except (ValueError, UnicodeError) as exc:
        raise AppError(400, "invalid_cursor", "Pagination cursor is invalid") from exc
