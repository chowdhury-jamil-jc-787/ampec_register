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