"""Guest registration and check-in/check-out lifecycle."""

import uuid
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.security import create_guest_token
from app.core.time import utc_now
from app.domain.enums import AuditEventType, GuestStatus
from app.models.guest_visit import GuestVisit
from app.models.user import User
from app.repositories.guests import GuestRepository
from app.schemas.attendance import LocationPayload
from app.schemas.guest import (
    AdminGuestUpdateRequest,
    GuestRegisterRequest,
)
from app.services.audit import AuditContext, record_event
from app.services.geofence import GeofenceResult, verify_location


# ============================================================
# Guest Registration
# ============================================================


def register_guest(
    db: Session,
    *,
    payload: GuestRegisterRequest,
    context: AuditContext,
) -> tuple[GuestVisit, str]:
    """
    Register a new guest visit and issue the guest JWT.

    Existing behavior is unchanged.
    """

    # A temporary unique value allows us to insert/flush and obtain
    # the numeric guest ID before creating the final JWT tied to
    # that ID.
    guest = GuestVisit(
        full_name=payload.full_name,
        company_name=payload.company_name,
        reason=payload.reason,
        host_name=payload.host_name,
        status=GuestStatus.REGISTERED.value,
        token_jti=(
            f"pending-{uuid.uuid4().hex}"
        ),
    )

    repository = GuestRepository(
        db
    )

    try:
        repository.add(
            guest
        )

        token, jti = create_guest_token(
            guest.id
        )

        guest.token_jti = (
            jti
        )

        record_event(
            db,
            event_type=(
                AuditEventType
                .GUEST_REGISTERED
                .value
            ),
            context=context,
            actor_type="guest",
            target_type="guest_visit",
            target_id=str(
                guest.id
            ),
            metadata={
                "company_name": (
                    guest.company_name
                )
            },
        )

        db.commit()

        return guest, token

    except Exception:
        db.rollback()
        raise


# ============================================================
# Guest Token Lookup
# ============================================================


def get_guest_for_token(
    db: Session,
    *,
    guest_id: int,
    token_jti: str,
    for_update: bool = False,
) -> GuestVisit:
    """
    Resolve an authenticated guest token to the guest visit.

    Existing behavior is unchanged.
    """

    guest = (
        GuestRepository(
            db
        ).get_by_id(
            guest_id,
            for_update=for_update,
        )
    )

    if (
        guest is None
        or guest.token_jti
        != token_jti
    ):
        raise AppError(
            401,
            "invalid_guest_token",
            "Guest token is invalid",
        )

    return guest


# ============================================================
# Guest Check In
# ============================================================


def check_in_guest(
    db: Session,
    *,
    guest_id: int,
    token_jti: str,
    location: LocationPayload,
    context: AuditContext,
) -> tuple[
    GuestVisit,
    GeofenceResult,
]:
    """
    Clock a registered guest into the site.

    Existing GPS/geofence behavior is unchanged.
    """

    geofence = verify_location(
        location.latitude,
        location.longitude,
        location.accuracy,
    )

    try:
        guest = get_guest_for_token(
            db,
            guest_id=guest_id,
            token_jti=token_jti,
            for_update=True,
        )

        if (
            guest.status
            != GuestStatus.REGISTERED.value
        ):
            raise AppError(
                409,
                "guest_state_invalid",
                (
                    "Guest is not waiting "
                    "to check in"
                ),
            )

        guest.status = (
            GuestStatus.CHECKED_IN.value
        )

        guest.check_in_at = (
            utc_now()
        )

        guest.check_in_latitude = Decimal(
            str(
                location.latitude
            )
        )

        guest.check_in_longitude = Decimal(
            str(
                location.longitude
            )
        )

        guest.check_in_accuracy = (
            Decimal(
                str(
                    location.accuracy
                )
            )
            if location.accuracy
            is not None
            else None
        )

        guest.check_in_distance = Decimal(
            str(
                round(
                    geofence.distance_meters,
                    2,
                )
            )
        )

        record_event(
            db,
            event_type=(
                AuditEventType
                .GUEST_CHECK_IN
                .value
            ),
            context=context,
            actor_type="guest",
            target_type="guest_visit",
            target_id=str(
                guest.id
            ),
            metadata={
                "distance_meters": round(
                    geofence.distance_meters,
                    2,
                ),
                "gps_accuracy_meters": (
                    location.accuracy
                ),
            },
        )

        db.commit()

        return guest, geofence

    except Exception:
        db.rollback()
        raise


