"""Admin user management and staff monitoring endpoints."""







from datetime import date, datetime, time, timedelta, timezone



from typing import Annotated



from zoneinfo import ZoneInfo







from fastapi import (



    APIRouter,



    Depends,



    HTTPException,



    Query,



    Request,



    Response,



    status,



)



from sqlalchemy import select







from app.api.deps import DBSession, PageLimit, require_permission



from app.core.config import settings



from app.domain.enums import AttendanceStatus, GuestStatus, PermissionCode



from app.models.user import User



from app.repositories.attendance import AttendanceRepository



from app.repositories.guests import GuestRepository



from app.repositories.leave_requests import LeaveRequestRepository



from app.repositories.users import UserRepository



from app.schemas.admin import (



    AdminAttendanceClockOutRequest,



    AdminDashboardAttendanceSession,



    AdminDashboardLeaveToday,



    AdminDashboardResponse,



    UserCreateRequest,



    UserUpdateRequest,



)



from app.schemas.attendance import AttendancePublic



from app.schemas.common import CursorPage



from app.schemas.guest import (



    AdminGuestUpdateRequest,



    GuestPublic,



)



from app.schemas.leave_request import (



    AdminLeaveCalendarItem,



    AdminLeaveCalendarResponse,



)



from app.schemas.user import UserPublic



from app.services.admin import (



    admin_clock_out_attendance,



    create_user,



    update_user,



)



from app.services.audit import audit_context_from_request



from app.services.guests import (



    delete_admin_guest,



    update_admin_guest,



)



from app.utils.pagination import decode_cursor, encode_cursor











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



            2026-08-18 23:30







        Australia/Sydney:



            2026-08-19 09:30







        Dashboard business date:



            2026-08-19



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



    Dashboard API datetimes must always contain timezone information.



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











def _dashboard_duration_seconds(



    *,



    check_in_at: datetime,



    check_out_at: datetime | None,



    status: str,



    server_now: datetime,



) -> int:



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







    if attendance_user_ids:



        attendance_users = list(



            db.scalars(



                select(



                    User



                ).where(



                    User.id.in_(



                        attendance_user_ids



                    )



                )



            ).all()



        )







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







        check_out_at = (



            _dashboard_utc_aware(



                attendance.check_out_at



            )



            if attendance.check_out_at



            is not None



            else None



        )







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







        today_attendance.append(



            AdminDashboardAttendanceSession(



                attendance_id=(



                    attendance.id



                ),



                user_id=user.id,



                employee_no=(



                    user.employee_no



                ),



                username=user.username,



                full_name=(



                    _dashboard_employee_name(



                        user



                    )



                ),



                department=(



                    user.department



                ),



                position=(



                    user.position



                ),



                check_in_at=check_in_at,



                check_out_at=check_out_at,



                status=status_value,



                duration_seconds=(



                    duration_seconds



                ),



            )



        )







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







    for leave_request in approved_leave_rows:



        if (



            leave_request.user_id



            in leave_user_ids_seen



        ):



            continue







        applicant = (



            leave_request.applicant



        )







        if applicant is None:



            continue







        leave_user_ids_seen.add(



            leave_request.user_id



        )







        leave_today_users.append(



            AdminDashboardLeaveToday(



                leave_request_id=(



                    leave_request.id



                ),



                user_id=applicant.id,



                employee_no=(



                    applicant.employee_no



                ),



                username=(



                    applicant.username



                ),



                full_name=(



                    _dashboard_employee_name(



                        applicant



                    )



                ),



                department=(



                    applicant.department



                ),



                position=(



                    applicant.position



                ),



                leave_type=(



                    leave_request.leave_type



                ),



                other_leave_type=(



                    leave_request.other_leave_type



                ),



                start_date=(



                    leave_request.start_date



                ),



                end_date=(



                    leave_request.end_date



                ),



                total_days=(



                    leave_request.total_days



                ),



            )



        )







    leave_today_users.sort(



        key=lambda item: (



            item.full_name.lower(),



            item.employee_no.lower(),



            item.leave_request_id,



        )



    )







    # ============================================================



    # Final Dashboard Response



    # ============================================================







    return AdminDashboardResponse(



        business_date=business_date,



        server_now=server_now,



        total_clock_in_today=(



            total_clock_in_today



        ),



        total_clock_out_today=(



            total_clock_out_today



        ),



        guests_today=guests_today,



        leave_today=leave_today,



        pending_leave_requests=(



            pending_leave_requests



        ),



        today_attendance=(



            today_attendance



        ),



        leave_today_users=(



            leave_today_users



        ),



    )











# ============================================================



# Administrator Leave Calendar



# ============================================================











@router.get(



    "/leave-calendar",



    response_model=AdminLeaveCalendarResponse,



)



