
"""Attendance persistence and Sydney-based weekly timesheet queries."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.active_attendance import ActiveAttendance
from app.models.attendance import Attendance, AttendanceWeeklyRemark
<<<<<<< Updated upstream
=======


# ============================================================
# Business-Date Helpers
# ============================================================
>>>>>>> Stashed changes


def _business_timezone() -> ZoneInfo:
    """Return the configured business timezone, normally Australia/Sydney."""
    try:
        return ZoneInfo(settings.business_timezone)
    except Exception as exc:
        raise RuntimeError(f"Invalid BUSINESS_TIMEZONE: {settings.business_timezone}") from exc


def _as_utc_aware(value: datetime) -> datetime:
    """Treat naive database timestamps as UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _to_business_date(value: datetime) -> date:
    return _as_utc_aware(value).astimezone(_business_timezone()).date()


def _business_date_start_utc(value: date) -> datetime:
    """Convert local midnight to a UTC-naive database timestamp."""
    local_start = datetime.combine(value, time.min, tzinfo=_business_timezone())
    return local_start.astimezone(timezone.utc).replace(tzinfo=None)


def _business_date_range_utc(value: date) -> tuple[datetime, datetime]:
    """Use separate Sydney midnights to handle daylight-saving changes."""
    return _business_date_start_utc(value), _business_date_start_utc(value + timedelta(days=1))


