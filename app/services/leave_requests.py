"""Leave Management business operations."""



from __future__ import annotations



import os

from datetime import date, datetime, timezone

from pathlib import Path

from uuid import uuid4



from sqlalchemy.exc import IntegrityError

from sqlalchemy.orm import Session



from app.core.exceptions import AppError

from app.core.time import utc_now

from app.domain.enums import PermissionCode, UserRole

from app.domain.leave_enums import (

    LeaveAuditEventType,

    LeaveCertificateStatus,

    LeaveRequestStatus,

    LeaveType,

)

from app.models.leave_attachment import LeaveAttachment

from app.models.leave_request import LeaveRequest

from app.models.user import User

from app.repositories.leave_requests import LeaveRequestRepository
from app.repositories.permissions import PermissionRepository

from app.schemas.leave_request import (

    LeaveRequestApproveRequest,

    LeaveRequestCancelRequest,

    LeaveRequestCreateRequest,

    LeaveRequestRejectRequest,

)

from app.services.audit import AuditContext, record_event





# ============================================================

# Certificate Upload Configuration

# ============================================================





MAX_CERTIFICATE_FILE_SIZE_BYTES = (

    10 * 1024 * 1024

)





ALLOWED_CERTIFICATE_CONTENT_TYPES = {

    "image/jpeg": ".jpg",

    "image/png": ".png",

    "image/webp": ".webp",

}





# ============================================================

# Internal Time Helpers

# ============================================================





def _database_utc_now() -> datetime:

    """

    Return the current UTC datetime in the UTC-naive format used by

    the MySQL DATETIME fields in Ampec Register.

    """



    value = utc_now()



    if value.tzinfo is None:

        return value



    return (

        value.astimezone(

            timezone.utc

        )

        .replace(

            tzinfo=None

        )

    )





# ============================================================

# Internal Authorization Helpers

# ============================================================





def _ensure_active_user(

    user: User,

) -> None:

    """

    Leave actions require an active Ampec Register account.

    """



    if not user.is_active:

        raise AppError(

            403,

            "inactive_user",

            "Your account is inactive",

        )





def _ensure_leave_permission(

    db: Session,

    user: User,

    permission: PermissionCode,

) -> None:

    """

    Enforce one administrative Leave Management permission.



    User.role is the backend authorization identity.



    User.access_page is intentionally not used for authorization.



    Administrators retain the global backend-role bypass used by the

    API permission dependency. Operator/employee permissions are read

    from role_permissions.

    """



    _ensure_active_user(

        user

    )



    if (

        user.role

        == UserRole.ADMIN.value

    ):

        return



    if user.role == UserRole.OPERATOR.value and permission != PermissionCode.LEAVE_VIEW:
        raise AppError(403, "insufficient_permissions", "Operators cannot decide leave requests")

    has_permission = (

        PermissionRepository(

            db

        )

        .role_has_permission(

            role=user.role,

            permission_code=permission.value,

        )

    )



    if not has_permission:

        raise AppError(

            403,

            "insufficient_permissions",

            (

                "You do not have permission to perform "

                "this Leave Management action"

            ),

        )





# ============================================================

# Working-Date Calculation

# ============================================================





def _is_weekend(

    value: date,

) -> bool:

    """

    Python weekday:



        Monday    = 0

        Tuesday   = 1

        Wednesday = 2

        Thursday  = 3

        Friday    = 4

        Saturday  = 5

        Sunday    = 6

    """



    return value.weekday() >= 5





def normalize_leave_dates(

    dates: list[date],

) -> list[date]:

    """

    Return unique working dates sorted chronologically.



    Saturday and Sunday are excluded.



    Example input:



        Friday    21 Aug

        Saturday  22 Aug

        Sunday    23 Aug

        Monday    24 Aug



    Result:



        Friday    21 Aug

        Monday    24 Aug



    Public holidays are NOT currently excluded because that

    requirement has not been defined yet.

    """



    unique_dates = sorted(

        set(

            dates

        )

    )



    return [

        leave_date

        for leave_date in unique_dates

        if not _is_weekend(

            leave_date

        )

    ]





# ============================================================

# Employee - Create Leave Request

# ============================================================