def admin_leave_calendar(



    _: LeaveCalendarViewUser,



    db: DBSession,



    start_date: Annotated[



        date,



        Query(



            description=(



                "Inclusive first date of the Leave Calendar range. "



                "Example: 2026-08-01"



            ),



        ),



    ],



    end_date: Annotated[



        date,



        Query(



            description=(



                "Inclusive final date of the Leave Calendar range. "



                "Example: 2026-08-31"



            ),



        ),



    ],



) -> AdminLeaveCalendarResponse:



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







    if end_date < start_date:



        raise HTTPException(



            status_code=422,



            detail=(



                "end_date must be greater than "



                "or equal to start_date"



            ),



        )







    # ============================================================



    # Validation - Maximum Range



    # ============================================================







    range_days = (



        end_date



        - start_date



    ).days + 1







    if range_days > 366:



        raise HTTPException(



            status_code=422,



            detail=(



                "Leave calendar range cannot "



                "exceed 366 days"



            ),



        )







    # ============================================================



    # Approved Leave Calendar Query



    # ============================================================







    leave_repository = (



        LeaveRequestRepository(



            db



        )



    )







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







        if applicant is None:



            continue







        calendar_items.append(



            AdminLeaveCalendarItem(



                leave_date=(



                    leave_request_date.leave_date



                ),



                leave_request_id=(



                    leave_request.id



                ),



                user_id=(



                    applicant.id



                ),



                employee_no=(



                    applicant.employee_no



                ),



                username=(



                    applicant.username



                ),



                full_name=(



                    _dashboard_employee_name(



                        applicant



                    )



                ),



                department=(



                    applicant.department



                ),



                position=(



                    applicant.position



                ),



                leave_type=(



                    leave_request.leave_type



                ),



                other_leave_type=(



                    leave_request.other_leave_type



                ),



                start_date=(



                    leave_request.start_date



                ),



                end_date=(



                    leave_request.end_date



                ),



                total_days=(



                    leave_request.total_days



                ),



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



        start_date=(



            start_date



        ),



        end_date=(



            end_date



        ),



        items=(



            calendar_items



        ),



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



    actor: UserCreateUser,



    db: DBSession,



) -> UserPublic:



    """



    Create a new Ampec Register user.







    Requires:



        users.create







    Authorization is permission-based. User.access_page is not used.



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



    actor: UserEditUser,



    db: DBSession,



) -> UserPublic:



    """



    Update an existing user.







    Requires:



        users.edit







    Authorization is permission-based. User.access_page is not used.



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



    _: UserViewUser,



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



    _: AttendanceViewUser,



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







    Requires:



        attendance.view







    Initial role mapping:



    - Admin



    - Operator







    Authorization is permission-based. User.access_page is not used.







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



    actor: AttendanceClockOutUser,



    db: DBSession,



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



    _: GuestViewUser,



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











# ============================================================



# Guest Management - Administrator Edit



# ============================================================











@router.patch(



    "/guests/{guest_id}",



    response_model=GuestPublic,



    responses={



        401: {



            "description": (



                "Authentication required."



            ),



        },



        403: {



            "description": (



                "guests.edit permission required."



            ),



        },



        404: {



            "description": (



                "Guest was not found."



            ),



        },



        409: {



            "description": (



                "Guest update conflict."



            ),



        },



        422: {



            "description": (



                "Invalid guest update request."



            ),



        },



    },



)



def update_admin_guest_endpoint(



    guest_id: int,



    payload: AdminGuestUpdateRequest,



    request: Request,



    actor: GuestEditUser,



    db: DBSession,



) -> GuestPublic:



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







    guest = update_admin_guest(



        db,



        guest_id=guest_id,



        payload=payload,



        actor=actor,



        context=audit_context_from_request(



            request



        ),



    )







    return GuestPublic.model_validate(



        guest



    )











# ============================================================



# Guest Management - Administrator Delete



# ============================================================











@router.delete(



    "/guests/{guest_id}",



    status_code=status.HTTP_204_NO_CONTENT,



    responses={



        401: {



            "description": (



                "Authentication required."



            ),



        },



        403: {



            "description": (



                "guests.delete permission required."



            ),



        },



        404: {



            "description": (



                "Guest was not found."



            ),



        },



        409: {



            "description": (



                "Guest cannot be deleted because "



                "related data prevents deletion."



            ),



        },



    },



)



def delete_admin_guest_endpoint(



    guest_id: int,



    request: Request,



    actor: GuestDeleteUser,



    db: DBSession,



) -> Response:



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







    delete_admin_guest(



        db,



        guest_id=guest_id,



        actor=actor,



        context=audit_context_from_request(



            request



        ),



    )







    return Response(



        status_code=(



            status.HTTP_204_NO_CONTENT



        )



    )