"""Shift Management repository.

Database access for:

- Shift CRUD
- Shift Assignment CRUD
- Assignment overlap detection
- Shift Day Override CRUD
- Weekly roster data loading

Business rules such as:

- whether an assignment may be created
- whether a shift may be deleted
- approved Leave taking priority
- final On / Off / Leave calculation

belong in the Shift Management service layer.

This repository only handles database queries and persistence.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, aliased, lazyload

from app.core.exceptions import AppError
from app.domain.enums import UserRole
from app.models.team_assignment import TeamAssignment
from app.repositories.users import UserRepository

from app.models.shift import Shift
from app.models.shift_assignment import ShiftAssignment
from app.models.shift_day_override import ShiftDayOverride
from app.models.user import User


class ShiftRepository:
    """Database operations for Shift Management."""

    def __init__(self, db: Session, *, actor: User | None = None) -> None:
        """Bind the authenticated principal. Feature grants are checked by callers."""
        self.db = db
        self._actor = actor

    def _principal(self) -> User:
        actor = self._actor
        if actor is None or not actor.is_active or actor.id is None:
            raise AppError(403, "insufficient_permissions", "Schedule access denied")
        return actor

    def _operator_ids(self) -> Select[tuple[int]]:
        """An operator sees only their own roster. A filter can only narrow it."""
        actor = self._principal()
        if actor.role == UserRole.OPERATOR.value:
            return select(User.id).where(
                User.id == actor.id, User.is_active.is_(True),
                User.role == UserRole.OPERATOR.value,
            ).correlate(None)
        return UserRepository(self.db).active_operator_ids_query(actor=actor)

    def _require_manager(self, *, write: bool = False) -> User:
        actor = self._principal()
        roles = (UserRole.EMPLOYEE.value,) if write else (
            UserRole.ADMIN.value, UserRole.EMPLOYEE.value,
        )
        if actor.role not in roles:
            raise AppError(403, "insufficient_permissions", "Schedule access denied")
        stmt = select(User.id).where(
            User.id == actor.id, User.role == actor.role, User.is_active.is_(True),
        )
        if self.db.scalar(stmt) is None:
            raise AppError(403, "insufficient_permissions", "Schedule access denied")
        return actor

    def _lock_operator(self, user_id: int) -> User:
        """Serialize competing edits by supervisors sharing an operator."""
        actor = self._principal()
        if actor.role != UserRole.EMPLOYEE.value:
            raise AppError(403, "insufficient_permissions", "Only employees can schedule operators")
        supervisor = aliased(User)
        stmt = (
            select(User)
            .join(TeamAssignment, TeamAssignment.operator_id == User.id)
            .join(supervisor, supervisor.id == TeamAssignment.supervisor_id)
            .where(
                User.id == user_id, User.role == UserRole.OPERATOR.value,
                User.is_active.is_(True), TeamAssignment.is_active.is_(True),
                supervisor.id == actor.id, supervisor.is_active.is_(True),
                supervisor.role == UserRole.EMPLOYEE.value,
            )
            .with_for_update()
        )
        operator = self.db.scalar(stmt)
        if operator is None:
            raise AppError(404, "operator_not_found", "Operator was not found")
        return operator

    def _assignments(self) -> Select[tuple[ShiftAssignment]]:
        stmt = select(ShiftAssignment).where(
            ShiftAssignment.user_id.in_(self._operator_ids())
        )
        if self._principal().role == UserRole.OPERATOR.value:
            stmt = stmt.where(ShiftAssignment.is_active.is_(True))
        return stmt

    def _overrides(self) -> Select[tuple[ShiftDayOverride]]:
        return select(ShiftDayOverride).where(
            ShiftDayOverride.user_id.in_(self._operator_ids())
        )

    def get_shift(self, shift_id: int, *, for_update: bool = False) -> Shift | None:
        """For template edits, lock the template and check every affected operator."""
        self._require_manager(write=for_update)
        stmt = select(Shift).where(Shift.id == shift_id)
        if not for_update:
            return self.db.scalar(stmt)
        shift = self.db.scalar(stmt.options(lazyload("*")).with_for_update()
                               .execution_options(populate_existing=True))
        if shift is not None:
            for model in (ShiftAssignment, ShiftDayOverride):
                outside = select(model.id).where(
                    model.shift_id == shift_id,
                    model.user_id.not_in(self._operator_ids()),
                ).limit(1).with_for_update()
                if self.db.scalar(outside) is not None:
                    raise AppError(403, "shared_shift_protected",
                                   "This shift is used outside your team")
        return shift

    def list_shifts(
        self,
        *,
        limit: int = 50,
        cursor_id: int | None = None,
        active: bool | None = None,
    ) -> list[Shift]:
        self._require_manager()
        statement = select(Shift)

        if active is not None:
            statement = statement.where(
                Shift.is_active == active
            )

        if cursor_id is not None:
            statement = statement.where(
                Shift.id < cursor_id
            )

        statement = (
            statement
            .order_by(
                Shift.id.desc()
            )
            .limit(
                limit
            )
        )

        return list(
            self.db.execute(
                statement
            )
            .scalars()
            .all()
        )

    def add_shift(
        self,
        shift: Shift,
    ) -> Shift:
        self._require_manager(write=True)
        self.db.add(
            shift
        )

        self.db.flush()

        return shift

    def delete_shift(
        self,
        shift: Shift,
    ) -> None:
        if self.get_shift(shift.id, for_update=True) is None:
            raise AppError(404, "shift_not_found", "Shift was not found")
        self.db.delete(
            shift
        )

        self.db.flush()

    def count_assignments_for_shift(
        self,
        shift_id: int,
    ) -> int:
        self._require_manager()
        statement = (
            select(
                func.count(
                    ShiftAssignment.id
                )
            )
            .where(
                ShiftAssignment.shift_id
                == shift_id
            )
        )

        value = self.db.execute(
            statement
        ).scalar_one()

        return int(
            value or 0
        )

    def count_overrides_for_shift(
        self,
        shift_id: int,
    ) -> int:
        self._require_manager()
        statement = (
            select(
                func.count(
                    ShiftDayOverride.id
                )
            )
            .where(
                ShiftDayOverride.shift_id
                == shift_id
            )
        )

        value = self.db.execute(
            statement
        ).scalar_one()

        return int(
            value or 0
        )

    def shift_has_history(
        self,
        shift_id: int,
    ) -> bool:
        assignment_count = (
            self.count_assignments_for_shift(
                shift_id
            )
        )

        if assignment_count > 0:
            return True

        override_count = (
            self.count_overrides_for_shift(
                shift_id
            )
        )

        return override_count > 0

    # ============================================================
    # Shift Assignment
    # ============================================================

    def get_assignment(
        self, assignment_id: int, *, for_update: bool = False,
    ) -> ShiftAssignment | None:
        stmt = self._assignments().where(ShiftAssignment.id == assignment_id)
        if not for_update:
            return self.db.scalar(stmt)
        user_id = self.db.scalar(stmt.with_only_columns(ShiftAssignment.user_id))
        if user_id is None:
            return None
        self._lock_operator(user_id)
        return self.db.scalar(
            stmt.where(ShiftAssignment.user_id == user_id).options(lazyload("*"))
            .with_for_update().execution_options(populate_existing=True)
        )

    def list_assignments(
        self,
        *,
        limit: int = 50,
        cursor_id: int | None = None,
        user_id: int | None = None,
        shift_id: int | None = None,
        active: bool | None = None,
    ) -> list[ShiftAssignment]:
        statement = self._assignments()

        if user_id is not None:
            statement = statement.where(
                ShiftAssignment.user_id
                == user_id
            )

        if shift_id is not None:
            statement = statement.where(
                ShiftAssignment.shift_id
                == shift_id
            )

        if active is not None:
            statement = statement.where(
                ShiftAssignment.is_active
                == active
            )

        if cursor_id is not None:
            statement = statement.where(
                ShiftAssignment.id
                < cursor_id
            )

        statement = (
            statement
            .order_by(
                ShiftAssignment.id.desc()
            )
            .limit(
                limit
            )
        )

        return list(
            self.db.execute(
                statement
            )
            .scalars()
            .all()
        )

    def add_assignment(
        self,
        assignment: ShiftAssignment,
    ) -> ShiftAssignment:
        self._lock_operator(assignment.user_id)
        self.db.add(
            assignment
        )

        self.db.flush()

        return assignment

    def delete_assignment(
        self,
        assignment: ShiftAssignment,
    ) -> None:
        row = self.get_assignment(assignment.id, for_update=True)
        if row is None:
            raise AppError(404, "shift_assignment_not_found", "Schedule entry was not found")
        self.db.delete(row)

        self.db.flush()

    def has_assignment_overlap(
        self,
        *,
        user_id: int,
        effective_from: date,
        effective_to: date | None,
        exclude_assignment_id: int | None = None,
    ) -> bool:
        """Return True when an active assignment overlaps the range.

        Date ranges are inclusive.

        Examples:

            Existing:
                2026-08-01 -> 2026-08-31

            New:
                2026-08-31 -> 2026-09-30

            Result:
                overlap = True

        effective_to=None means ongoing.
        """

        # A locking read sees a competing supervisor's newly committed change
        # even under MySQL repeatable-read isolation.
        self._lock_operator(user_id)
        statement = select(ShiftAssignment.id).where(
            ShiftAssignment.user_id == user_id,
            ShiftAssignment.is_active.is_(True),
            or_(ShiftAssignment.effective_to.is_(None),
                ShiftAssignment.effective_to >= effective_from),
        )
        if effective_to is not None:
            statement = statement.where(ShiftAssignment.effective_from <= effective_to)
        if exclude_assignment_id is not None:
            statement = statement.where(ShiftAssignment.id != exclude_assignment_id)
        return self.db.scalar(statement.limit(1).with_for_update()) is not None

    def find_assignment_for_user_date(
        self,
        *,
        user_id: int,
        schedule_date: date,
    ) -> ShiftAssignment | None:
        """Find the active assignment covering one date."""

        statement = (
            self._assignments()
            .where(
                ShiftAssignment.user_id
                == user_id,
                ShiftAssignment.is_active
                .is_(True),
                ShiftAssignment.effective_from
                <= schedule_date,
                or_(
                    ShiftAssignment.effective_to
                    .is_(None),
                    ShiftAssignment.effective_to
                    >= schedule_date,
                ),
            )
            .order_by(
                ShiftAssignment.effective_from
                .desc(),
                ShiftAssignment.id.desc(),
            )
            .limit(1)
        )

        return self.db.execute(
            statement
        ).scalar_one_or_none()

    def list_assignments_between(
        self,
        *,
        start_date: date,
        end_date: date,
        user_ids: list[int] | None = None,
    ) -> list[ShiftAssignment]:
        """Load active assignments intersecting a date range."""

        statement = (
            self._assignments()
            .where(
                ShiftAssignment.is_active
                .is_(True),
                ShiftAssignment.effective_from
                <= end_date,
                or_(
                    ShiftAssignment.effective_to
                    .is_(None),
                    ShiftAssignment.effective_to
                    >= start_date,
                ),
            )
        )

        if user_ids is not None:
            if not user_ids:
                return []

            statement = statement.where(
                ShiftAssignment.user_id
                .in_(
                    user_ids
                )
            )

        statement = statement.order_by(
            ShiftAssignment.user_id.asc(),
            ShiftAssignment.effective_from.asc(),
            ShiftAssignment.id.asc(),
        )

        return list(
            self.db.execute(
                statement
            )
            .scalars()
            .all()
        )

    def list_user_assignments(
        self,
        user_id: int,
    ) -> list[ShiftAssignment]:
        statement = (
            self._assignments()
            .where(
                ShiftAssignment.user_id
                == user_id
            )
            .order_by(
                ShiftAssignment.effective_from
                .desc(),
                ShiftAssignment.id.desc(),
            )
        )

        return list(
            self.db.execute(
                statement
            )
            .scalars()
            .all()
        )

    # ============================================================
    # Shift Day Override
    # ============================================================

    def get_override(
        self, override_id: int, *, for_update: bool = False,
    ) -> ShiftDayOverride | None:
        stmt = self._overrides().where(ShiftDayOverride.id == override_id)
        if not for_update:
            return self.db.scalar(stmt)
        user_id = self.db.scalar(stmt.with_only_columns(ShiftDayOverride.user_id))
        if user_id is None:
            return None
        self._lock_operator(user_id)
        return self.db.scalar(
            stmt.where(ShiftDayOverride.user_id == user_id).options(lazyload("*"))
            .with_for_update().execution_options(populate_existing=True)
        )

    def get_override_for_user_date(
        self,
        *,
        user_id: int,
        override_date: date,
    ) -> ShiftDayOverride | None:
        statement = (
            self._overrides()
            .where(
                ShiftDayOverride.user_id
                == user_id,
                ShiftDayOverride.override_date
                == override_date,
            )
            .limit(1)
        )

        return self.db.execute(
            statement
        ).scalar_one_or_none()

    def list_overrides(
        self,
        *,
        limit: int = 50,
        cursor_id: int | None = None,
        user_id: int | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[ShiftDayOverride]:
        statement = self._overrides()

        if user_id is not None:
            statement = statement.where(
                ShiftDayOverride.user_id
                == user_id
            )

        if start_date is not None:
            statement = statement.where(
                ShiftDayOverride.override_date
                >= start_date
            )

        if end_date is not None:
            statement = statement.where(
                ShiftDayOverride.override_date
                <= end_date
            )

        if cursor_id is not None:
            statement = statement.where(
                ShiftDayOverride.id
                < cursor_id
            )

        statement = (
            statement
            .order_by(
                ShiftDayOverride.id.desc()
            )
            .limit(
                limit
            )
        )

        return list(
            self.db.execute(
                statement
            )
            .scalars()
            .all()
        )

    def add_override(
        self,
        override: ShiftDayOverride,
    ) -> ShiftDayOverride:
        self._lock_operator(override.user_id)
        self.db.add(
            override
        )

        self.db.flush()

        return override

    def delete_override(
        self,
        override: ShiftDayOverride,
    ) -> None:
        row = self.get_override(override.id, for_update=True)
        if row is None:
            raise AppError(404, "shift_override_not_found", "Schedule entry was not found")
        self.db.delete(row)

        self.db.flush()

    def list_overrides_between(
        self,
        *,
        start_date: date,
        end_date: date,
        user_ids: list[int] | None = None,
    ) -> list[ShiftDayOverride]:
        statement = (
            self._overrides()
            .where(
                ShiftDayOverride.override_date
                >= start_date,
                ShiftDayOverride.override_date
                <= end_date,
            )
        )

        if user_ids is not None:
            if not user_ids:
                return []

            statement = statement.where(
                ShiftDayOverride.user_id
                .in_(
                    user_ids
                )
            )

        statement = statement.order_by(
            ShiftDayOverride.user_id.asc(),
            ShiftDayOverride.override_date.asc(),
            ShiftDayOverride.id.asc(),
        )

        return list(
            self.db.execute(
                statement
            )
            .scalars()
            .all()
        )

    # ============================================================
    # User / Operator Lookup
    # ============================================================

    def get_user(self, user_id: int, *, for_update: bool = False) -> User | None:
        if for_update:
            return self._lock_operator(user_id)
        return self.db.scalar(select(User).where(
            User.id == user_id, User.id.in_(self._operator_ids())
        ))

    def _users(self) -> Select[tuple[User]]:
        return select(User).where(User.id.in_(self._operator_ids())).order_by(
            User.full_name.asc(), User.employee_no.asc(), User.id.asc(),
        )

    def list_active_users(self) -> list[User]:
        """Include eligible operators who have no schedule yet."""
        return list(self.db.scalars(self._users()))

    def list_users_by_ids(self, user_ids: list[int]) -> list[User]:
        if not user_ids:
            return []
        return list(self.db.scalars(self._users().where(User.id.in_(user_ids))))

    def list_users_with_assignment_between(
        self, *, start_date: date, end_date: date,
    ) -> list[User]:
        """Include each visible operator once for intersecting active assignments."""
        assigned = select(ShiftAssignment.id).where(
            ShiftAssignment.user_id == User.id,
            ShiftAssignment.is_active.is_(True),
            ShiftAssignment.effective_from <= end_date,
            or_(ShiftAssignment.effective_to.is_(None),
                ShiftAssignment.effective_to >= start_date),
        ).exists()
        return list(self.db.scalars(self._users().where(assigned)))

    # ============================================================
    # Transaction Helpers
    # ============================================================

    def flush(
        self,
    ) -> None:
        self.db.flush()

    def commit(
        self,
    ) -> None:
        self.db.commit()

    def refresh(
        self,
        instance: object,
    ) -> None:
        self.db.refresh(
            instance
        )