class AttendanceRepository:
    """Keep every clock-in/out pair as a separate permanent attendance row."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_active_link(self, user_id: int, *, for_update: bool = False) -> ActiveAttendance | None:
        stmt = select(ActiveAttendance).where(ActiveAttendance.user_id == user_id)
        return self.db.scalar(stmt.with_for_update() if for_update else stmt)

    def get_active_link_by_attendance_id(
        self, attendance_id: int, *, for_update: bool = False,
    ) -> ActiveAttendance | None:
        stmt = select(ActiveAttendance).where(ActiveAttendance.attendance_id == attendance_id)
        return self.db.scalar(stmt.with_for_update() if for_update else stmt)

    def get_attendance(self, attendance_id: int, *, for_update: bool = False) -> Attendance | None:
        stmt = select(Attendance).where(Attendance.id == attendance_id)
        return self.db.scalar(stmt.with_for_update() if for_update else stmt)

    def create_session(self, attendance: Attendance) -> Attendance:
        self.db.add(attendance)
        self.db.flush()
        self.db.add(ActiveAttendance(user_id=attendance.user_id, attendance_id=attendance.id))
        self.db.flush()
        return attendance

    def delete_active_link(self, link: ActiveAttendance) -> None:
        self.db.delete(link)
        self.db.flush()

    def delete_active_link_for_attendance(self, attendance_id: int) -> bool:
        link = self.get_active_link_by_attendance_id(attendance_id, for_update=True)
        if link is None:
            return False
        self.delete_active_link(link)
        return True

    def has_overlapping_session(
        self, *, user_id: int, start_at: datetime, end_at: datetime,
        exclude_attendance_id: int | None = None,
    ) -> bool:
        if end_at <= start_at:
            return True
        stmt = select(Attendance.id).where(
            Attendance.user_id == user_id,
            Attendance.check_in_at < end_at,
            or_(Attendance.check_out_at.is_(None), Attendance.check_out_at > start_at),
        ).limit(1)
        if exclude_attendance_id is not None:
            stmt = stmt.where(Attendance.id != exclude_attendance_id)
        return self.db.scalar(stmt) is not None

    def get_next_session(
        self, *, user_id: int, after_check_in_at: datetime,
        exclude_attendance_id: int | None = None,
    ) -> Attendance | None:
        stmt = select(Attendance).where(
            Attendance.user_id == user_id,
            Attendance.check_in_at > after_check_in_at,
        ).order_by(Attendance.check_in_at.asc(), Attendance.id.asc()).limit(1)
        if exclude_attendance_id is not None:
            stmt = stmt.where(Attendance.id != exclude_attendance_id)
        return self.db.scalar(stmt)

    def get_previous_session(
        self, *, user_id: int, before_check_in_at: datetime,
        exclude_attendance_id: int | None = None,
    ) -> Attendance | None:
        stmt = select(Attendance).where(
            Attendance.user_id == user_id,
            Attendance.check_in_at < before_check_in_at,
        ).order_by(Attendance.check_in_at.desc(), Attendance.id.desc()).limit(1)
        if exclude_attendance_id is not None:
            stmt = stmt.where(Attendance.id != exclude_attendance_id)
        return self.db.scalar(stmt)

    def list_missing_clock_out(
        self, *, cursor_id: int | None, limit: int, user_id: int | None = None,
    ) -> list[Attendance]:
        stmt = select(Attendance).where(
            Attendance.status == "missing_clock_out",
            Attendance.check_out_at.is_(None),
        )
        if user_id is not None:
            stmt = stmt.where(Attendance.user_id == user_id)
        if cursor_id is not None:
            stmt = stmt.where(Attendance.id < cursor_id)
        return list(self.db.scalars(stmt.order_by(Attendance.id.desc()).limit(limit)))

    def count_missing_clock_out_for_user(self, *, user_id: int) -> int:
        stmt = select(Attendance.id).where(
            Attendance.user_id == user_id,
            Attendance.status == "missing_clock_out",
            Attendance.check_out_at.is_(None),
        )
        return len(self.db.scalars(stmt).all())

    def list_for_user(
        self, *, user_id: int, cursor_id: int | None, limit: int,
    ) -> list[Attendance]:
        stmt = select(Attendance).where(Attendance.user_id == user_id)
        if cursor_id is not None:
            stmt = stmt.where(Attendance.id < cursor_id)
        return list(self.db.scalars(stmt.order_by(Attendance.id.desc()).limit(limit)))

    def list_history_days(
        self, *, user_id: int, before_date: date | None, limit: int,
    ) -> list[date]:
        """Page unique Sydney dates using a timestamp+ID keyset cursor."""
        if limit <= 0:
            return []
        batch_size = max(100, min(limit * 20, 1000))
        result: list[date] = []
        seen_dates: set[date] = set()
        cursor_check_in_at: datetime | None = None
        cursor_id: int | None = None
        before_utc = _business_date_start_utc(before_date) if before_date is not None else None

        while len(result) < limit:
            stmt = select(Attendance.check_in_at, Attendance.id).where(Attendance.user_id == user_id)
            if before_utc is not None:
                stmt = stmt.where(Attendance.check_in_at < before_utc)
            if cursor_check_in_at is not None and cursor_id is not None:
                stmt = stmt.where(or_(
                    Attendance.check_in_at < cursor_check_in_at,
                    and_(Attendance.check_in_at == cursor_check_in_at, Attendance.id < cursor_id),
                ))
            rows = self.db.execute(stmt.order_by(
                Attendance.check_in_at.desc(), Attendance.id.desc(),
            ).limit(batch_size)).all()
            if not rows:
                break
            for check_in_at, attendance_id in rows:
                if check_in_at is None:
                    continue
                business_day = _to_business_date(check_in_at)
                if before_date is not None and business_day >= before_date:
                    continue
                if business_day in seen_dates:
                    continue
                seen_dates.add(business_day)
                result.append(business_day)
                if len(result) >= limit:
                    break
            if len(result) >= limit or len(rows) < batch_size:
                break
            cursor_check_in_at, cursor_id = rows[-1]
        return result

    def get_sessions_for_day(
        self, *, user_id: int, start_at: datetime, end_at: datetime,
    ) -> list[Attendance]:
        stmt = select(Attendance).where(
            Attendance.user_id == user_id,
            Attendance.check_in_at >= start_at,
            Attendance.check_in_at < end_at,
        ).order_by(Attendance.check_in_at.asc(), Attendance.id.asc())
        return list(self.db.scalars(stmt))

    def list_for_user_range(
        self, *, user_id: int, start_at: datetime, end_at: datetime,
    ) -> list[Attendance]:
        stmt = select(Attendance).where(
            Attendance.user_id == user_id,
            Attendance.check_in_at >= start_at,
            Attendance.check_in_at < end_at,
        ).order_by(Attendance.check_in_at.asc(), Attendance.id.asc())
        return list(self.db.scalars(stmt))

    def get_latest_for_user(self, *, user_id: int) -> Attendance | None:
        stmt = select(Attendance).where(Attendance.user_id == user_id).order_by(
            Attendance.id.desc(),
        ).limit(1)
        return self.db.scalar(stmt)

    def list_all(
<<<<<<< Updated upstream
        self, *, cursor_id: int | None, limit: int, status: str | None = None,
        start_date: date | None = None, end_date: date | None = None,
    ) -> list[Attendance]:
        """Admin listing; date filters are inclusive Sydney clock-in dates."""
        if start_date is not None and end_date is not None and start_date > end_date:
            raise ValueError("start_date must be on or before end_date")
        stmt = select(Attendance)
        if start_date is not None:
            stmt = stmt.where(Attendance.check_in_at >= _business_date_start_utc(start_date))
        if end_date is not None:
            stmt = stmt.where(Attendance.check_in_at < _business_date_start_utc(end_date + timedelta(days=1)))
=======
        self,
        *,
        cursor_id: int | None,
        limit: int,
        status: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[Attendance]:
        """Administrator attendance listing with optional business-date filters.

        start_date/end_date are inclusive calendar dates in BUSINESS_TIMEZONE.
        They filter by the employee's Clock In date. Both are optional, and
        existing callers that provide only cursor/limit/status behave exactly
        as before. UTC database boundaries account for Sydney DST changes.
        """

        if start_date is not None and end_date is not None and start_date > end_date:
            raise ValueError("start_date must be on or before end_date")

        stmt = select(
            Attendance
        )

        if start_date is not None:
            stmt = stmt.where(
                Attendance.check_in_at >= _business_date_start_utc(start_date)
            )

        if end_date is not None:
            stmt = stmt.where(
                Attendance.check_in_at
                < _business_date_start_utc(end_date + timedelta(days=1))
            )

>>>>>>> Stashed changes
        if cursor_id is not None:
            stmt = stmt.where(Attendance.id < cursor_id)
        if status:
            stmt = stmt.where(Attendance.status == status)
        return list(self.db.scalars(stmt.order_by(Attendance.id.desc()).limit(limit)))

    def count_clock_ins_on_business_day(self, *, business_date: date) -> int:
        start_at, end_at = _business_date_range_utc(business_date)
        stmt = select(func.count(Attendance.id)).where(
            Attendance.check_in_at >= start_at, Attendance.check_in_at < end_at,
        )
        return int(self.db.scalar(stmt) or 0)

    def count_clock_outs_on_business_day(self, *, business_date: date) -> int:
        start_at, end_at = _business_date_range_utc(business_date)
        stmt = select(func.count(Attendance.id)).where(
            Attendance.status == "checked_out",
            Attendance.check_out_at.is_not(None),
            Attendance.check_out_at >= start_at,
            Attendance.check_out_at < end_at,
        )
        return int(self.db.scalar(stmt) or 0)

    def list_sessions_clocked_in_on_business_day(self, *, business_date: date) -> list[Attendance]:
        start_at, end_at = _business_date_range_utc(business_date)
        stmt = select(Attendance).where(
            Attendance.check_in_at >= start_at, Attendance.check_in_at < end_at,
        ).order_by(Attendance.check_in_at.asc(), Attendance.id.asc())
        return list(self.db.scalars(stmt))

    def list_user_ids_checked_in_on_business_day(self, *, business_date: date) -> list[int]:
        start_at, end_at = _business_date_range_utc(business_date)
        stmt = select(Attendance.user_id).where(
            Attendance.check_in_at >= start_at, Attendance.check_in_at < end_at,
        ).distinct().order_by(Attendance.user_id.asc())
        return [int(user_id) for user_id in self.db.scalars(stmt).all()]

    def count_users_checked_in_on_business_day(self, *, business_date: date) -> int:
        start_at, end_at = _business_date_range_utc(business_date)
        stmt = select(func.count(func.distinct(Attendance.user_id))).where(
            Attendance.check_in_at >= start_at, Attendance.check_in_at < end_at,
        )
        return int(self.db.scalar(stmt) or 0)

    def list_active_on_business_day(self, *, business_date: date) -> list[Attendance]:
        start_at, end_at = _business_date_range_utc(business_date)
        stmt = select(Attendance).join(
            ActiveAttendance, ActiveAttendance.attendance_id == Attendance.id,
        ).where(
            Attendance.check_in_at >= start_at,
            Attendance.check_in_at < end_at,
            Attendance.status == "checked_in",
            Attendance.check_out_at.is_(None),
        ).order_by(Attendance.check_in_at.asc(), Attendance.id.asc())
        return list(self.db.scalars(stmt))

    def count_active_on_business_day(self, *, business_date: date) -> int:
        start_at, end_at = _business_date_range_utc(business_date)
        stmt = select(func.count(Attendance.id)).join(
            ActiveAttendance, ActiveAttendance.attendance_id == Attendance.id,
        ).where(
            Attendance.check_in_at >= start_at,
            Attendance.check_in_at < end_at,
            Attendance.status == "checked_in",
            Attendance.check_out_at.is_(None),
        )
        return int(self.db.scalar(stmt) or 0)

    def list_for_pay_week(
        self, *, week_start_date: date, user_id: int | None = None,
    ) -> list[Attendance]:
        """All Wednesday-Tuesday sessions, preserving separate IN/OUT pairs."""
        if week_start_date.weekday() != 2:
            raise ValueError("week_start_date must be a Wednesday")
        if user_id is not None and user_id < 1:
            raise ValueError("user_id must be positive")
        start_at = _business_date_start_utc(week_start_date)
        end_at = _business_date_start_utc(week_start_date + timedelta(days=7))
        stmt = select(Attendance).where(
            Attendance.check_in_at >= start_at,
            Attendance.check_in_at < end_at,
        )
        if user_id is not None:
            stmt = stmt.where(Attendance.user_id == user_id)
        return list(self.db.scalars(stmt.order_by(
            Attendance.user_id.asc(), Attendance.check_in_at.asc(), Attendance.id.asc(),
        )))

    def get_weekly_remark(
        self, *, user_id: int, week_start_date: date, for_update: bool = False,
    ) -> AttendanceWeeklyRemark | None:
        """Read one employee remark for a Wednesday pay week."""
        if week_start_date.weekday() != 2:
            raise ValueError("week_start_date must be a Wednesday")
        if user_id < 1:
            raise ValueError("user_id must be positive")
        stmt = select(AttendanceWeeklyRemark).where(
            AttendanceWeeklyRemark.user_id == user_id,
            AttendanceWeeklyRemark.week_start_date == week_start_date,
        )
        return self.db.scalar(stmt.with_for_update() if for_update else stmt)

    def list_weekly_remarks(self, *, week_start_date: date) -> list[AttendanceWeeklyRemark]:
        if week_start_date.weekday() != 2:
            raise ValueError("week_start_date must be a Wednesday")
        stmt = select(AttendanceWeeklyRemark).where(
            AttendanceWeeklyRemark.week_start_date == week_start_date,
        ).order_by(AttendanceWeeklyRemark.user_id.asc())
        return list(self.db.scalars(stmt))

    def save_weekly_remark(
        self, *, user_id: int, week_start_date: date, remarks: str, actor_id: int,
    ) -> AttendanceWeeklyRemark:
        """Upsert without commit; service commits it together with audit."""
        if actor_id < 1:
            raise ValueError("actor_id must be positive")
        if not isinstance(remarks, str):
            raise ValueError("remarks must be a string")
        normalized = remarks.strip()
        if not normalized or len(normalized) > 5000:
            raise ValueError("remarks must be between 1 and 5000 characters")
        entry = self.get_weekly_remark(
            user_id=user_id, week_start_date=week_start_date, for_update=True,
        )
        if entry is None:
            entry = AttendanceWeeklyRemark(
                user_id=user_id, week_start_date=week_start_date,
                remarks=normalized, created_by=actor_id, updated_by=actor_id,
            )
            self.db.add(entry)
        else:
            entry.remarks = normalized
            entry.updated_by = actor_id
        self.db.flush()
        return entry

    def delete_weekly_remark(self, *, user_id: int, week_start_date: date) -> bool:
        """Delete a remark, not attendance; transaction is owned by service."""
        entry = self.get_weekly_remark(
            user_id=user_id, week_start_date=week_start_date, for_update=True,
        )
<<<<<<< Updated upstream
        if entry is None:
            return False
=======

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

        Retained for backwards compatibility.

        The NEW Admin Dashboard does not use this for Total Clock In.
        It uses:

            count_clock_ins_on_business_day()

        because the new KPI is session-based.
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
    # Existing Admin Dashboard - Currently Active Attendance
    #
    # Retained for backwards compatibility.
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

        This method is retained for backwards compatibility.

        The NEW Admin Dashboard Today's Attendance table instead uses:

            list_sessions_clocked_in_on_business_day()

        because that table must contain both active and completed
        sessions.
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

        Retained for backwards compatibility with the previous Admin
        Dashboard implementation.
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

    # ============================================================
    # Weekly Attendance Report (Wednesday through Tuesday)
    # ============================================================

    def list_for_pay_week(
        self,
        *,
        week_start_date: date,
        user_id: int | None = None,
    ) -> list[Attendance]:
        """Return every attendance session Clocked In during the pay week.

        The business week runs Wednesday 00:00 through the *following*
        Wednesday 00:00, with an exclusive UTC end boundary. This includes
        Saturday and Sunday and accounts for Australia/Sydney DST changes.

        All Clock In/Out pairs remain separate rows. Aggregation, durations,
        and incomplete-session labels belong in the report service; it must
        never invent a missing Clock Out time or GPS distance.
        """
        if week_start_date.weekday() != 2:
            raise ValueError("week_start_date must be a Wednesday")
        if user_id is not None and user_id < 1:
            raise ValueError("user_id must be positive")

        start_at = _business_date_start_utc(week_start_date)
        end_at = _business_date_start_utc(week_start_date + timedelta(days=7))

        stmt = select(Attendance).where(
            Attendance.check_in_at >= start_at,
            Attendance.check_in_at < end_at,
        )

        if user_id is not None:
            stmt = stmt.where(Attendance.user_id == user_id)

        stmt = stmt.order_by(
            Attendance.user_id.asc(),
            Attendance.check_in_at.asc(),
            Attendance.id.asc(),
        )
        return list(self.db.scalars(stmt))

    # ============================================================
    # Weekly Attendance Remarks
    # ============================================================

    def get_weekly_remark(
        self,
        *,
        user_id: int,
        week_start_date: date,
        for_update: bool = False,
    ) -> AttendanceWeeklyRemark | None:
        """Fetch an employee's saved remark for a Wednesday pay week."""
        if week_start_date.weekday() != 2:
            raise ValueError("week_start_date must be a Wednesday")
        if user_id < 1:
            raise ValueError("user_id must be positive")

        stmt = select(AttendanceWeeklyRemark).where(
            AttendanceWeeklyRemark.user_id == user_id,
            AttendanceWeeklyRemark.week_start_date == week_start_date,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self.db.scalar(stmt)

    def list_weekly_remarks(
        self,
        *,
        week_start_date: date,
    ) -> list[AttendanceWeeklyRemark]:
        """Return all saved remarks for a Wednesday-to-Tuesday pay cycle."""
        if week_start_date.weekday() != 2:
            raise ValueError("week_start_date must be a Wednesday")

        stmt = (
            select(AttendanceWeeklyRemark)
            .where(AttendanceWeeklyRemark.week_start_date == week_start_date)
            .order_by(AttendanceWeeklyRemark.user_id.asc())
        )
        return list(self.db.scalars(stmt))

    def save_weekly_remark(
        self,
        *,
        user_id: int,
        week_start_date: date,
        remarks: str,
        actor_id: int,
    ) -> AttendanceWeeklyRemark:
        """Insert or update one weekly remark without committing a transaction.

        The caller must commit this write together with its audit event.
        The database unique key enforces one row per employee and week.
        If two concurrent callers insert the same new row, the service must
        handle IntegrityError by rolling back and returning a safe conflict
        response or retrying in a fresh transaction.
        """
        if actor_id < 1:
            raise ValueError("actor_id must be positive")
        if not isinstance(remarks, str):
            raise ValueError("remarks must be a string")
        normalized = remarks.strip()
        if not normalized or len(normalized) > 5000:
            raise ValueError("remarks must be between 1 and 5000 characters")

        entry = self.get_weekly_remark(
            user_id=user_id,
            week_start_date=week_start_date,
            for_update=True,
        )
        if entry is None:
            entry = AttendanceWeeklyRemark(
                user_id=user_id,
                week_start_date=week_start_date,
                remarks=normalized,
                created_by=actor_id,
                updated_by=actor_id,
            )
            self.db.add(entry)
        else:
            entry.remarks = normalized
            entry.updated_by = actor_id

        self.db.flush()
        return entry

    def delete_weekly_remark(
        self,
        *,
        user_id: int,
        week_start_date: date,
    ) -> bool:
        """Delete a saved weekly remark; caller commits and records the audit.

        Returns True if a row was deleted, False when no remark exists.
        This never deletes or modifies employee attendance sessions.
        """
        entry = self.get_weekly_remark(
            user_id=user_id,
            week_start_date=week_start_date,
            for_update=True,
        )
        if entry is None:
            return False

>>>>>>> Stashed changes
        self.db.delete(entry)
        self.db.flush()
        return True
