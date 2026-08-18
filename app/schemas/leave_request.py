"""Leave Management API request and response contracts."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import Field, model_validator

from app.domain.leave_enums import (
    LeaveCertificateStatus,
    LeaveRequestStatus,
    LeaveType,
)
from app.schemas.common import APIModel


# ============================================================
# Employee - Create Leave Request
# ============================================================


class LeaveRequestCreateRequest(APIModel):
    """
    Create a new Leave Request.

    The mobile application may use:

        - one selected date
        - multiple selected dates
        - a calendar range converted into individual dates

    The backend remains responsible for:

        - removing duplicate dates
        - excluding Saturday
        - excluding Sunday
        - calculating total_days
        - calculating start_date
        - calculating end_date

    Android / Flutter must not be trusted to calculate the final
    working-day total.
    """

    leave_type: LeaveType

    other_leave_type: str | None = Field(
        default=None,
        min_length=2,
        max_length=150,
    )

    dates: list[date] = Field(
        min_length=1,
        max_length=366,
        description=(
            "Dates selected by the employee. "
            "The backend removes weekends and duplicates."
        ),
    )

    reason: str | None = Field(
        default=None,
        max_length=2000,
    )

    @model_validator(
        mode="after"
    )
    def validate_other_leave_type(
        self,
    ) -> LeaveRequestCreateRequest:
        """
        'Others' requires the employee to specify the leave type.

        For standard leave types, other_leave_type is discarded so
        inconsistent data is not stored.
        """

        if (
            self.leave_type
            == LeaveType.OTHERS
        ):
            if (
                self.other_leave_type is None
                or not self.other_leave_type.strip()
            ):
                raise ValueError(
                    "Please specify the leave type when "
                    "leave_type is 'others'"
                )

            self.other_leave_type = (
                self.other_leave_type.strip()
            )

        else:
            self.other_leave_type = None

        return self


# ============================================================
# Employee - Cancel Leave Request
# ============================================================


class LeaveRequestCancelRequest(APIModel):
    """
    Optional employee reason when cancelling their own pending Leave
    Request.
    """

    reason: str | None = Field(
        default=None,
        max_length=500,
    )


# ============================================================
# Admin - Approve Leave Request
# ============================================================


class LeaveRequestApproveRequest(APIModel):
    """
    Administrator approval request.

    A note is optional.

    Approval authority is taken from the authenticated administrator,
    never from a user ID supplied by the client.
    """

    note: str | None = Field(
        default=None,
        max_length=1000,
    )


# ============================================================
# Admin - Reject Leave Request
# ============================================================


class LeaveRequestRejectRequest(APIModel):
    """
    Administrator rejection request.

    A rejection reason is mandatory so the employee can understand why
    the Leave Request was rejected.
    """

    reason: str = Field(
        min_length=3,
        max_length=500,
    )


# ============================================================
# Leave Request Date Response
# ============================================================


class LeaveRequestDatePublic(APIModel):
    id: int

    leave_date: date


# ============================================================
# Leave Attachment Response
# ============================================================


class LeaveAttachmentPublic(APIModel):
    id: int

    leave_request_id: int

    uploaded_by_user_id: int | None

    attachment_type: str

    original_file_name: str

    content_type: str

    file_size_bytes: int

    uploaded_at: datetime

    created_at: datetime


# ============================================================
# Applicant Summary
# ============================================================


class LeaveApplicantPublic(APIModel):
    """
    Minimal employee information required by the Leave Management
    screens.

    Password/security information is never exposed.
    """

    id: int

    employee_no: str

    username: str

    full_name: str

    department: str | None

    position: str | None


# ============================================================
# Leave Request Response
# ============================================================


class LeaveRequestPublic(APIModel):
    id: int

    user_id: int

    leave_type: LeaveType

    other_leave_type: str | None

    reason: str | None

    start_date: date

    end_date: date

    total_days: int = Field(
        ge=1,
    )

    status: LeaveRequestStatus

    certificate_status: LeaveCertificateStatus

    submitted_at: datetime

    approved_by_user_id: int | None

    approved_at: datetime | None

    rejected_by_user_id: int | None

    rejected_at: datetime | None

    rejection_reason: str | None

    cancelled_at: datetime | None

    created_at: datetime

    updated_at: datetime

    applicant: LeaveApplicantPublic

    dates: list[
        LeaveRequestDatePublic
    ] = Field(
        default_factory=list,
    )

    attachments: list[
        LeaveAttachmentPublic
    ] = Field(
        default_factory=list,
    )


# ============================================================
# Employee Leave Request List
# ============================================================


class LeaveRequestListResponse(APIModel):
    """
    Cursor-paginated response for:

        My Leave Requests

    The next cursor is simply the final returned Leave Request ID.
    """

    items: list[
        LeaveRequestPublic
    ] = Field(
        default_factory=list,
    )

    limit: int = Field(
        ge=1,
    )

    has_more: bool

    next_cursor_id: int | None = None


# ============================================================
# Admin Leave Management List
# ============================================================


class AdminLeaveRequestListResponse(APIModel):
    """
    Cursor-paginated administrator Leave Management response.
    """

    items: list[
        LeaveRequestPublic
    ] = Field(
        default_factory=list,
    )

    limit: int = Field(
        ge=1,
    )

    has_more: bool

    next_cursor_id: int | None = None


# ============================================================
# Certificate Upload Result
# ============================================================


class LeaveCertificateUploadResponse(APIModel):
    success: bool = True

    message: str

    certificate_status: LeaveCertificateStatus

    attachment: LeaveAttachmentPublic