# ============================================================
# Guest Check Out
# ============================================================


def check_out_guest(
    db: Session,
    *,
    guest_id: int,
    token_jti: str,
    location: LocationPayload,
    context: AuditContext,
) -> tuple[
    GuestVisit,
    GeofenceResult,
]:
    """
    Clock an active guest out of the site.

    Existing GPS/geofence behavior is unchanged.
    """

    geofence = verify_location(
        location.latitude,
        location.longitude,
        location.accuracy,
    )

    try:
        guest = get_guest_for_token(
            db,
            guest_id=guest_id,
            token_jti=token_jti,
            for_update=True,
        )

        if (
            guest.status
            != GuestStatus.CHECKED_IN.value
        ):
            raise AppError(
                409,
                "guest_state_invalid",
                (
                    "Guest is not currently "
                    "checked in"
                ),
            )

        guest.status = (
            GuestStatus.CHECKED_OUT.value
        )

        guest.check_out_at = (
            utc_now()
        )

        guest.check_out_latitude = Decimal(
            str(
                location.latitude
            )
        )

        guest.check_out_longitude = Decimal(
            str(
                location.longitude
            )
        )

        guest.check_out_accuracy = (
            Decimal(
                str(
                    location.accuracy
                )
            )
            if location.accuracy
            is not None
            else None
        )

        guest.check_out_distance = Decimal(
            str(
                round(
                    geofence.distance_meters,
                    2,
                )
            )
        )

        record_event(
            db,
            event_type=(
                AuditEventType
                .GUEST_CHECK_OUT
                .value
            ),
            context=context,
            actor_type="guest",
            target_type="guest_visit",
            target_id=str(
                guest.id
            ),
            metadata={
                "distance_meters": round(
                    geofence.distance_meters,
                    2,
                ),
                "gps_accuracy_meters": (
                    location.accuracy
                ),
            },
        )

        db.commit()

        return guest, geofence

    except Exception:
        db.rollback()
        raise


# ============================================================
# Admin Guest - Update
# ============================================================


