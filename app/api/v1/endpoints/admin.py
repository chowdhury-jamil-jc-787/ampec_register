"""Admin user management and staff monitoring endpoints."""

<<<<<<< Updated upstream
=======


>>>>>>> Stashed changes
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated
from zoneinfo import ZoneInfo

<<<<<<< Updated upstream
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import AwareDatetime, Field
from sqlalchemy import or_, select
=======


from fastapi import (



    APIRouter,



    Depends,



    HTTPException,



    Query,



    Request,



    Response,



    status,



)



from sqlalchemy import or_, select
from pydantic import AwareDatetime, Field


>>>>>>> Stashed changes

from app.api.deps import DBSession, PageLimit, require_permission
from app.core.config import settings
from app.domain.enums import AttendanceStatus, GuestStatus, PermissionCode, UserRole
from app.domain.leave_enums import LeaveType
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
<<<<<<< Updated upstream
=======



>>>>>>> Stashed changes
    AdminDashboardAttendanceSession,
    AdminDashboardLeaveToday,
    AdminDashboardResponse,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.schemas.attendance import AttendancePublic
<<<<<<< Updated upstream
from app.schemas.common import APIModel, CursorPage
from app.schemas.guest import AdminGuestUpdateRequest, GuestPublic
from app.schemas.leave_request import AdminLeaveCalendarItem, AdminLeaveCalendarResponse
=======



from app.schemas.common import APIModel, CursorPage



from app.schemas.guest import (



    AdminGuestUpdateRequest,



    GuestPublic,



)



from app.schemas.leave_request import (



    AdminLeaveCalendarItem,



    AdminLeaveCalendarResponse,



)



>>>>>>> Stashed changes
from app.schemas.user import UserPublic
from app.services.admin import (
    admin_clock_out_attendance,
<<<<<<< Updated upstream
=======
    delete_weekly_attendance_remark,
    list_weekly_attendance_remarks,
    list_weekly_attendance_sessions,
    save_weekly_attendance_remark,



>>>>>>> Stashed changes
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

<<<<<<< Updated upstream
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
=======


router = APIRouter()



# ============================================================



# Dashboard / Leave Calendar Permission Dependencies



# ============================================================



# View the full administrator dashboard.

DashboardViewUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.DASHBOARD_VIEW

        )

    ),

]



# View approved Leave Calendar records.

LeaveCalendarViewUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.LEAVE_VIEW

        )

    ),

]



# ============================================================



# User Management Permission Dependencies



# ============================================================



# View user records.



UserViewUser = Annotated[



    User,



    Depends(



        require_permission(



            PermissionCode.USERS_VIEW



        )



    ),



]



# Create user records.



UserCreateUser = Annotated[



    User,



    Depends(



        require_permission(



            PermissionCode.USERS_CREATE



        )



    ),



]



# Edit existing user records.



UserEditUser = Annotated[



    User,



    Depends(



        require_permission(



            PermissionCode.USERS_EDIT



        )



    ),



]



# ============================================================



# Attendance Permission Dependencies



# ============================================================



# View administrative attendance monitoring records.



AttendanceViewUser = Annotated[



    User,



    Depends(



        require_permission(



            PermissionCode.ATTENDANCE_VIEW



        )



    ),



]



# Manually Clock Out an active attendance session or correct a

# historical missing Clock Out.



AttendanceClockOutUser = Annotated[



    User,



    Depends(



        require_permission(



            PermissionCode.ATTENDANCE_CLOCK_OUT



        )



    ),



]



# ============================================================



# Manage weekly attendance remarks. This is separate from the existing
# attendance.clock_out permission, which retains its original meaning.
AttendanceManageUser = Annotated[
    User,
    Depends(require_permission(PermissionCode.ATTENDANCE_MANAGE)),
]


# Guest Permission Dependencies



# ============================================================



# View guest monitoring records.



GuestViewUser = Annotated[



    User,



    Depends(



        require_permission(



            PermissionCode.GUESTS_VIEW



        )



    ),



]



# Edit guest descriptive information.



GuestEditUser = Annotated[



    User,



    Depends(



        require_permission(



            PermissionCode.GUESTS_EDIT



        )



    ),



]



# Permanently delete guest records.



