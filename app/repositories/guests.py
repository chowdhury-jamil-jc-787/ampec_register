"""Guest-visit persistence operations."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.guest_visit import GuestVisit


class GuestRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, guest: GuestVisit) -> GuestVisit:
        self.db.add(guest)
        self.db.flush()
        return guest

    def get_by_id(self, guest_id: int, *, for_update: bool = False) -> GuestVisit | None:
        stmt = select(GuestVisit).where(GuestVisit.id == guest_id)
        if for_update:
            stmt = stmt.with_for_update()
        return self.db.scalar(stmt)

    def list(self, *, cursor_id: int | None, limit: int, status: str | None = None) -> list[GuestVisit]:
        stmt = select(GuestVisit)
        if cursor_id is not None:
            stmt = stmt.where(GuestVisit.id < cursor_id)
        if status:
            stmt = stmt.where(GuestVisit.status == status)
        return list(self.db.scalars(stmt.order_by(GuestVisit.id.desc()).limit(limit)))
