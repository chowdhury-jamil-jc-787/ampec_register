"""Leave Management API endpoints.



Leave Management is intentionally implemented as a standalone module.



Employee/user functionality:



    POST   /leave-requests

    GET    /leave-requests

    GET    /leave-requests/{leave_request_id}

    PATCH  /leave-requests/{leave_request_id}/cancel



    POST   /leave-requests/{leave_request_id}/certificate

    GET    /leave-requests/{leave_request_id}/attachments/{attachment_id}



Administrator functionality:



    GET    /admin/leave-requests

    GET    /admin/leave-requests/{leave_request_id}



    PATCH  /admin/leave-requests/{leave_request_id}/approve

    PATCH  /admin/leave-requests/{leave_request_id}/reject



    GET    /admin/leave-requests/{leave_request_id}/attachments/{attachment_id}

"""



from __future__ import annotations



from pathlib import Path

from typing import Annotated



from fastapi import (

    APIRouter,

    Depends,

    File,

    Query,

    Request,

    UploadFile,

)

from fastapi.responses import FileResponse



from app.api.deps import (

    DBSession,

    PageLimit,

    require_permission,

    require_roles,

)

from app.core.exceptions import AppError

from app.domain.enums import PermissionCode, UserRole

from app.domain.leave_enums import (

    LeaveRequestStatus,

    LeaveType,

)

from app.models.user import User

from app.schemas.leave_request import (

    AdminLeaveRequestListResponse,

    LeaveCertificateUploadResponse,

    LeaveRequestApproveRequest,

    LeaveRequestCancelRequest,

    LeaveRequestCreateRequest,

    LeaveRequestListResponse,

    LeaveRequestPublic,

    LeaveRequestRejectRequest,

)

from app.services.audit import (

    audit_context_from_request,

)

from app.services.leave_requests import (

    approve_leave_request,

    cancel_leave_request,

    create_leave_request,

    get_admin_leave_attachment,

    get_admin_leave_request,

    get_my_leave_attachment,

    get_my_leave_request,

    list_admin_leave_requests,

    list_my_leave_requests,

    reject_leave_request,

    upload_leave_certificate,

)





# ============================================================

# Routers

# ============================================================



# Mounted later as:

#

#     /api/v1/leave-requests

#

router = APIRouter()





# Mounted later as:

#

#     /api/v1/admin/leave-requests

#

admin_router = APIRouter()





# ============================================================

# Role Dependencies

# ============================================================



# Leave Request functionality is available to every authenticated

# active Ampec Register user.

#

# This is deliberate.

#

# Some Ampec employees have role=admin or role=operator because they

# need additional application permissions, but they are still

# employees who may need to submit personal Leave Requests.

#

# Therefore Leave Request creation must NOT be restricted only to:

#

#     role = employee

#

# Otherwise administrators/operators would lose personal leave

# functionality.

LeaveUser = Annotated[

    User,

    Depends(

        require_roles(

            UserRole.ADMIN,

            UserRole.OPERATOR,

            UserRole.EMPLOYEE,

        )

    ),

]





# ============================================================

# Administrative Leave Management Permission Dependencies

# ============================================================



# View administrative Leave Management records and attachments.

LeaveViewUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.LEAVE_VIEW

        )

    ),

]



# Approve pending Leave Requests.

LeaveApproveUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.LEAVE_APPROVE

        )

    ),

]



# Reject pending Leave Requests.

LeaveRejectUser = Annotated[

    User,

    Depends(

        require_permission(

            PermissionCode.LEAVE_REJECT

        )

    ),

]





# ============================================================

# Internal Response Helper

# ============================================================





def _leave_public(

    leave_request,

) -> LeaveRequestPublic:

    """

    Convert a LeaveRequest ORM model into its public API contract.

    """



    return LeaveRequestPublic.model_validate(

        leave_request

    )





# ============================================================

# Employee/User - Submit Leave Request

# ============================================================





@router.post(

    "",

    response_model=LeaveRequestPublic,

    status_code=201,

)

def create_leave_request_endpoint(

    payload: LeaveRequestCreateRequest,

    request: Request,

    actor: LeaveUser,

    db: DBSession,

) -> LeaveRequestPublic:

    """

    Submit a Leave Request for the authenticated user.



    The authenticated user is automatically used as the applicant.



    The client must NOT send:



        user_id

        employee name

        total_days

        status

        approval information



    Example:



        {

            "leave_type": "sick_leave",

            "dates": [

                "2026-08-21",

                "2026-08-22",

                "2026-08-23",

                "2026-08-24"

            ],

            "reason": "Medical leave"

        }



    Backend processing:



        Friday       counted

        Saturday     skipped

        Sunday       skipped

        Monday       counted



    Result:



        total_days = 2



    Weekend calculation is always repeated by the backend even when

    the mobile application has already calculated the displayed total.

    """



    leave_request = (

        create_leave_request(

            db,

            payload=payload,

            actor=actor,

            context=(

                audit_context_from_request(

                    request

                )

            ),

        )

    )



    return _leave_public(

        leave_request

    )





