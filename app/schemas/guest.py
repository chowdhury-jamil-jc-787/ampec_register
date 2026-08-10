"""Guest registration and visit contracts."""

from datetime import datetime
from decimal import Decimal

from pydantic import Field

from app.schemas.common import APIModel


class GuestRegisterRequest(APIModel):
    full_name: str = Field(min_length=2, max_length=200)
    company_name: str = Field(min_length=2, max_length=200)
    reason: str = Field(min_length=2, max_length=500)
    host_name: str | None = Field(default=None, max_length=200)


class GuestPublic(APIModel):
    id: int
    full_name: str
    company_name: str
    reason: str
    host_name: str | None
    status: str
    check_in_at: datetime | None
    check_out_at: datetime | None
    check_in_latitude: Decimal | None
    check_in_longitude: Decimal | None
    check_in_accuracy: Decimal | None
    check_in_distance: Decimal | None
    check_out_latitude: Decimal | None
    check_out_longitude: Decimal | None
    check_out_accuracy: Decimal | None
    check_out_distance: Decimal | None
    created_at: datetime


class GuestRegisterResponse(APIModel):
    success: bool = True
    message: str
    guest_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    guest: GuestPublic


class GuestActionResponse(APIModel):
    success: bool = True
    message: str
    distance_from_site_meters: float
    guest: GuestPublic
