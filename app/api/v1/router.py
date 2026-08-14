"""Version 1 route registration."""

from fastapi import APIRouter

from app.api.v1.endpoints import (
    admin,
    attendance,
    audit,
    auth,
    guests,
)


router = APIRouter()

router.include_router(
    auth.router,
    prefix="/auth",
    tags=["Authentication"],
)

router.include_router(
    attendance.router,
    prefix="/attendance",
    tags=["Attendance"],
)

router.include_router(
    guests.router,
    prefix="/guests",
    tags=["Guests"],
)

router.include_router(
    admin.router,
    prefix="/admin",
    tags=["Administration"],
)

router.include_router(
    audit.router,
    prefix="/admin/audit",
    tags=["Audit"],
)