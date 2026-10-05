"""Shift Management administrator endpoints.



Provides permission-protected administrative APIs for:



- Shift CRUD

- Shift Assignment CRUD

- Shift Day Override CRUD

- Weekly Operator Roster



Shift names are generated automatically from:



    start_time - end_time



Examples:



    08:00 -> 21:00

        8am - 9pm



    09:30 -> 17:30

        9:30am - 5:30pm



    18:00 -> 02:00

        6pm - 2am



Administrators do not manually enter a Shift name or Shift code.



Final weekly roster priority:



    Approved Leave

        ↓

    Day Override

        ↓

    Normal Shift Assignment

        ↓

    Off

"""



from datetime import date

from typing import Annotated



from fastapi import (

    APIRouter,

    Depends,

    Query,

    Request,

    Response,

    status,

)



from app.api.deps import (

    DBSession,

    require_permission,

)

from app.domain.enums import PermissionCode

from app.models.user import User

from app.schemas.shift import (

    ShiftAssignmentCreateRequest,

    ShiftAssignmentListResponse,

    ShiftAssignmentPublic,

    ShiftAssignmentUpdateRequest,

    ShiftCreateRequest,

    ShiftDayOverrideCreateRequest,

    ShiftDayOverrideListResponse,

    ShiftDayOverridePublic,

    ShiftDayOverrideUpdateRequest,

    ShiftListResponse,

    ShiftPublic,

    ShiftRosterResponse,

    ShiftUpdateRequest,

)

from app.services.audit import (

    audit_context_from_request,

)

from app.services.shifts import (

    create_assignment,

    create_override,

    create_shift,

    delete_assignment,

    delete_override,

    delete_shift,

    get_assignment,

    get_override,

    get_shift,

    get_weekly_roster,

    list_assignments,

    list_overrides,

    list_shifts,

    update_assignment,

    update_override,

    update_shift,

)





router = APIRouter()





# ============================================================

# Shift Management Permission Dependencies

# ============================================================



ShiftViewUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.SHIFTS_VIEW

        )

    ),

]



ShiftManageUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.SHIFTS_MANAGE

        )

    ),

]



ShiftAssignmentViewUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.SHIFT_ASSIGNMENTS_VIEW

        )

    ),

]



ShiftAssignmentManageUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.SHIFT_ASSIGNMENTS_MANAGE

        )

    ),

]



ShiftOverrideViewUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.SHIFT_OVERRIDES_VIEW

        )

    ),

]



ShiftOverrideManageUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.SHIFT_OVERRIDES_MANAGE

        )

    ),

]



ShiftRosterViewUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.SHIFT_ROSTER_VIEW

        )

    ),

]





# ============================================================

# Shared Pagination Types

# ============================================================



ShiftPageLimit = Annotated[

    int,

    Query(

        ge=1,

        le=100,

        description=(

            "Maximum number of rows to return."

        ),

    ),

]





# ============================================================

# Shift - Create

# ============================================================





@router.post(

    "/shifts",

    response_model=ShiftPublic,

    status_code=status.HTTP_201_CREATED,

)

def create_shift_endpoint(

    payload: ShiftCreateRequest,

    request: Request,

    actor: ShiftManageUser,

    db: DBSession,

) -> ShiftPublic:

    """

    Create a reusable Shift.



    Requires:

        shifts.manage

    Authorization is permission-based. User.access_page is not used.



    The administrator supplies Start Time and End Time.



    The backend automatically generates the Shift name from those

    times.



    Example:



        POST /api/v1/admin/shifts



        {

            "start_time": "08:00:00",

            "end_time": "21:00:00",

            "break_minutes": 60,

            "description": "Normal production shift"

        }



    Generated Shift name:



        8am - 9pm



    Another example:



        {

            "start_time": "09:30:00",

            "end_time": "17:30:00",

            "break_minutes": 30

        }



    Generated Shift name:



        9:30am - 5:30pm



    Shift name is not manually entered.



    Shift code is no longer used.



    Overnight shifts are supported.



    Example:



        {

            "start_time": "18:00:00",

            "end_time": "02:00:00"

        }



    Generated Shift name:



        6pm - 2am



    The end time being earlier than the start time means that the

    Shift finishes on the following calendar day.

    """



    shift = create_shift(

        db,

        payload=payload,

        actor=actor,

        context=audit_context_from_request(

            request

        ),

    )



    return ShiftPublic.model_validate(

        shift

    )





