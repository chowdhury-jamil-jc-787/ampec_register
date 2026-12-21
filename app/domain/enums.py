"""Shared domain enums.

String enums keep API payloads and database values readable while avoiding
vendor-specific database ENUM migrations.
"""

from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    EMPLOYEE = "employee"


class PermissionCode(StrEnum):
    # ============================================================
    # Dashboard
    # ============================================================

    DASHBOARD_VIEW = "dashboard.view"

    # ============================================================
    # User Management
    # ============================================================

    USERS_VIEW = "users.view"
    USERS_CREATE = "users.create"
    USERS_EDIT = "users.edit"
    USERS_DELETE = "users.delete"

    # ============================================================
    # Team membership
    # ============================================================

    # Employees with view access are limited to their assigned operators.
    # Managing membership is separate from assigning a work shift.
    TEAMS_VIEW = "teams.view"
    TEAMS_MANAGE = "teams.manage"

    # ============================================================
    # Attendance
    # ============================================================

    ATTENDANCE_VIEW = "attendance.view"
    ATTENDANCE_MANAGE = "attendance.manage"
    # Legacy permission for a manual clock-out on another user's behalf.
    ATTENDANCE_CLOCK_OUT = "attendance.clock_out"

    # ============================================================
    # Guest Management
    # ============================================================

    GUESTS_VIEW = "guests.view"
    GUESTS_EDIT = "guests.edit"
    GUESTS_DELETE = "guests.delete"

    # ============================================================
    # Leave Management
    # ============================================================

    LEAVE_VIEW = "leave.view"
    LEAVE_MANAGE = "leave.manage"
    LEAVE_APPROVE = "leave.approve"
    LEAVE_REJECT = "leave.reject"

    # ============================================================
    # Shift Management
    # ============================================================

    SHIFTS_VIEW = "shifts.view"
    SHIFTS_MANAGE = "shifts.manage"

    SHIFT_ASSIGNMENTS_VIEW = "shift_assignments.view"
    SHIFT_ASSIGNMENTS_MANAGE = "shift_assignments.manage"

    SHIFT_OVERRIDES_VIEW = "shift_overrides.view"
    SHIFT_OVERRIDES_MANAGE = "shift_overrides.manage"

    SHIFT_ROSTER_VIEW = "shift_roster.view"

    # ============================================================
    # Permission Management
    # ============================================================

    PERMISSIONS_VIEW = "permissions.view"
    PERMISSIONS_MANAGE = "permissions.manage"


class AttendanceStatus(StrEnum):
    CHECKED_IN = "checked_in"
    CHECKED_OUT = "checked_out"
    MISSING_CLOCK_OUT = "missing_clock_out"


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

    # Changes to the supervisor/operator relationship.
    TEAM_OPERATOR_ASSIGNED = "team.operator_assigned"
    TEAM_OPERATOR_REASSIGNED = "team.operator_reassigned"
    TEAM_OPERATOR_REMOVED = "team.operator_removed"

    ATTENDANCE_CHECK_IN = "attendance.check_in"
    ATTENDANCE_CHECK_OUT = "attendance.check_out"

    # Previous-day Clock In session was left open and automatically
    # marked for administrator review when the operator Clocked In
    # on a new business day.
    ATTENDANCE_MISSING_CLOCK_OUT = "attendance.missing_clock_out"

    # Retain the event name for historical administrator corrections.
    ATTENDANCE_ADMIN_CLOCK_OUT = "attendance.admin_clock_out"

    GUEST_REGISTERED = "guest.registered"
    GUEST_CHECK_IN = "guest.check_in"
    GUEST_CHECK_OUT = "guest.check_out"

    # Role permission configuration was changed by an administrator.
    ROLE_PERMISSIONS_UPDATED = "role_permissions.updated"