def create_leave_request(

    db: Session,

    *,

    payload: LeaveRequestCreateRequest,

    actor: User,

    context: AuditContext,

) -> LeaveRequest:

    """

    Submit a new Leave Request for the authenticated employee.



    Important:



    The client does NOT control:



        user_id

        total_days

        status

        certificate_status

        approval information



    The backend:



        1. Removes duplicate dates.

        2. Removes Saturday.

        3. Removes Sunday.

        4. Checks date conflicts.

        5. Calculates start_date.

        6. Calculates end_date.

        7. Calculates total_days.

        8. Creates individual leave_request_dates rows.

    """



    _ensure_active_user(

        actor

    )



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    working_dates = (

        normalize_leave_dates(

            payload.dates

        )

    )



    # --------------------------------------------------------

    # Employee may have selected only weekend dates.

    # --------------------------------------------------------



    if not working_dates:

        raise AppError(

            422,

            "leave_dates_invalid",

            (

                "The selected dates do not contain "

                "any working days"

            ),

        )



    # --------------------------------------------------------

    # Prevent duplicate active Leave Requests for the same

    # employee/date.

    #

    # Pending and approved requests block duplicates.

    #

    # Rejected and cancelled requests do not.

    # --------------------------------------------------------



    if repository.has_leave_date_conflict(

        user_id=actor.id,

        leave_dates=working_dates,

    ):

        raise AppError(

            409,

            "leave_date_conflict",

            (

                "You already have a pending or "

                "approved Leave Request for one "

                "or more selected dates"

            ),

        )



    # --------------------------------------------------------

    # Sick Leave may require a doctor / medical certificate.

    #

    # The employee does NOT need to upload the certificate

    # during initial request creation.

    # --------------------------------------------------------



    if (

        payload.leave_type

        == LeaveType.SICK_LEAVE

    ):

        certificate_status = (

            LeaveCertificateStatus

            .PENDING

            .value

        )



    else:

        certificate_status = (

            LeaveCertificateStatus

            .NOT_REQUIRED

            .value

        )



    now = _database_utc_now()



    leave_request = LeaveRequest(

        user_id=actor.id,

        leave_type=(

            payload.leave_type.value

        ),

        other_leave_type=(

            payload.other_leave_type

        ),

        reason=payload.reason,

        start_date=working_dates[0],

        end_date=working_dates[-1],

        total_days=len(

            working_dates

        ),

        status=(

            LeaveRequestStatus

            .PENDING

            .value

        ),

        submitted_at=now,

        certificate_status=(

            certificate_status

        ),

    )



    try:

        repository.add(

            leave_request

        )



        repository.add_dates(

            leave_request_id=(

                leave_request.id

            ),

            leave_dates=working_dates,

        )



        record_event(

            db,

            event_type=(

                LeaveAuditEventType

                .REQUEST_CREATED

                .value

            ),

            context=context,

            actor_user_id=actor.id,

            actor_type="user",

            target_type="leave_request",

            target_id=str(

                leave_request.id

            ),

            metadata={

                "employee_no": (

                    actor.employee_no

                ),

                "leave_type": (

                    leave_request.leave_type

                ),

                "start_date": (

                    leave_request

                    .start_date

                    .isoformat()

                ),

                "end_date": (

                    leave_request

                    .end_date

                    .isoformat()

                ),

                "total_days": (

                    leave_request.total_days

                ),

                "certificate_status": (

                    certificate_status

                ),

            },

        )



        db.commit()



        db.refresh(

            leave_request

        )



        return leave_request



    except AppError:

        db.rollback()

        raise



    except IntegrityError as exc:

        db.rollback()



        raise AppError(

            409,

            "leave_request_conflict",

            (

                "The Leave Request could not be "

                "created because of a database "

                "conflict"

            ),

        ) from exc



    except Exception:

        db.rollback()

        raise





# ============================================================

# Employee - My Leave Requests

# ============================================================





def list_my_leave_requests(

    db: Session,

    *,

    actor: User,

    cursor_id: int | None,

    limit: int,

    status: str | None = None,

) -> tuple[

    list[LeaveRequest],

    bool,

    int | None,

]:

    """

    Return the authenticated employee's Leave Requests.



    Uses cursor pagination.



    The repository is requested with limit + 1 so we can determine

    has_more without performing a COUNT query.

    """



    _ensure_active_user(

        actor

    )



    if limit < 1:

        limit = 1



    if limit > 100:

        limit = 100



    if status is not None:

        try:

            LeaveRequestStatus(

                status

            )



        except ValueError as exc:

            raise AppError(

                422,

                "invalid_leave_status",

                "Invalid Leave Request status",

            ) from exc



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    rows = repository.list_for_user(

        user_id=actor.id,

        cursor_id=cursor_id,

        limit=limit + 1,

        status=status,

    )



    has_more = (

        len(rows) > limit

    )



    items = rows[:limit]



    next_cursor_id = None



    if (

        has_more

        and items

    ):

        next_cursor_id = (

            items[-1].id

        )



    return (

        items,

        has_more,

        next_cursor_id,

    )





