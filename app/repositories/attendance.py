"""Attendance persistence operations."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.active_attendance import ActiveAttendance
from app.models.attendance import Attendance


# ============================================================
# Business-Date Helpers
# ============================================================


def _business_timezone() -> ZoneInfo:
    """
    Return the configured attendance business timezone.

    Attendance timestamps are stored in UTC, while attendance days
    are grouped according to BUSINESS_TIMEZONE.

    Normally:

        Australia/Sydney
    """

    try:
        return ZoneInfo(
            settings.business_timezone
        )
    except Exception as exc:
        raise RuntimeError(
            "Invalid BUSINESS_TIMEZONE: "
            f"{settings.business_timezone}"
        ) from exc


def _as_utc_aware(
    value: datetime,
) -> datetime:
    """
    Convert a database datetime into timezone-aware UTC.

    MySQL DATETIME and SQLite test values are normally returned
    without timezone information.
    """

    if value.tzinfo is None:
        return value.replace(
            tzinfo=timezone.utc
        )

    return value.astimezone(
        timezone.utc
    )


def _to_business_date(
    value: datetime,
) -> date:
    """
    Convert a stored UTC datetime to its configured business date.

    Example:

        UTC:
            2026-08-13 14:30

        Australia/Sydney:
            2026-08-14 00:30

        Business date:
            2026-08-14
    """

    return (
        _as_utc_aware(value)
        .astimezone(
            _business_timezone()
        )
        .date()
    )


def _business_date_start_utc(
    value: date,
) -> datetime:
    """
    Convert the start of a business date into the UTC-naive format
    used by the database.

    This is used for attendance-history cursor filtering.

    Example:

        before_date=2026-08-14

    means:

        return business dates earlier than 14 August 2026.

    The corresponding Sydney midnight boundary is converted to UTC
    before being applied to check_in_at.
    """

    business_start = datetime.combine(
        value,
        time.min,
        tzinfo=_business_timezone(),
    )

    return (
        business_start
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )


def _business_date_range_utc(
    value: date,
) -> tuple[datetime, datetime]:
    """
    Return the exact UTC-naive database boundaries for one configured
    business date.

    Example:

        business_date:
            2026-08-14

        BUSINESS_TIMEZONE:
            Australia/Sydney

    Returns:

        start_at:
            Sydney 14 Aug 00:00 converted to UTC

        end_at:
            Sydney 15 Aug 00:00 converted to UTC

    The end boundary is exclusive:

        check_in_at >= start_at
        check_in_at < end_at

    Calculating both boundaries independently through ZoneInfo also
    keeps the range correct across daylight-saving transitions.
    """

    start_at = _business_date_start_utc(
        value
    )

    end_at = _business_date_start_utc(
        value
        + timedelta(days=1)
    )

    return (
        start_at,
        end_at,
    )


class AttendanceRepository:
    """
    Persistence layer for employee attendance.

    Responsibilities:
    - Active attendance lookup
    - Attendance session lookup
    - Attendance session creation
    - Active attendance deletion
    - Missing Clock Out support
    - Admin manual Clock Out support
    - Attendance overlap validation
    - Existing cursor-based attendance listing
    - Business-day attendance history
    - Attendance session retrieval for a specific business day
    - Admin dashboard business-day attendance queries

    Important:
    Every Clock In -> Clock Out pair remains a separate Attendance row.

    Example:

        08:00 -> 08:30 = attendance row #1
        08:45 -> 09:20 = attendance row #2
        09:30 -> 10:15 = attendance row #3

    If an employee forgets to Clock Out, the original attendance row
    remains permanently stored.

    It may later become:

        missing_clock_out

    and its ActiveAttendance link is removed so the employee can
    Clock In on the next business day.

    An administrator may later provide the correct Clock Out time.
    """

    def __init__(
        self,
        db: Session,
    ) -> None:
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
        database transaction.
        """

        stmt = select(
            ActiveAttendance
        ).where(
            ActiveAttendance.user_id
            == user_id
        )

        if for_update:
            stmt = stmt.with_for_update()

        return self.db.scalar(
            stmt
        )

    def get_active_link_by_attendance_id(
        self,
        attendance_id: int,
        *,
        for_update: bool = False,
    ) -> ActiveAttendance | None:
        """
        Return an ActiveAttendance link by attendance ID.

        Used by administrator Clock Out operations.

        If an administrator manually Clocks Out an employee who is
        currently active, the corresponding ActiveAttendance pointer
        must be removed immediately.
        """

        stmt = select(
            ActiveAttendance
        ).where(
            ActiveAttendance.attendance_id
            == attendance_id
        )

        if for_update:
            stmt = stmt.with_for_update()

        return self.db.scalar(
            stmt
        )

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
        Return one attendance session by primary key.

        When for_update=True, the attendance row is locked for
        the current transaction.
        """

        stmt = select(
            Attendance
        ).where(
            Attendance.id
            == attendance_id
        )

        if for_update:
            stmt = stmt.with_for_update()

        return self.db.scalar(
            stmt
        )

    # ============================================================
    # Create Attendance Session
    # ============================================================

    def create_session(
        self,
        attendance: Attendance,
    ) -> Attendance:
        """
        Create a new attendance session and ActiveAttendance link.

        Every successful Clock In creates:

        1. A permanent Attendance row.
        2. An ActiveAttendance row.

        ActiveAttendance is removed after:

        - normal Clock Out,
        - previous-day Missing Clock Out rollover, or
        - administrator manual Clock Out.

        Attendance history itself is never deleted.
        """

        self.db.add(
            attendance
        )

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
        Remove an employee's current active-attendance pointer.

        The permanent Attendance record remains unchanged unless the
        calling service explicitly updates it.
        """

        self.db.delete(
            link
        )

        self.db.flush()

    def delete_active_link_for_attendance(
        self,
        attendance_id: int,
    ) -> bool:
        """
        Remove an active link for a specific attendance session.

        Returns True when a link existed and was removed.
        """

        link = (
            self.get_active_link_by_attendance_id(
                attendance_id,
                for_update=True,
            )
        )

        if link is None:
            return False

        self.delete_active_link(
            link
        )

        return True

    # ============================================================
    # Attendance Overlap Validation
    # ============================================================

    def has_overlapping_session(
        self,
        *,
        user_id: int,
        start_at: datetime,
        end_at: datetime,
        exclude_attendance_id: int | None = None,
    ) -> bool:
        """
        Check whether a proposed attendance interval overlaps another
        attendance session for the same employee.

        Primarily used when an administrator manually provides a
        Clock Out time.

        Overlap rule:

            existing.check_in_at < proposed_end

        AND

            existing.check_out_at IS NULL
            OR existing.check_out_at > proposed_start
        """

        if end_at <= start_at:
            return True

        stmt = (
            select(
                Attendance.id
            )
            .where(
                Attendance.user_id
                == user_id,
                Attendance.check_in_at
                < end_at,
                or_(
                    Attendance.check_out_at.is_(
                        None
                    ),
                    Attendance.check_out_at
                    > start_at,
                ),
            )
            .limit(1)
        )

        if (
            exclude_attendance_id
            is not None
        ):
            stmt = stmt.where(
                Attendance.id
                != exclude_attendance_id
            )

        return (
            self.db.scalar(stmt)
            is not None
        )

    def get_next_session(
        self,
        *,
        user_id: int,
        after_check_in_at: datetime,
        exclude_attendance_id: int | None = None,
    ) -> Attendance | None:
        """
        Return the employee's next attendance session after a given
        Clock In datetime.

        Useful when validating an administrator correction.

        A corrected Clock Out must not extend into the employee's
        next attendance session.
        """

        stmt = (
            select(
                Attendance
            )
            .where(
                Attendance.user_id
                == user_id,
                Attendance.check_in_at
                > after_check_in_at,
            )
            .order_by(
                Attendance.check_in_at.asc(),
                Attendance.id.asc(),
            )
            .limit(1)
        )

        if (
            exclude_attendance_id
            is not None
        ):
            stmt = stmt.where(
                Attendance.id
                != exclude_attendance_id
            )

        return self.db.scalar(
            stmt
        )

    def get_previous_session(
        self,
        *,
        user_id: int,
        before_check_in_at: datetime,
        exclude_attendance_id: int | None = None,
    ) -> Attendance | None:
        """
        Return the attendance session immediately before the supplied
        Clock In datetime.
        """

        stmt = (
            select(
                Attendance
            )
            .where(
                Attendance.user_id
                == user_id,
                Attendance.check_in_at
                < before_check_in_at,
            )
            .order_by(
                Attendance.check_in_at.desc(),
                Attendance.id.desc(),
            )
            .limit(1)
        )

        if (
            exclude_attendance_id
            is not None
        ):
            stmt = stmt.where(
                Attendance.id
                != exclude_attendance_id
            )

        return self.db.scalar(
            stmt
        )

    # ============================================================
    # Missing Clock Out
    # ============================================================

    def list_missing_clock_out(
        self,
        *,
        cursor_id: int | None,
        limit: int,
        user_id: int | None = None,
    ) -> list[Attendance]:
        """
        Return unresolved Missing Clock Out attendance records.

        Required state:

            status = missing_clock_out
            check_out_at = NULL
        """

        stmt = select(
            Attendance
        ).where(
            Attendance.status
            == "missing_clock_out",
            Attendance.check_out_at.is_(
                None
            ),
        )

        if user_id is not None:
            stmt = stmt.where(
                Attendance.user_id
                == user_id
            )

        if cursor_id is not None:
            stmt = stmt.where(
                Attendance.id
                < cursor_id
            )

        stmt = (
            stmt
            .order_by(
                Attendance.id.desc()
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

    def count_missing_clock_out_for_user(
        self,
        *,
        user_id: int,
    ) -> int:
        """
        Return unresolved Missing Clock Out count for an employee.

        Used for:
        - employee warnings,
        - admin indicators,
        - attendance summaries.
        """

        stmt = select(
            Attendance.id
        ).where(
            Attendance.user_id
            == user_id,
            Attendance.status
            == "missing_clock_out",
            Attendance.check_out_at.is_(
                None
            ),
        )

        return len(
            self.db.scalars(
                stmt
            ).all()
        )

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
        Existing cursor-based raw attendance history.

        Pagination is by individual Attendance row.

        This method is retained for backwards compatibility.
        """

        stmt = select(
            Attendance
        ).where(
            Attendance.user_id
            == user_id
        )

        if cursor_id is not None:
            stmt = stmt.where(
                Attendance.id
                < cursor_id
            )

        stmt = (
            stmt
            .order_by(
                Attendance.id.desc()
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
        Return distinct BUSINESS dates for an employee.

        This implementation intentionally does NOT use:

            CAST(check_in_at AS DATE)

        because:

        1. SQLite and MySQL handle datetime-to-date casting
           differently.

        2. SQLite's SQLAlchemy Date processor can fail with:

               TypeError:
               fromisoformat: argument must be str

        3. More importantly, the database stores UTC timestamps while
           attendance history must be grouped using BUSINESS_TIMEZONE.

        Example:

            UTC:
                2026-08-13 14:30

            Australia/Sydney:
                2026-08-14 00:30

        This attendance belongs to business date:

            2026-08-14

        not:

            2026-08-13


        Pagination
        ----------

        limit=10 means 10 unique BUSINESS DAYS.

        This method uses keyset pagination internally rather than
        loading the employee's entire attendance history.

        It reads attendance timestamps in descending order until the
        requested number of unique business dates has been found.
        """

        if limit <= 0:
            return []

        # --------------------------------------------------------
        # Internal scan size.
        #
        # An employee may Clock In/Out several times per day, so we
        # fetch more rows than requested business days.
        #
        # The query remains bounded and continues using keyset
        # pagination if additional rows are required.
        # --------------------------------------------------------

        batch_size = max(
            100,
            min(
                limit * 20,
                1000,
            ),
        )

        result: list[date] = []

        seen_dates: set[date] = set()

        cursor_check_in_at: datetime | None = None
        cursor_id: int | None = None

        # --------------------------------------------------------
        # Convert before_date into the exact UTC boundary of the
        # business day.
        #
        # This lets the database use:
        #
        #     user_id + check_in_at
        #
        # rather than applying a SQL function to every row.
        # --------------------------------------------------------

        before_utc = (
            _business_date_start_utc(
                before_date
            )
            if before_date is not None
            else None
        )

        while len(result) < limit:
            stmt = (
                select(
                    Attendance.check_in_at,
                    Attendance.id,
                )
                .where(
                    Attendance.user_id
                    == user_id
                )
            )

            if before_utc is not None:
                stmt = stmt.where(
                    Attendance.check_in_at
                    < before_utc
                )

            # ----------------------------------------------------
            # Keyset cursor for subsequent internal batches.
            #
            # Ordering by both timestamp and ID makes pagination
            # deterministic even if two records have exactly the
            # same Clock In timestamp.
            # ----------------------------------------------------

            if (
                cursor_check_in_at
                is not None
                and cursor_id is not None
            ):
                stmt = stmt.where(
                    or_(
                        Attendance.check_in_at
                        < cursor_check_in_at,
                        and_(
                            Attendance.check_in_at
                            == cursor_check_in_at,
                            Attendance.id
                            < cursor_id,
                        ),
                    )
                )

            stmt = (
                stmt
                .order_by(
                    Attendance.check_in_at.desc(),
                    Attendance.id.desc(),
                )
                .limit(
                    batch_size
                )
            )

            rows = self.db.execute(
                stmt
            ).all()

            if not rows:
                break

            for (
                check_in_at,
                attendance_id,
            ) in rows:
                if check_in_at is None:
                    continue

                business_date = (
                    _to_business_date(
                        check_in_at
                    )
                )

                # Defensive check.
                #
                # before_utc already performs this filtering at the
                # database level, but keeping this ensures business
                # date semantics remain correct.
                if (
                    before_date is not None
                    and business_date >= before_date
                ):
                    continue

                if (
                    business_date
                    in seen_dates
                ):
                    continue

                seen_dates.add(
                    business_date
                )

                result.append(
                    business_date
                )

                if len(result) >= limit:
                    break

            if len(result) >= limit:
                break

            # ----------------------------------------------------
            # No more rows exist when the database returned fewer
            # than the requested batch size.
            # ----------------------------------------------------

            if len(rows) < batch_size:
                break

            last_row = rows[-1]

            cursor_check_in_at = (
                last_row[0]
            )

            cursor_id = (
                last_row[1]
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
        Return every employee attendance session whose Clock In is
        inside the supplied UTC datetime range.

        The service layer calculates start_at and end_at according
        to BUSINESS_TIMEZONE.

        Range:

            check_in_at >= start_at
            check_in_at < end_at

        Sessions are returned oldest-first.
        """

        stmt = (
            select(
                Attendance
            )
            .where(
                Attendance.user_id
                == user_id,
                Attendance.check_in_at
                >= start_at,
                Attendance.check_in_at
                < end_at,
            )
            .order_by(
                Attendance.check_in_at.asc(),
                Attendance.id.asc(),
            )
        )

        return list(
            self.db.scalars(
                stmt
            )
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

        Useful for:
        - daily reports,
        - weekly reports,
        - monthly reports,
        - payroll calculations,
        - admin reports,
        - attendance exports.
        """

        stmt = (
            select(
                Attendance
            )
            .where(
                Attendance.user_id
                == user_id,
                Attendance.check_in_at
                >= start_at,
                Attendance.check_in_at
                < end_at,
            )
            .order_by(
                Attendance.check_in_at.asc(),
                Attendance.id.asc(),
            )
        )

        return list(
            self.db.scalars(
                stmt
            )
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
        """

        stmt = (
            select(
                Attendance
            )
            .where(
                Attendance.user_id
                == user_id
            )
            .order_by(
                Attendance.id.desc()
            )
            .limit(1)
        )

        return self.db.scalar(
            stmt
        )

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
        Administrator attendance listing.

        Supported status filters include:

            checked_in
            checked_out
            missing_clock_out
        """

        stmt = select(
            Attendance
        )

        if cursor_id is not None:
            stmt = stmt.where(
                Attendance.id
                < cursor_id
            )

        if status:
            stmt = stmt.where(
                Attendance.status
                == status
            )

        stmt = (
            stmt
            .order_by(
                Attendance.id.desc()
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
    # Admin Dashboard - Users Who Checked In On Business Day
    # ============================================================

    def list_user_ids_checked_in_on_business_day(
        self,
        *,
        business_date: date,
    ) -> list[int]:
        """
        Return distinct user IDs that recorded at least one Clock In
        during the supplied BUSINESS date.

        Important:

        This does NOT mean the employee is still currently Clocked In.

        Example:

            08:00 Clock In
            12:00 Clock Out

        The employee is still included because they successfully
        Clocked In during that business day.

        This is used for the dashboard KPI:

            Clocked In Today

        The admin dashboard can later intersect these IDs with active
        employee accounts so Admin/Operator accounts are not counted
        as employees if those roles ever use attendance.

        The query runs as DISTINCT user_id in SQL. It does not load
        complete Attendance rows.
        """

        start_at, end_at = (
            _business_date_range_utc(
                business_date
            )
        )

        stmt = (
            select(
                Attendance.user_id
            )
            .where(
                Attendance.check_in_at
                >= start_at,
                Attendance.check_in_at
                < end_at,
            )
            .distinct()
            .order_by(
                Attendance.user_id.asc()
            )
        )

        return [
            int(user_id)
            for user_id in self.db.scalars(
                stmt
            ).all()
        ]

    def count_users_checked_in_on_business_day(
        self,
        *,
        business_date: date,
    ) -> int:
        """
        Count distinct users that recorded at least one Clock In
        during the supplied BUSINESS date.

        This is a database COUNT(DISTINCT user_id), so the repository
        does not need to read all attendance records into Python.

        This method is intentionally role-neutral.

        For the final Admin Dashboard employee KPI, the API layer will
        use the active employee population so only employee accounts
        are included.
        """

        start_at, end_at = (
            _business_date_range_utc(
                business_date
            )
        )

        stmt = select(
            func.count(
                func.distinct(
                    Attendance.user_id
                )
            )
        ).where(
            Attendance.check_in_at
            >= start_at,
            Attendance.check_in_at
            < end_at,
        )

        return int(
            self.db.scalar(
                stmt
            )
            or 0
        )

    # ============================================================
    # Admin Dashboard - Currently Active Attendance
    # ============================================================

    def list_active_on_business_day(
        self,
        *,
        business_date: date,
    ) -> list[Attendance]:
        """
        Return attendance sessions that are CURRENTLY active and whose
        Clock In belongs to the supplied BUSINESS date.

        ActiveAttendance is used as the source of truth for an active
        session.

        Required state:

            ActiveAttendance pointer exists
            Attendance.status = checked_in
            Attendance.check_out_at IS NULL
            check_in_at belongs to business_date

        This prevents:

        - completed sessions from appearing in the live dashboard,
        - missing_clock_out sessions from appearing as active,
        - historical sessions from appearing in today's live table.

        Each employee has at most one ActiveAttendance pointer, so the
        returned rows are suitable for the dashboard's live timer
        table.

        The Flutter app can calculate:

            current server snapshot
            -
            attendance.check_in_at

        and then increase the displayed duration every second.

        No attendance duration is written or modified here.
        """

        start_at, end_at = (
            _business_date_range_utc(
                business_date
            )
        )

        stmt = (
            select(
                Attendance
            )
            .join(
                ActiveAttendance,
                ActiveAttendance.attendance_id
                == Attendance.id,
            )
            .where(
                Attendance.check_in_at
                >= start_at,
                Attendance.check_in_at
                < end_at,
                Attendance.status
                == "checked_in",
                Attendance.check_out_at.is_(
                    None
                ),
            )
            .order_by(
                Attendance.check_in_at.asc(),
                Attendance.id.asc(),
            )
        )

        return list(
            self.db.scalars(
                stmt
            )
        )

    def count_active_on_business_day(
        self,
        *,
        business_date: date,
    ) -> int:
        """
        Return the number of currently active attendance sessions for
        the supplied BUSINESS date.

        ActiveAttendance is the source of truth.

        This value is useful for the live-table header, while the
        separate "Clocked In Today" KPI can represent employees who
        recorded at least one Clock In today, including employees who
        have already Clocked Out.
        """

        start_at, end_at = (
            _business_date_range_utc(
                business_date
            )
        )

        stmt = (
            select(
                func.count(
                    Attendance.id
                )
            )
            .join(
                ActiveAttendance,
                ActiveAttendance.attendance_id
                == Attendance.id,
            )
            .where(
                Attendance.check_in_at
                >= start_at,
                Attendance.check_in_at
                < end_at,
                Attendance.status
                == "checked_in",
                Attendance.check_out_at.is_(
                    None
                ),
            )
        )

        return int(
            self.db.scalar(
                stmt
            )
            or 0
        )