"""Guest registration and visit actions."""

from fastapi import APIRouter, Request

from app.api.deps import DBSession, GuestAuth
from app.core.rate_limit import enforce_guest_register_rate_limit
from app.schemas.attendance import LocationPayload
from app.schemas.guest import GuestActionResponse, GuestPublic, GuestRegisterRequest, GuestRegisterResponse
from app.services.audit import audit_context_from_request
from app.services.guests import (
    check_in_guest,
    check_out_guest,
    get_guest_for_token,
    guest_token_expires_in_seconds,
    register_guest,
)
from app.services.messages import guest_outro_message

router = APIRouter()


@router.post("/register", response_model=GuestRegisterResponse)
def register(payload: GuestRegisterRequest, request: Request, db: DBSession) -> GuestRegisterResponse:
    enforce_guest_register_rate_limit(request)
    guest, token = register_guest(db, payload=payload, context=audit_context_from_request(request))
    return GuestRegisterResponse(
        message="Guest registration created successfully",
        guest_token=token,
        expires_in_seconds=guest_token_expires_in_seconds(),
        guest=GuestPublic.model_validate(guest),
    )


@router.get("/me", response_model=GuestPublic)
def me(principal: GuestAuth, db: DBSession) -> GuestPublic:
    guest = get_guest_for_token(db, guest_id=principal.guest_id, token_jti=principal.token_jti)
    return GuestPublic.model_validate(guest)


@router.post("/check-in", response_model=GuestActionResponse)
def check_in(payload: LocationPayload, request: Request, principal: GuestAuth, db: DBSession) -> GuestActionResponse:
    guest, geofence = check_in_guest(
        db,
        guest_id=principal.guest_id,
        token_jti=principal.token_jti,
        location=payload,
        context=audit_context_from_request(request),
    )
    return GuestActionResponse(
        message=guest_outro_message("check_in"),
        distance_from_site_meters=round(geofence.distance_meters, 2),
        guest=GuestPublic.model_validate(guest),
    )


@router.post("/check-out", response_model=GuestActionResponse)
def check_out(payload: LocationPayload, request: Request, principal: GuestAuth, db: DBSession) -> GuestActionResponse:
    guest, geofence = check_out_guest(
        db,
        guest_id=principal.guest_id,
        token_jti=principal.token_jti,
        location=payload,
        context=audit_context_from_request(request),
    )
    return GuestActionResponse(
        message=guest_outro_message("check_out"),
        distance_from_site_meters=round(geofence.distance_meters, 2),
        guest=GuestPublic.model_validate(guest),
    )