# ============================================================

# Employee - Leave Request Detail

# ============================================================





def get_my_leave_request(

    db: Session,

    *,

    leave_request_id: int,

    actor: User,

) -> LeaveRequest:

    """

    Return one Leave Request belonging to the authenticated employee.

    """



    _ensure_active_user(

        actor

    )



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    leave_request = (

        repository.get_for_user(

            leave_request_id=(

                leave_request_id

            ),

            user_id=actor.id,

        )

    )



    if leave_request is None:

        raise AppError(

            404,

            "leave_request_not_found",

            "Leave Request was not found",

        )



    return leave_request





# ============================================================

# Employee - Cancel Pending Leave Request

# ============================================================





def cancel_leave_request(

    db: Session,

    *,

    leave_request_id: int,

    payload: LeaveRequestCancelRequest,

    actor: User,

    context: AuditContext,

) -> LeaveRequest:

    """

    Allow an employee to cancel their own pending Leave Request.



    Approved or rejected requests cannot be silently cancelled by the

    employee through this endpoint.

    """



    _ensure_active_user(

        actor

    )



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    try:

        leave_request = (

            repository.get_for_user(

                leave_request_id=(

                    leave_request_id

                ),

                user_id=actor.id,

                for_update=True,

            )

        )



        if leave_request is None:

            raise AppError(

                404,

                "leave_request_not_found",

                "Leave Request was not found",

            )



        if (

            leave_request.status

            != LeaveRequestStatus

            .PENDING

            .value

        ):

            raise AppError(

                409,

                "leave_request_not_pending",

                (

                    "Only a pending Leave Request "

                    "can be cancelled"

                ),

            )



        leave_request.status = (

            LeaveRequestStatus

            .CANCELLED

            .value

        )



        leave_request.cancelled_at = (

            _database_utc_now()

        )



        record_event(

            db,

            event_type=(

                LeaveAuditEventType

                .REQUEST_CANCELLED

                .value

            ),

            context=context,

            actor_user_id=actor.id,

            actor_type="user",

            target_type="leave_request",

            target_id=str(

                leave_request.id

            ),

            metadata={

                "employee_no": (

                    actor.employee_no

                ),

                "reason": payload.reason,

            },

        )



        db.commit()



        db.refresh(

            leave_request

        )



        return leave_request



    except AppError:

        db.rollback()

        raise



    except Exception:

        db.rollback()

        raise





# ============================================================

# Certificate Storage Helpers

# ============================================================





def _certificate_storage_root() -> Path:

    """

    Return the private Leave certificate storage directory.



    This folder must NOT be exposed directly as a public static

    directory.



    Production may override it using:



        LEAVE_UPLOAD_DIR



    Example:



        LEAVE_UPLOAD_DIR=/home/ampecportal/private/leave-certificates



    Local fallback:



        storage/leave_certificates

    """



    configured = os.getenv(

        "LEAVE_UPLOAD_DIR",

        "storage/leave_certificates",

    )



    return Path(

        configured

    ).resolve()





def _certificate_extension(

    content_type: str,

) -> str:

    """

    Return the safe server-side extension for a supported certificate

    image.

    """



    extension = (

        ALLOWED_CERTIFICATE_CONTENT_TYPES

        .get(

            content_type.lower()

        )

    )



    if extension is None:

        raise AppError(

            422,

            "invalid_certificate_type",

            (

                "Doctor certificate must be "

                "a JPEG, PNG or WebP image"

            ),

        )



    return extension





# ============================================================

# Employee - Upload Doctor Certificate

# ============================================================





