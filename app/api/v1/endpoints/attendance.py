"""Employee check-in/check-out and personal attendance history."""

from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.deps import CurrentUser, DBSession, PageLimit
from app.repositories.attendance import AttendanceRepository
from app.schemas.attendance import AttendanceActionResponse, AttendancePublic, AttendanceStatusResponse, LocationPayload
from app.schemas.common import CursorPage
from app.services import attendance as attendance_service
from app.services.audit import audit_context_from_request
from app.services.messages import employee_outro_message
from app.utils.pagination import decode_cursor, encode_cursor

router = APIRouter()


@router.get("/status", response_model=AttendanceStatusResponse)
def status(user: CurrentUser, db: DBSession) -> AttendanceStatusResponse:
    attendance = attendance_service.get_active_attendance(db, user.id)
    return AttendanceStatusResponse(
        checked_in=attendance is not None,
        active_attendance=AttendancePublic.model_validate(attendance) if attendance else None,
    )


@router.post("/check-in", response_model=AttendanceActionResponse)
def check_in(payload: LocationPayload, request: Request, user: CurrentUser, db: DBSession) -> AttendanceActionResponse:
    attendance, geofence = attendance_service.check_in(
        db,
        user=user,
        location=payload,
        context=audit_context_from_request(request),
    )
    return AttendanceActionResponse(
        message=employee_outro_message(user.full_name, "check_in"),
        distance_from_site_meters=round(geofence.distance_meters, 2),
        attendance=AttendancePublic.model_validate(attendance),
    )


@router.post("/check-out", response_model=AttendanceActionResponse)
def check_out(payload: LocationPayload, request: Request, user: CurrentUser, db: DBSession) -> AttendanceActionResponse:
    attendance, geofence = attendance_service.check_out(
        db,
        user=user,
        location=payload,
        context=audit_context_from_request(request),
    )
    return AttendanceActionResponse(
        message=employee_outro_message(user.full_name, "check_out"),
        distance_from_site_meters=round(geofence.distance_meters, 2),
        attendance=AttendancePublic.model_validate(attendance),
    )


@router.get("/history", response_model=CursorPage[AttendancePublic])
def history(
    user: CurrentUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[str | None, Query()] = None,
) -> CursorPage[AttendancePublic]:
    rows = AttendanceRepository(db).list_for_user(user_id=user.id, cursor_id=decode_cursor(cursor), limit=limit + 1)
    has_more = len(rows) > limit
    items = rows[:limit]
    return CursorPage[AttendancePublic](
        items=[AttendancePublic.model_validate(item) for item in items],
        has_more=has_more,
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        limit=limit,
    )