# ============================================================

# Shift - List

# ============================================================





@router.get(

    "/shifts",

    response_model=ShiftListResponse,

)

def list_shifts_endpoint(

    _: ShiftViewUser,

    db: DBSession,

    limit: ShiftPageLimit = 50,

    cursor_id: Annotated[

        int | None,

        Query(

            ge=1,

            description=(

                "Return records with IDs lower "

                "than this cursor."

            ),

        ),

    ] = None,

    active: Annotated[

        bool | None,

        Query(

            description=(

                "Optional active/inactive filter."

            ),

        ),

    ] = None,

) -> ShiftListResponse:

    """

    List Shifts using ID cursor pagination.



    Requires:

        shifts.view

    Authorization is permission-based. User.access_page is not used.



    Each Shift contains its backend-generated name.



    Examples:



        GET /api/v1/admin/shifts



        GET /api/v1/admin/shifts?active=true



        GET /api/v1/admin/shifts?limit=20&cursor_id=100

    """



    rows = list_shifts(

        db,

        limit=limit + 1,

        cursor_id=cursor_id,

        active=active,

    )



    has_more = (

        len(rows) > limit

    )



    items = rows[:limit]



    return ShiftListResponse(

        items=[

            ShiftPublic.model_validate(

                item

            )

            for item in items

        ],

        limit=limit,

        has_more=has_more,

        next_cursor_id=(

            items[-1].id

            if has_more and items

            else None

        ),

    )





# ============================================================

# Shift - Detail

# ============================================================





@router.get(

    "/shifts/{shift_id}",

    response_model=ShiftPublic,

)

def get_shift_endpoint(

    shift_id: int,

    _: ShiftViewUser,

    db: DBSession,

) -> ShiftPublic:

    """

    Return one Shift.



    Requires:

        shifts.view

    Authorization is permission-based. User.access_page is not used.



    The returned Shift name is generated from its Start Time and End

    Time.

    """



    shift = get_shift(

        db,

        shift_id=shift_id,

    )



    return ShiftPublic.model_validate(

        shift

    )





# ============================================================

# Shift - Update

# ============================================================





@router.patch(

    "/shifts/{shift_id}",

    response_model=ShiftPublic,

)

def update_shift_endpoint(

    shift_id: int,

    payload: ShiftUpdateRequest,

    request: Request,

    actor: ShiftManageUser,

    db: DBSession,

) -> ShiftPublic:

    """

    Update a Shift.



    Requires:

        shifts.manage

    Authorization is permission-based. User.access_page is not used.



    Shift name is not manually editable.



    Whenever Start Time or End Time changes, the backend automatically

    recalculates the Shift name from the final times.



    Example:



        Existing Shift:



            start_time = 08:00

            end_time   = 17:00

            name       = 8am - 5pm



        PATCH:



            {

                "end_time": "18:00:00"

            }



        Result:



            start_time = 08:00

            end_time   = 18:00

            name       = 8am - 6pm



    Start Time may also be updated independently:



        {

            "start_time": "07:30:00"

        }



    Other editable fields include:



        break_minutes

        description

        is_active



    A Shift may be deactivated:



        {

            "is_active": false

        }



    Shift code is no longer used.



    Historical Shifts should normally be deactivated rather than

    permanently deleted.

    """



    shift = update_shift(

        db,

        shift_id=shift_id,

        payload=payload,

        actor=actor,

        context=audit_context_from_request(

            request

        ),

    )



    return ShiftPublic.model_validate(

        shift

    )





# ============================================================

# Shift - Delete

# ============================================================





@router.delete(

    "/shifts/{shift_id}",

    status_code=status.HTTP_204_NO_CONTENT,

)

