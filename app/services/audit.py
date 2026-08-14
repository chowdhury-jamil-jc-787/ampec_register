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
    """
    Request information stored with an audit event.

    This allows attendance corrections and other sensitive actions
    to be traced back to the request that performed them.
    """

    request_id: str | None
    ip_address: str | None
    user_agent: str | None


def audit_context_from_request(
    request: Request,
) -> AuditContext:
    """
    Build audit context from the current HTTP request.
    """

    return AuditContext(
        request_id=getattr(
            request.state,
            "request_id",
            None,
        ),
        ip_address=get_client_ip(
            request
        ),
        user_agent=(
            request.headers.get("user-agent") or ""
        )[:500]
        or None,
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
    """
    Create an audit event inside the current database transaction.

    The calling service controls commit/rollback so the audit event
    and the business operation remain atomic.

    This supports the new attendance events:

        attendance.missing_clock_out
        attendance.admin_clock_out

    metadata can contain details such as:

        employee_user_id
        employee_no
        original_status
        new_status
        original_check_out_at
        new_check_out_at
        reason
        was_currently_active
        active_attendance_removed
    """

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

    return AuditRepository(
        db
    ).add(
        event
    )