def upload_leave_certificate(

    db: Session,

    *,

    leave_request_id: int,

    original_file_name: str,

    content_type: str,

    file_bytes: bytes,

    actor: User,

    context: AuditContext,

) -> LeaveAttachment:

    """

    Upload a doctor / medical certificate to the employee's Sick Leave

    request.



    The certificate may be uploaded AFTER the Sick Leave request has

    already been submitted.



    The physical file is stored privately on the server.



    The database stores metadata only.

    """



    _ensure_active_user(

        actor

    )



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    saved_path: Path | None = None



    try:

        # ----------------------------------------------------

        # Lock Leave Request while certificate state changes.

        # ----------------------------------------------------



        leave_request = (

            repository.get_for_user(

                leave_request_id=(

                    leave_request_id

                ),

                user_id=actor.id,

                for_update=True,

            )

        )



        if leave_request is None:

            raise AppError(

                404,

                "leave_request_not_found",

                "Leave Request was not found",

            )



        # ----------------------------------------------------

        # Medical certificates belong to Sick Leave.

        # ----------------------------------------------------



        if (

            leave_request.leave_type

            != LeaveType.SICK_LEAVE.value

        ):

            raise AppError(

                409,

                "certificate_not_required",

                (

                    "Doctor certificates can only "

                    "be uploaded for Sick Leave"

                ),

            )



        # ----------------------------------------------------

        # Do not attach documents to requests that are no

        # longer active.

        # ----------------------------------------------------



        if leave_request.status in {

            LeaveRequestStatus.REJECTED.value,

            LeaveRequestStatus.CANCELLED.value,

        }:

            raise AppError(

                409,

                "leave_request_closed",

                (

                    "A certificate cannot be "

                    "uploaded to this Leave Request"

                ),

            )



        # ----------------------------------------------------

        # Validate actual payload size.

        # ----------------------------------------------------



        file_size = len(

            file_bytes

        )



        if file_size <= 0:

            raise AppError(

                422,

                "certificate_empty",

                (

                    "The uploaded doctor certificate "

                    "is empty"

                ),

            )



        if (

            file_size

            > MAX_CERTIFICATE_FILE_SIZE_BYTES

        ):

            raise AppError(

                413,

                "certificate_too_large",

                (

                    "Doctor certificate must be "

                    "10 MB or smaller"

                ),

            )



        extension = (

            _certificate_extension(

                content_type

            )

        )



        # ----------------------------------------------------

        # Generate server-controlled filename.

        #

        # Never trust the employee's filename as the physical

        # storage filename.

        # ----------------------------------------------------



        stored_file_name = (

            f"{uuid4().hex}{extension}"

        )



        request_directory = (

            _certificate_storage_root()

            / str(

                leave_request.id

            )

        )



        request_directory.mkdir(

            parents=True,

            exist_ok=True,

        )



        saved_path = (

            request_directory

            / stored_file_name

        )



        # "xb" ensures an existing file can never be

        # accidentally overwritten.

        with saved_path.open(

            "xb"

        ) as file_handle:

            file_handle.write(

                file_bytes

            )



        uploaded_at = (

            _database_utc_now()

        )



        attachment = LeaveAttachment(

            leave_request_id=(

                leave_request.id

            ),

            uploaded_by_user_id=(

                actor.id

            ),

            attachment_type=(

                "medical_certificate"

            ),

            original_file_name=(

                original_file_name[:255]

            ),

            content_type=(

                content_type.lower()

            ),

            file_size_bytes=(

                file_size

            ),

            stored_file_name=(

                stored_file_name

            ),

            storage_path=str(

                saved_path

            ),

            uploaded_at=(

                uploaded_at

            ),

        )



        repository.add_attachment(

            attachment

        )



        leave_request.certificate_status = (

            LeaveCertificateStatus

            .UPLOADED

            .value

        )



        record_event(

            db,

            event_type=(

                LeaveAuditEventType

                .CERTIFICATE_UPLOADED

                .value

            ),

            context=context,

            actor_user_id=actor.id,

            actor_type="user",

            target_type="leave_request",

            target_id=str(

                leave_request.id

            ),

            metadata={

                "attachment_id": (

                    attachment.id

                ),

                "employee_no": (

                    actor.employee_no

                ),

                "original_file_name": (

                    attachment

                    .original_file_name

                ),

                "content_type": (

                    attachment

                    .content_type

                ),

                "file_size_bytes": (

                    file_size

                ),

            },

        )



        db.commit()



        db.refresh(

            attachment

        )



        return attachment



    except AppError:

        db.rollback()



        if (

            saved_path is not None

            and saved_path.exists()

        ):

            saved_path.unlink(

                missing_ok=True

            )



        raise



    except IntegrityError as exc:

        db.rollback()



        if (

            saved_path is not None

            and saved_path.exists()

        ):

            saved_path.unlink(

                missing_ok=True

            )



        raise AppError(

            409,

            "certificate_upload_conflict",

            (

                "The doctor certificate could not "

                "be saved because of a database "

                "conflict"

            ),

        ) from exc



    except Exception:

        db.rollback()



        if (

            saved_path is not None

            and saved_path.exists()

        ):

            saved_path.unlink(

                missing_ok=True

            )



        raise





