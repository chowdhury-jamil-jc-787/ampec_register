"""Guest-visit persistence operations."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.guest_visit import GuestVisit


class GuestRepository:
    def __init__(
        self,
        db: Session,
    ) -> None:
        self.db = db

    # ============================================================
    # Create Guest
    # ============================================================

    def add(
        self,
        guest: GuestVisit,
    ) -> GuestVisit:
        """
        Persist a new guest visit.
        """

        self.db.add(
            guest
        )

        self.db.flush()

        return guest

    # ============================================================
    # Guest Lookup
    # ============================================================

    def get_by_id(
        self,
        guest_id: int,
        *,
        for_update: bool = False,
    ) -> GuestVisit | None:
        """
        Return a guest visit by primary key.

        When for_update=True, lock the guest row for the current
        database transaction.

        The row lock is useful for administrative write operations
        such as Edit/Delete so another concurrent transaction cannot
        modify the same guest between lookup and commit.
        """

        stmt = select(
            GuestVisit
        ).where(
            GuestVisit.id
            == guest_id
        )

        if for_update:
            stmt = stmt.with_for_update()

        return self.db.scalar(
            stmt
        )

    # ============================================================
    # Update Guest
    # ============================================================

    def update(
        self,
        guest: GuestVisit,
    ) -> GuestVisit:
        """
        Flush changes made to an existing guest visit.

        The service layer remains responsible for deciding which
        guest fields may be changed.

        This repository method intentionally does not accept arbitrary
        field dictionaries. That prevents database/system-controlled
        fields from being accidentally overwritten here.

        Example service flow:

            guest = repository.get_by_id(
                guest_id,
                for_update=True,
            )

            guest.full_name = "Updated Name"

            repository.update(
                guest
            )

            db.commit()
        """

        self.db.add(
            guest
        )

        self.db.flush()

        return guest

    # ============================================================
    # Delete Guest
    # ============================================================

    def delete(
        self,
        guest: GuestVisit,
    ) -> None:
        """
        Permanently delete one guest visit.

        The caller must first obtain the exact GuestVisit object,
        normally using get_by_id(..., for_update=True).

        Transaction commit/rollback remains the responsibility of
        the service layer.

        Keeping transaction control in the service layer allows:

        - existence validation
        - authorization
        - audit logging
        - safe rollback on database errors

        to happen as one business transaction.
        """

        self.db.delete(
            guest
        )

        self.db.flush()

    # ============================================================
    # Existing Admin Guest Listing
    # ============================================================

    def list(
        self,
        *,
        cursor_id: int | None,
        limit: int,
        status: str | None = None,
    ) -> list[GuestVisit]:
        """
        Existing cursor-based administrator guest listing.

        Existing behavior is unchanged.

        After an administrator edits a guest and the transaction is
        committed, this query immediately returns the updated values.

        After an administrator permanently deletes a guest and the
        transaction is committed, that guest naturally disappears
        from this listing.

        Cursor pagination and status filtering remain unchanged.
        """

        stmt = select(
            GuestVisit
        )

        if cursor_id is not None:
            stmt = stmt.where(
                GuestVisit.id
                < cursor_id
            )

        if status:
            stmt = stmt.where(
                GuestVisit.status
                == status
            )

        stmt = (
            stmt
            .order_by(
                GuestVisit.id.desc()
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
    # Admin Dashboard - Guests Checked In During Business Range
    # ============================================================

    def count_checked_in_between(
        self,
        *,
        start_at: datetime,
        end_at: datetime,
    ) -> int:
        """
        Count guests that actually checked in within the supplied
        datetime range.

        Intended dashboard KPI:

            Guests Today

        Important:

        A guest is counted only when:

            check_in_at IS NOT NULL

        and:

            check_in_at >= start_at
            check_in_at < end_at

        Guests who are only registered but have not yet checked in are
        not included.

        The caller must supply the correct UTC database boundaries for
        the configured BUSINESS_TIMEZONE.

        Example:

            Sydney business date:
                2026-08-14

            start_at:
                Sydney 14 Aug 00:00 converted to UTC

            end_at:
                Sydney 15 Aug 00:00 converted to UTC

        This is a database COUNT query. It does not load all guest
        records into Python.
        """

        stmt = select(
            func.count(
                GuestVisit.id
            )
        ).where(
            GuestVisit.check_in_at.is_not(
                None
            ),
            GuestVisit.check_in_at
            >= start_at,
            GuestVisit.check_in_at
            < end_at,
        )

        return int(
            self.db.scalar(
                stmt
            )
            or 0
        )

    # ============================================================
    # Admin Dashboard - Guests Checked In During Business Range
    # ============================================================

    def list_checked_in_between(
        self,
        *,
        start_at: datetime,
        end_at: datetime,
        limit: int | None = None,
    ) -> list[GuestVisit]:
        """
        Return guests who actually checked in during the supplied
        business datetime range.

        This helper can later support the clickable Guests Today KPI
        or a dashboard preview without affecting the existing
        cursor-based /admin/guests endpoint.

        Results are newest Clock In first.
        """

        stmt = (
            select(
                GuestVisit
            )
            .where(
                GuestVisit.check_in_at.is_not(
                    None
                ),
                GuestVisit.check_in_at
                >= start_at,
                GuestVisit.check_in_at
                < end_at,
            )
            .order_by(
                GuestVisit.check_in_at.desc(),
                GuestVisit.id.desc(),
            )
        )

        if limit is not None:
            stmt = stmt.limit(
                limit
            )

        return list(
            self.db.scalars(
                stmt
            )
        )