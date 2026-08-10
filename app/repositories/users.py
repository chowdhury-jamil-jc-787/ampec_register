"""User persistence operations."""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.user import User


class UserRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_id(self, user_id: int) -> User | None:
        return self.db.get(User, user_id)

    def get_by_id_for_update(self, user_id: int) -> User | None:
        return self.db.scalar(select(User).where(User.id == user_id).with_for_update())

    def get_by_username(self, username: str) -> User | None:
        return self.db.scalar(select(User).where(User.username == username))

    def find_conflict(self, *, username: str, employee_no: str, email: str | None) -> User | None:
        predicates = [User.username == username, User.employee_no == employee_no]
        if email:
            predicates.append(User.email == email)
        return self.db.scalar(select(User).where(or_(*predicates)).limit(1))

    def add(self, user: User) -> User:
        self.db.add(user)
        self.db.flush()
        return user

    def list(self, *, cursor_id: int | None, limit: int, active_only: bool | None = None) -> list[User]:
        stmt = select(User)
        if cursor_id is not None:
            stmt = stmt.where(User.id < cursor_id)
        if active_only is not None:
            stmt = stmt.where(User.is_active.is_(active_only))
        return list(self.db.scalars(stmt.order_by(User.id.desc()).limit(limit)))
