"""User persistence operations."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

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
    # Admin Dashboard - Total Active Employees
    # ============================================================

    def count_active_employees(
        self,
    ) -> int:
        """
        Return the total number of ACTIVE employee accounts.

        Dashboard KPI:

            Total Employees

        Required state:

            role = employee
            is_active = True

        Admin and Operator accounts are deliberately excluded.

        This is a SQL COUNT query and does not load User rows into
        application memory.
        """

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

    # ============================================================
    # Admin Dashboard - Active Employees From IDs
    # ============================================================

    def count_active_employees_by_ids(
        self,
        *,
        user_ids: list[int],
    ) -> int:
        """
        Count active employee accounts contained in the supplied user
        IDs.

        This is useful after AttendanceRepository returns distinct
        users who recorded a Clock In during today's BUSINESS date.

        Example:

            Attendance user IDs:
                [1, 2, 5, 8]

        If user 1 is Admin and user 5 is inactive:

            counted employee IDs:
                [2, 8]

        This keeps the dashboard KPI strictly employee-only.

        An empty input returns 0 without executing an unnecessary IN
        query.
        """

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

    # ============================================================
    # Admin Dashboard - Employee Details By IDs
    # ============================================================

    def list_active_employees_by_ids(
        self,
        *,
        user_ids: list[int],
    ) -> list[User]:
        """
        Return active employee accounts matching the supplied IDs.

        Used by the dashboard live Clocked In table so the API can
        combine:

            Attendance:
                attendance_id
                check_in_at
                status

        with:

            User:
                employee_no
                full_name
                username

        Only the required employee rows are retrieved.

        Admin, Operator and inactive accounts are excluded.
        """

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

    # ============================================================
    # Admin Dashboard - Active Employee IDs
    # ============================================================

    def list_active_employee_ids(
        self,
    ) -> list[int]:
        """
        Return IDs for every currently active employee account.

        This helper is available for dashboard/report workflows that
        need the active employee population without loading complete
        User models.

        Normal dashboard KPI calculations should prefer:

            count_active_employees()

        because a COUNT query is cheaper when IDs are not required.
        """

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