"""Admin user management and staff monitoring endpoints."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import AwareDatetime, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import joinedload, raiseload

from app.api.deps import DBSession, PageLimit, require_permission
from app.core.config import settings
from app.domain.enums import AttendanceStatus, GuestStatus, PermissionCode, UserRole
from app.domain.leave_enums import LeaveRequestStatus, LeaveType
from app.models.leave_request import LeaveRequest
from app.models.leave_request_date import LeaveRequestDate
from app.models.user import User
from app.repositories.attendance import AttendanceRepository
from app.repositories.guests import GuestRepository
from app.repositories.leave_requests import LeaveRequestRepository
from app.repositories.permissions import PermissionRepository
from app.repositories.users import UserRepository
from app.schemas.admin import (
    AdminAttendanceClockOutRequest,
    AdminAttendanceWeeklyRemarkResponse,
    AdminAttendanceWeeklyRemarkUpsertRequest,
    AdminAttendanceWeeklyRemarksResponse,
    AdminDashboardAttendanceSession,
    AdminDashboardLeaveToday,
    AdminDashboardResponse,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.schemas.attendance import AttendancePublic
from app.schemas.common import APIModel, CursorPage
from app.schemas.guest import AdminGuestUpdateRequest, GuestPublic
from app.schemas.leave_request import AdminLeaveCalendarItem, AdminLeaveCalendarResponse
from app.schemas.user import UserPublic
from app.services.admin import (
    admin_clock_out_attendance,
    create_user,
    delete_weekly_attendance_remark,
    list_weekly_attendance_remarks,
    list_weekly_attendance_sessions,
    save_weekly_attendance_remark,
    update_user,
)
from app.services.audit import audit_context_from_request
from app.services.guests import delete_admin_guest, update_admin_guest
from app.utils.pagination import decode_cursor, encode_cursor

router = APIRouter()

DashboardViewUser = Annotated[User, Depends(require_permission(PermissionCode.DASHBOARD_VIEW))]
LeaveCalendarViewUser = Annotated[User, Depends(require_permission(PermissionCode.LEAVE_VIEW))]
UserViewUser = Annotated[User, Depends(require_permission(PermissionCode.USERS_VIEW))]
UserCreateUser = Annotated[User, Depends(require_permission(PermissionCode.USERS_CREATE))]
UserEditUser = Annotated[User, Depends(require_permission(PermissionCode.USERS_EDIT))]
AttendanceViewUser = Annotated[User, Depends(require_permission(PermissionCode.ATTENDANCE_VIEW))]
AttendanceClockOutUser = Annotated[User, Depends(require_permission(PermissionCode.ATTENDANCE_CLOCK_OUT))]
AttendanceManageUser = Annotated[User, Depends(require_permission(PermissionCode.ATTENDANCE_MANAGE))]
GuestViewUser = Annotated[User, Depends(require_permission(PermissionCode.GUESTS_VIEW))]
GuestEditUser = Annotated[User, Depends(require_permission(PermissionCode.GUESTS_EDIT))]
GuestDeleteUser = Annotated[User, Depends(require_permission(PermissionCode.GUESTS_DELETE))]


def _dashboard_business_timezone() -> ZoneInfo:
    try:
        return ZoneInfo(settings.business_timezone)
    except Exception as exc:
        raise RuntimeError(f"Invalid BUSINESS_TIMEZONE: {settings.business_timezone}") from exc


def _dashboard_business_date(server_now: datetime) -> date:
    if server_now.tzinfo is None:
        server_now = server_now.replace(tzinfo=timezone.utc)
    return server_now.astimezone(_dashboard_business_timezone()).date()


def _dashboard_business_range_utc(business_date: date) -> tuple[datetime, datetime]:
    business_timezone = _dashboard_business_timezone()
    business_start = datetime.combine(
        business_date, time.min, tzinfo=business_timezone,
    )
    business_end = datetime.combine(
        business_date + timedelta(days=1), time.min, tzinfo=business_timezone,
    )
    start_at = business_start.astimezone(timezone.utc).replace(tzinfo=None)
    end_at = business_end.astimezone(timezone.utc).replace(tzinfo=None)
    return start_at, end_at


def _dashboard_utc_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _dashboard_employee_name(user: User) -> str:
    full_name = (user.full_name or "").strip()
    if full_name:
        return full_name
    username = (user.username or "").strip()
    if username:
        return username
    employee_no = (user.employee_no or "").strip()
    if employee_no:
        return employee_no
    return f"Employee {user.id}"


def _dashboard_attendance_status(value: object) -> str:
    return str(getattr(value, "value", value))


def _dashboard_duration_seconds(
    *, check_in_at: datetime, check_out_at: datetime | None,
    status: str, server_now: datetime,
) -> int:
    check_in_utc = _dashboard_utc_aware(check_in_at)
    if check_out_at is not None:
        check_out_utc = _dashboard_utc_aware(check_out_at)
        return max(int((check_out_utc - check_in_utc).total_seconds()), 0)
    if status == "checked_in":
        return max(int((server_now - check_in_utc).total_seconds()), 0)
    return 0


def _can_view_leave(db: DBSession, actor: User) -> bool:
    return actor.role == UserRole.ADMIN.value or PermissionRepository(db).role_has_permission(
        role=actor.role, permission_code=PermissionCode.LEAVE_VIEW.value,
    )


def _approved_leave_dates(
    db: DBSession, *, actor: User, start_date: date, end_date: date,
) -> list[tuple[LeaveRequest, LeaveRequestDate]]:
    """Use individual approved dates and apply visibility before loading rows."""
    stmt = (
        select(LeaveRequest, LeaveRequestDate)
        .join(LeaveRequestDate, LeaveRequestDate.leave_request_id == LeaveRequest.id)
        .options(raiseload("*"), joinedload(LeaveRequest.applicant))
        .where(
            LeaveRequest.status == LeaveRequestStatus.APPROVED.value,
            LeaveRequestDate.leave_date.between(start_date, end_date),
        )
        .order_by(
            LeaveRequestDate.leave_date, LeaveRequest.user_id,
            LeaveRequest.id, LeaveRequestDate.id,
        )
    )
    if actor.role == UserRole.OPERATOR.value:
        # A calendar grant gives an operator access to personal leave only.
        stmt = stmt.where(LeaveRequest.user_id == actor.id)
    elif actor.role != UserRole.ADMIN.value:
        stmt = stmt.where(LeaveRequest.user_id.in_(
            UserRepository(db).active_operator_ids_query(actor=actor)
        ))
    return [(request, day) for request, day in db.execute(stmt)]


def _pending_leave_count(db: DBSession, actor: User) -> int:
    if actor.role == UserRole.ADMIN.value:
        return LeaveRequestRepository(db).count_pending_for_admin()
    stmt = select(func.count(LeaveRequest.id)).where(
        LeaveRequest.status == LeaveRequestStatus.PENDING.value,
        LeaveRequest.user_id.in_(UserRepository(db).active_operator_ids_query(actor=actor)),
    )
    return int(db.scalar(stmt) or 0)


@router.get("/dashboard", response_model=AdminDashboardResponse)
def admin_dashboard(actor: DashboardViewUser, db: DBSession) -> AdminDashboardResponse:
    """Return attendance and leave visible to the signed-in manager."""
    server_now = datetime.now(timezone.utc)
    business_date = _dashboard_business_date(server_now)
    business_start_at, business_end_at = _dashboard_business_range_utc(business_date)

    attendance_repository = AttendanceRepository(db, actor=actor)
    guest_repository = GuestRepository(db)

    total_clock_out_today = attendance_repository.count_clock_outs_on_business_day(
        business_date=business_date,
    )
    guests_today = guest_repository.count_checked_in_between(
        start_at=business_start_at, end_at=business_end_at,
    )
    can_view_leave = _can_view_leave(db, actor)
    pending_leave_requests = _pending_leave_count(db, actor) if can_view_leave else 0
    attendance_rows = attendance_repository.list_sessions_clocked_in_on_business_day(
        business_date=business_date,
    )

    attendance_users = UserRepository(db).list_active_operators_by_ids(
        actor=actor, user_ids=[row.user_id for row in attendance_rows],
    )
    attendance_user_by_id = {user.id: user for user in attendance_users}
    today_attendance: list[AdminDashboardAttendanceSession] = []

    for attendance in attendance_rows:
        user = attendance_user_by_id.get(attendance.user_id)
        if user is None or attendance.check_in_at is None:
            continue

        check_in_at = _dashboard_utc_aware(attendance.check_in_at)
        check_out_at = (
            _dashboard_utc_aware(attendance.check_out_at)
            if attendance.check_out_at is not None else None
        )
        status_value = _dashboard_attendance_status(attendance.status)
        duration_seconds = _dashboard_duration_seconds(
            check_in_at=check_in_at,
            check_out_at=check_out_at,
            status=status_value,
            server_now=server_now,
        )

        today_attendance.append(
            AdminDashboardAttendanceSession(
                attendance_id=attendance.id,
                user_id=user.id,
                employee_no=user.employee_no,
                username=user.username,
                full_name=_dashboard_employee_name(user),
                department=user.department,
                position=user.position,
                check_in_at=check_in_at,
                check_out_at=check_out_at,
                status=status_value,
                duration_seconds=duration_seconds,
            )
        )

    today_attendance.sort(key=lambda item: (item.check_in_at, item.attendance_id))

    approved_leave_rows = _approved_leave_dates(
        db, actor=actor, start_date=business_date, end_date=business_date,
    ) if can_view_leave else []
    leave_today_users: list[AdminDashboardLeaveToday] = []
    leave_user_ids_seen: set[int] = set()

    for leave_request, _ in approved_leave_rows:
        if leave_request.user_id in leave_user_ids_seen:
            continue
        applicant = leave_request.applicant
        if applicant is None:
            continue

        leave_user_ids_seen.add(leave_request.user_id)
        leave_today_users.append(
            AdminDashboardLeaveToday(
                leave_request_id=leave_request.id,
                user_id=applicant.id,
                employee_no=applicant.employee_no,
                username=applicant.username,
                full_name=_dashboard_employee_name(applicant),
                department=applicant.department,
                position=applicant.position,
                leave_type=leave_request.leave_type,
                other_leave_type=leave_request.other_leave_type,
                start_date=leave_request.start_date,
                end_date=leave_request.end_date,
                total_days=leave_request.total_days,
            )
        )

    leave_today_users.sort(
        key=lambda item: (
            item.full_name.lower(),
            item.employee_no.lower(),
            item.leave_request_id,
        )
    )

    return AdminDashboardResponse(
        business_date=business_date,
        server_now=server_now,
        total_clock_in_today=len(today_attendance),
        total_clock_out_today=total_clock_out_today,
        guests_today=guests_today,
        leave_today=len(leave_today_users),
        pending_leave_requests=pending_leave_requests,
        today_attendance=today_attendance,
        leave_today_users=leave_today_users,
    )


@router.get("/leave-calendar", response_model=AdminLeaveCalendarResponse)
def admin_leave_calendar(
    actor: LeaveCalendarViewUser,
    db: DBSession,
    start_date: Annotated[date, Query(description="Inclusive first date of the Leave Calendar range.")],
    end_date: Annotated[date, Query(description="Inclusive final date of the Leave Calendar range.")],
) -> AdminLeaveCalendarResponse:
    """Return approved leave dates for the selected calendar period."""
    if end_date < start_date:
        raise HTTPException(
            status_code=422,
            detail="end_date must be greater than or equal to start_date",
        )
    if (end_date - start_date).days + 1 > 366:
        raise HTTPException(
            status_code=422,
            detail="Leave calendar range cannot exceed 366 days",
        )

    calendar_rows = _approved_leave_dates(
        db, actor=actor,
        start_date=start_date, end_date=end_date,
    )
    calendar_items: list[AdminLeaveCalendarItem] = []

    for leave_request, leave_request_date in calendar_rows:
        applicant = leave_request.applicant
        if applicant is None:
            continue

        calendar_items.append(
            AdminLeaveCalendarItem(
                leave_date=leave_request_date.leave_date,
                leave_request_id=leave_request.id,
                user_id=applicant.id,
                employee_no=applicant.employee_no,
                username=applicant.username,
                full_name=_dashboard_employee_name(applicant),
                department=applicant.department,
                position=applicant.position,
                leave_type=leave_request.leave_type,
                other_leave_type=leave_request.other_leave_type,
                start_date=leave_request.start_date,
                end_date=leave_request.end_date,
                total_days=leave_request.total_days,
            )
        )

    calendar_items.sort(
        key=lambda item: (
            item.leave_date,
            item.full_name.lower(),
            item.employee_no.lower(),
            item.leave_request_id,
        )
    )

    return AdminLeaveCalendarResponse(
        start_date=start_date,
        end_date=end_date,
        items=calendar_items,
    )


@router.post("/users", response_model=UserPublic, status_code=201)
def create_user_endpoint(
    payload: UserCreateRequest, request: Request, actor: UserCreateUser, db: DBSession,
) -> UserPublic:
    user = create_user(
        db, payload=payload, actor=actor,
        context=audit_context_from_request(request),
    )
    return UserPublic.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserPublic)
def update_user_endpoint(
    user_id: int, payload: UserUpdateRequest, request: Request,
    actor: UserEditUser, db: DBSession,
) -> UserPublic:
    user = update_user(
        db, user_id=user_id, payload=payload, actor=actor,
        context=audit_context_from_request(request),
    )
    return UserPublic.model_validate(user)


@router.get("/users", response_model=CursorPage[UserPublic])
def list_users(
    _: UserViewUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[str | None, Query()] = None,
    active: Annotated[bool | None, Query()] = None,
) -> CursorPage[UserPublic]:
    rows = UserRepository(db).list(
        cursor_id=decode_cursor(cursor),
        limit=limit + 1,
        active_only=active,
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    return CursorPage[UserPublic](
        items=[UserPublic.model_validate(item) for item in items],
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        has_more=has_more,
        limit=limit,
    )


@router.get("/attendance", response_model=CursorPage[AttendancePublic])
def list_attendance(
    actor: AttendanceViewUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[str | None, Query()] = None,
    status: Annotated[AttendanceStatus | None, Query(description="Optional attendance status filter.")] = None,
    start_date: Annotated[date | None, Query(description="Inclusive first Sydney business date.")] = None,
    end_date: Annotated[date | None, Query(description="Inclusive final Sydney business date.")] = None,
) -> CursorPage[AttendancePublic]:
    if start_date is not None and end_date is not None:
        if end_date < start_date:
            raise HTTPException(
                status_code=422,
                detail="end_date must be greater than or equal to start_date",
            )
        if (end_date - start_date).days > 365:
            raise HTTPException(
                status_code=422,
                detail="Attendance date range cannot exceed 366 days",
            )

    rows = AttendanceRepository(db, actor=actor).list_all(
        cursor_id=decode_cursor(cursor),
        limit=limit + 1,
        status=status.value if status else None,
        start_date=start_date,
        end_date=end_date,
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    return CursorPage[AttendancePublic](
        items=[AttendancePublic.model_validate(item) for item in items],
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        has_more=has_more,
        limit=limit,
    )


# Weekly Attendance Schemas
class AdminWeeklyAttendanceSession(APIModel):
    id: int = Field(ge=1)
    check_in_at: AwareDatetime
    check_out_at: AwareDatetime | None = None
    status: str
    duration_seconds: int = Field(ge=0)
    check_in_distance: float | None = None
    check_out_distance: float | None = None


class AdminWeeklyAttendanceLeave(APIModel):
    """Approved leave information for an individual business date."""

    leave_request_id: int | None = Field(default=None, ge=1)
    leave_type: LeaveType | None = None
    other_leave_type: str | None = None


class AdminWeeklyAttendanceDay(APIModel):
    date: date
    sessions: list[AdminWeeklyAttendanceSession] = Field(default_factory=list)
    completed_seconds: int = Field(default=0, ge=0)
    incomplete_count: int = Field(default=0, ge=0)
    approved_leaves: list[AdminWeeklyAttendanceLeave] = Field(default_factory=list)
    leave_attendance_conflict: bool = False


class AdminWeeklyAttendanceEmployee(APIModel):
    user_id: int = Field(ge=1)
    employee_no: str
    full_name: str
    department: str | None = None
    days: dict[str, AdminWeeklyAttendanceDay]
    workday_seconds: int = Field(ge=0)
    weekend_seconds: int = Field(ge=0)
    period_seconds: int = Field(ge=0)
    incomplete_count: int = Field(ge=0)
    remarks: str | None = None
    remarks_updated_at: AwareDatetime | None = None
    remarks_updated_by: int | None = None


class AdminWeeklyAttendanceReportResponse(APIModel):
    start_date: date
    end_date: date
    workdays: list[date]
    weekend_dates: list[date]
    timezone: str
    generated_at: AwareDatetime
    employees: list[AdminWeeklyAttendanceEmployee]
    completed_seconds: int = Field(ge=0)
    incomplete_count: int = Field(ge=0)


@router.get("/attendance/weekly-report", response_model=AdminWeeklyAttendanceReportResponse)
def admin_weekly_attendance_report(
    actor: AttendanceViewUser,
    db: DBSession,
    week_start: Annotated[
        date | None,
        Query(description="Any Sydney date within the requested pay week."),
    ] = None,
) -> AdminWeeklyAttendanceReportResponse:
    """Return Wednesday-Tuesday attendance and approved leave, excluding administrators."""
    tz = _dashboard_business_timezone()
    anchor = week_start or datetime.now(tz).date()
    first_day = anchor - timedelta(days=(anchor.weekday() - 2) % 7)
    workdays = [first_day + timedelta(days=i) for i in (0, 1, 2, 5, 6)]
    weekend_dates = [first_day + timedelta(days=i) for i in (3, 4)]
    all_dates = [first_day + timedelta(days=i) for i in range(7)]

    sessions = list_weekly_attendance_sessions(
        db, week_start_date=first_day, actor=actor,
    )
    manual_remarks = list_weekly_attendance_remarks(
        db, week_start_date=first_day, actor=actor,
    )
    remark_by_user = {
        remark.user_id: remark for remark in manual_remarks
    }

    can_view_leave = _can_view_leave(db, actor)
    leave_rows = _approved_leave_dates(
        db, actor=actor, start_date=first_day, end_date=all_dates[-1],
    )
    leaves_by_user: dict[int, dict[str, list[AdminWeeklyAttendanceLeave]]] = {}

    for leave_request, leave_date_row in leave_rows:
        day_key = leave_date_row.leave_date.isoformat()
        leaves_by_user.setdefault(
            leave_request.user_id, {}
        ).setdefault(day_key, []).append(
            AdminWeeklyAttendanceLeave(
                leave_request_id=leave_request.id if can_view_leave else None,
                leave_type=leave_request.leave_type if can_view_leave else None,
                other_leave_type=leave_request.other_leave_type if can_view_leave else None,
            )
        )

    active_ids = UserRepository(db).active_operator_ids_query(actor=actor)
    visible = User.id.in_(active_ids)
    if actor.role == UserRole.ADMIN.value:
        # Preserve historical payroll data, including staff who have left.
        relevant_ids = {row.user_id for row in sessions}
        relevant_ids.update(remark_by_user)
        relevant_ids.update(leaves_by_user)
        if relevant_ids:
            visible = or_(visible, and_(
                User.role.in_((UserRole.OPERATOR.value, UserRole.EMPLOYEE.value)),
                User.id.in_(relevant_ids),
            ))
    users_stmt = select(User).where(visible)
    users = list(db.scalars(users_stmt))
    users.sort(
        key=lambda person: (
            _dashboard_employee_name(person).casefold(),
            str(person.employee_no or "").casefold(),
            person.id,
        )
    )

    sessions_by_user: dict[int, list] = {}
    for session in sessions:
        sessions_by_user.setdefault(session.user_id, []).append(session)

    employee_items: list[AdminWeeklyAttendanceEmployee] = []
    report_seconds = 0
    report_incomplete = 0

    for employee in users:
        day_map: dict[str, AdminWeeklyAttendanceDay] = {
            day.isoformat(): AdminWeeklyAttendanceDay(date=day)
            for day in all_dates
        }

        # Preserve every original attendance session.
        for session in sessions_by_user.get(employee.id, []):
            if session.check_in_at is None:
                continue

            checked_in = _dashboard_utc_aware(session.check_in_at)
            key = checked_in.astimezone(tz).date().isoformat()
            current_day = day_map.get(key)
            if current_day is None:
                continue

            checked_out = (
                _dashboard_utc_aware(session.check_out_at)
                if session.check_out_at is not None else None
            )
            status_value = _dashboard_attendance_status(session.status)
            complete = (
                status_value == AttendanceStatus.CHECKED_OUT.value
                and checked_out is not None
                and checked_out > checked_in
            )
            seconds = (
                int((checked_out - checked_in).total_seconds())
                if complete else 0
            )

            current_day.sessions.append(
                AdminWeeklyAttendanceSession(
                    id=session.id,
                    check_in_at=checked_in,
                    check_out_at=checked_out,
                    status=status_value,
                    duration_seconds=seconds,
                    check_in_distance=(
                        float(session.check_in_distance)
                        if session.check_in_distance is not None else None
                    ),
                    check_out_distance=(
                        float(session.check_out_distance)
                        if session.check_out_distance is not None else None
                    ),
                )
            )
            current_day.completed_seconds += seconds
            if not complete:
                current_day.incomplete_count += 1

        # Attach approved leave without replacing actual attendance sessions.
        for day_key, leaves in leaves_by_user.get(employee.id, {}).items():
            day = day_map.get(day_key)
            if day is not None:
                day.approved_leaves = leaves
                day.leave_attendance_conflict = bool(day.sessions)

        # Worked-hour totals deliberately exclude approved leave.
        workday_seconds = sum(
            day_map[day.isoformat()].completed_seconds for day in workdays
        )
        weekend_seconds = sum(
            day_map[day.isoformat()].completed_seconds for day in weekend_dates
        )
        employee_incomplete = sum(
            day.incomplete_count for day in day_map.values()
        )
        remark = remark_by_user.get(employee.id)

        employee_items.append(
            AdminWeeklyAttendanceEmployee(
                user_id=employee.id,
                employee_no=employee.employee_no,
                full_name=_dashboard_employee_name(employee),
                department=employee.department,
                days=day_map,
                workday_seconds=workday_seconds,
                weekend_seconds=weekend_seconds,
                period_seconds=workday_seconds + weekend_seconds,
                incomplete_count=employee_incomplete,
                remarks=remark.remarks if remark else None,
                remarks_updated_at=remark.updated_at if remark else None,
                remarks_updated_by=remark.updated_by if remark else None,
            )
        )
        report_seconds += workday_seconds + weekend_seconds
        report_incomplete += employee_incomplete

    return AdminWeeklyAttendanceReportResponse(
        start_date=first_day,
        end_date=first_day + timedelta(days=6),
        workdays=workdays,
        weekend_dates=weekend_dates,
        timezone=settings.business_timezone,
        generated_at=datetime.now(timezone.utc),
        employees=employee_items,
        completed_seconds=report_seconds,
        incomplete_count=report_incomplete,
    )


@router.get("/attendance/weekly-remarks", response_model=AdminAttendanceWeeklyRemarksResponse)
def get_admin_attendance_weekly_remarks(
    actor: AttendanceViewUser,
    db: DBSession,
    week_start_date: Annotated[date, Query(description="Pay-week Wednesday")],
) -> AdminAttendanceWeeklyRemarksResponse:
    items = list_weekly_attendance_remarks(
        db, week_start_date=week_start_date, actor=actor,
    )
    return AdminAttendanceWeeklyRemarksResponse(
        week_start_date=week_start_date,
        items=items,
    )


@router.put("/attendance/weekly-remarks", response_model=AdminAttendanceWeeklyRemarkResponse)
def put_admin_attendance_weekly_remark(
    payload: AdminAttendanceWeeklyRemarkUpsertRequest,
    request: Request,
    actor: AttendanceManageUser,
    db: DBSession,
) -> AdminAttendanceWeeklyRemarkResponse:
    return save_weekly_attendance_remark(
        db, payload=payload, actor=actor,
        context=audit_context_from_request(request),
    )


@router.delete("/attendance/weekly-remarks/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_admin_attendance_weekly_remark_endpoint(
    user_id: int,
    request: Request,
    actor: AttendanceManageUser,
    db: DBSession,
    week_start_date: Annotated[date, Query(description="Pay-week Wednesday")],
) -> Response:
    delete_weekly_attendance_remark(
        db, user_id=user_id, week_start_date=week_start_date,
        actor=actor, context=audit_context_from_request(request),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/attendance/{attendance_id}/clock-out", response_model=AttendancePublic)
def admin_clock_out_attendance_endpoint(
    attendance_id: int,
    payload: AdminAttendanceClockOutRequest,
    request: Request,
    actor: AttendanceClockOutUser,
    db: DBSession,
) -> AttendancePublic:
    attendance = admin_clock_out_attendance(
        db, attendance_id=attendance_id, payload=payload,
        actor=actor, context=audit_context_from_request(request),
    )
    return AttendancePublic.model_validate(attendance)


@router.get("/guests", response_model=CursorPage[GuestPublic])
def list_guests(
    _: GuestViewUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[str | None, Query()] = None,
    status: Annotated[GuestStatus | None, Query()] = None,
) -> CursorPage[GuestPublic]:
    rows = GuestRepository(db).list(
        cursor_id=decode_cursor(cursor),
        limit=limit + 1,
        status=status.value if status else None,
    )
    has_more = len(rows) > limit
    items = rows[:limit]
    return CursorPage[GuestPublic](
        items=[GuestPublic.model_validate(item) for item in items],
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        has_more=has_more,
        limit=limit,
    )


@router.patch(
    "/guests/{guest_id}",
    response_model=GuestPublic,
    responses={
        401: {"description": "Authentication required."},
        403: {"description": "guests.edit permission required."},
        404: {"description": "Guest was not found."},
        409: {"description": "Guest update conflict."},
        422: {"description": "Invalid guest update request."},
    },
)
def update_admin_guest_endpoint(
    guest_id: int,
    payload: AdminGuestUpdateRequest,
    request: Request,
    actor: GuestEditUser,
    db: DBSession,
) -> GuestPublic:
    guest = update_admin_guest(
        db, guest_id=guest_id, payload=payload,
        actor=actor, context=audit_context_from_request(request),
    )
    return GuestPublic.model_validate(guest)


@router.delete(
    "/guests/{guest_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Authentication required."},
        403: {"description": "guests.delete permission required."},
        404: {"description": "Guest was not found."},
        409: {
            "description": "Guest cannot be deleted because related data prevents deletion.",
        },
    },
)
def delete_admin_guest_endpoint(
    guest_id: int,
    request: Request,
    actor: GuestDeleteUser,
    db: DBSession,
) -> Response:
    delete_admin_guest(
        db, guest_id=guest_id, actor=actor,
        context=audit_context_from_request(request),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
