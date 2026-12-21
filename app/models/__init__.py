"""ORM models.

Importing this package registers all tables with SQLAlchemy metadata,
which is required by Alembic autogeneration.
"""

from app.models.active_attendance import ActiveAttendance
from app.models.attendance import Attendance, AttendanceWeeklyRemark
from app.models.audit_event import AuditEvent
from app.models.guest_visit import GuestVisit
from app.models.leave_attachment import LeaveAttachment
from app.models.leave_request import LeaveRequest
from app.models.leave_request_date import LeaveRequestDate
from app.models.permission import Permission, RolePermission
from app.models.refresh_token import RefreshToken
from app.models.schedule_notification import ScheduleNotification
from app.models.shift import Shift
from app.models.shift_assignment import ShiftAssignment
from app.models.shift_day_override import ShiftDayOverride
from app.models.team_assignment import TeamAssignment
from app.models.user import User

__all__ = [
    "ActiveAttendance",
    "Attendance",
    "AttendanceWeeklyRemark",
    "AuditEvent",
    "GuestVisit",
    "LeaveAttachment",
    "LeaveRequest",
    "LeaveRequestDate",
    "Permission",
    "RefreshToken",
    "RolePermission",
    "ScheduleNotification",
    "Shift",
    "ShiftAssignment",
    "ShiftDayOverride",
    "TeamAssignment",
    "User",
]
