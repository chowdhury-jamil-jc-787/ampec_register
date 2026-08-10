"""ORM models.

Importing this package registers all tables with SQLAlchemy metadata, which is
required by Alembic autogeneration.
"""

from app.models.active_attendance import ActiveAttendance
from app.models.attendance import Attendance
from app.models.audit_event import AuditEvent
from app.models.guest_visit import GuestVisit
from app.models.refresh_token import RefreshToken
from app.models.user import User

__all__ = [
    "ActiveAttendance",
    "Attendance",
    "AuditEvent",
    "GuestVisit",
    "RefreshToken",
    "User",
]
