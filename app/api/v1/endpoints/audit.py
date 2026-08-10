"""Administrator audit-history endpoint."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import DBSession, PageLimit, require_roles
from app.domain.enums import UserRole
from app.models.user import User
from app.repositories.audit import AuditRepository
from app.schemas.audit import AuditEventPublic
from app.schemas.common import CursorPage
from app.utils.pagination import decode_cursor, encode_cursor

router = APIRouter()
AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]


@router.get("", response_model=CursorPage[AuditEventPublic])
def list_audit_events(
    _: AdminUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[str | None, Query()] = None,
    event_type: Annotated[str | None, Query(max_length=80)] = None,
) -> CursorPage[AuditEventPublic]:
    rows = AuditRepository(db).list(cursor_id=decode_cursor(cursor), limit=limit + 1, event_type=event_type)
    has_more = len(rows) > limit
    items = rows[:limit]
    return CursorPage[AuditEventPublic](
        items=[AuditEventPublic.model_validate(item) for item in items],
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        has_more=has_more,
        limit=limit,
    )