# ============================================================

# Employee/User - My Leave Requests

# ============================================================





@router.get(

    "",

    response_model=LeaveRequestListResponse,

)

def list_my_leave_requests_endpoint(

    actor: LeaveUser,

    db: DBSession,

    limit: PageLimit,

    cursor_id: Annotated[

        int | None,

        Query(

            ge=1,

            description=(

                "Leave Request ID returned as next_cursor_id "

                "from the previous response."

            ),

        ),

    ] = None,

    status: Annotated[

        LeaveRequestStatus | None,

        Query(

            description=(

                "Optional Leave Request status filter."

            )

        ),

    ] = None,

) -> LeaveRequestListResponse:

    """

    Return Leave Requests belonging to the authenticated user.



    Supported statuses:



        pending

        approved

        rejected

        cancelled



    Pagination:



        GET /leave-requests?limit=20



    Next page:



        GET /leave-requests?limit=20&cursor_id=123

    """



    (

        items,

        has_more,

        next_cursor_id,

    ) = list_my_leave_requests(

        db,

        actor=actor,

        cursor_id=cursor_id,

        limit=limit,

        status=(

            status.value

            if status

            else None

        ),

    )



    return LeaveRequestListResponse(

        items=[

            _leave_public(

                item

            )

            for item in items

        ],

        limit=limit,

        has_more=has_more,

        next_cursor_id=(

            next_cursor_id

        ),

    )





# ============================================================

# Employee/User - Leave Request Detail

# ============================================================





@router.get(

    "/{leave_request_id}",

    response_model=LeaveRequestPublic,

)

def get_my_leave_request_endpoint(

    leave_request_id: int,

    actor: LeaveUser,

    db: DBSession,

) -> LeaveRequestPublic:

    """

    Return one Leave Request belonging to the authenticated user.



    A user cannot retrieve another user's Leave Request through this

    endpoint.

    """



    leave_request = (

        get_my_leave_request(

            db,

            leave_request_id=(

                leave_request_id

            ),

            actor=actor,

        )

    )



    return _leave_public(

        leave_request

    )





# ============================================================

# Employee/User - Cancel Leave Request

# ============================================================





@router.patch(

    "/{leave_request_id}/cancel",

    response_model=LeaveRequestPublic,

)

def cancel_leave_request_endpoint(

    leave_request_id: int,

    payload: LeaveRequestCancelRequest,

    request: Request,

    actor: LeaveUser,

    db: DBSession,

) -> LeaveRequestPublic:

    """

    Cancel the authenticated user's own pending Leave Request.



    Only:



        status = pending



    can be cancelled through this endpoint.



    Approved/rejected requests cannot be silently changed by the

    employee.

    """



    leave_request = (

        cancel_leave_request(

            db,

            leave_request_id=(

                leave_request_id

            ),

            payload=payload,

            actor=actor,

            context=(

                audit_context_from_request(

                    request

                )

            ),

        )

    )



    return _leave_public(

        leave_request

    )





# ============================================================

# Employee/User - Upload Doctor Certificate

# ============================================================





@router.post(

    "/{leave_request_id}/certificate",

    response_model=LeaveCertificateUploadResponse,

    status_code=201,

)

