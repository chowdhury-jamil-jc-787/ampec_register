"""Leave Management persistence operations."""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.enums import UserRole
from app.models.user import User
from app.repositories.users import UserRepository
from app.domain.leave_enums import LeaveRequestStatus
from app.models.leave_attachment import LeaveAttachment
from app.models.leave_request import LeaveRequest
from app.models.leave_request_date import LeaveRequestDate


class LeaveRequestRepository:
    def __init__(
        self,
        db: Session,
    ) -> None:
        self.db = db

    # ============================================================
    # Leave Request Creation
    # ============================================================

    def add(
        self,
        leave_request: LeaveRequest,
    ) -> LeaveRequest:
        """
        Add a new Leave Request to the current transaction.

        The caller is responsible for committing the transaction.
        """

        self.db.add(
            leave_request
        )

        self.db.flush()

        return leave_request

    # ============================================================
    # Leave Request Lookup
    # ============================================================

    def _visible_requests(self, actor: User):
        """Scope every administrative read and decision before filtering or paging."""
        stmt = select(LeaveRequest)
        if actor.role == UserRole.ADMIN.value:
            return stmt.where(UserRepository._active_actor_exists(actor, UserRole.ADMIN))
        if actor.role == UserRole.OPERATOR.value:
            return stmt.where(
                LeaveRequest.user_id == actor.id,
                UserRepository._active_actor_exists(actor, UserRole.OPERATOR),
            )
        return stmt.where(LeaveRequest.user_id.in_(
            UserRepository(self.db).active_operator_ids_query(actor=actor)
        ))

    def get_by_id(
        self, leave_request_id: int, *, actor: User, for_update: bool = False,
    ) -> LeaveRequest | None:
        stmt = self._visible_requests(actor).where(LeaveRequest.id == leave_request_id)
        return self.db.scalar(stmt.with_for_update() if for_update else stmt)

    def get_for_user(
        self,
        *,
        leave_request_id: int,
        user_id: int,
        for_update: bool = False,
    ) -> LeaveRequest | None:
        """
        Return a Leave Request only when it belongs to the supplied
        employee.

        This prevents one employee from opening or modifying another
        employee's Leave Request.
        """

        stmt = (
            select(
                LeaveRequest
            )
            .where(
                LeaveRequest.id
                == leave_request_id,
                LeaveRequest.user_id
                == user_id,
            )
        )

        if for_update:
            stmt = stmt.with_for_update()

        return self.db.scalar(
            stmt
        )

    # ============================================================
    # Employee - My Leave Requests
    # ============================================================

    def list_for_user(
        self,
        *,
        user_id: int,
        cursor_id: int | None,
        limit: int,
        status: str | None = None,
    ) -> list[LeaveRequest]:
        """
        Return an employee's Leave Requests newest first.

        Cursor pagination is used to remain consistent with the rest
        of Ampec Register.

        Optional status examples:

            pending
            approved
            rejected
            cancelled
        """

        stmt = select(
            LeaveRequest
        ).where(
            LeaveRequest.user_id
            == user_id
        )

        if cursor_id is not None:
            stmt = stmt.where(
                LeaveRequest.id
                < cursor_id
            )

        if status:
            stmt = stmt.where(
                LeaveRequest.status
                == status
            )

        stmt = (
            stmt
            .order_by(
                LeaveRequest.id.desc()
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
    # Administrator - Leave Management
    # ============================================================

    def list_for_admin(
        self,
        *,
        actor: User,
        cursor_id: int | None,
        limit: int,
        status: str | None = None,
        user_id: int | None = None,
        leave_type: str | None = None,
    ) -> list[LeaveRequest]:
        """
        Return Leave Requests for the administrator Leave Management
        screen.

        Supports filtering by:

            status
            employee
            leave type

        Results are newest first.
        """

        stmt = self._visible_requests(actor)

        if cursor_id is not None:
            stmt = stmt.where(
                LeaveRequest.id
                < cursor_id
            )

        if status:
            stmt = stmt.where(
                LeaveRequest.status
                == status
            )

        if user_id is not None:
            stmt = stmt.where(
                LeaveRequest.user_id
                == user_id
            )

        if leave_type:
            stmt = stmt.where(
                LeaveRequest.leave_type
                == leave_type
            )

        stmt = (
            stmt
            .order_by(
                LeaveRequest.id.desc()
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
    # Leave Request Dates
    # ============================================================

    def add_date(
        self,
        *,
        leave_request_id: int,
        leave_date: date,
    ) -> LeaveRequestDate:
        """
        Add one valid working date to a Leave Request.

        Weekend filtering must already have been performed by the
        Leave Management service before this method is called.
        """

        request_date = LeaveRequestDate(
            leave_request_id=leave_request_id,
            leave_date=leave_date,
        )

        self.db.add(
            request_date
        )

        self.db.flush()

        return request_date

    def add_dates(
        self,
        *,
        leave_request_id: int,
        leave_dates: list[date],
    ) -> list[LeaveRequestDate]:
        """
        Add multiple valid working dates to a Leave Request.

        Duplicate dates are removed before insertion.

        Example input:

            [
                2026-08-21,
                2026-08-24,
                2026-08-24
            ]

        Stored:

            2026-08-21
            2026-08-24
        """

        unique_dates = sorted(
            set(
                leave_dates
            )
        )

        rows: list[
            LeaveRequestDate
        ] = []

        for leave_date in unique_dates:
            row = LeaveRequestDate(
                leave_request_id=leave_request_id,
                leave_date=leave_date,
            )

            self.db.add(
                row
            )

            rows.append(
                row
            )

        self.db.flush()

        return rows

    def list_dates(
        self,
        *,
        leave_request_id: int,
    ) -> list[LeaveRequestDate]:
        """
        Return all requested working dates in chronological order.
        """

        stmt = (
            select(
                LeaveRequestDate
            )
            .where(
                LeaveRequestDate.leave_request_id
                == leave_request_id
            )
            .order_by(
                LeaveRequestDate.leave_date.asc(),
                LeaveRequestDate.id.asc(),
            )
        )

        return list(
            self.db.scalars(
                stmt
            )
        )

    # ============================================================
    # Employee Leave Date Conflict
    # ============================================================

    def has_leave_date_conflict(
        self,
        *,
        user_id: int,
        leave_dates: list[date],
        exclude_leave_request_id: int | None = None,
    ) -> bool:
        """
        Return True when the employee already has another active
        Leave Request containing any of the supplied working dates.

        Cancelled and rejected requests do not block another request.

        Blocking statuses:

            pending
            approved

        This prevents duplicate requests such as:

            Existing:
                21 Aug - Annual Leave - pending

            New:
                21 Aug - Sick Leave

        from being submitted for the same employee/date.
        """

        if not leave_dates:
            return False

        stmt = (
            select(
                LeaveRequestDate.id
            )
            .join(
                LeaveRequest,
                LeaveRequest.id
                == LeaveRequestDate.leave_request_id,
            )
            .where(
                LeaveRequest.user_id
                == user_id,
                LeaveRequest.status.in_(
                    [
                        LeaveRequestStatus.PENDING.value,
                        LeaveRequestStatus.APPROVED.value,
                    ]
                ),
                LeaveRequestDate.leave_date.in_(
                    leave_dates
                ),
            )
            .limit(
                1
            )
        )

        if exclude_leave_request_id is not None:
            stmt = stmt.where(
                LeaveRequest.id
                != exclude_leave_request_id
            )

        return (
            self.db.scalar(
                stmt
            )
            is not None
        )

    # ============================================================
    # Medical / Doctor Certificate Attachments
    # ============================================================

    def add_attachment(
        self,
        attachment: LeaveAttachment,
    ) -> LeaveAttachment:
        """
        Add an attachment record.

        The physical file must already have been safely written by the
        Leave Management service before the database transaction is
        committed.
        """

        self.db.add(
            attachment
        )

        self.db.flush()

        return attachment

    def get_attachment(
        self,
        *,
        attachment_id: int,
    ) -> LeaveAttachment | None:
        """
        Return one Leave attachment.
        """

        return self.db.get(
            LeaveAttachment,
            attachment_id,
        )

    def get_attachment_for_request(
        self,
        *,
        leave_request_id: int,
        attachment_id: int,
    ) -> LeaveAttachment | None:
        """
        Return an attachment only when it belongs to the supplied
        Leave Request.
        """

        stmt = (
            select(
                LeaveAttachment
            )
            .where(
                LeaveAttachment.id
                == attachment_id,
                LeaveAttachment.leave_request_id
                == leave_request_id,
            )
        )

        return self.db.scalar(
            stmt
        )

    def list_attachments(
        self,
        *,
        leave_request_id: int,
    ) -> list[LeaveAttachment]:
        """
        Return all files uploaded against a Leave Request.
        """

        stmt = (
            select(
                LeaveAttachment
            )
            .where(
                LeaveAttachment.leave_request_id
                == leave_request_id
            )
            .order_by(
                LeaveAttachment.id.asc()
            )
        )

        return list(
            self.db.scalars(
                stmt
            )
        )

    # ============================================================
    # Leave Request Counts
    # ============================================================

    def count_for_admin(
        self,
        *,
        status: str | None = None,
    ) -> int:
        """
        Count Leave Requests efficiently using SQL COUNT.

        Optional status examples:

            pending
            approved
            rejected
            cancelled
        """

        stmt = select(
            func.count(
                LeaveRequest.id
            )
        )

        if status:
            stmt = stmt.where(
                LeaveRequest.status
                == status
            )

        return int(
            self.db.scalar(
                stmt
            )
            or 0
        )

    # ============================================================
    # NEW Admin Dashboard - Pending Leave Notification Count
    # ============================================================

    def count_pending_for_admin(
        self,
    ) -> int:
        """
        Return the exact number of Leave Requests waiting for
        administrator review.

        Used by the Admin Dashboard notification bell.

        Android behavior:

            count = 0
                no badge

            count = 1
                badge "1"

            count = 5
                badge "5"
        """

        stmt = select(
            func.count(
                LeaveRequest.id
            )
        ).where(
            LeaveRequest.status
            == LeaveRequestStatus.PENDING.value
        )

        return int(
            self.db.scalar(
                stmt
            )
            or 0
        )

    # ============================================================
    # NEW Admin Dashboard - Approved Leave Today Count
    # ============================================================

    def count_approved_users_on_date(
        self,
        *,
        leave_date: date,
    ) -> int:
        """
        Count employees with APPROVED Leave on one exact working date.

        Source of truth:

            leave_request_dates.leave_date

        This is important because weekends are deliberately removed
        when Leave Requests are created.

        Example:

            Request boundaries:
                Friday 21 Aug -> Monday 24 Aug

            Stored leave_request_dates:
                21 Aug
                24 Aug

        Saturday/Sunday must NOT appear as official leave days.

        Only:

            status = approved

        contributes to Leave Today.

        Pending, rejected and cancelled Leave Requests are excluded.

        COUNT(DISTINCT user_id) provides employee-based Leave Today,
        not Leave Request row count.
        """

        stmt = (
            select(
                func.count(
                    func.distinct(
                        LeaveRequest.user_id
                    )
                )
            )
            .join(
                LeaveRequestDate,
                LeaveRequestDate.leave_request_id
                == LeaveRequest.id,
            )
            .where(
                LeaveRequest.status
                == LeaveRequestStatus.APPROVED.value,
                LeaveRequestDate.leave_date
                == leave_date,
            )
        )

        return int(
            self.db.scalar(
                stmt
            )
            or 0
        )

    # ============================================================
    # NEW Admin Dashboard - Approved Leave Today Rows
    # ============================================================

    def list_approved_on_date(
        self,
        *,
        leave_date: date,
    ) -> list[LeaveRequest]:
        """
        Return approved Leave Requests containing the exact supplied
        working date.

        Used by:

            Admin Dashboard
                Leave Today
                leave_today_users

        Only approved requests are returned.

        The query uses leave_request_dates rather than checking:

            start_date <= date <= end_date

        because weekend dates may exist inside those boundaries but
        are intentionally not valid Leave days.
        """

        stmt = (
            select(
                LeaveRequest
            )
            .join(
                LeaveRequestDate,
                LeaveRequestDate.leave_request_id
                == LeaveRequest.id,
            )
            .where(
                LeaveRequest.status
                == LeaveRequestStatus.APPROVED.value,
                LeaveRequestDate.leave_date
                == leave_date,
            )
            .order_by(
                LeaveRequest.user_id.asc(),
                LeaveRequest.id.asc(),
            )
        )

        return list(
            self.db.scalars(
                stmt
            )
        )

    # ============================================================
    # NEW Admin Leave Calendar - Approved Leave Date Range
    # ============================================================

    def list_approved_dates_between(
        self,
        *,
        start_date: date,
        end_date: date,
    ) -> list[
        tuple[
            LeaveRequest,
            LeaveRequestDate,
        ]
    ]:
        """
        Return approved Leave Request + individual Leave Date rows
        inside an inclusive calendar range.

        This powers the Microsoft/Outlook-style monthly Leave
        Calendar.

        Example request:

            start_date = 2026-08-01
            end_date   = 2026-08-31

        Only approved Leave is returned.

        Pending:
            excluded

        Rejected:
            excluded

        Cancelled:
            excluded

        Weekends do not need special filtering here because weekend
        dates were already removed before leave_request_dates were
        created.

        Result ordering:

            leave date ascending
            employee/user ascending
            Leave Request ID ascending
        """

        if end_date < start_date:
            return []

        stmt = (
            select(
                LeaveRequest,
                LeaveRequestDate,
            )
            .join(
                LeaveRequestDate,
                LeaveRequestDate.leave_request_id
                == LeaveRequest.id,
            )
            .where(
                LeaveRequest.status
                == LeaveRequestStatus.APPROVED.value,
                LeaveRequestDate.leave_date
                >= start_date,
                LeaveRequestDate.leave_date
                <= end_date,
            )
            .order_by(
                LeaveRequestDate.leave_date.asc(),
                LeaveRequest.user_id.asc(),
                LeaveRequest.id.asc(),
                LeaveRequestDate.id.asc(),
            )
        )

        rows = self.db.execute(
            stmt
        ).all()

        return [
            (
                leave_request,
                leave_request_date,
            )
            for (
                leave_request,
                leave_request_date,
            ) in rows
        ]