def delete_shift_endpoint(

    shift_id: int,

    request: Request,

    actor: ShiftManageUser,

    db: DBSession,

) -> Response:

    """

    Permanently delete an UNUSED Shift.



    Requires:

        shifts.manage

    Authorization is permission-based. User.access_page is not used.



    If the Shift already has assignment or override history, the

    backend returns 409.



    In that situation Admin should deactivate the Shift instead.

    """



    delete_shift(

        db,

        shift_id=shift_id,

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





# ============================================================

# Shift Assignment - Create

# ============================================================





@router.post(

    "/shift-assignments",

    response_model=ShiftAssignmentPublic,

    status_code=status.HTTP_201_CREATED,

)

def create_assignment_endpoint(

    payload: ShiftAssignmentCreateRequest,

    request: Request,

    actor: ShiftAssignmentManageUser,

    db: DBSession,

) -> ShiftAssignmentPublic:

    """

    Assign an employee/operator to a Shift.



    Requires:

        shift_assignments.manage

    Authorization is permission-based. User.access_page is not used.



    Example:



        {

            "user_id": 25,

            "shift_id": 1,

            "effective_from": "2026-08-24",

            "effective_to": null,



            "monday_on": true,

            "tuesday_on": true,

            "wednesday_on": true,

            "thursday_on": true,

            "friday_on": true,

            "saturday_on": false,

            "sunday_on": false

        }



    Overlapping ACTIVE assignments for the same employee are rejected.

    """



    assignment = create_assignment(

        db,

        payload=payload,

        actor=actor,

        context=audit_context_from_request(

            request

        ),

    )



    return (

        ShiftAssignmentPublic

        .model_validate(

            assignment

        )

    )





# ============================================================

# Shift Assignment - List

# ============================================================





@router.get(

    "/shift-assignments",

    response_model=ShiftAssignmentListResponse,

)

def list_assignments_endpoint(

    _: ShiftAssignmentViewUser,

    db: DBSession,

    limit: ShiftPageLimit = 50,

    cursor_id: Annotated[

        int | None,

        Query(

            ge=1,

        ),

    ] = None,

    user_id: Annotated[

        int | None,

        Query(

            ge=1,

            description=(

                "Optional employee filter."

            ),

        ),

    ] = None,

    shift_id: Annotated[

        int | None,

        Query(

            ge=1,

            description=(

                "Optional Shift filter."

            ),

        ),

    ] = None,

    active: Annotated[

        bool | None,

        Query(),

    ] = None,

) -> ShiftAssignmentListResponse:

    """

    List Shift Assignments.



    Requires:

        shift_assignments.view

    Authorization is permission-based. User.access_page is not used.



    Optional filters:



        user_id

        shift_id

        active

    """



    rows = list_assignments(

        db,

        limit=limit + 1,

        cursor_id=cursor_id,

        user_id=user_id,

        shift_id=shift_id,

        active=active,

    )



    has_more = (

        len(rows) > limit

    )



    items = rows[:limit]



    return ShiftAssignmentListResponse(

        items=[

            ShiftAssignmentPublic

            .model_validate(

                item

            )

            for item in items

        ],

        limit=limit,

        has_more=has_more,

        next_cursor_id=(

            items[-1].id

            if has_more and items

            else None

        ),

    )





# ============================================================

# Shift Assignment - Detail

# ============================================================





@router.get(

    "/shift-assignments/{assignment_id}",

    response_model=ShiftAssignmentPublic,

)

def get_assignment_endpoint(

    assignment_id: int,

    _: ShiftAssignmentViewUser,

    db: DBSession,

) -> ShiftAssignmentPublic:

    """

    Return one Shift Assignment.



    Requires:

        shift_assignments.view

    Authorization is permission-based. User.access_page is not used.

    """



    assignment = get_assignment(

        db,

        assignment_id=assignment_id,

    )



    return (

        ShiftAssignmentPublic

        .model_validate(

            assignment

        )

    )





# ============================================================

# Shift Assignment - Update

# ============================================================





@router.patch(

    "/shift-assignments/{assignment_id}",

    response_model=ShiftAssignmentPublic,

)

def update_assignment_endpoint(

    assignment_id: int,

    payload: ShiftAssignmentUpdateRequest,

    request: Request,

    actor: ShiftAssignmentManageUser,

    db: DBSession,

) -> ShiftAssignmentPublic:

    """

    Update an existing Shift Assignment.



    Requires:

        shift_assignments.manage

    Authorization is permission-based. User.access_page is not used.



    Supports:



    - changing Shift

    - changing effective dates

    - changing weekly On/Off pattern

    - activating/deactivating assignment



    Overlapping ACTIVE assignments remain prohibited.

    """



    assignment = update_assignment(

        db,

        assignment_id=assignment_id,

        payload=payload,

        actor=actor,

        context=audit_context_from_request(

            request

        ),

    )



    return (

        ShiftAssignmentPublic

        .model_validate(

            assignment

        )

    )





# ============================================================

# Shift Assignment - Delete

# ============================================================





@router.delete(

    "/shift-assignments/{assignment_id}",

    status_code=status.HTTP_204_NO_CONTENT,

)

def delete_assignment_endpoint(

    assignment_id: int,

    request: Request,

    actor: ShiftAssignmentManageUser,

    db: DBSession,

) -> Response:

    """

    Permanently delete a FUTURE Shift Assignment.



    Requires:

        shift_assignments.manage

    Authorization is permission-based. User.access_page is not used.



    Once an assignment has started, it is historical data and cannot

    be permanently deleted.



    Admin should instead:



        PATCH assignment

        {

            "is_active": false

        }



    or set an effective_to date.

    """



    delete_assignment(

        db,

        assignment_id=assignment_id,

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





# ============================================================

# Shift Day Override - Create

# ============================================================





@router.post(

    "/shift-overrides",

    response_model=ShiftDayOverridePublic,

    status_code=status.HTTP_201_CREATED,

)

def create_override_endpoint(

    payload: ShiftDayOverrideCreateRequest,

    request: Request,

    actor: ShiftOverrideManageUser,

    db: DBSession,

) -> ShiftDayOverridePublic:

    """

    Create one specific-date roster override.



    Requires:

        shift_overrides.manage

    Authorization is permission-based. User.access_page is not used.





    ============================================================

    Normal On -> Off

    ============================================================



        {

            "user_id": 25,

            "override_date": "2026-09-02",

            "override_type": "off",

            "shift_id": null,

            "reason": "Roster change"

        }





    ============================================================

    Normal Off -> On

    ============================================================



        {

            "user_id": 25,

            "override_date": "2026-09-05",

            "override_type": "on",

            "shift_id": 1,

            "reason": "Saturday work"

        }





    ============================================================

    Change Shift For One Day

    ============================================================



        {

            "user_id": 25,

            "override_date": "2026-09-08",

            "override_type": "shift_change",

            "shift_id": 2,

            "reason": "Cover night shift"

        }



    Only one override may exist per employee/date.

    """



    override = create_override(

        db,

        payload=payload,

        actor=actor,

        context=audit_context_from_request(

            request

        ),

    )



    return (

        ShiftDayOverridePublic

        .model_validate(

            override

        )

    )





# ============================================================

# Shift Day Override - List

# ============================================================





@router.get(

    "/shift-overrides",

    response_model=ShiftDayOverrideListResponse,

)

def list_overrides_endpoint(

    _: ShiftOverrideViewUser,

    db: DBSession,

    limit: ShiftPageLimit = 50,

    cursor_id: Annotated[

        int | None,

        Query(

            ge=1,

        ),

    ] = None,

    user_id: Annotated[

        int | None,

        Query(

            ge=1,

        ),

    ] = None,

    start_date: Annotated[

        date | None,

        Query(

            description=(

                "Optional override range start."

            ),

        ),

    ] = None,

    end_date: Annotated[

        date | None,

        Query(

            description=(

                "Optional override range end."

            ),

        ),

    ] = None,

) -> ShiftDayOverrideListResponse:

    """

    List Shift Day Overrides.



    Requires:

        shift_overrides.view

    Authorization is permission-based. User.access_page is not used.



    Optional:



        user_id

        start_date

        end_date

    """



    rows = list_overrides(

        db,

        limit=limit + 1,

        cursor_id=cursor_id,

        user_id=user_id,

        start_date=start_date,

        end_date=end_date,

    )



    has_more = (

        len(rows) > limit

    )



    items = rows[:limit]



    return ShiftDayOverrideListResponse(

        items=[

            ShiftDayOverridePublic

            .model_validate(

                item

            )

            for item in items

        ],

        limit=limit,

        has_more=has_more,

        next_cursor_id=(

            items[-1].id

            if has_more and items

            else None

        ),

    )





# ============================================================

# Shift Day Override - Detail

# ============================================================





@router.get(

    "/shift-overrides/{override_id}",

    response_model=ShiftDayOverridePublic,

)

def get_override_endpoint(

    override_id: int,

    _: ShiftOverrideViewUser,

    db: DBSession,

) -> ShiftDayOverridePublic:

    """

    Return one Shift Day Override.



    Requires:

        shift_overrides.view

    Authorization is permission-based. User.access_page is not used.

    """



    override = get_override(

        db,

        override_id=override_id,

    )



    return (

        ShiftDayOverridePublic

        .model_validate(

            override

        )

    )





# ============================================================

# Shift Day Override - Update

# ============================================================





@router.patch(

    "/shift-overrides/{override_id}",

    response_model=ShiftDayOverridePublic,

)

def update_override_endpoint(

    override_id: int,

    payload: ShiftDayOverrideUpdateRequest,

    request: Request,

    actor: ShiftOverrideManageUser,

    db: DBSession,

) -> ShiftDayOverridePublic:

    """

    Update one date override.



    Requires:

        shift_overrides.manage

    Authorization is permission-based. User.access_page is not used.



    Important:



    When changing:



        on -> off



    Android should send:



        {

            "override_type": "off",

            "shift_id": null

        }



    because Off does not use a Shift.

    """



    override = update_override(

        db,

        override_id=override_id,

        payload=payload,

        actor=actor,

        context=audit_context_from_request(

            request

        ),

    )



    return (

        ShiftDayOverridePublic

        .model_validate(

            override

        )

    )





# ============================================================

# Shift Day Override - Delete / Reset

# ============================================================





@router.delete(

    "/shift-overrides/{override_id}",

    status_code=status.HTTP_204_NO_CONTENT,

)

def delete_override_endpoint(

    override_id: int,

    request: Request,

    actor: ShiftOverrideManageUser,

    db: DBSession,

) -> Response:

    """

    Delete an override and return the date to its NORMAL schedule.



    Requires:

        shift_overrides.manage

    Authorization is permission-based. User.access_page is not used.



    Flutter can display this action as:



        Reset to Normal Schedule

    """



    delete_override(

        db,

        override_id=override_id,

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





# ============================================================

# Weekly Operator Roster

# ============================================================





@router.get(

    "/shift-roster",

    response_model=ShiftRosterResponse,

)

def weekly_roster_endpoint(

    _: ShiftRosterViewUser,

    db: DBSession,

    week_start: Annotated[

        date,

        Query(

            description=(

                "Any date inside the required week. "

                "The backend automatically normalizes "

                "the value to Monday."

            ),

        ),

    ],

) -> ShiftRosterResponse:

    """

    Return the Monday-Sunday operator roster.



    Requires:

        shift_roster.view

    Authorization is permission-based. User.access_page is not used.



    Example:



        GET

        /api/v1/admin/shift-roster

            ?week_start=2026-08-24





    The supplied date does NOT strictly need to be Monday.



    Example:



        week_start=2026-08-27



    Backend still returns:



        Monday 24 Aug 2026

        through

        Sunday 30 Aug 2026





    ============================================================

    Final Cell Priority

    ============================================================



    Approved Leave

        ↓

        A/L / S/L / C/L / Leave



    Otherwise Date Override

        ↓

        On / Off / changed Shift



    Otherwise Normal Assignment

        ↓

        On / Off



    Otherwise

        ↓

        Off





    Pending, rejected and cancelled Leave Requests do NOT override the

    Shift roster.

    """



    return get_weekly_roster(

        db,

        week_start=week_start,

    )