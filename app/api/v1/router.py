"""Version 1 route registration."""

from fastapi import APIRouter

from app.api.v1.endpoints import (
    admin,
    attendance,
    audit,
    auth,
    guests,
    leave_requests,
    permissions,
    shifts,
    teams,
    notifications,
)


router = APIRouter()

router.include_router(teams.router, prefix="/admin/teams", tags=["Team Management"])
router.include_router(notifications.router, prefix="/notifications", tags=["Schedule Notifications"])


# ============================================================
# Authentication
# ============================================================

router.include_router(
    auth.router,
    prefix="/auth",
    tags=["Authentication"],
)


# ============================================================
# Attendance
# ============================================================

router.include_router(
    attendance.router,
    prefix="/attendance",
    tags=["Attendance"],
)


# ============================================================
# Operator's personal weekly roster
# ============================================================

router.include_router(
    shifts.operator_router,
    tags=["Operator Roster"],
)


# ============================================================
# Guests
# ============================================================

router.include_router(
    guests.router,
    prefix="/guests",
    tags=["Guests"],
)


# ============================================================
# Leave Management - Employee/User
# ============================================================

router.include_router(
    leave_requests.router,
    prefix="/leave-requests",
    tags=["Leave Management"],
)


# ============================================================
# Administration
# ============================================================

router.include_router(
    admin.router,
    prefix="/admin",
    tags=["Administration"],
)


# ============================================================
# Leave Management - Administrator
# ============================================================

router.include_router(
    leave_requests.admin_router,
    prefix="/admin/leave-requests",
    tags=["Admin Leave Management"],
)


# ============================================================
# Shift Management - Administrator
# ============================================================

router.include_router(
    shifts.router,
    prefix="/admin",
    tags=["Admin Shift Management"],
)


# ============================================================
# Permission Management - Administrator
# ============================================================

router.include_router(
    permissions.router,
    prefix="/admin",
    tags=["Admin Permission Management"],
)


# ============================================================
# Audit
# ============================================================

router.include_router(
    audit.router,
    prefix="/admin/audit",
    tags=["Audit"],
)
