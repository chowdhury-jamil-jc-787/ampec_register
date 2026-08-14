"""Attendance persistence operations."""

from datetime import date, datetime

from sqlalchemy import Date, cast, select
from sqlalchemy.orm import Session

from app.models.active_attendance import ActiveAttendance
from app.models.attendance import Attendance


class AttendanceRepository:
    """
    Persistence layer for employee attendance.

    Responsibilities:
    - Active attendance lookup
    - Attendance session lookup
    - Attendance session creation
    - Active attendance deletion
    - Existing cursor-based attendance listing
    - Day-based attendance history
    - Attendance session retrieval for a specific business day

    Important:
    Every Clock In -> Clock Out pair remains a separate Attendance row.

    Example:
        08:00 -> 08:30 = attendance row #1
        08:45 -> 09:20 = attendance row #2
        09:30 -> 10:15 = attendance row #3

    Attendance history may group these rows by date for presentation,
    but the original attendance rows are never merged or overwritten.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    # ============================================================
    # Active Attendance
    # ============================================================

    def get_active_link(
        self,
        user_id: int,
        *,
        for_update: bool = False,
    ) -> ActiveAttendance | None:
        """
        Return the employee's currently active attendance link.

        When for_update=True, the row is locked for the current
        database transaction. This is useful for preventing race
        conditions during Clock Out operations.
        """

        stmt = select(ActiveAttendance).where(
            ActiveAttendance.user_id == user_id
        )

        if for_update:
            stmt = stmt.with_for_update()

        return self.db.scalar(stmt)

    # ============================================================
    # Attendance Lookup
    # ============================================================

    def get_attendance(
        self,
        attendance_id: int,
        *,
        for_update: bool = False,
    ) -> Attendance | None:
        """
        Return a single attendance session by primary key.

        When for_update=True, the attendance row is locked for
        the current transaction.
        """

        stmt = select(Attendance).where(
            Attendance.id == attendance_id
        )

        if for_update:
            stmt = stmt.with_for_update()

        return self.db.scalar(stmt)

    # ============================================================
    # Create Attendance Session
    # ============================================================

    def create_session(
        self,
        attendance: Attendance,
    ) -> Attendance:
        """
        Create a new attendance session and active-attendance link.

        Every new Clock In creates:
        1. A permanent Attendance row.
        2. An ActiveAttendance row pointing to that attendance.

        The ActiveAttendance record is removed when Clock Out
        completes, while the Attendance record remains permanently
        in attendance history.
        """

        self.db.add(attendance)
        self.db.flush()

        self.db.add(
            ActiveAttendance(
                user_id=attendance.user_id,
                attendance_id=attendance.id,
            )
        )

        self.db.flush()

        return attendance

    # ============================================================
    # Delete Active Attendance
    # ============================================================

    def delete_active_link(
        self,
        link: ActiveAttendance,
    ) -> None:
        """
        Remove the employee's active-attendance marker.

        This is normally called after the corresponding attendance
        row has successfully received its Clock Out information.
        """

        self.db.delete(link)
        self.db.flush()

    # ============================================================
    # Existing Employee Attendance History
    # ============================================================

    def list_for_user(
        self,
        *,
        user_id: int,
        cursor_id: int | None,
        limit: int,
    ) -> list[Attendance]:
        """
        Existing cursor-based attendance history.

        This method is intentionally preserved so any existing API
        or service depending on it continues to work.

        Pagination here is by individual attendance session.
        """

        stmt = select(Attendance).where(
            Attendance.user_id == user_id
        )

        if cursor_id is not None:
            stmt = stmt.where(
                Attendance.id < cursor_id
            )

        stmt = (
            stmt
            .order_by(Attendance.id.desc())
            .limit(limit)
        )

        return list(self.db.scalars(stmt))

    # ============================================================
    # Day-Based Attendance History
    # ============================================================

    def list_history_days(
        self,
        *,
        user_id: int,
        before_date: date | None,
        limit: int,
    ) -> list[date]:
        """
        Return distinct attendance dates for an employee.

        This supports professional attendance-history pagination
        where pagination represents DAYS rather than raw attendance
        rows.

        Example:

            limit=10

        means:

            10 attendance days

        NOT:

            10 Clock In / Clock Out sessions.

        Example result:

            [
                date(2026, 8, 14),
                date(2026, 8, 13),
                date(2026, 8, 12),
            ]

        before_date acts as the cursor.

        Example:

            before_date=2026-08-12

        returns attendance days older than 12 August 2026.

        Note:
        The service layer remains responsible for business-timezone
        presentation and for calculating the exact UTC/local datetime
        boundaries when loading sessions for an individual day.
        """

        if limit <= 0:
            return []

        attendance_date = cast(
            Attendance.check_in_at,
            Date,
        )

        stmt = (
            select(
                attendance_date.label("attendance_date")
            )
            .where(
                Attendance.user_id == user_id
            )
        )

        if before_date is not None:
            stmt = stmt.where(
                attendance_date < before_date
            )

        stmt = (
            stmt
            .group_by(attendance_date)
            .order_by(attendance_date.desc())
            .limit(limit)
        )

        values = self.db.scalars(stmt).all()

        result: list[date] = []

        for value in values:
            if value is None:
                continue

            if isinstance(value, datetime):
                result.append(value.date())
                continue

            if isinstance(value, date):
                result.append(value)
                continue

            # Defensive fallback for DB drivers that return DATE
            # values as ISO-formatted strings.
            result.append(
                date.fromisoformat(str(value))
            )

        return result

    # ============================================================
    # Sessions For One Business Day
    # ============================================================

    def get_sessions_for_day(
        self,
        *,
        user_id: int,
        start_at: datetime,
        end_at: datetime,
    ) -> list[Attendance]:
        """
        Return every attendance session for one employee within
        a specific datetime range.

        The service layer should calculate start_at and end_at
        according to BUSINESS_TIMEZONE.

        The range is intentionally:

            check_in_at >= start_at
            check_in_at < end_at

        instead of using SQL DATE(check_in_at).

        This allows MySQL to make better use of an index such as:

            (user_id, check_in_at)

        and avoids overlapping midnight boundaries.

        Sessions are returned oldest-first so the mobile application
        can display the day's timeline naturally.

        Example:

            08:01 -> 08:35
            08:42 -> 09:15
            09:27 -> 10:05
        """

        stmt = (
            select(Attendance)
            .where(
                Attendance.user_id == user_id,
                Attendance.check_in_at >= start_at,
                Attendance.check_in_at < end_at,
            )
            .order_by(
                Attendance.check_in_at.asc(),
                Attendance.id.asc(),
            )
        )

        return list(
            self.db.scalars(stmt)
        )

    # ============================================================
    # Attendance Range
    # ============================================================

    def list_for_user_range(
        self,
        *,
        user_id: int,
        start_at: datetime,
        end_at: datetime,
    ) -> list[Attendance]:
        """
        Return employee attendance sessions within a datetime range.

        This reusable method is useful for:
        - Daily reports
        - Weekly reports
        - Monthly reports
        - Payroll calculations
        - Admin reporting
        - Attendance exports
        """

        stmt = (
            select(Attendance)
            .where(
                Attendance.user_id == user_id,
                Attendance.check_in_at >= start_at,
                Attendance.check_in_at < end_at,
            )
            .order_by(
                Attendance.check_in_at.asc(),
                Attendance.id.asc(),
            )
        )

        return list(
            self.db.scalars(stmt)
        )

    # ============================================================
    # Latest Employee Attendance
    # ============================================================

    def get_latest_for_user(
        self,
        *,
        user_id: int,
    ) -> Attendance | None:
        """
        Return the employee's most recent attendance session.

        Useful for:
        - Attendance status displays
        - Dashboard summaries
        - Recent activity
        - Diagnostics
        """

        stmt = (
            select(Attendance)
            .where(
                Attendance.user_id == user_id
            )
            .order_by(
                Attendance.id.desc()
            )
            .limit(1)
        )

        return self.db.scalar(stmt)

    # ============================================================
    # Admin Attendance History
    # ============================================================

    def list_all(
        self,
        *,
        cursor_id: int | None,
        limit: int,
        status: str | None = None,
    ) -> list[Attendance]:
        """
        Existing administrator attendance listing.

        This method remains unchanged in behavior so existing admin
        APIs continue working normally.
        """

        stmt = select(Attendance)

        if cursor_id is not None:
            stmt = stmt.where(
                Attendance.id < cursor_id
            )

        if status:
            stmt = stmt.where(
                Attendance.status == status
            )

        stmt = (
            stmt
            .order_by(Attendance.id.desc())
            .limit(limit)
        )

        return list(
            self.db.scalars(stmt)
        )