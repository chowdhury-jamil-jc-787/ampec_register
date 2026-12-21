"""User persistence operations."""

from __future__ import annotations

from sqlalchemy import ColumnElement, Select, false, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.domain.enums import UserRole
from app.models.team_assignment import TeamAssignment
from app.models.user import User


class UserRepository:
    def __init__(
        self,
        db: Session,
    ) -> None:
        self.db = db

    # ============================================================
    # User Lookup
    # ============================================================

    def get_by_id(
        self,
        user_id: int,
    ) -> User | None:
        return self.db.get(
            User,
            user_id,
        )

    def get_by_id_for_update(
        self,
        user_id: int,
    ) -> User | None:
        return self.db.scalar(
            select(
                User
            )
            .where(
                User.id
                == user_id
            )
            .with_for_update()
        )

    def get_by_username(
        self,
        username: str,
    ) -> User | None:
        return self.db.scalar(
            select(
                User
            ).where(
                User.username
                == username
            )
        )

    # ============================================================
    # Conflict Lookup
    # ============================================================

    def find_conflict(
        self,
        *,
        username: str,
        employee_no: str,
        email: str | None,
    ) -> User | None:
        predicates = [
            User.username
            == username,
            User.employee_no
            == employee_no,
        ]

        if email:
            predicates.append(
                User.email
                == email
            )

        return self.db.scalar(
            select(
                User
            )
            .where(
                or_(
                    *predicates
                )
            )
            .limit(
                1
            )
        )

    # ============================================================
    # Add User
    # ============================================================

    def add(
        self,
        user: User,
    ) -> User:
        self.db.add(
            user
        )

        self.db.flush()

        return user

    # ============================================================
    # Existing Admin User Listing
    # ============================================================

    def list(
        self,
        *,
        cursor_id: int | None,
        limit: int,
        active_only: bool | None = None,
    ) -> list[User]:
        """
        Existing cursor-based administrator user listing.

        This behavior is unchanged.
        """

        stmt = select(
            User
        )

        if cursor_id is not None:
            stmt = stmt.where(
                User.id
                < cursor_id
            )

        if active_only is not None:
            stmt = stmt.where(
                User.is_active.is_(
                    active_only
                )
            )

        stmt = (
            stmt
            .order_by(
                User.id.desc()
            )
            .limit(
                limit
            )
        )

        return list(
            self.db.scalars(
                stmt
            )
        )

    # ============================================================
    # Active operators and team membership
    # ============================================================

    @staticmethod
    def _active_actor_exists(actor: User, role: UserRole) -> ColumnElement[bool]:
        """Check the caller's current account in the same database query."""
        if actor.id is None or not actor.is_active or actor.role != role.value:
            return false()

        principal = aliased(User)
        return (
            select(principal.id)
            .where(
                principal.id == actor.id,
                principal.role == role.value,
                principal.is_active.is_(True),
            )
            .correlate(None)
            .exists()
        )

    def _active_operators(self, actor: User) -> Select[tuple[User]]:
        """Limit a management query to the authenticated caller's operators.

        Callers must enforce the relevant feature permission separately.
        The caller comes from authentication, never from a request filter.
        Only an active admin can see unassigned operators. Personal attendance
        and roster routes use the signed-in operator's own ID instead.
        """
        stmt = select(User).where(
            User.role == UserRole.OPERATOR.value,
            User.is_active.is_(True),
        )
        if actor.role == UserRole.ADMIN.value:
            return stmt.where(self._active_actor_exists(actor, UserRole.ADMIN))
        if actor.role != UserRole.EMPLOYEE.value:
            return stmt.where(false())

        # A shared operator appears once. Never fall back to all operators
        # when a supervisor has no active assignments.
        membership = (
            select(TeamAssignment.id)
            .where(
                TeamAssignment.supervisor_id == actor.id,
                TeamAssignment.operator_id == User.id,
                TeamAssignment.is_active.is_(True),
            )
            .correlate(User)
            .exists()
        )
        return stmt.where(
            self._active_actor_exists(actor, UserRole.EMPLOYEE),
            membership,
        )

    def active_operator_ids_query(self, *, actor: User) -> Select[tuple[int]]:
        """Composable subquery for attendance, leave and roster filters.

        Use with Model.user_id.in_(...) so the database applies team scope
        before counting, sorting or limiting the result.
        """
        return self._active_operators(actor).with_only_columns(User.id).correlate(None)

    def count_active_operators(self, *, actor: User) -> int:
        """Count visible active operators, including those without shifts."""
        stmt = self._active_operators(actor).with_only_columns(func.count(User.id))
        return int(self.db.scalar(stmt) or 0)

    def count_active_operators_by_ids(
        self,
        *,
        actor: User,
        user_ids: list[int],
    ) -> int:
        """Count each visible operator once, even for multiple attendance sessions."""
        if not user_ids:
            return 0
        stmt = (
            self._active_operators(actor)
            .where(User.id.in_(set(user_ids)))
            .with_only_columns(func.count(User.id))
        )
        return int(self.db.scalar(stmt) or 0)

    def list_active_operator_ids(self, *, actor: User) -> list[int]:
        """Materialise scoped IDs only when a caller needs a Python list."""
        stmt = self.active_operator_ids_query(actor=actor).order_by(User.id.asc())
        return list(self.db.scalars(stmt))

    def list_active_operators_by_ids(
        self,
        *,
        actor: User,
        user_ids: list[int],
    ) -> list[User]:
        """Fetch visible operators for dashboard details in display order."""
        if not user_ids:
            return []
        stmt = (
            self._active_operators(actor)
            .where(User.id.in_(set(user_ids)))
            .order_by(User.full_name.asc(), User.employee_no.asc(), User.id.asc())
        )
        return list(self.db.scalars(stmt))

    def get_active_operator(self, *, actor: User, operator_id: int) -> User | None:
        """Return the visible operator or None for missing or out-of-scope users."""
        stmt = self._active_operators(actor).where(User.id == operator_id)
        return self.db.scalar(stmt)

    def _people_page(
        self,
        stmt: Select[tuple[User]],
        *,
        cursor_id: int | None,
        limit: int,
        search: str | None,
    ) -> list[User]:
        """Apply literal text search and a descending ID cursor to scoped users."""
        if limit < 1:
            raise ValueError("limit must be positive")
        if cursor_id is not None:
            stmt = stmt.where(User.id < cursor_id)

        term = (search or "").strip()
        if term:
            stmt = stmt.where(
                or_(
                    User.full_name.icontains(term, autoescape=True),
                    User.employee_no.icontains(term, autoescape=True),
                    User.username.icontains(term, autoescape=True),
                )
            )

        return list(self.db.scalars(stmt.order_by(User.id.desc()).limit(limit)))

    def list_active_operators(
        self,
        *,
        actor: User,
        limit: int,
        cursor_id: int | None = None,
        search: str | None = None,
    ) -> list[User]:
        """Page through active operators visible to the current manager."""
        return self._people_page(
            self._active_operators(actor),
            cursor_id=cursor_id,
            limit=limit,
            search=search,
        )

    def list_active_supervisors(
        self,
        *,
        actor: User,
        limit: int,
        cursor_id: int | None = None,
        search: str | None = None,
    ) -> list[User]:
        """List eligible team leaders and supervisors for admin team management."""
        stmt = select(User).where(
            self._active_actor_exists(actor, UserRole.ADMIN),
            User.role == UserRole.EMPLOYEE.value,
            User.is_active.is_(True),
        )
        return self._people_page(
            stmt,
            cursor_id=cursor_id,
            limit=limit,
            search=search,
        )

    # ============================================================
    # Employee account lookups retained for existing callers.
    # Use the scoped operator methods above for attendance reporting.
    # ============================================================

    def count_active_employees(
        self,
    ) -> int:
        """Count active employee accounts across all teams."""

        stmt = select(
            func.count(
                User.id
            )
        ).where(
            User.role
            == "employee",
            User.is_active.is_(
                True
            ),
        )

        return int(
            self.db.scalar(
                stmt
            )
            or 0
        )

    def count_active_employees_by_ids(
        self,
        *,
        user_ids: list[int],
    ) -> int:
        """Count active employees matching the supplied user IDs."""

        if not user_ids:
            return 0

        unique_ids = list(
            set(
                user_ids
            )
        )

        stmt = select(
            func.count(
                User.id
            )
        ).where(
            User.id.in_(
                unique_ids
            ),
            User.role
            == "employee",
            User.is_active.is_(
                True
            ),
        )

        return int(
            self.db.scalar(
                stmt
            )
            or 0
        )

    def list_active_employees_by_ids(
        self,
        *,
        user_ids: list[int],
    ) -> list[User]:
        """Return matching active employees in display order."""

        if not user_ids:
            return []

        unique_ids = list(
            set(
                user_ids
            )
        )

        stmt = (
            select(
                User
            )
            .where(
                User.id.in_(
                    unique_ids
                ),
                User.role
                == "employee",
                User.is_active.is_(
                    True
                ),
            )
            .order_by(
                User.full_name.asc(),
                User.employee_no.asc(),
                User.id.asc(),
            )
        )

        return list(
            self.db.scalars(
                stmt
            )
        )

    def list_active_employee_ids(
        self,
    ) -> list[int]:
        """Return active employee account IDs in ascending order."""

        stmt = (
            select(
                User.id
            )
            .where(
                User.role
                == "employee",
                User.is_active.is_(
                    True
                ),
            )
            .order_by(
                User.id.asc()
            )
        )

        return [
            int(user_id)
            for user_id in self.db.scalars(
                stmt
            ).all()
        ]