def update_admin_guest(
    db: Session,
    *,
    guest_id: int,
    payload: AdminGuestUpdateRequest,
    actor: User,
    context: AuditContext,
) -> GuestVisit:
    """
    Partially update an existing guest.

    Only administrator-editable descriptive fields are supported:

        full_name
        company_name
        reason
        host_name

    The following remain system controlled and cannot be modified by
    this service:

        status
        token_jti

        check_in_at
        check_out_at

        check_in_latitude
        check_in_longitude
        check_in_accuracy
        check_in_distance

        check_out_latitude
        check_out_longitude
        check_out_accuracy
        check_out_distance

        created_at

    Fields omitted from the PATCH payload are preserved exactly as
    they currently exist in the database.
    """

    repository = GuestRepository(
        db
    )

    try:
        # --------------------------------------------------------
        # Lock the exact guest row for the duration of the update.
        # --------------------------------------------------------

        guest = repository.get_by_id(
            guest_id,
            for_update=True,
        )

        if guest is None:
            raise AppError(
                404,
                "guest_not_found",
                "Guest was not found",
            )

        # --------------------------------------------------------
        # PATCH must contain at least one editable property.
        # --------------------------------------------------------

        supplied_fields = (
            payload.model_fields_set
        )

        if not supplied_fields:
            raise AppError(
                422,
                "guest_update_empty",
                (
                    "At least one editable guest "
                    "field must be supplied"
                ),
            )

        # --------------------------------------------------------
        # Capture previous values for the audit record.
        # --------------------------------------------------------

        before = {
            "full_name": (
                guest.full_name
            ),
            "company_name": (
                guest.company_name
            ),
            "reason": (
                guest.reason
            ),
            "host_name": (
                guest.host_name
            ),
        }

        changed_fields: list[str] = []

        # ========================================================
        # Full Name
        # ========================================================

        if (
            "full_name"
            in supplied_fields
        ):
            # Schema validation already rejects explicit null and
            # trims whitespace.
            guest.full_name = (
                payload.full_name
            )

            changed_fields.append(
                "full_name"
            )

        # ========================================================
        # Company Name
        # ========================================================

        if (
            "company_name"
            in supplied_fields
        ):
            guest.company_name = (
                payload.company_name
            )

            changed_fields.append(
                "company_name"
            )

        # ========================================================
        # Reason
        # ========================================================

        if (
            "reason"
            in supplied_fields
        ):
            guest.reason = (
                payload.reason
            )

            changed_fields.append(
                "reason"
            )

        # ========================================================
        # Host Name
        # ========================================================

        if (
            "host_name"
            in supplied_fields
        ):
            # host_name is intentionally nullable so Admin may clear
            # it using:
            #
            #     {
            #         "host_name": null
            #     }
            #
            guest.host_name = (
                payload.host_name
            )

            changed_fields.append(
                "host_name"
            )

        # --------------------------------------------------------
        # Flush only the explicitly allowed modifications.
        # --------------------------------------------------------

        repository.update(
            guest
        )

        after = {
            "full_name": (
                guest.full_name
            ),
            "company_name": (
                guest.company_name
            ),
            "reason": (
                guest.reason
            ),
            "host_name": (
                guest.host_name
            ),
        }

        # --------------------------------------------------------
        # Audit the administrative modification.
        #
        # String event names are used here so Guest Edit/Delete can
        # be introduced without altering the existing AuditEventType
        # enum or breaking current audit consumers.
        # --------------------------------------------------------

        record_event(
            db,
            event_type="guest_updated",
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="guest_visit",
            target_id=str(
                guest.id
            ),
            metadata={
                "changed_fields": (
                    changed_fields
                ),
                "before": before,
                "after": after,
            },
        )

        db.commit()

        db.refresh(
            guest
        )

        return guest

    except AppError:
        db.rollback()
        raise

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "guest_update_conflict",
            (
                "Guest could not be updated "
                "because of a data conflict"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Admin Guest - Delete
# ============================================================


def delete_admin_guest(
    db: Session,
    *,
    guest_id: int,
    actor: User,
    context: AuditContext,
) -> None:
    """
    Permanently delete one guest visit.

    The current GuestVisit architecture does not expose a standard
    soft-delete flag, therefore this operation performs an actual
    database deletion.

    Deleting the row automatically means it no longer appears in:

        GET /api/v1/admin/guests

    Existing cursor pagination requires no modification because the
    list query is based on GuestVisit.id and simply skips the removed
    row.

    The row is locked before deletion so the correct guest cannot be
    concurrently changed by another transaction while the Admin
    deletion is being performed.
    """

    repository = GuestRepository(
        db
    )

    try:
        guest = repository.get_by_id(
            guest_id,
            for_update=True,
        )

        if guest is None:
            raise AppError(
                404,
                "guest_not_found",
                "Guest was not found",
            )

        # --------------------------------------------------------
        # Preserve meaningful non-sensitive information for the
        # audit event before the GuestVisit ORM row is removed.
        # --------------------------------------------------------

        metadata = {
            "full_name": (
                guest.full_name
            ),
            "company_name": (
                guest.company_name
            ),
            "reason": (
                guest.reason
            ),
            "host_name": (
                guest.host_name
            ),
            "status": (
                guest.status
            ),
            "check_in_at": (
                guest.check_in_at.isoformat()
                if guest.check_in_at
                is not None
                else None
            ),
            "check_out_at": (
                guest.check_out_at.isoformat()
                if guest.check_out_at
                is not None
                else None
            ),
        }

        record_event(
            db,
            event_type="guest_deleted",
            context=context,
            actor_user_id=actor.id,
            actor_type="user",
            target_type="guest_visit",
            target_id=str(
                guest.id
            ),
            metadata=metadata,
        )

        repository.delete(
            guest
        )

        db.commit()

    except AppError:
        db.rollback()
        raise

    except IntegrityError as exc:
        db.rollback()

        # Do not expose SQL/FK/internal database information to the
        # client. Flutter receives the normal application error
        # structure instead.
        raise AppError(
            409,
            "guest_delete_conflict",
            (
                "Guest could not be deleted "
                "because related data prevents "
                "the deletion"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Guest Token Expiry
# ============================================================


def guest_token_expires_in_seconds() -> int:
    """
    Return the configured guest-token lifetime.

    Existing behavior is unchanged.
    """

    return (
        settings.guest_token_hours
        * 60
        * 60
    )