# ============================================================

# Employee - Get Certificate Attachment

# ============================================================





def get_my_leave_attachment(

    db: Session,

    *,

    leave_request_id: int,

    attachment_id: int,

    actor: User,

) -> LeaveAttachment:

    """

    Return attachment metadata only when:



        1. Leave Request belongs to employee.

        2. Attachment belongs to that Leave Request.

    """



    _ensure_active_user(

        actor

    )



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    leave_request = (

        repository.get_for_user(

            leave_request_id=(

                leave_request_id

            ),

            user_id=actor.id,

        )

    )



    if leave_request is None:

        raise AppError(

            404,

            "leave_request_not_found",

            "Leave Request was not found",

        )



    attachment = (

        repository

        .get_attachment_for_request(

            leave_request_id=(

                leave_request.id

            ),

            attachment_id=(

                attachment_id

            ),

        )

    )



    if attachment is None:

        raise AppError(

            404,

            "leave_attachment_not_found",

            "Leave attachment was not found",

        )



    return attachment





# ============================================================

# Admin - List Leave Requests

# ============================================================





def list_admin_leave_requests(

    db: Session,

    *,

    actor: User,

    cursor_id: int | None,

    limit: int,

    status: str | None = None,

    user_id: int | None = None,

    leave_type: str | None = None,

) -> tuple[

    list[LeaveRequest],

    bool,

    int | None,

]:

    """

    Administrator Leave Management listing.

    """



    _ensure_leave_permission(

        db,

        actor,

        PermissionCode.LEAVE_VIEW,

    )



    if limit < 1:

        limit = 1



    if limit > 100:

        limit = 100



    if status is not None:

        try:

            LeaveRequestStatus(

                status

            )



        except ValueError as exc:

            raise AppError(

                422,

                "invalid_leave_status",

                "Invalid Leave Request status",

            ) from exc



    if leave_type is not None:

        try:

            LeaveType(

                leave_type

            )



        except ValueError as exc:

            raise AppError(

                422,

                "invalid_leave_type",

                "Invalid Leave Request type",

            ) from exc



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    rows = repository.list_for_admin(
        actor=actor,

        cursor_id=cursor_id,

        limit=limit + 1,

        status=status,

        user_id=user_id,

        leave_type=leave_type,

    )



    has_more = (

        len(rows) > limit

    )



    items = rows[:limit]



    next_cursor_id = None



    if (

        has_more

        and items

    ):

        next_cursor_id = (

            items[-1].id

        )



    return (

        items,

        has_more,

        next_cursor_id,

    )





# ============================================================

# Admin - Leave Request Detail

# ============================================================





def get_admin_leave_request(

    db: Session,

    *,

    leave_request_id: int,

    actor: User,

) -> LeaveRequest:

    """

    Return one Leave Request for administrator review.

    """



    _ensure_leave_permission(

        db,

        actor,

        PermissionCode.LEAVE_VIEW,

    )



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    leave_request = (

        repository.get_by_id(leave_request_id, actor=actor,

        )

    )



    if leave_request is None:

        raise AppError(

            404,

            "leave_request_not_found",

            "Leave Request was not found",

        )



    return leave_request





# ============================================================

# Admin - Approve Leave Request

# ============================================================