GuestDeleteUser = Annotated[



    User,



    Depends(



        require_permission(



            PermissionCode.GUESTS_DELETE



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



>>>>>>> Stashed changes
    try:
        return ZoneInfo(settings.business_timezone)
    except Exception as exc:
        raise RuntimeError(f"Invalid BUSINESS_TIMEZONE: {settings.business_timezone}") from exc


<<<<<<< Updated upstream
def _dashboard_business_date(server_now: datetime) -> date:
=======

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



            2026-08-18 23:30







        Australia/Sydney:



            2026-08-19 09:30







        Dashboard business date:



            2026-08-19



    """



>>>>>>> Stashed changes
    if server_now.tzinfo is None:
        server_now = server_now.replace(tzinfo=timezone.utc)
    return server_now.astimezone(_dashboard_business_timezone()).date()


<<<<<<< Updated upstream
def _dashboard_business_range_utc(business_date: date) -> tuple[datetime, datetime]:
    business_timezone = _dashboard_business_timezone()
=======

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



>>>>>>> Stashed changes
    business_start = datetime.combine(
        business_date, time.min, tzinfo=business_timezone,
    )
<<<<<<< Updated upstream
=======



>>>>>>> Stashed changes
    business_end = datetime.combine(
        business_date + timedelta(days=1), time.min, tzinfo=business_timezone,
    )
    start_at = business_start.astimezone(timezone.utc).replace(tzinfo=None)
    end_at = business_end.astimezone(timezone.utc).replace(tzinfo=None)
    return start_at, end_at


<<<<<<< Updated upstream
def _dashboard_utc_aware(value: datetime) -> datetime:
=======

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



    Dashboard API datetimes must always contain timezone information.



    """



>>>>>>> Stashed changes
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


<<<<<<< Updated upstream
def _dashboard_employee_name(user: User) -> str:
    full_name = (user.full_name or "").strip()
=======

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



    Return a safe employee display name.







    Priority:







        full_name



        username



        employee_no



        fallback ID



    """



    full_name = (



        user.full_name



        or ""



    ).strip()



>>>>>>> Stashed changes
    if full_name:
        return full_name
<<<<<<< Updated upstream
    username = (user.username or "").strip()
=======



    username = (



        user.username



        or ""



    ).strip()



>>>>>>> Stashed changes
    if username:
        return username
<<<<<<< Updated upstream
    employee_no = (user.employee_no or "").strip()
=======



    employee_no = (



        user.employee_no



        or ""



    ).strip()



>>>>>>> Stashed changes
    if employee_no:
        return employee_no
<<<<<<< Updated upstream
    return f"Employee {user.id}"


def _dashboard_attendance_status(value: object) -> str:
    return str(getattr(value, "value", value))
=======



    return f"Employee {user.id}"



def _dashboard_attendance_status(



    value: object,



) -> str:



    """



    Return a plain attendance status string.







    SQLAlchemy may return the database value directly as a string or



    another enum-like value depending on model configuration.



    """



    enum_value = getattr(



        value,



        "value",



        value,



    )



    return str(



        enum_value



    )

>>>>>>> Stashed changes


def _dashboard_duration_seconds(
    *, check_in_at: datetime, check_out_at: datetime | None,
    status: str, server_now: datetime,
) -> int:
<<<<<<< Updated upstream
    check_in_utc = _dashboard_utc_aware(check_in_at)
    if check_out_at is not None:
        check_out_utc = _dashboard_utc_aware(check_out_at)
        return max(int((check_out_utc - check_in_utc).total_seconds()), 0)
    if status == "checked_in":
        return max(int((server_now - check_in_utc).total_seconds()), 0)
    return 0


@router.get("/dashboard", response_model=AdminDashboardResponse)
def admin_dashboard(_: DashboardViewUser, db: DBSession) -> AdminDashboardResponse:
    """Return administrator dashboard KPIs, attendance and approved leave."""
    server_now = datetime.now(timezone.utc)
    business_date = _dashboard_business_date(server_now)
    business_start_at, business_end_at = _dashboard_business_range_utc(business_date)

    attendance_repository = AttendanceRepository(db)
    guest_repository = GuestRepository(db)
    leave_repository = LeaveRequestRepository(db)

    total_clock_in_today = attendance_repository.count_clock_ins_on_business_day(
        business_date=business_date,
    )
    total_clock_out_today = attendance_repository.count_clock_outs_on_business_day(
        business_date=business_date,
    )
    guests_today = guest_repository.count_checked_in_between(
        start_at=business_start_at, end_at=business_end_at,
    )
    leave_today = leave_repository.count_approved_users_on_date(
        leave_date=business_date,
    )
    pending_leave_requests = leave_repository.count_pending_for_admin()
    attendance_rows = attendance_repository.list_sessions_clocked_in_on_business_day(
        business_date=business_date,
    )

    attendance_user_ids = sorted({attendance.user_id for attendance in attendance_rows})
    attendance_users: list[User] = []
=======



    """



    Calculate the duration shown by Today's Attendance.







    Completed attendance



    ------------------------------------------------------------







        Clock In -> Clock Out







    returns its final fixed duration.











    Currently active attendance



    ------------------------------------------------------------







        status = checked_in



        check_out_at = NULL







    returns elapsed duration using the exact same server_now snapshot



    as the rest of the dashboard response.











    Missing Clock Out



    ------------------------------------------------------------







        status = missing_clock_out



        check_out_at = NULL







    returns 0.







    Missing Clock Out must never become a continuously increasing



    live timer.



    """



    check_in_utc = (



        _dashboard_utc_aware(



            check_in_at



        )



    )



    if check_out_at is not None:



        check_out_utc = (



            _dashboard_utc_aware(



                check_out_at



            )



        )



        return max(



            int(



                (



                    check_out_utc



                    - check_in_utc



                ).total_seconds()



            ),



            0,



        )



    if status == "checked_in":



        return max(



            int(



                (



                    server_now



                    - check_in_utc



                ).total_seconds()



            ),



            0,



        )



    return 0



# ============================================================



# Administrator Dashboard



# ============================================================



@router.get(



    "/dashboard",



    response_model=AdminDashboardResponse,



)



def admin_dashboard(



    _: DashboardViewUser,



    db: DBSession,



) -> AdminDashboardResponse:



    """



    Return the new administrator dashboard.







    Requires:

        dashboard.view

    Initial role mapping:

    - Admin
    - Operator

    Authorization is permission-based. User.access_page is not used.











    ============================================================



    KPI 1 - Total Clock In



    ============================================================







    Counts attendance SESSIONS that Clocked In during the current



    configured business date.







    It does not count unique employees.







    Example:







        John:



            08:00 Clock In



            10:00 Clock Out







            10:30 Clock In



            12:00 Clock Out







            13:00 Clock In







        Total Clock In contribution = 3











    ============================================================



    KPI 2 - Total Clock Out



    ============================================================







    Counts attendance SESSIONS successfully Clocked Out during the



    current configured business date.







    The Clock In itself may have happened on an earlier business date.







    Example:







        Clock In:



            18 Aug 23:00







        Clock Out:



            19 Aug 01:00







        The Clock Out contributes to:







            19 Aug Total Clock Out











    ============================================================



    KPI 3 - Guests Today



    ============================================================







    Counts guest visits whose actual check_in_at occurred during the



    current configured business date.







    Merely registered guests are not counted.











    ============================================================



    KPI 4 - Leave Today



    ============================================================







    Counts distinct employees whose APPROVED Leave includes the exact



    current business date.







    Source of truth:







        leave_request_dates







    Pending, rejected and cancelled requests are excluded.







    This means a weekend between an approved Leave Request's



    start_date and end_date does not accidentally count as Leave



    Today.











    ============================================================



    Notification Bell



    ============================================================







    pending_leave_requests is the exact count of Leave Requests whose



    current status is:







        pending







    Android behavior:







        0:



            show bell without badge







        1:



            show badge "1"







        5:



            show badge "5"







    Tapping the bell should navigate directly to:







        Leave Management



            -> Pending











    ============================================================



    Today's Attendance



    ============================================================







    Returns every attendance session whose Clock In belongs to the



    current business date.







    It includes:







        checked_in



        checked_out



        missing_clock_out







    Completed session:







        check_out_at != null



        duration_seconds = fixed final duration







    Active session:







        status = checked_in



        check_out_at = null



        duration_seconds = live duration at server_now







    Missing Clock Out:







        status = missing_clock_out



        check_out_at = null



        duration_seconds = 0







    Android may locally increase duration_seconds once per second only



    when:







        status = checked_in



        check_out_at = null











    ============================================================



    Leave Today Users



    ============================================================







    Returns employee details for approved Leave matching the exact



    current business date.







    Used for:







        Leave Today dashboard section



        selected-date Leave Calendar list











    ============================================================



    Time Handling



    ============================================================







    "Today" is determined by BUSINESS_TIMEZONE.







    Normally:







        Australia/Sydney







    The device timezone is never authoritative.







    server_now is captured exactly once for the complete response.



    """



    # ------------------------------------------------------------



    # One authoritative UTC snapshot for the complete dashboard.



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



    attendance_repository = (



        AttendanceRepository(



            db



        )



    )



    guest_repository = (



        GuestRepository(



            db



        )



    )



    leave_repository = (



        LeaveRequestRepository(



            db



        )



    )



    # ============================================================



    # KPI 1 - Total Clock In



    # ============================================================



    total_clock_in_today = (



        attendance_repository



        .count_clock_ins_on_business_day(



            business_date=business_date,



        )



    )



    # ============================================================



    # KPI 2 - Total Clock Out



    # ============================================================



    total_clock_out_today = (



        attendance_repository



        .count_clock_outs_on_business_day(



            business_date=business_date,



        )



    )



    # ============================================================



    # KPI 3 - Guests Today



    # ============================================================



    guests_today = (



        guest_repository



        .count_checked_in_between(



            start_at=business_start_at,



            end_at=business_end_at,



        )



    )



    # ============================================================



    # KPI 4 - Approved Leave Today



    # ============================================================



    leave_today = (



        leave_repository



        .count_approved_users_on_date(



            leave_date=business_date,



        )



    )



    # ============================================================



    # Notification Bell - Pending Leave Requests



    # ============================================================



    pending_leave_requests = (



        leave_repository



        .count_pending_for_admin()



    )



    # ============================================================



    # Today's Attendance - All Sessions Clocked In Today



    # ============================================================



    attendance_rows = (



        attendance_repository



        .list_sessions_clocked_in_on_business_day(



            business_date=business_date,



        )



    )



    # ------------------------------------------------------------



    # Load all user records required by today's attendance in one



    # query.



    #



    # We deliberately do not use the old:



    #



    #     list_active_employees_by_ids()



    #



    # here.



    #



    # Today's Attendance represents stored attendance sessions.



    # If an employee became inactive after attending, their valid



    # historical attendance should still be visible.



    # ------------------------------------------------------------



    attendance_user_ids = sorted(



        {



            attendance.user_id



            for attendance



            in attendance_rows



        }



    )



    attendance_users: list[



        User



    ] = []



>>>>>>> Stashed changes
    if attendance_user_ids:
        attendance_users = list(
            db.scalars(select(User).where(User.id.in_(attendance_user_ids))).all()
        )

<<<<<<< Updated upstream
    attendance_user_by_id = {user.id: user for user in attendance_users}
    today_attendance: list[AdminDashboardAttendanceSession] = []

    for attendance in attendance_rows:
        user = attendance_user_by_id.get(attendance.user_id)
        if user is None or attendance.check_in_at is None:
            continue

        check_in_at = _dashboard_utc_aware(attendance.check_in_at)
=======


    attendance_user_by_id = {



        user.id: user



        for user in attendance_users



    }



    today_attendance: list[



        AdminDashboardAttendanceSession



    ] = []



    for attendance in attendance_rows:



        user = (



            attendance_user_by_id.get(



                attendance.user_id



            )



        )



        # --------------------------------------------------------



        # Every valid attendance session should normally point to a



        # valid user because the FK is RESTRICT.



        #



        # This defensive guard prevents a malformed legacy row from



        # breaking the entire dashboard.



        # --------------------------------------------------------



        if user is None:



            continue



        if attendance.check_in_at is None:



            continue



        check_in_at = (



            _dashboard_utc_aware(



                attendance.check_in_at



            )



        )



>>>>>>> Stashed changes
        check_out_at = (
            _dashboard_utc_aware(attendance.check_out_at)
            if attendance.check_out_at is not None else None
        )
<<<<<<< Updated upstream
        status_value = _dashboard_attendance_status(attendance.status)
        duration_seconds = _dashboard_duration_seconds(
            check_in_at=check_in_at,
            check_out_at=check_out_at,
            status=status_value,
            server_now=server_now,
        )

=======



        status_value = (



            _dashboard_attendance_status(



                attendance.status



            )



        )



        duration_seconds = (



            _dashboard_duration_seconds(



                check_in_at=check_in_at,



                check_out_at=check_out_at,



                status=status_value,



                server_now=server_now,



            )



        )



>>>>>>> Stashed changes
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

<<<<<<< Updated upstream
    approved_leave_rows = leave_repository.list_approved_on_date(
        leave_date=business_date,
    )
    leave_today_users: list[AdminDashboardLeaveToday] = []
    leave_user_ids_seen: set[int] = set()
=======

    # ------------------------------------------------------------



    # Oldest Clock In first.



    # ------------------------------------------------------------



    today_attendance.sort(



        key=lambda item: (



            item.check_in_at,



            item.attendance_id,



        )



    )



    # ============================================================



    # Approved Leave Today - Employee Rows



    # ============================================================



    approved_leave_rows = (



        leave_repository



        .list_approved_on_date(



            leave_date=business_date,



        )



    )



    leave_today_users: list[



        AdminDashboardLeaveToday



    ] = []



    leave_user_ids_seen: set[



        int



    ] = set()


>>>>>>> Stashed changes

    for leave_request in approved_leave_rows:
        if leave_request.user_id in leave_user_ids_seen:
            continue
<<<<<<< Updated upstream
        applicant = leave_request.applicant
=======



        applicant = (



            leave_request.applicant



        )



>>>>>>> Stashed changes
        if applicant is None:
            continue

<<<<<<< Updated upstream
        leave_user_ids_seen.add(leave_request.user_id)
=======


        leave_user_ids_seen.add(



            leave_request.user_id



        )



>>>>>>> Stashed changes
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

<<<<<<< Updated upstream
=======


>>>>>>> Stashed changes
    leave_today_users.sort(
        key=lambda item: (
            item.full_name.lower(),
            item.employee_no.lower(),
            item.leave_request_id,
        )
    )

<<<<<<< Updated upstream
=======


    # ============================================================



    # Final Dashboard Response



    # ============================================================



>>>>>>> Stashed changes
    return AdminDashboardResponse(
        business_date=business_date,
        server_now=server_now,
        total_clock_in_today=total_clock_in_today,
        total_clock_out_today=total_clock_out_today,
        guests_today=guests_today,
        leave_today=leave_today,
        pending_leave_requests=pending_leave_requests,
        today_attendance=today_attendance,
        leave_today_users=leave_today_users,
    )


<<<<<<< Updated upstream
@router.get("/leave-calendar", response_model=AdminLeaveCalendarResponse)
=======

# ============================================================



# Administrator Leave Calendar



# ============================================================



@router.get(



    "/leave-calendar",



    response_model=AdminLeaveCalendarResponse,



)



>>>>>>> Stashed changes
def admin_leave_calendar(
    _: LeaveCalendarViewUser,
    db: DBSession,
    start_date: Annotated[date, Query(description="Inclusive first date of the Leave Calendar range.")],
    end_date: Annotated[date, Query(description="Inclusive final date of the Leave Calendar range.")],
) -> AdminLeaveCalendarResponse:
<<<<<<< Updated upstream
    """Return approved leave dates for the selected calendar period."""
=======



    """



    Return approved Leave records for the administrator calendar.







    Requires:

        leave.view

    Initial role mapping:

    - Admin
    - Operator

    Authorization is permission-based. User.access_page is not used.







    Example:







        GET /api/v1/admin/leave-calendar



            ?start_date=2026-08-01



            &end_date=2026-08-31











    ============================================================



    Calendar Source Of Truth



    ============================================================







    The calendar uses:







        leave_request_dates







    instead of simply checking:







        LeaveRequest.start_date <= date



        LeaveRequest.end_date >= date







    This is required because Leave Management removes Saturday and



    Sunday before storing approved working Leave dates.







    Example:







        Request:







            Friday 21 Aug 2026



            Monday 24 Aug 2026







        Request boundaries:







            start_date = 2026-08-21



            end_date   = 2026-08-24







        Actual stored Leave dates:







            2026-08-21



            2026-08-24







    Therefore:







        21 Aug -> Leave indicator



        22 Aug -> no Leave



        23 Aug -> no Leave



        24 Aug -> Leave indicator











    ============================================================



    Approval Rule



    ============================================================







    Only:







        approved







    Leave Requests are returned.







    These statuses are excluded:







        pending



        rejected



        cancelled







    Pending requests are shown through Leave Management and the



    dashboard notification badge, but they do not represent official



    Leave Calendar entries.











    ============================================================



    Date Range



    ============================================================







    start_date and end_date are inclusive.







    The API allows a maximum of 366 calendar days in one request.







    This is more than enough for:







        monthly calendar



        multi-month calendar



        yearly Leave view







    while preventing an accidentally unbounded query.











    ============================================================



    Android Usage



    ============================================================







    When Android opens August 2026:







        GET /api/v1/admin/leave-calendar



            ?start_date=2026-08-01



            &end_date=2026-08-31







    Android receives all approved Leave entries for August.







    It can:







        1. Group items by leave_date.



        2. Show a dot on dates containing approved Leave.



        3. Automatically select today's date.



        4. Display the matching employees below the calendar.



        5. Change the employee list locally when another date is



           selected.







    Android does not need another API request for each individual



    calendar-day tap.



    """



    # ============================================================



    # Validation - Date Order



    # ============================================================



>>>>>>> Stashed changes
    if end_date < start_date:
        raise HTTPException(
            status_code=422,
            detail="end_date must be greater than or equal to start_date",
        )
<<<<<<< Updated upstream
    if (end_date - start_date).days + 1 > 366:
=======



    # ============================================================



    # Validation - Maximum Range



    # ============================================================



    range_days = (



        end_date



        - start_date



    ).days + 1



    if range_days > 366:



>>>>>>> Stashed changes
        raise HTTPException(
            status_code=422,
            detail="Leave calendar range cannot exceed 366 days",
        )

<<<<<<< Updated upstream
    calendar_rows = LeaveRequestRepository(db).list_approved_dates_between(
        start_date=start_date, end_date=end_date,
=======


    # ============================================================



    # Approved Leave Calendar Query



    # ============================================================



    leave_repository = (



        LeaveRequestRepository(



            db



        )



>>>>>>> Stashed changes
    )
    calendar_items: list[AdminLeaveCalendarItem] = []

<<<<<<< Updated upstream
    for leave_request, leave_request_date in calendar_rows:
        applicant = leave_request.applicant
=======


    calendar_rows = (



        leave_repository



        .list_approved_dates_between(



            start_date=start_date,



            end_date=end_date,



        )



    )



    # ============================================================



    # Calendar Response



    # ============================================================



    calendar_items: list[



        AdminLeaveCalendarItem



    ] = []



    for (



        leave_request,



        leave_request_date,



    ) in calendar_rows:



        applicant = (



            leave_request.applicant



        )



>>>>>>> Stashed changes
        if applicant is None:
            continue

<<<<<<< Updated upstream
=======


>>>>>>> Stashed changes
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

<<<<<<< Updated upstream
=======


>>>>>>> Stashed changes
    calendar_items.sort(
        key=lambda item: (
            item.leave_date,
            item.full_name.lower(),
            item.employee_no.lower(),
            item.leave_request_id,
        )
    )

<<<<<<< Updated upstream
=======


>>>>>>> Stashed changes
    return AdminLeaveCalendarResponse(
        start_date=start_date,
        end_date=end_date,
        items=calendar_items,
    )


<<<<<<< Updated upstream
@router.post("/users", response_model=UserPublic, status_code=201)
=======

# ============================================================



# User Management - Create



# ============================================================



@router.post(



    "/users",



    response_model=UserPublic,



    status_code=201,



)



>>>>>>> Stashed changes
def create_user_endpoint(
    payload: UserCreateRequest, request: Request, actor: UserCreateUser, db: DBSession,
) -> UserPublic:
<<<<<<< Updated upstream
=======



    """



    Create a new Ampec Register user.







    Requires:



        users.create







    Authorization is permission-based. User.access_page is not used.



    """



>>>>>>> Stashed changes
    user = create_user(
        db, payload=payload, actor=actor,
        context=audit_context_from_request(request),
    )
    return UserPublic.model_validate(user)


<<<<<<< Updated upstream
@router.patch("/users/{user_id}", response_model=UserPublic)
=======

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



>>>>>>> Stashed changes
def update_user_endpoint(
    user_id: int, payload: UserUpdateRequest, request: Request,
    actor: UserEditUser, db: DBSession,
) -> UserPublic:
<<<<<<< Updated upstream
=======



    """



    Update an existing user.







    Requires:



        users.edit







    Authorization is permission-based. User.access_page is not used.



    """



>>>>>>> Stashed changes
    user = update_user(
        db, user_id=user_id, payload=payload, actor=actor,
        context=audit_context_from_request(request),
    )
    return UserPublic.model_validate(user)


<<<<<<< Updated upstream
@router.get("/users", response_model=CursorPage[UserPublic])
=======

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



>>>>>>> Stashed changes
def list_users(
    _: UserViewUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[str | None, Query()] = None,
    active: Annotated[bool | None, Query()] = None,
) -> CursorPage[UserPublic]:
<<<<<<< Updated upstream
    rows = UserRepository(db).list(
        cursor_id=decode_cursor(cursor),
=======



    """



    List users using cursor-based pagination.







    Requires:



        users.view







    Authorization is permission-based. User.access_page is not used.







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



>>>>>>> Stashed changes
        limit=limit + 1,
        active_only=active,
    )
<<<<<<< Updated upstream
    has_more = len(rows) > limit
    items = rows[:limit]
=======



    has_more = len(rows) > limit



    items = rows[:limit]



>>>>>>> Stashed changes
    return CursorPage[UserPublic](
        items=[UserPublic.model_validate(item) for item in items],
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        has_more=has_more,
        limit=limit,
    )


<<<<<<< Updated upstream
@router.get("/attendance", response_model=CursorPage[AttendancePublic])
=======

# ============================================================



# Attendance Monitoring



# ============================================================



@router.get(



    "/attendance",



    response_model=CursorPage[AttendancePublic],



)



>>>>>>> Stashed changes
def list_attendance(
    _: AttendanceViewUser,
    db: DBSession,
    limit: PageLimit,
    cursor: Annotated[str | None, Query()] = None,
<<<<<<< Updated upstream
    status: Annotated[AttendanceStatus | None, Query(description="Optional attendance status filter.")] = None,
    start_date: Annotated[date | None, Query(description="Inclusive first Sydney business date.")] = None,
    end_date: Annotated[date | None, Query(description="Inclusive final Sydney business date.")] = None,
) -> CursorPage[AttendancePublic]:
=======
    status: Annotated[
        AttendanceStatus | None,
        Query(description="Optional attendance status filter."),
    ] = None,
    start_date: Annotated[
        date | None,
        Query(description="Inclusive first Sydney business date (YYYY-MM-DD)."),
    ] = None,
    end_date: Annotated[
        date | None,
        Query(description="Inclusive final Sydney business date (YYYY-MM-DD)."),
    ] = None,
) -> CursorPage[AttendancePublic]:
    """Cursor-based admin attendance, optionally filtered by Sydney dates.

    Existing callers need no changes. Status, cursor and response format remain
    identical; the optional date parameters filter on the clock-in business day.
    """
>>>>>>> Stashed changes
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

    rows = AttendanceRepository(db).list_all(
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

<<<<<<< Updated upstream

class AdminWeeklyAttendanceLeave(APIModel):
    """Approved leave information for an individual business date."""

    leave_request_id: int | None = Field(default=None, ge=1)
    leave_type: LeaveType | None = None
    other_leave_type: str | None = None
=======
# ============================================================



# Administrator Manual Clock Out / Missing Clock Out Correction



# ============================================================



# ============================================================
# Weekly attendance report contracts
# ============================================================


class AdminWeeklyAttendanceSession(APIModel):
    id: int = Field(ge=1)
    check_in_at: AwareDatetime
    check_out_at: AwareDatetime | None = None
    status: str
    duration_seconds: int = Field(ge=0)
    check_in_distance: float | None = None
    check_out_distance: float | None = None
>>>>>>> Stashed changes


class AdminWeeklyAttendanceDay(APIModel):
    date: date
    sessions: list[AdminWeeklyAttendanceSession] = Field(default_factory=list)
    completed_seconds: int = Field(default=0, ge=0)
    incomplete_count: int = Field(default=0, ge=0)
<<<<<<< Updated upstream
    approved_leaves: list[AdminWeeklyAttendanceLeave] = Field(default_factory=list)
    leave_attendance_conflict: bool = False
=======
>>>>>>> Stashed changes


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
<<<<<<< Updated upstream
=======


# ============================================================
# Wednesday-to-Tuesday Weekly Attendance Report
# ============================================================


@router.get(
    "/attendance/weekly-report",
    response_model=AdminWeeklyAttendanceReportResponse,
)
def admin_weekly_attendance_report(
    actor: AttendanceViewUser,
    db: DBSession,
    week_start: Annotated[
        date | None,
        Query(description="Any Sydney date within the requested pay week."),
    ] = None,
) -> AdminWeeklyAttendanceReportResponse:
    """Return a complete seven-day pay cycle for staff timesheet printing.

    The five displayed workdays are Wed, Thu, Fri, Mon, Tue, each including
    every IN/OUT pair, corresponding GPS distances, and total completed time.
    Sat/Sun remain available separately and contribute to period totals.

    One session belongs to the Sydney date of its clock-in. Only a valid
    checked_out session contributes recorded hours. A missing clock-out
    contributes no guessed hours or distances. This is a recorded-time
    report, not a payroll entitlement or break-adjusted pay calculation.
    """
    tz = _dashboard_business_timezone()
    anchor = week_start or datetime.now(tz).date()
    first_day = anchor - timedelta(days=(anchor.weekday() - 2) % 7)
    workdays = [first_day + timedelta(days=i) for i in (0, 1, 2, 5, 6)]
    weekend_dates = [first_day + timedelta(days=i) for i in (3, 4)]
    all_dates = [first_day + timedelta(days=i) for i in range(7)]

    sessions = list_weekly_attendance_sessions(
        db,
        week_start_date=first_day,
        actor=actor,
    )
    manual_remarks = list_weekly_attendance_remarks(
        db,
        week_start_date=first_day,
        actor=actor,
    )
    remark_by_user = {remark.user_id: remark for remark in manual_remarks}
    relevant_ids = {row.user_id for row in sessions}
    relevant_ids.update(remark_by_user)

    # Include active staff (even with no clocks this week), and inactive
    # staff who still have historical sessions or a saved weekly remark.
    users_stmt = select(User).where(
        or_(User.is_active.is_(True), User.id.in_(relevant_ids))
    )
    users = list(db.scalars(users_stmt))
    users.sort(key=lambda person: (
        _dashboard_employee_name(person).casefold(),
        str(person.employee_no or "").casefold(),
        person.id,
    ))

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
                if session.check_out_at is not None
                else None
            )
            status_value = _dashboard_attendance_status(session.status)
            complete = (
                status_value == "checked_out"
                and checked_out is not None
                and checked_out > checked_in
            )
            seconds = (
                int((checked_out - checked_in).total_seconds())
                if complete
                else 0
            )
            current_day.sessions.append(AdminWeeklyAttendanceSession(
                id=session.id,
                check_in_at=checked_in,
                check_out_at=checked_out,
                status=status_value,
                duration_seconds=seconds,
                check_in_distance=(
                    float(session.check_in_distance)
                    if session.check_in_distance is not None
                    else None
                ),
                check_out_distance=(
                    float(session.check_out_distance)
                    if session.check_out_distance is not None
                    else None
                ),
            ))
            current_day.completed_seconds += seconds
            if not complete:
                current_day.incomplete_count += 1

        workday_seconds = sum(
            day_map[day.isoformat()].completed_seconds for day in workdays
        )
        weekend_seconds = sum(
            day_map[day.isoformat()].completed_seconds for day in weekend_dates
        )
        employee_incomplete = sum(day.incomplete_count for day in day_map.values())
        remark = remark_by_user.get(employee.id)
        employee_items.append(AdminWeeklyAttendanceEmployee(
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
        ))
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


# ============================================================
# Weekly remarks (one editable note per employee and pay week)
# ============================================================


@router.get(
    "/attendance/weekly-remarks",
    response_model=AdminAttendanceWeeklyRemarksResponse,
)
def get_admin_attendance_weekly_remarks(
    actor: AttendanceViewUser,
    db: DBSession,
    week_start_date: Annotated[date, Query(description="Pay-week Wednesday")],
) -> AdminAttendanceWeeklyRemarksResponse:
    """List administrator-entered remarks for the specified pay week."""
    items = list_weekly_attendance_remarks(
        db, week_start_date=week_start_date, actor=actor
    )
    return AdminAttendanceWeeklyRemarksResponse(
        week_start_date=week_start_date,
        items=items,
    )


@router.put(
    "/attendance/weekly-remarks",
    response_model=AdminAttendanceWeeklyRemarkResponse,
)
def put_admin_attendance_weekly_remark(
    payload: AdminAttendanceWeeklyRemarkUpsertRequest,
    request: Request,
    actor: AttendanceManageUser,
    db: DBSession,
) -> AdminAttendanceWeeklyRemarkResponse:
    """Create/update a weekly remark and its audit event in one transaction."""
    return save_weekly_attendance_remark(
        db,
        payload=payload,
        actor=actor,
        context=audit_context_from_request(request),
    )


@router.delete(
    "/attendance/weekly-remarks/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_admin_attendance_weekly_remark_endpoint(
    user_id: int,
    request: Request,
    actor: AttendanceManageUser,
    db: DBSession,
    week_start_date: Annotated[date, Query(description="Pay-week Wednesday")],
) -> Response:
    """Clear one employee's manual remark (idempotent, audited when present)."""
    delete_weekly_attendance_remark(
        db,
        user_id=user_id,
        week_start_date=week_start_date,
        actor=actor,
        context=audit_context_from_request(request),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(



    "/attendance/{attendance_id}/clock-out",



    response_model=AttendancePublic,



)



def admin_clock_out_attendance_endpoint(



    attendance_id: int,



    payload: AdminAttendanceClockOutRequest,



    request: Request,



    actor: AttendanceClockOutUser,

>>>>>>> Stashed changes


@router.get("/attendance/weekly-report", response_model=AdminWeeklyAttendanceReportResponse)
def admin_weekly_attendance_report(
    actor: AttendanceViewUser,
    db: DBSession,
<<<<<<< Updated upstream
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

    # Preserve the existing permission policy for detailed leave information.
    can_view_leave = (
        actor.role == UserRole.ADMIN.value
        or PermissionRepository(db).role_has_permission(
            role=actor.role,
            permission_code=PermissionCode.LEAVE_VIEW.value,
        )
    )

    # Retrieve approved leave using actual stored leave dates.
    # Pending, rejected and cancelled requests are excluded by the repository.
    leave_rows = LeaveRequestRepository(db).list_approved_dates_between(
        start_date=first_day,
        end_date=first_day + timedelta(days=6),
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
=======



) -> AttendancePublic:



    """



    Administrator manually Clocks Out an attendance session.







    Requires:



        attendance.clock_out







    Initial role mapping:



        Admin







    Authorization is permission-based. User.access_page is not used.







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



>>>>>>> Stashed changes
        )

    # Include inactive employees with relevant historical attendance or leave.
    relevant_ids = {row.user_id for row in sessions}
    relevant_ids.update(remark_by_user)
    relevant_ids.update(leaves_by_user)

    # Exclude administrator accounts from payroll reports.
    users_stmt = select(User).where(
        User.role != UserRole.ADMIN.value,
        or_(
            User.is_active.is_(True),
            User.id.in_(relevant_ids),
        ),
    )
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


<<<<<<< Updated upstream
@router.get("/attendance/weekly-remarks", response_model=AdminAttendanceWeeklyRemarksResponse)
def get_admin_attendance_weekly_remarks(
    actor: AttendanceViewUser,
=======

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



    _: GuestViewUser,



>>>>>>> Stashed changes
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
<<<<<<< Updated upstream
    rows = GuestRepository(db).list(
        cursor_id=decode_cursor(cursor),
=======



    """



    List guest visits using cursor-based pagination.







    Requires:



        guests.view







    Initial role mapping:



    - Admin



    - Operator







    Authorization is permission-based. User.access_page is not used.







    Query parameters:







        limit



        cursor



        status







    Supported status values follow the existing GuestStatus enum.



    """



    rows = GuestRepository(



        db



    ).list(



        cursor_id=decode_cursor(



            cursor



        ),



>>>>>>> Stashed changes
        limit=limit + 1,
        status=status.value if status else None,
    )
<<<<<<< Updated upstream
    has_more = len(rows) > limit
    items = rows[:limit]
=======



    has_more = len(rows) > limit



    items = rows[:limit]



>>>>>>> Stashed changes
    return CursorPage[GuestPublic](
        items=[GuestPublic.model_validate(item) for item in items],
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
        has_more=has_more,
        limit=limit,
    )


<<<<<<< Updated upstream
=======

# ============================================================



# Guest Management - Administrator Edit



# ============================================================



>>>>>>> Stashed changes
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
<<<<<<< Updated upstream
=======



    """



    Partially update an existing guest visit.







    Requires:



        guests.edit



    Initial role mapping:



        Admin











    ============================================================



    Endpoint



    ============================================================







        PATCH /api/v1/admin/guests/{guest_id}











    ============================================================



    Editable Fields



    ============================================================







    The PATCH request may contain any combination of:







        full_name



        company_name



        reason



        host_name







    Example:







        {



            "full_name": "Jamil Chowdhury",



            "company_name": "Ampec Technologies",



            "reason": "Business Meeting",



            "host_name": "Fayezur Rahman"



        }











    ============================================================



    Partial Update



    ============================================================







    The frontend does not need to send every field.







    Example:







        {



            "full_name": "Updated Guest Name"



        }







    changes only full_name.







    Existing values for:







        company_name



        reason



        host_name







    remain unchanged.











    ============================================================



    Clear Host Name



    ============================================================







    host_name is nullable.







    Admin may explicitly clear it:







        {



            "host_name": null



        }











    ============================================================



    System-Controlled Fields



    ============================================================







    This endpoint intentionally does NOT accept:







        status







        check_in_at



        check_out_at







        check_in_latitude



        check_in_longitude



        check_in_accuracy



        check_in_distance







        check_out_latitude



        check_out_longitude



        check_out_accuracy



        check_out_distance







        token_jti



        created_at







    Guest state and attendance/GPS information remain controlled by



    the existing guest registration/check-in/check-out lifecycle.







    This prevents invalid states such as:







        status = checked_out



        check_out_at = null











    ============================================================



    Response



    ============================================================







    Returns the complete updated GuestPublic object using the same



    field structure as:







        GET /api/v1/admin/guests



    """



>>>>>>> Stashed changes
    guest = update_admin_guest(
        db, guest_id=guest_id, payload=payload,
        actor=actor, context=audit_context_from_request(request),
    )
<<<<<<< Updated upstream
    return GuestPublic.model_validate(guest)
=======



    return GuestPublic.model_validate(



        guest



    )



# ============================================================



# Guest Management - Administrator Delete



# ============================================================

>>>>>>> Stashed changes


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
<<<<<<< Updated upstream
=======



    """



    Permanently delete one guest visit.







    Requires:



        guests.delete



    Initial role mapping:



        Admin











    ============================================================



    Endpoint



    ============================================================







        DELETE /api/v1/admin/guests/{guest_id}











    ============================================================



    Success



    ============================================================







        HTTP 204 No Content











    ============================================================



    Effect



    ============================================================







    The exact requested guest record is removed.







    After successful deletion:







        GET /api/v1/admin/guests







    will no longer include the guest.







    Existing:







        limit



        cursor



        status







    pagination/filtering behavior remains unchanged.











    ============================================================



    Safety



    ============================================================







    The service:







        1. Locks and verifies the guest row.



        2. Returns 404 when the guest does not exist.



        3. Creates an administrator audit event.



        4. Deletes the exact guest.



        5. Commits as one transaction.



        6. Rolls back on failure.







    Database/internal exception information is not exposed to the



    client.



    """



>>>>>>> Stashed changes
    delete_admin_guest(
        db, guest_id=guest_id, actor=actor,
        context=audit_context_from_request(request),
    )
<<<<<<< Updated upstream
    return Response(status_code=status.HTTP_204_NO_CONTENT)
=======



    return Response(



        status_code=(



            status.HTTP_204_NO_CONTENT



        )



    )
>>>>>>> Stashed changes
