"""Audit-log response contracts."""

from datetime import datetime
from typing import Any

from app.schemas.common import APIModel


class AuditEventPublic(APIModel):
    id: int
    event_type: str
    actor_user_id: int | None
    actor_type: str
    target_type: str | None
    target_id: str | None
    request_id: str | None
    ip_address: str | None
    user_agent: str | None
    metadata_json: dict[str, Any] | None
    created_at: datetime