def approve_leave_request(

    db: Session,

    *,

    leave_request_id: int,

    payload: LeaveRequestApproveRequest,

    actor: User,

    context: AuditContext,

) -> LeaveRequest:

    """

    Approve a pending Leave Request.



    Sick Leave certificate status is visible to the administrator,

    but certificate upload is not forcibly required for approval.



    This allows administrators to handle exceptional cases manually.

    """



    _ensure_leave_permission(

        db,

        actor,

        PermissionCode.LEAVE_APPROVE,

    )



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    try:

        leave_request = (

            repository.get_by_id(leave_request_id, actor=actor,

                for_update=True,

            )

        )



        if leave_request is None:

            raise AppError(

                404,

                "leave_request_not_found",

                "Leave Request was not found",

            )



        if (

            leave_request.status

            != LeaveRequestStatus

            .PENDING

            .value

        ):

            raise AppError(

                409,

                "leave_request_not_pending",

                (

                    "Only a pending Leave Request "

                    "can be approved"

                ),

            )



        leave_request.status = (

            LeaveRequestStatus

            .APPROVED

            .value

        )



        leave_request.approved_by_user_id = (

            actor.id

        )



        leave_request.approved_at = (

            _database_utc_now()

        )



        leave_request.rejected_by_user_id = (

            None

        )



        leave_request.rejected_at = None



        leave_request.rejection_reason = (

            None

        )



        record_event(

            db,

            event_type=(

                LeaveAuditEventType

                .REQUEST_APPROVED

                .value

            ),

            context=context,

            actor_user_id=actor.id,

            actor_type="user",

            target_type="leave_request",

            target_id=str(

                leave_request.id

            ),

            metadata={

                "employee_user_id": (

                    leave_request.user_id

                ),

                "leave_type": (

                    leave_request.leave_type

                ),

                "total_days": (

                    leave_request.total_days

                ),

                "certificate_status": (

                    leave_request

                    .certificate_status

                ),

                "approval_note": (

                    payload.note

                ),

                "approved_by_user_id": (

                    actor.id

                ),

            },

        )



        db.commit()



        db.refresh(

            leave_request

        )



        return leave_request



    except AppError:

        db.rollback()

        raise



    except Exception:

        db.rollback()

        raise





# ============================================================

# Admin - Reject Leave Request

# ============================================================





def reject_leave_request(

    db: Session,

    *,

    leave_request_id: int,

    payload: LeaveRequestRejectRequest,

    actor: User,

    context: AuditContext,

) -> LeaveRequest:

    """

    Reject a pending Leave Request.



    The administrator must provide a rejection reason.

    """



    _ensure_leave_permission(

        db,

        actor,

        PermissionCode.LEAVE_REJECT,

    )



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    try:

        leave_request = (

            repository.get_by_id(leave_request_id, actor=actor,

                for_update=True,

            )

        )



        if leave_request is None:

            raise AppError(

                404,

                "leave_request_not_found",

                "Leave Request was not found",

            )



        if (

            leave_request.status

            != LeaveRequestStatus

            .PENDING

            .value

        ):

            raise AppError(

                409,

                "leave_request_not_pending",

                (

                    "Only a pending Leave Request "

                    "can be rejected"

                ),

            )



        leave_request.status = (

            LeaveRequestStatus

            .REJECTED

            .value

        )



        leave_request.rejected_by_user_id = (

            actor.id

        )



        leave_request.rejected_at = (

            _database_utc_now()

        )



        leave_request.rejection_reason = (

            payload.reason.strip()

        )



        leave_request.approved_by_user_id = (

            None

        )



        leave_request.approved_at = None



        record_event(

            db,

            event_type=(

                LeaveAuditEventType

                .REQUEST_REJECTED

                .value

            ),

            context=context,

            actor_user_id=actor.id,

            actor_type="user",

            target_type="leave_request",

            target_id=str(

                leave_request.id

            ),

            metadata={

                "employee_user_id": (

                    leave_request.user_id

                ),

                "leave_type": (

                    leave_request.leave_type

                ),

                "total_days": (

                    leave_request.total_days

                ),

                "rejection_reason": (

                    leave_request

                    .rejection_reason

                ),

                "rejected_by_user_id": (

                    actor.id

                ),

            },

        )



        db.commit()



        db.refresh(

            leave_request

        )



        return leave_request



    except AppError:

        db.rollback()

        raise



    except Exception:

        db.rollback()

        raise





# ============================================================

# Admin - Certificate Attachment

# ============================================================





def get_admin_leave_attachment(

    db: Session,

    *,

    leave_request_id: int,

    attachment_id: int,

    actor: User,

) -> LeaveAttachment:

    """

    Allow an administrator to access certificate metadata for Leave

    Management review.



    The API endpoint will later use attachment.storage_path to stream

    the private file after authorization succeeds.

    """



    _ensure_leave_permission(

        db,

        actor,

        PermissionCode.LEAVE_VIEW,

    )



    repository = (

        LeaveRequestRepository(

            db

        )

    )



    leave_request = (

        repository.get_by_id(leave_request_id, actor=actor,

        )

    )



    if leave_request is None:

        raise AppError(

            404,

            "leave_request_not_found",

            "Leave Request was not found",

        )



    attachment = (

        repository

        .get_attachment_for_request(

            leave_request_id=(

                leave_request.id

            ),

            attachment_id=(

                attachment_id

            ),

        )

    )



    if attachment is None:

        raise AppError(

            404,

            "leave_attachment_not_found",

            "Leave attachment was not found",

        )



    return attachment