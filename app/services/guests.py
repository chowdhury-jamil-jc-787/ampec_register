"""Guest registration and check-in/check-out lifecycle."""

import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.security import create_guest_token
from app.core.time import utc_now
from app.domain.enums import AuditEventType, GuestStatus
from app.models.guest_visit import GuestVisit
from app.repositories.guests import GuestRepository
from app.schemas.attendance import LocationPayload
from app.schemas.guest import GuestRegisterRequest
from app.services.audit import AuditContext, record_event
from app.services.geofence import GeofenceResult, verify_location


def register_guest(db: Session, *, payload: GuestRegisterRequest, context: AuditContext) -> tuple[GuestVisit, str]:
    # A temporary unique value allows us to insert/flush and obtain the numeric
    # guest ID before creating the final JWT tied to that ID.
    guest = GuestVisit(
        full_name=payload.full_name,
        company_name=payload.company_name,
        reason=payload.reason,
        host_name=payload.host_name,
        status=GuestStatus.REGISTERED.value,
        token_jti=f"pending-{uuid.uuid4().hex}",
    )
    repository = GuestRepository(db)
    try:
        repository.add(guest)
        token, jti = create_guest_token(guest.id)
        guest.token_jti = jti
        record_event(
            db,
            event_type=AuditEventType.GUEST_REGISTERED.value,
            context=context,
            actor_type="guest",
            target_type="guest_visit",
            target_id=str(guest.id),
            metadata={"company_name": guest.company_name},
        )
        db.commit()
        return guest, token
    except Exception:
        db.rollback()
        raise


def get_guest_for_token(db: Session, *, guest_id: int, token_jti: str, for_update: bool = False) -> GuestVisit:
    guest = GuestRepository(db).get_by_id(guest_id, for_update=for_update)
    if guest is None or guest.token_jti != token_jti:
        raise AppError(401, "invalid_guest_token", "Guest token is invalid")
    return guest


def check_in_guest(
    db: Session,
    *,
    guest_id: int,
    token_jti: str,
    location: LocationPayload,
    context: AuditContext,
) -> tuple[GuestVisit, GeofenceResult]:
    geofence = verify_location(location.latitude, location.longitude, location.accuracy)
    try:
        guest = get_guest_for_token(db, guest_id=guest_id, token_jti=token_jti, for_update=True)
        if guest.status != GuestStatus.REGISTERED.value:
            raise AppError(409, "guest_state_invalid", "Guest is not waiting to check in")

        guest.status = GuestStatus.CHECKED_IN.value
        guest.check_in_at = utc_now()
        guest.check_in_latitude = Decimal(str(location.latitude))
        guest.check_in_longitude = Decimal(str(location.longitude))
        guest.check_in_accuracy = Decimal(str(location.accuracy)) if location.accuracy is not None else None
        guest.check_in_distance = Decimal(str(round(geofence.distance_meters, 2)))
        record_event(
            db,
            event_type=AuditEventType.GUEST_CHECK_IN.value,
            context=context,
            actor_type="guest",
            target_type="guest_visit",
            target_id=str(guest.id),
            metadata={"distance_meters": round(geofence.distance_meters, 2), "gps_accuracy_meters": location.accuracy},
        )
        db.commit()
        return guest, geofence
    except Exception:
        db.rollback()
        raise


def check_out_guest(
    db: Session,
    *,
    guest_id: int,
    token_jti: str,
    location: LocationPayload,
    context: AuditContext,
) -> tuple[GuestVisit, GeofenceResult]:
    geofence = verify_location(location.latitude, location.longitude, location.accuracy)
    try:
        guest = get_guest_for_token(db, guest_id=guest_id, token_jti=token_jti, for_update=True)
        if guest.status != GuestStatus.CHECKED_IN.value:
            raise AppError(409, "guest_state_invalid", "Guest is not currently checked in")

        guest.status = GuestStatus.CHECKED_OUT.value
        guest.check_out_at = utc_now()
        guest.check_out_latitude = Decimal(str(location.latitude))
        guest.check_out_longitude = Decimal(str(location.longitude))
        guest.check_out_accuracy = Decimal(str(location.accuracy)) if location.accuracy is not None else None
        guest.check_out_distance = Decimal(str(round(geofence.distance_meters, 2)))
        record_event(
            db,
            event_type=AuditEventType.GUEST_CHECK_OUT.value,
            context=context,
            actor_type="guest",
            target_type="guest_visit",
            target_id=str(guest.id),
            metadata={"distance_meters": round(geofence.distance_meters, 2), "gps_accuracy_meters": location.accuracy},
        )
        db.commit()
        return guest, geofence
    except Exception:
        db.rollback()
        raise


def guest_token_expires_in_seconds() -> int:
    return settings.guest_token_hours * 60 * 60
