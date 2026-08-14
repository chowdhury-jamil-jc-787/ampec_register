"""Admin user management and staff monitoring endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import DBSession, PageLimit, require_roles
from app.domain.enums import AttendanceStatus, GuestStatus, UserRole
from app.models.user import User
from app.repositories.attendance import AttendanceRepository
from app.repositories.guests import GuestRepository
from app.repositories.users import UserRepository
from app.schemas.admin import (
    AdminAttendanceClockOutRequest,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.schemas.attendance import AttendancePublic
from app.schemas.common import CursorPage
from app.schemas.guest import GuestPublic
from app.schemas.user import UserPublic
from app.services.admin import (
    admin_clock_out_attendance,
    create_user,
    update_user,
)
from app.services.audit import audit_context_from_request
from app.utils.pagination import decode_cursor, encode_cursor


router = APIRouter()


# ============================================================
# Role Dependencies
# ============================================================

# Only administrators can:
# - create users
# - update users
# - manually Clock Out employees
# - correct missing Clock Out attendance
AdminUser = Annotated[
    User,
    Depends(
        require_roles(
            UserRole.ADMIN
        )
    ),
]


# Admin and Operator can view monitoring information.
StaffUser = Annotated[
    User,
    Depends(
        require_roles(
            UserRole.ADMIN,
            UserRole.OPERATOR,
        )
    ),
]


# ============================================================
# User Management - Create
# ============================================================


@router.post(
    "/users",
    response_model=UserPublic,
    status_code=201,
)
def create_user_endpoint(
    payload: UserCreateRequest,
    request: Request,
    actor: AdminUser,
    db: DBSession,
) -> UserPublic:
    """
    Create a new Ampec Register user.

    Admin only.
    """

    user = create_user(
        db,
        payload=payload,
        actor=actor,
        context=audit_context_from_request(
            request
        ),
    )

    return UserPublic.model_validate(
        user
    )


# ============================================================
# User Management - Update
# ============================================================


@router.patch(
    "/users/{user_id}",
    response_model=UserPublic,
)
def update_user_endpoint(
    user_id: int,
    payload: UserUpdateRequest,
    request: Request,
    actor: AdminUser,
    db: DBSession,
) -> UserPublic:
    """
    Update an existing user.

    Admin only.
    """

    user = update_user(
        db,
        user_id=user_id,
        payload=payload,
        actor=actor,
        context=audit_context_from_request(
            request
        ),
    )

    return UserPublic.model_validate(
        user
    )


# ============================================================
# User Management - List
# ============================================================


@router.get(
    "/users",
    response_model=CursorPage[UserPublic],
)
def list_users(
    _: AdminUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[
        str | None,
        Query(),
    ] = None,
    active: Annotated[
        bool | None,
        Query(),
    ] = None,
) -> CursorPage[UserPublic]:
    """
    List users using cursor-based pagination.

    Admin only.

    Optional:
        active=true
        active=false
    """

    rows = UserRepository(
        db
    ).list(
        cursor_id=decode_cursor(
            cursor
        ),
        limit=limit + 1,
        active_only=active,
    )

    has_more = len(rows) > limit

    items = rows[:limit]

    return CursorPage[UserPublic](
        items=[
            UserPublic.model_validate(
                item
            )
            for item in items
        ],
        next_cursor=(
            encode_cursor(
                items[-1].id
            )
            if has_more and items
            else None
        ),
        has_more=has_more,
        limit=limit,
    )


# ============================================================
# Attendance Monitoring
# ============================================================


@router.get(
    "/attendance",
    response_model=CursorPage[AttendancePublic],
)
def list_attendance(
    _: StaffUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[
        str | None,
        Query(),
    ] = None,
    status: Annotated[
        AttendanceStatus | None,
        Query(
            description=(
                "Optional attendance status filter. "
                "Supported values: checked_in, checked_out, "
                "missing_clock_out."
            )
        ),
    ] = None,
) -> CursorPage[AttendancePublic]:
    """
    List employee attendance records.

    Accessible by:
    - Admin
    - Operator

    Attendance can be filtered by status.

    Examples:

        GET /api/v1/admin/attendance

        GET /api/v1/admin/attendance?status=checked_in

        GET /api/v1/admin/attendance?status=checked_out

        GET /api/v1/admin/attendance?status=missing_clock_out

    The missing_clock_out filter allows the admin dashboard to
    display employees who forgot to Clock Out.
    """

    rows = AttendanceRepository(
        db
    ).list_all(
        cursor_id=decode_cursor(
            cursor
        ),
        limit=limit + 1,
        status=(
            status.value
            if status
            else None
        ),
    )

    has_more = len(rows) > limit

    items = rows[:limit]

    return CursorPage[AttendancePublic](
        items=[
            AttendancePublic.model_validate(
                item
            )
            for item in items
        ],
        next_cursor=(
            encode_cursor(
                items[-1].id
            )
            if has_more and items
            else None
        ),
        has_more=has_more,
        limit=limit,
    )


# ============================================================
# Administrator Manual Clock Out / Missing Clock Out Correction
# ============================================================


@router.patch(
    "/attendance/{attendance_id}/clock-out",
    response_model=AttendancePublic,
)
def admin_clock_out_attendance_endpoint(
    attendance_id: int,
    payload: AdminAttendanceClockOutRequest,
    request: Request,
    actor: AdminUser,
    db: DBSession,
) -> AttendancePublic:
    """
    Administrator manually Clocks Out an attendance session.

    Admin only.

    This endpoint supports TWO scenarios.


    ------------------------------------------------------------
    1. Missing Clock Out Correction
    ------------------------------------------------------------

    Example:

        13 Aug
        08:00 -> Clock In
        Employee forgets Clock Out

        14 Aug
        Employee Clock In again

    Backend automatically leaves:

        13 Aug:
            status = missing_clock_out
            check_out_at = null

    Admin can later call:

        PATCH
        /api/v1/admin/attendance/{attendance_id}/clock-out

    Body:

        {
            "clock_out_at": "2026-08-13T17:15:00+10:00",
            "reason": "Employee forgot to clock out"
        }

    After successful correction:

        status = checked_out
        check_out_at = supplied time


    ------------------------------------------------------------
    2. Clock Out Employee Who Is Currently Clocked In
    ------------------------------------------------------------

    Example:

        Employee:
            08:00 -> currently Clocked In

    Admin may call:

        PATCH
        /api/v1/admin/attendance/{attendance_id}/clock-out

    Body with specific time:

        {
            "clock_out_at": "2026-08-14T16:30:00+10:00",
            "reason": "Supervisor ended employee shift"
        }

    Or body without time:

        {
            "reason": "Supervisor clocked employee out"
        }

    If the attendance is CURRENTLY ACTIVE and clock_out_at is
    omitted, the backend uses the current server time.

    The backend also removes the employee's active_attendance row.

    Therefore:

        GET /api/v1/attendance/status

    immediately returns:

        {
            "checked_in": false,
            "active_attendance": null
        }


    ------------------------------------------------------------
    Validation
    ------------------------------------------------------------

    Backend validates:

    - Attendance exists.
    - Attendance is not already completed.
    - Clock Out is after Clock In.
    - Clock Out is not in the future.
    - Clock Out does not overlap another attendance session.
    - Missing historical attendance requires a Clock Out datetime.
    - Reason is required.
    - Manual change is written to the audit log.
    """

    attendance = (
        admin_clock_out_attendance(
            db,
            attendance_id=attendance_id,
            payload=payload,
            actor=actor,
            context=audit_context_from_request(
                request
            ),
        )
    )

    return AttendancePublic.model_validate(
        attendance
    )


# ============================================================
# Guest Monitoring
# ============================================================


@router.get(
    "/guests",
    response_model=CursorPage[GuestPublic],
)
def list_guests(
    _: StaffUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[
        str | None,
        Query(),
    ] = None,
    status: Annotated[
        GuestStatus | None,
        Query(),
    ] = None,
) -> CursorPage[GuestPublic]:
    """
    List guest visits using cursor-based pagination.

    Accessible by:
    - Admin
    - Operator
    """

    rows = GuestRepository(
        db
    ).list(
        cursor_id=decode_cursor(
            cursor
        ),
        limit=limit + 1,
        status=(
            status.value
            if status
            else None
        ),
    )

    has_more = len(rows) > limit

    items = rows[:limit]

    return CursorPage[GuestPublic](
        items=[
            GuestPublic.model_validate(
                item
            )
            for item in items
        ],
        next_cursor=(
            encode_cursor(
                items[-1].id
            )
            if has_more and items
            else None
        ),
        has_more=has_more,
        limit=limit,
    )