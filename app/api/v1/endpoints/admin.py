"""Admin user management and staff monitoring endpoints."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import DBSession, PageLimit, require_roles
from app.core.config import settings
from app.domain.enums import AttendanceStatus, GuestStatus, UserRole
from app.models.user import User
from app.repositories.attendance import AttendanceRepository
from app.repositories.guests import GuestRepository
from app.repositories.users import UserRepository
from app.schemas.admin import (
    AdminAttendanceClockOutRequest,
    AdminDashboardActiveAttendance,
    AdminDashboardResponse,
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
# - view the full administrator dashboard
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
# Dashboard Time Helpers
# ============================================================


def _dashboard_business_timezone() -> ZoneInfo:
    """
    Return the configured attendance business timezone.

    Normally:

        Australia/Sydney

    The administrator dashboard must never use the phone/device
    timezone to determine what "today" means.
    """

    try:
        return ZoneInfo(
            settings.business_timezone
        )
    except Exception as exc:
        raise RuntimeError(
            "Invalid BUSINESS_TIMEZONE: "
            f"{settings.business_timezone}"
        ) from exc


def _dashboard_business_date(
    server_now: datetime,
) -> date:
    """
    Convert the authoritative server UTC snapshot into the configured
    business date.

    Example:

        UTC:
            2026-08-13 14:30

        Australia/Sydney:
            2026-08-14 00:30

        Dashboard business date:
            2026-08-14
    """

    if server_now.tzinfo is None:
        server_now = server_now.replace(
            tzinfo=timezone.utc
        )

    return (
        server_now
        .astimezone(
            _dashboard_business_timezone()
        )
        .date()
    )


def _dashboard_business_range_utc(
    business_date: date,
) -> tuple[datetime, datetime]:
    """
    Convert one configured business date to the UTC-naive boundaries
    used by the database.

    Range:

        start_at <= timestamp < end_at

    Both day boundaries are converted independently so daylight-saving
    timezone changes remain correct.
    """

    business_timezone = (
        _dashboard_business_timezone()
    )

    business_start = datetime.combine(
        business_date,
        time.min,
        tzinfo=business_timezone,
    )

    business_end = datetime.combine(
        business_date
        + timedelta(days=1),
        time.min,
        tzinfo=business_timezone,
    )

    start_at = (
        business_start
        .astimezone(
            timezone.utc
        )
        .replace(
            tzinfo=None
        )
    )

    end_at = (
        business_end
        .astimezone(
            timezone.utc
        )
        .replace(
            tzinfo=None
        )
    )

    return (
        start_at,
        end_at,
    )


def _dashboard_utc_aware(
    value: datetime,
) -> datetime:
    """
    Convert a database datetime into timezone-aware UTC.

    Database values may be returned as timezone-naive UTC values.
    The dashboard API must return timezone-aware datetimes.
    """

    if value.tzinfo is None:
        return value.replace(
            tzinfo=timezone.utc
        )

    return value.astimezone(
        timezone.utc
    )


def _dashboard_employee_name(
    user: User,
) -> str:
    """
    Return a safe display name for the live attendance table.
    """

    full_name = (
        user.full_name
        or ""
    ).strip()

    if full_name:
        return full_name

    username = (
        user.username
        or ""
    ).strip()

    if username:
        return username

    employee_no = (
        user.employee_no
        or ""
    ).strip()

    if employee_no:
        return employee_no

    return f"Employee {user.id}"


# ============================================================
# Administrator Dashboard
# ============================================================


@router.get(
    "/dashboard",
    response_model=AdminDashboardResponse,
)
def admin_dashboard(
    _: AdminUser,
    db: DBSession,
) -> AdminDashboardResponse:
    """
    Return the administrator dashboard summary.

    Admin only.


    ============================================================
    KPI Definitions
    ============================================================

    Total Employees
    ------------------------------------------------------------

    Active users where:

        role = employee
        is_active = true


    Clocked In Today
    ------------------------------------------------------------

    Active employee accounts that recorded at least one Clock In
    during the CURRENT configured business date.

    An employee remains counted after Clock Out.

    Multiple Clock In sessions during the same day count only once.


    Not Clocked In Today
    ------------------------------------------------------------

    Active employee accounts that have not recorded any Clock In
    during the current configured business date.

    Formula:

        total_employees - clocked_in_today


    Guests Today
    ------------------------------------------------------------

    Guest visits whose actual check_in_at belongs to the current
    configured business date.

    Guests who are only registered are not counted.


    Active Now
    ------------------------------------------------------------

    Active employee attendance sessions for the current business date.

    ActiveAttendance is used as the source of truth.

    These rows power the live Clocked In table in the mobile Admin
    Dashboard.


    ============================================================
    Time Handling
    ============================================================

    "Today" is determined by BUSINESS_TIMEZONE.

    Normally:

        Australia/Sydney

    Device timezone is never used.

    server_now is captured once at the beginning of this request.

    Each live attendance row receives:

        elapsed_seconds

    calculated from the SAME server_now snapshot.

    Flutter may increase that value once per second until the next
    dashboard refresh.
    """

    # ------------------------------------------------------------
    # One authoritative server snapshot for the entire response.
    # ------------------------------------------------------------

    server_now = datetime.now(
        timezone.utc
    )

    business_date = (
        _dashboard_business_date(
            server_now
        )
    )

    business_start_at, business_end_at = (
        _dashboard_business_range_utc(
            business_date
        )
    )

    user_repository = UserRepository(
        db
    )

    attendance_repository = AttendanceRepository(
        db
    )

    guest_repository = GuestRepository(
        db
    )

    # ============================================================
    # KPI 1 - Total Employees
    # ============================================================

    total_employees = (
        user_repository
        .count_active_employees()
    )

    # ============================================================
    # KPI 2 - Employees Who Clocked In Today
    # ============================================================

    checked_in_user_ids = (
        attendance_repository
        .list_user_ids_checked_in_on_business_day(
            business_date=business_date,
        )
    )

    clocked_in_today = (
        user_repository
        .count_active_employees_by_ids(
            user_ids=checked_in_user_ids,
        )
    )

    # ============================================================
    # KPI 3 - Employees Who Did Not Clock In Today
    # ============================================================

    not_clocked_in_today = max(
        total_employees
        - clocked_in_today,
        0,
    )

    # ============================================================
    # KPI 4 - Guests Today
    # ============================================================

    guests_today = (
        guest_repository
        .count_checked_in_between(
            start_at=business_start_at,
            end_at=business_end_at,
        )
    )

    # ============================================================
    # Live Attendance
    # ============================================================

    active_attendance_rows = (
        attendance_repository
        .list_active_on_business_day(
            business_date=business_date,
        )
    )

    # ------------------------------------------------------------
    # Load only the active employee accounts required by the table.
    #
    # This also protects the dashboard from accidentally displaying
    # Admin/Operator attendance if those roles ever generate an
    # attendance row.
    # ------------------------------------------------------------

    active_user_ids = [
        attendance.user_id
        for attendance in active_attendance_rows
    ]

    active_employees = (
        user_repository
        .list_active_employees_by_ids(
            user_ids=active_user_ids,
        )
    )

    employee_by_id = {
        employee.id: employee
        for employee in active_employees
    }

    live_items: list[
        AdminDashboardActiveAttendance
    ] = []

    for attendance in active_attendance_rows:
        employee = employee_by_id.get(
            attendance.user_id
        )

        # --------------------------------------------------------
        # Only ACTIVE employee-role accounts belong in the Admin
        # Dashboard live employee table.
        # --------------------------------------------------------

        if employee is None:
            continue

        if attendance.check_in_at is None:
            continue

        check_in_at = (
            _dashboard_utc_aware(
                attendance.check_in_at
            )
        )

        elapsed_seconds = max(
            int(
                (
                    server_now
                    - check_in_at
                ).total_seconds()
            ),
            0,
        )

        live_items.append(
            AdminDashboardActiveAttendance(
                attendance_id=attendance.id,
                user_id=employee.id,
                employee_no=employee.employee_no,
                username=employee.username,
                full_name=(
                    _dashboard_employee_name(
                        employee
                    )
                ),
                check_in_at=check_in_at,
                elapsed_seconds=elapsed_seconds,
            )
        )

    # ------------------------------------------------------------
    # Keep the live table deterministic.
    #
    # Longest-running current session first.
    # ------------------------------------------------------------

    live_items.sort(
        key=lambda item: (
            item.check_in_at,
            item.attendance_id,
        )
    )

    return AdminDashboardResponse(
        business_date=business_date,
        server_now=server_now,
        total_employees=total_employees,
        clocked_in_today=clocked_in_today,
        not_clocked_in_today=not_clocked_in_today,
        guests_today=guests_today,
        active_now=len(
            live_items
        ),
        active_attendance=live_items,
    )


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
    List guest visits using cursor-based paginationc.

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