async def upload_leave_certificate_endpoint(

    leave_request_id: int,

    request: Request,

    actor: LeaveUser,

    db: DBSession,

    file: Annotated[

        UploadFile,

        File(

            description=(

                "Doctor/medical certificate image. "

                "Supported: JPEG, PNG, WebP. "

                "Maximum size: 10 MB."

            )

        ),

    ],

) -> LeaveCertificateUploadResponse:

    """

    Upload a doctor certificate/photo for a Sick Leave request.



    Important workflow:



        Employee submits Sick Leave

                ↓

        certificate_status = pending

                ↓

        employee may upload certificate later

                ↓

        certificate_status = uploaded



    The employee does NOT need to upload a certificate at the same

    time the initial Sick Leave request is created.



    Supported image formats:



        image/jpeg

        image/png

        image/webp



    Maximum size:



        10 MB



    The physical file is stored privately.



    The database stores only the attachment metadata.

    """



    # ------------------------------------------------------------

    # Validate basic file metadata before reading the body.

    # ------------------------------------------------------------



    if not file.filename:

        raise AppError(

            422,

            "certificate_filename_required",

            (

                "Doctor certificate file name "

                "is required"

            ),

        )



    content_type = (

        file.content_type

        or ""

    ).lower()



    # ------------------------------------------------------------

    # Read maximum 10 MB + one byte.

    #

    # Reading one extra byte lets us reject oversized uploads

    # without accepting an unbounded request into the service.

    # ------------------------------------------------------------



    max_size = 10 * 1024 * 1024



    file_bytes = await file.read(

        max_size + 1

    )



    await file.close()



    if len(file_bytes) > max_size:

        raise AppError(

            413,

            "certificate_too_large",

            (

                "Doctor certificate must be "

                "10 MB or smaller"

            ),

        )



    attachment = (

        upload_leave_certificate(

            db,

            leave_request_id=(

                leave_request_id

            ),

            original_file_name=(

                file.filename

            ),

            content_type=(

                content_type

            ),

            file_bytes=file_bytes,

            actor=actor,

            context=(

                audit_context_from_request(

                    request

                )

            ),

        )

    )



    return LeaveCertificateUploadResponse(

        success=True,

        message=(

            "Doctor certificate uploaded successfully"

        ),

        certificate_status="uploaded",

        attachment=attachment,

    )





# ============================================================

# Employee/User - View Doctor Certificate

# ============================================================





@router.get(

    "/{leave_request_id}/attachments/{attachment_id}",

    response_class=FileResponse,

)

def get_my_leave_attachment_endpoint(

    leave_request_id: int,

    attachment_id: int,

    actor: LeaveUser,

    db: DBSession,

) -> FileResponse:

    """

    Securely return an attachment belonging to the authenticated

    user's Leave Request.



    The Leave certificate directory itself is not public.



    Authorization occurs before the file is returned.

    """



    attachment = (

        get_my_leave_attachment(

            db,

            leave_request_id=(

                leave_request_id

            ),

            attachment_id=(

                attachment_id

            ),

            actor=actor,

        )

    )



    file_path = Path(

        attachment.storage_path

    )



    if (

        not file_path.exists()

        or not file_path.is_file()

    ):

        raise AppError(

            404,

            "leave_attachment_file_not_found",

            (

                "Leave attachment file was "

                "not found on the server"

            ),

        )



    return FileResponse(

        path=str(

            file_path

        ),

        media_type=(

            attachment.content_type

        ),

        filename=(

            attachment.original_file_name

        ),

    )





# ============================================================

# Administrator - Leave Request Listing

# ============================================================





@admin_router.get(

    "",

    response_model=AdminLeaveRequestListResponse,

)

def list_admin_leave_requests_endpoint(

    actor: LeaveViewUser,

    db: DBSession,

    limit: PageLimit,

    cursor_id: Annotated[

        int | None,

        Query(

            ge=1,

            description=(

                "Leave Request ID returned as next_cursor_id "

                "from the previous response."

            ),

        ),

    ] = None,

    status: Annotated[

        LeaveRequestStatus | None,

        Query(),

    ] = None,

    user_id: Annotated[

        int | None,

        Query(

            ge=1,

        ),

    ] = None,

    leave_type: Annotated[

        LeaveType | None,

        Query(),

    ] = None,

) -> AdminLeaveRequestListResponse:

    """

    Administrator Leave Management list.



    Requires:

        leave.view



    Admins see all requests. Authorized employees see assigned operators.
    Operators with leave.view can only read their own requests.



    Authorization is permission-based. User.access_page is not used.



    Optional filters:



        status

        user_id

        leave_type



    Examples:



        /admin/leave-requests?status=pending



        /admin/leave-requests?status=approved



        /admin/leave-requests?leave_type=sick_leave



        /admin/leave-requests?user_id=25

    """



    (

        items,

        has_more,

        next_cursor_id,

    ) = list_admin_leave_requests(

        db,

        actor=actor,

        cursor_id=cursor_id,

        limit=limit,

        status=(

            status.value

            if status

            else None

        ),

        user_id=user_id,

        leave_type=(

            leave_type.value

            if leave_type

            else None

        ),

    )



    return AdminLeaveRequestListResponse(

        items=[

            _leave_public(

                item

            )

            for item in items

        ],

        limit=limit,

        has_more=has_more,

        next_cursor_id=(

            next_cursor_id

        ),

    )





# ============================================================

# Administrator - Leave Request Detail

