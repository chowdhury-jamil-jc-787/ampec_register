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

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.models.shift import Shift
from app.models.shift_assignment import ShiftAssignment
from app.models.shift_day_override import ShiftDayOverride
from app.models.user import User


class ShiftRepository:
    """Database operations for Shift Management."""

    def __init__(
        self,
        db: Session,
    ) -> None:
        self.db = db

    # ============================================================
    # Shift
    # ============================================================

    def get_shift(
        self,
        shift_id: int,
    ) -> Shift | None:
        return self.db.get(
            Shift,
            shift_id,
        )

    def get_shift_by_code(
        self,
        code: str,
    ) -> Shift | None:
        statement = (
            select(Shift)
            .where(
                Shift.code == code,
            )
            .limit(1)
        )

        return self.db.execute(
            statement
        ).scalar_one_or_none()

    def list_shifts(
        self,
        *,
        limit: int = 50,
        cursor_id: int | None = None,
        active: bool | None = None,
    ) -> list[Shift]:
        statement = select(
            Shift
        )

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
        self.db.add(
            shift
        )

        self.db.flush()

        return shift

    def delete_shift(
        self,
        shift: Shift,
    ) -> None:
        self.db.delete(
            shift
        )

        self.db.flush()

    def count_assignments_for_shift(
        self,
        shift_id: int,
    ) -> int:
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
        self,
        assignment_id: int,
    ) -> ShiftAssignment | None:
        return self.db.get(
            ShiftAssignment,
            assignment_id,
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
        statement = select(
            ShiftAssignment
        )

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
        self.db.add(
            assignment
        )

        self.db.flush()

        return assignment

    def delete_assignment(
        self,
        assignment: ShiftAssignment,
    ) -> None:
        self.db.delete(
            assignment
        )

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

        statement = (
            select(
                ShiftAssignment.id
            )
            .where(
                ShiftAssignment.user_id
                == user_id,
                ShiftAssignment.is_active
                .is_(True),
            )
        )

        if effective_to is None:
            # ----------------------------------------------------
            # New assignment continues indefinitely.
            #
            # Any existing active assignment that has no end date
            # or ends on/after the new start date overlaps.
            # ----------------------------------------------------

            statement = statement.where(
                or_(
                    ShiftAssignment.effective_to
                    .is_(None),
                    ShiftAssignment.effective_to
                    >= effective_from,
                )
            )

        else:
            # ----------------------------------------------------
            # Standard inclusive date-range overlap:
            #
            # existing.start <= new.end
            #
            # AND
            #
            # (
            #   existing.end IS NULL
            #   OR
            #   existing.end >= new.start
            # )
            # ----------------------------------------------------

            statement = statement.where(
                ShiftAssignment.effective_from
                <= effective_to,
                or_(
                    ShiftAssignment.effective_to
                    .is_(None),
                    ShiftAssignment.effective_to
                    >= effective_from,
                ),
            )

        if exclude_assignment_id is not None:
            statement = statement.where(
                ShiftAssignment.id
                != exclude_assignment_id
            )

        statement = statement.limit(
            1
        )

        return (
            self.db.execute(
                statement
            ).scalar_one_or_none()
            is not None
        )

    def find_assignment_for_user_date(
        self,
        *,
        user_id: int,
        schedule_date: date,
    ) -> ShiftAssignment | None:
        """Find the active assignment covering one date."""

        statement = (
            select(
                ShiftAssignment
            )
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
            select(
                ShiftAssignment
            )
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
            select(
                ShiftAssignment
            )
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
        self,
        override_id: int,
    ) -> ShiftDayOverride | None:
        return self.db.get(
            ShiftDayOverride,
            override_id,
        )

    def get_override_for_user_date(
        self,
        *,
        user_id: int,
        override_date: date,
    ) -> ShiftDayOverride | None:
        statement = (
            select(
                ShiftDayOverride
            )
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
        statement = select(
            ShiftDayOverride
        )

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
        self.db.add(
            override
        )

        self.db.flush()

        return override

    def delete_override(
        self,
        override: ShiftDayOverride,
    ) -> None:
        self.db.delete(
            override
        )

        self.db.flush()

    def list_overrides_between(
        self,
        *,
        start_date: date,
        end_date: date,
        user_ids: list[int] | None = None,
    ) -> list[ShiftDayOverride]:
        statement = (
            select(
                ShiftDayOverride
            )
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

    def get_user(
        self,
        user_id: int,
    ) -> User | None:
        return self.db.get(
            User,
            user_id,
        )

    def list_active_users(
        self,
    ) -> list[User]:
        """Return all currently active users.

        We intentionally do NOT filter using role="operator" here.

        In Ampec Register, role is an authorization role and position
        is the employee's job title. Therefore a production operator
        may still have role="employee".

        The service layer can decide which employees should appear in
        the roster.
        """

        statement = (
            select(
                User
            )
            .where(
                User.is_active.is_(True)
            )
            .order_by(
                User.full_name.asc(),
                User.employee_no.asc(),
                User.id.asc(),
            )
        )

        return list(
            self.db.execute(
                statement
            )
            .scalars()
            .all()
        )

    def list_users_by_ids(
        self,
        user_ids: list[int],
    ) -> list[User]:
        if not user_ids:
            return []

        statement = (
            select(
                User
            )
            .where(
                User.id.in_(
                    user_ids
                )
            )
            .order_by(
                User.full_name.asc(),
                User.employee_no.asc(),
                User.id.asc(),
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
    # Weekly Roster User Discovery
    # ============================================================

    def list_users_with_assignment_between(
        self,
        *,
        start_date: date,
        end_date: date,
    ) -> list[User]:
        """Return active users with a shift assignment in the week.

        This is safer than filtering by User.role == "operator"
        because role controls authorization, not employee job title.
        """

        statement = (
            select(
                User
            )
            .join(
                ShiftAssignment,
                ShiftAssignment.user_id
                == User.id,
            )
            .where(
                User.is_active.is_(True),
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
            .distinct()
            .order_by(
                User.full_name.asc(),
                User.employee_no.asc(),
                User.id.asc(),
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