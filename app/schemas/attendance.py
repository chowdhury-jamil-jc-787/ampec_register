"""Attendance and GPS request/response contracts."""

from datetime import datetime
from decimal import Decimal

from pydantic import Field

from app.schemas.common import APIModel


class LocationPayload(APIModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy: float | None = Field(default=None, ge=0, le=10000)


class AttendancePublic(APIModel):
    id: int
    user_id: int
    status: str
    check_in_at: datetime
    check_out_at: datetime | None
    check_in_latitude: Decimal
    check_in_longitude: Decimal
    check_in_accuracy: Decimal | None
    check_in_distance: Decimal
    check_out_latitude: Decimal | None
    check_out_longitude: Decimal | None
    check_out_accuracy: Decimal | None
    check_out_distance: Decimal | None


class AttendanceStatusResponse(APIModel):
    checked_in: bool
    active_attendance: AttendancePublic | None


class AttendanceActionResponse(APIModel):
    success: bool = True
    message: str
    distance_from_site_meters: float
    attendance: AttendancePublic
