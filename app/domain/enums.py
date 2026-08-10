"""Shared domain enums.

String enums keep API payloads and database values readable while avoiding
vendor-specific database ENUM migrations.
"""

from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    EMPLOYEE = "employee"


class AttendanceStatus(StrEnum):
    CHECKED_IN = "checked_in"
    CHECKED_OUT = "checked_out"


class GuestStatus(StrEnum):
    REGISTERED = "registered"
    CHECKED_IN = "checked_in"
    CHECKED_OUT = "checked_out"
    CANCELLED = "cancelled"


class TokenType(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"
    GUEST = "guest"


class AuditEventType(StrEnum):
    LOGIN_SUCCEEDED = "login.succeeded"
    LOGIN_FAILED = "login.failed"
    TOKEN_REFRESHED = "token.refreshed"
    LOGOUT = "logout"
    USER_CREATED = "user.created"
    USER_UPDATED = "user.updated"
    ATTENDANCE_CHECK_IN = "attendance.check_in"
    ATTENDANCE_CHECK_OUT = "attendance.check_out"
    GUEST_REGISTERED = "guest.registered"
    GUEST_CHECK_IN = "guest.check_in"
    GUEST_CHECK_OUT = "guest.check_out"
