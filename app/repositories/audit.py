"""Audit-event persistence operations."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent


class AuditRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, event: AuditEvent) -> AuditEvent:
        self.db.add(event)
        self.db.flush()
        return event

    def list(self, *, cursor_id: int | None, limit: int, event_type: str | None = None) -> list[AuditEvent]:
        stmt = select(AuditEvent)
        if cursor_id is not None:
            stmt = stmt.where(AuditEvent.id < cursor_id)
        if event_type:
            stmt = stmt.where(AuditEvent.event_type == event_type)
        return list(self.db.scalars(stmt.order_by(AuditEvent.id.desc()).limit(limit)))