# ============================================================





@admin_router.get(

    "/{leave_request_id}",

    response_model=LeaveRequestPublic,

)

def get_admin_leave_request_endpoint(

    leave_request_id: int,

    actor: LeaveViewUser,

    db: DBSession,

) -> LeaveRequestPublic:

    """

    Return one Leave Request for administrative review.



    Requires:

        leave.view



    Admins see all requests. Authorized employees see assigned operators.
    Operators with leave.view can only read their own requests.



    Authorization is permission-based. User.access_page is not used.



    Includes:



        employee

        requested dates

        leave type

        reason

        total days

        status

        certificate status

        certificate metadata

        approval/rejection information

    """



    leave_request = (

        get_admin_leave_request(

            db,

            leave_request_id=(

                leave_request_id

            ),

            actor=actor,

        )

    )



    return _leave_public(

        leave_request

    )





# ============================================================

# Administrator - Approve Leave Request

# ============================================================





@admin_router.patch(

    "/{leave_request_id}/approve",

    response_model=LeaveRequestPublic,

)

def approve_leave_request_endpoint(

    leave_request_id: int,

    payload: LeaveRequestApproveRequest,

    request: Request,

    actor: LeaveApproveUser,

    db: DBSession,

) -> LeaveRequestPublic:

    """

    Approve a pending Leave Request.



    Requires:

        leave.approve



    Admin or an authorized employee for an assigned operator.



    Authorization is permission-based. User.access_page is not used.



    The authenticated approver is automatically recorded as:



        approved_by_user_id



    and:



        approved_at



    The client cannot specify who approved the request.



    Sick Leave certificate status is visible to the administrator.



    A certificate is not technically required before approval because

    Ampec's workflow allows the certificate to be supplied later.

    """



    leave_request = (

        approve_leave_request(

            db,

            leave_request_id=(

                leave_request_id

            ),

            payload=payload,

            actor=actor,

            context=(

                audit_context_from_request(

                    request

                )

            ),

        )

    )



    return _leave_public(

        leave_request

    )





# ============================================================

# Administrator - Reject Leave Request

# ============================================================





@admin_router.patch(

    "/{leave_request_id}/reject",

    response_model=LeaveRequestPublic,

)

def reject_leave_request_endpoint(

    leave_request_id: int,

    payload: LeaveRequestRejectRequest,

    request: Request,

    actor: LeaveRejectUser,

    db: DBSession,

) -> LeaveRequestPublic:

    """

    Reject a pending Leave Request.



    Requires:

        leave.reject



    Admin or an authorized employee for an assigned operator.



    Authorization is permission-based. User.access_page is not used.



    Body example:



        {

            "reason": "Insufficient leave balance"

        }



    A rejection reason is mandatory.



    The authenticated administrator is automatically recorded as:



        rejected_by_user_id



    and:



        rejected_at

    """



    leave_request = (

        reject_leave_request(

            db,

            leave_request_id=(

                leave_request_id

            ),

            payload=payload,

            actor=actor,

            context=(

                audit_context_from_request(

                    request

                )

            ),

        )

    )



    return _leave_public(

        leave_request

    )





# ============================================================

# Administrator - View Doctor Certificate

# ============================================================





@admin_router.get(

    "/{leave_request_id}/attachments/{attachment_id}",

    response_class=FileResponse,

)

def get_admin_leave_attachment_endpoint(

    leave_request_id: int,

    attachment_id: int,

    actor: LeaveViewUser,

    db: DBSession,

) -> FileResponse:

    """

    Securely return a Leave Request attachment for administrative

    review.



    Requires:

        leave.view



    Admins see all requests. Authorized employees see assigned operators.
    Operators with leave.view can only read their own requests.



    Authorization is permission-based. User.access_page is not used.



    This allows the administrative Leave Management page to open the

    uploaded doctor certificate/photo.



    Certificate files remain in private server storage and are never

    exposed through a public static directory.

    """



    attachment = (

        get_admin_leave_attachment(

            db,

            leave_request_id=(

                leave_request_id

            ),

            attachment_id=(

                attachment_id

            ),

            actor=actor,

        )

    )



    file_path = Path(

        attachment.storage_path

    )



    if (

        not file_path.exists()

        or not file_path.is_file()

    ):

        raise AppError(

            404,

            "leave_attachment_file_not_found",

            (

                "Leave attachment file was "

                "not found on the server"

            ),

        )



    return FileResponse(

        path=str(

            file_path

        ),

        media_type=(

            attachment.content_type

        ),

        filename=(

            attachment.original_file_name

        ),

    )