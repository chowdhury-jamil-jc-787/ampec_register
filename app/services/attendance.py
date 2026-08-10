"""Employee attendance transaction logic."""

from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.core.time import utc_now
from app.domain.enums import AttendanceStatus, AuditEventType
from app.models.attendance import Attendance
from app.models.user import User
from app.repositories.attendance import AttendanceRepository
from app.repositories.users import UserRepository
from app.schemas.attendance import LocationPayload
from app.services.audit import AuditContext, record_event
from app.services.geofence import GeofenceResult, verify_location


def get_active_attendance(db: Session, user_id: int) -> Attendance | None:
    repository = AttendanceRepository(db)
    link = repository.get_active_link(user_id)
    return repository.get_attendance(link.attendance_id) if link else None


def check_in(db: Session, *, user: User, location: LocationPayload, context: AuditContext) -> tuple[Attendance, GeofenceResult]:
    geofence = verify_location(location.latitude, location.longitude, location.accuracy)
    repository = AttendanceRepository(db)

    try:
        locked_user = UserRepository(db).get_by_id_for_update(user.id)
        if locked_user is None or not locked_user.is_active:
            raise AppError(401, "inactive_user", "User account is inactive")

        if repository.get_active_link(user.id, for_update=True) is not None:
            raise AppError(409, "already_checked_in", "You are already checked in")

        attendance = Attendance(
            user_id=user.id,
            status=AttendanceStatus.CHECKED_IN.value,
            check_in_at=utc_now(),
            check_in_latitude=Decimal(str(location.latitude)),
            check_in_longitude=Decimal(str(location.longitude)),
            check_in_accuracy=Decimal(str(location.accuracy)) if location.accuracy is not None else None,
            check_in_distance=Decimal(str(round(geofence.distance_meters, 2))),
        )
        repository.create_session(attendance)
        record_event(
            db,
            event_type=AuditEventType.ATTENDANCE_CHECK_IN.value,
            context=context,
            actor_user_id=user.id,
            actor_type="user",
            target_type="attendance",
            target_id=str(attendance.id),
            metadata={"distance_meters": round(geofence.distance_meters, 2), "gps_accuracy_meters": location.accuracy},
        )
        db.commit()
        return attendance, geofence
    except IntegrityError as exc:
        db.rollback()
        # The active_attendance primary key is the final concurrency guard.
        raise AppError(409, "already_checked_in", "You are already checked in") from exc
    except Exception:
        db.rollback()
        raise


def check_out(db: Session, *, user: User, location: LocationPayload, context: AuditContext) -> tuple[Attendance, GeofenceResult]:
    geofence = verify_location(location.latitude, location.longitude, location.accuracy)
    repository = AttendanceRepository(db)

    try:
        locked_user = UserRepository(db).get_by_id_for_update(user.id)
        if locked_user is None or not locked_user.is_active:
            raise AppError(401, "inactive_user", "User account is inactive")

        link = repository.get_active_link(user.id, for_update=True)
        if link is None:
            raise AppError(409, "not_checked_in", "You are not currently checked in")

        attendance = repository.get_attendance(link.attendance_id, for_update=True)
        if attendance is None:
            raise AppError(409, "attendance_state_invalid", "Active attendance record is unavailable")

        attendance.status = AttendanceStatus.CHECKED_OUT.value
        attendance.check_out_at = utc_now()
        attendance.check_out_latitude = Decimal(str(location.latitude))
        attendance.check_out_longitude = Decimal(str(location.longitude))
        attendance.check_out_accuracy = Decimal(str(location.accuracy)) if location.accuracy is not None else None
        attendance.check_out_distance = Decimal(str(round(geofence.distance_meters, 2)))
        repository.delete_active_link(link)
        record_event(
            db,
            event_type=AuditEventType.ATTENDANCE_CHECK_OUT.value,
            context=context,
            actor_user_id=user.id,
            actor_type="user",
            target_type="attendance",
            target_id=str(attendance.id),
            metadata={"distance_meters": round(geofence.distance_meters, 2), "gps_accuracy_meters": location.accuracy},
        )
        db.commit()
        return attendance, geofence
    except Exception:
        db.rollback()
        raise
