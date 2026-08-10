"""Attendance persistence operations."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.active_attendance import ActiveAttendance
from app.models.attendance import Attendance


class AttendanceRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_active_link(self, user_id: int, *, for_update: bool = False) -> ActiveAttendance | None:
        stmt = select(ActiveAttendance).where(ActiveAttendance.user_id == user_id)
        if for_update:
            stmt = stmt.with_for_update()
        return self.db.scalar(stmt)

    def get_attendance(self, attendance_id: int, *, for_update: bool = False) -> Attendance | None:
        stmt = select(Attendance).where(Attendance.id == attendance_id)
        if for_update:
            stmt = stmt.with_for_update()
        return self.db.scalar(stmt)

    def create_session(self, attendance: Attendance) -> Attendance:
        self.db.add(attendance)
        self.db.flush()
        self.db.add(ActiveAttendance(user_id=attendance.user_id, attendance_id=attendance.id))
        self.db.flush()
        return attendance

    def delete_active_link(self, link: ActiveAttendance) -> None:
        self.db.delete(link)
        self.db.flush()

    def list_for_user(self, *, user_id: int, cursor_id: int | None, limit: int) -> list[Attendance]:
        stmt = select(Attendance).where(Attendance.user_id == user_id)
        if cursor_id is not None:
            stmt = stmt.where(Attendance.id < cursor_id)
        return list(self.db.scalars(stmt.order_by(Attendance.id.desc()).limit(limit)))

    def list_all(self, *, cursor_id: int | None, limit: int, status: str | None = None) -> list[Attendance]:
        stmt = select(Attendance)
        if cursor_id is not None:
            stmt = stmt.where(Attendance.id < cursor_id)
        if status:
            stmt = stmt.where(Attendance.status == status)
        return list(self.db.scalars(stmt.order_by(Attendance.id.desc()).limit(limit)))
