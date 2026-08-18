"""Leave Management domain enums.

Leave Management is intentionally kept separate from the existing
User, Attendance and Guest modules.

String enums keep API payloads and database values readable while
avoiding vendor-specific database ENUM migrations.
"""

from enum import StrEnum


class LeaveType(StrEnum):
    SICK_LEAVE = "sick_leave"
    ANNUAL_LEAVE = "annual_leave"
    CASUAL_LEAVE = "casual_leave"
    OTHERS = "others"


class LeaveRequestStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class LeaveCertificateStatus(StrEnum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    UPLOADED = "uploaded"


class LeaveAuditEventType(StrEnum):
    REQUEST_CREATED = "leave.request_created"
    REQUEST_UPDATED = "leave.request_updated"
    REQUEST_CANCELLED = "leave.request_cancelled"

    CERTIFICATE_UPLOADED = "leave.certificate_uploaded"

    REQUEST_APPROVED = "leave.request_approved"
    REQUEST_REJECTED = "leave.request_rejected"