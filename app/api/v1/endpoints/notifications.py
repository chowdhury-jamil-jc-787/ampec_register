"""Read and acknowledge only the authenticated operator's schedule notifications."""

from datetime import date, datetime

from fastapi import APIRouter, Response
from sqlalchemy import func, select

from app.api.deps import DBSession, OperatorUser, PageLimit
from app.core.exceptions import AppError
from app.core.time import as_utc_aware, utc_now
from app.models.schedule_notification import ScheduleNotification as Notice
from app.schemas.common import APIModel, CursorPage
from app.utils.pagination import decode_cursor, encode_cursor

router = APIRouter()


class Notification(APIModel):
    id: int
    event_type: str
    target_id: int
    roster_date: date
    message: str
    created_at: datetime
    read_at: datetime | None


class Inbox(CursorPage[Notification]):
    unread_count: int


def _public(row: Notice) -> Notification:
    return Notification.model_validate(row).model_copy(
        update={
            "created_at": as_utc_aware(row.created_at),
            "read_at": as_utc_aware(row.read_at) if row.read_at else None,
        }
    )


@router.get("", response_model=Inbox)
def inbox(
    actor: OperatorUser,
    db: DBSession,
    limit: PageLimit,
    response: Response,
    cursor: str | None = None,
    unread_only: bool = False,
):
    response.headers["Cache-Control"] = "private, no-store"
    owned = Notice.user_id == actor.id
    unread = db.scalar(select(func.count(Notice.id)).where(owned, Notice.read_at.is_(None)))
    stmt = select(Notice).where(owned)
    if unread_only:
        stmt = stmt.where(Notice.read_at.is_(None))
    cursor_id = decode_cursor(cursor)
    if cursor_id is not None:
        stmt = stmt.where(Notice.id < cursor_id)
    rows = list(db.scalars(stmt.order_by(Notice.id.desc()).limit(limit + 1)))
    more = len(rows) > limit
    return Inbox(
        items=[_public(row) for row in rows[:limit]],
        limit=limit,
        has_more=more,
        unread_count=unread or 0,
        next_cursor=encode_cursor(rows[limit - 1].id) if more else None,
    )


@router.put("/{notification_id}/read", response_model=Notification)
def mark_read(notification_id: int, actor: OperatorUser, db: DBSession):
    row = db.scalar(
        select(Notice)
        .where(
            Notice.user_id == actor.id,
            Notice.id == notification_id,
        )
        .with_for_update()
    )
    if row is None:
        raise AppError(404, "notification_not_found", "Notification was not found")
    if row.read_at is None:
        row.read_at = utc_now()
    result = _public(row)
    db.commit()
    return result
