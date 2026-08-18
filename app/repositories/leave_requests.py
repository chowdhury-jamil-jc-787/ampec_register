"""Leave Management persistence operations."""

from __future__ import annotations

from datetime import date

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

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

    def get_by_id(
        self,
        leave_request_id: int,
        *,
        for_update: bool = False,
    ) -> LeaveRequest | None:
        """
        Return a Leave Request by primary key.

        for_update=True locks the row for workflows such as:

        - approval
        - rejection
        - cancellation
        - certificate upload state change
        """

        stmt = (
            select(
                LeaveRequest
            )
            .where(
                LeaveRequest.id
                == leave_request_id
            )
        )

        if for_update:
            stmt = stmt.with_for_update()

        return self.db.scalar(
            stmt
        )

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

        stmt = select(
            LeaveRequest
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

        rows: list[LeaveRequestDate] = []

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
        Count Leave Requests for administrator dashboard or Leave
        Management indicators.

        Example:

            status = pending

        can be used to show the number of requests waiting for
        approval.
        """

        stmt = select(
            LeaveRequest.id
        )

        if status:
            stmt = stmt.where(
                LeaveRequest.status
                == status
            )

        return len(
            self.db.scalars(
                stmt
            ).all()
        )