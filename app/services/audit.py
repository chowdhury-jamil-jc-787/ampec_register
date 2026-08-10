"""Audit-event creation helpers."""

from dataclasses import dataclass
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent
from app.repositories.audit import AuditRepository
from app.utils.client_ip import get_client_ip


@dataclass(slots=True)
class AuditContext:
    request_id: str | None
    ip_address: str | None
    user_agent: str | None


def audit_context_from_request(request: Request) -> AuditContext:
    return AuditContext(
        request_id=getattr(request.state, "request_id", None),
        ip_address=get_client_ip(request),
        user_agent=(request.headers.get("user-agent") or "")[:500] or None,
    )


def record_event(
    db: Session,
    *,
    event_type: str,
    context: AuditContext,
    actor_user_id: int | None = None,
    actor_type: str = "system",
    target_type: str | None = None,
    target_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        event_type=event_type,
        actor_user_id=actor_user_id,
        actor_type=actor_type,
        target_type=target_type,
        target_id=target_id,
        request_id=context.request_id,
        ip_address=context.ip_address,
        user_agent=context.user_agent,
        metadata_json=metadata,
    )
    return AuditRepository(db).add(event)
