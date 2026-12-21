"""Shift Management business logic.

Provides:

- Shift CRUD
- Shift Assignment CRUD
- Assignment overlap protection
- Shift Day Override CRUD
- Weekly operator roster calculation
- Approved Leave integration
- Audit logging

Weekly roster priority:

    Approved Leave
        ↓
    Day Override
        ↓
    Normal Shift Assignment
        ↓
    Off

Attendance is intentionally not used to determine whether an employee
is scheduled On or Off.

Shift Management is the source of truth for scheduled work.

Leave Management overrides the schedule when an approved Leave date
exists.

Attendance represents what actually happened and can be added to the
roster as additional information later.
"""

from __future__ import annotations

from datetime import date, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import role_allows_permission
from app.core.config import settings
from app.core.exceptions import AppError
from app.domain.enums import PermissionCode, UserRole
from app.domain.leave_enums import LeaveRequestStatus, LeaveType
from app.domain.shift_enums import (
    ShiftAuditEventType,
    ShiftOverrideType,
    ShiftRosterStatus,
)
from app.models.shift import Shift
from app.models.shift_assignment import ShiftAssignment
from app.models.shift_day_override import ShiftDayOverride
from app.models.user import User
from app.models.leave_request import LeaveRequest
from app.models.leave_request_date import LeaveRequestDate
from app.repositories.permissions import PermissionRepository
from app.repositories.shifts import ShiftRepository
from app.schemas.shift import (
    ShiftAssignmentCreateRequest,
    ShiftAssignmentUpdateRequest,
    ShiftCreateRequest,
    ShiftDayOverrideCreateRequest,
    ShiftDayOverrideUpdateRequest,
    ShiftRosterDay,
    ShiftRosterOperator,
    ShiftRosterResponse,
    ShiftUpdateRequest,
    validate_shift_window,
)
from app.services.schedule_notifications import notify_schedule_change
from app.services.audit import (
    AuditContext,
    record_event,
)


# ============================================================
# Internal Helpers
# ============================================================


def _business_timezone() -> ZoneInfo:
    """Return the configured Ampec business timezone."""

    try:
        return ZoneInfo(
            settings.business_timezone
        )
    except Exception as exc:
        raise RuntimeError(
            "Invalid BUSINESS_TIMEZONE: "
            f"{settings.business_timezone}"
        ) from exc


def _business_today() -> date:
    """Return today's date in the configured business timezone."""

    from datetime import datetime

    return datetime.now(
        _business_timezone()
    ).date()


def _plain_enum_value(
    value: object,
) -> str:
    """Return a plain string from a string/enum-like value."""

    enum_value = getattr(
        value,
        "value",
        value,
    )

    return str(
        enum_value
    )


def _format_shift_time(
    value: time,
) -> str:
    """Return a compact 12-hour Shift time label.

    Examples:

        08:00:00 -> 8am
        09:30:00 -> 9:30am
        12:00:00 -> 12pm
        18:00:00 -> 6pm
        21:00:00 -> 9pm
        02:00:00 -> 2am
    """

    hour_12 = (
        value.hour % 12
        or 12
    )

    suffix = (
        "am"
        if value.hour < 12
        else "pm"
    )

    if value.second:
        return (
            f"{hour_12}:"
            f"{value.minute:02d}:"
            f"{value.second:02d}"
            f"{suffix}"
        )

    if value.minute:
        return (
            f"{hour_12}:"
            f"{value.minute:02d}"
            f"{suffix}"
        )

    return (
        f"{hour_12}"
        f"{suffix}"
    )


def _generate_shift_name(
    *,
    start_time: time,
    end_time: time,
) -> str:
    """Generate the Shift name from Start Time and End Time.

    The scheduler does not manually enter a Shift name.

    Examples:

        08:00 -> 21:00
            8am - 9pm

        09:30 -> 17:30
            9:30am - 5:30pm

        18:00 -> 02:00
            6pm - 2am
    """

    return (
        f"{_format_shift_time(start_time)}"
        " - "
        f"{_format_shift_time(end_time)}"
    )


def _safe_user_name(
    user: User,
) -> str:
    """Return a safe roster display name."""

    full_name = (
        user.full_name
        or ""
    ).strip()

    if full_name:
        return full_name

    username = (
        user.username
        or ""
    ).strip()

    if username:
        return username

    employee_no = (
        user.employee_no
        or ""
    ).strip()

    if employee_no:
        return employee_no

    return f"Employee {user.id}"


def _leave_display(
    leave_type: object,
) -> str:
    """Return the short Leave display used by the weekly roster."""

    value = _plain_enum_value(
        leave_type
    )

    mapping = {
        LeaveType.ANNUAL_LEAVE.value: "A/L",
        LeaveType.SICK_LEAVE.value: "S/L",
        LeaveType.CASUAL_LEAVE.value: "C/L",
        LeaveType.OTHERS.value: "Leave",
    }

    return mapping.get(
        value,
        "Leave",
    )


def _assignment_weekday_enabled(
    assignment: ShiftAssignment,
    schedule_date: date,
) -> bool:
    """Return whether an assignment is On for the supplied weekday."""

    weekday_fields = {
        0: "monday_on",
        1: "tuesday_on",
        2: "wednesday_on",
        3: "thursday_on",
        4: "friday_on",
        5: "saturday_on",
        6: "sunday_on",
    }

    field_name = weekday_fields[
        schedule_date.weekday()
    ]

    return bool(
        getattr(
            assignment,
            field_name,
        )
    )


def _assignment_covers_date(
    assignment: ShiftAssignment,
    schedule_date: date,
) -> bool:
    """Return whether an assignment is effective on a date."""

    if not assignment.is_active:
        return False

    if (
        assignment.effective_from
        > schedule_date
    ):
        return False

    if (
        assignment.effective_to
        is not None
        and assignment.effective_to
        < schedule_date
    ):
        return False

    return True


def _find_assignment_for_date(
    assignments: list[ShiftAssignment],
    schedule_date: date,
) -> ShiftAssignment | None:
    """Return the most appropriate assignment for one date.

    Overlapping active assignments are prevented by the service.

    The defensive ordering below still ensures that if malformed
    legacy data somehow contains an overlap, the most recently
    effective assignment wins.
    """

    candidates = [
        assignment
        for assignment in assignments
        if _assignment_covers_date(
            assignment,
            schedule_date,
        )
    ]

    if not candidates:
        return None

    candidates.sort(
        key=lambda assignment: (
            assignment.effective_from,
            assignment.id,
        ),
        reverse=True,
    )

    return candidates[0]


def _validate_shift_is_available(
    shift: Shift | None,
) -> Shift:
    """Validate that a shift exists and is active."""

    if shift is None:
        raise AppError(
            404,
            "shift_not_found",
            "Shift was not found",
        )

    if not shift.is_active:
        raise AppError(
            409,
            "shift_inactive",
            (
                "The selected shift is inactive "
                "and cannot be assigned"
            ),
        )

    return shift


def _validate_assignment_dates(
    *,
    effective_from: date,
    effective_to: date | None,
) -> None:
    """Validate assignment effective date range."""

    if (
        effective_to is not None
        and effective_to < effective_from
    ):
        raise AppError(
            422,
            "invalid_shift_assignment_dates",
            (
                "effective_to must be greater than "
                "or equal to effective_from"
            ),
        )


def _validate_override_configuration(
    *,
    override_type: ShiftOverrideType,
    shift_id: int | None,
) -> None:
    """Validate a final day override configuration."""

    if override_type in {
        ShiftOverrideType.ON,
        ShiftOverrideType.SHIFT_CHANGE,
    }:
        if shift_id is None:
            raise AppError(
                422,
                "shift_override_shift_required",
                (
                    "shift_id is required for "
                    "on or shift_change overrides"
                ),
            )

    if (
        override_type
        == ShiftOverrideType.OFF
        and shift_id is not None
    ):
        raise AppError(
            422,
            "shift_override_shift_not_allowed",
            (
                "shift_id must be empty for "
                "an off override"
            ),
        )


def _record_shift_event(
    db: Session,
    *,
    event_type: ShiftAuditEventType,
    context: AuditContext,
    actor: User,
    target_type: str,
    target_id: int,
    metadata: dict,
) -> None:
    """Write one Shift Management audit event."""

    notify_schedule_change(
        db, event=event_type, target_id=target_id, metadata=metadata, today=_business_today(),
    )
    record_event(
        db,
        event_type=event_type.value,
        context=context,
        actor_user_id=actor.id,
        actor_type="user",
        target_type=target_type,
        target_id=str(
            target_id
        ),
        metadata=metadata,
    )


# ============================================================
# Shift - Get
# ============================================================


def _management_repository(
    db: Session, actor: User | None, permission: PermissionCode,
) -> ShiftRepository:
    """Apply mandatory role limits before checking configurable permissions."""
    if (
        actor is None or actor.id is None or not actor.is_active
        or not role_allows_permission(actor.role, permission.value)
        or (actor.role != UserRole.ADMIN.value and not PermissionRepository(db).role_has_permission(
            role=actor.role, permission_code=permission.value,
        ))
    ):
        raise AppError(403, "insufficient_permissions", "Schedule access denied")
    return ShiftRepository(db, actor=actor)


def get_shift(
    db: Session,
    *,
    actor: User | None = None,
    shift_id: int,
) -> Shift:
    repository = _management_repository(db, actor, PermissionCode.SHIFTS_VIEW)

    shift = repository.get_shift(
        shift_id
    )

    if shift is None:
        raise AppError(
            404,
            "shift_not_found",
            "Shift was not found",
        )

    return shift


# ============================================================
# Shift - List
# ============================================================


def list_shifts(
    db: Session,
    *,
    actor: User | None = None,
    limit: int,
    cursor_id: int | None = None,
    active: bool | None = None,
) -> list[Shift]:
    return _management_repository(db, actor, PermissionCode.SHIFTS_VIEW).list_shifts(
        limit=limit,
        cursor_id=cursor_id,
        active=active,
    )


# ============================================================
# Shift - Create
# ============================================================


def create_shift(
    db: Session,
    *,
    payload: ShiftCreateRequest,
    actor: User,
    context: AuditContext,
) -> Shift:
    """Create a Shift with an automatically generated name.

    The scheduler supplies only the Shift times and optional
    configuration.

    Example:

        start_time = 08:00
        end_time   = 21:00

    Stored/displayed name:

        8am - 9pm

    Shift code is no longer part of Shift Management.
    """

    repository = _management_repository(db, actor, PermissionCode.SHIFTS_MANAGE)

    generated_name = (
        _generate_shift_name(
            start_time=(
                payload.start_time
            ),
            end_time=(
                payload.end_time
            ),
        )
    )

    shift = Shift(
        name=generated_name,
        start_time=payload.start_time,
        end_time=payload.end_time,
        break_minutes=(
            payload.break_minutes
        ),
        description=(
            payload.description
        ),
        is_active=True,
        created_by_user_id=actor.id,
        updated_by_user_id=actor.id,
    )

    try:
        repository.add_shift(
            shift
        )

        _record_shift_event(
            db,
            event_type=(
                ShiftAuditEventType
                .SHIFT_CREATED
            ),
            context=context,
            actor=actor,
            target_type="shift",
            target_id=shift.id,
            metadata={
                "name": shift.name,
                "start_time": (
                    shift.start_time
                    .isoformat()
                ),
                "end_time": (
                    shift.end_time
                    .isoformat()
                ),
                "break_minutes": (
                    shift.break_minutes
                ),
                "description": (
                    shift.description
                ),
            },
        )

        db.commit()

        db.refresh(
            shift
        )

        return shift

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "shift_conflict",
            (
                "Shift could not be created "
                "because of a database conflict"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Shift - Update
# ============================================================


def update_shift(
    db: Session,
    *,
    shift_id: int,
    payload: ShiftUpdateRequest,
    actor: User,
    context: AuditContext,
) -> Shift:
    """Partially update a Shift.

    Shift name is always derived from the final Start Time and End
    Time. The frontend cannot directly edit the name.

    Example:

        Existing:
            start_time = 08:00
            end_time   = 17:00
            name       = 8am - 5pm

        PATCH:
            {
                "end_time": "18:00:00"
            }

        Result:
            name = 8am - 6pm

    Shift code is no longer part of Shift Management.
    """

    repository = _management_repository(db, actor, PermissionCode.SHIFTS_MANAGE)

    shift = repository.get_shift(shift_id, for_update=True)

    if shift is None:
        raise AppError(
            404,
            "shift_not_found",
            "Shift was not found",
        )

    if not payload.model_fields_set:
        return shift

    original = {
        "name": shift.name,
        "start_time": (
            shift.start_time
            .isoformat()
        ),
        "end_time": (
            shift.end_time
            .isoformat()
        ),
        "break_minutes": (
            shift.break_minutes
        ),
        "description": (
            shift.description
        ),
        "is_active": (
            shift.is_active
        ),
    }

    final_start_time = (
        payload.start_time
        if (
            "start_time"
            in payload.model_fields_set
        )
        else shift.start_time
    )

    if final_start_time is None:
        raise AppError(
            422,
            "shift_start_time_required",
            "Shift start time is required",
        )

    final_end_time = (
        payload.end_time
        if (
            "end_time"
            in payload.model_fields_set
        )
        else shift.end_time
    )

    if final_end_time is None:
        raise AppError(
            422,
            "shift_end_time_required",
            "Shift end time is required",
        )

    # A partial update may shorten the shift without replacing its saved break.
    if payload.model_fields_set & {"start_time", "end_time", "break_minutes"}:
        final_break = payload.break_minutes if "break_minutes" in payload.model_fields_set else shift.break_minutes
        if final_break is None:
            raise AppError(422, "shift_break_minutes_required", "Shift break minutes cannot be empty")
        try:
            validate_shift_window(final_start_time, final_end_time, final_break)
        except ValueError as exc:
            raise AppError(422, "invalid_shift_window", str(exc)) from exc
        shift.break_minutes = final_break

    shift.start_time = final_start_time
    shift.end_time = final_end_time

    # ------------------------------------------------------------
    # Name is never manually edited.
    #
    # Always recalculate it from the final times so even an older
    # legacy Shift becomes consistent the next time a scheduler edits it.
    # ------------------------------------------------------------

    shift.name = (
        _generate_shift_name(
            start_time=(
                final_start_time
            ),
            end_time=(
                final_end_time
            ),
        )
    )

    if (
        "description"
        in payload.model_fields_set
    ):
        shift.description = (
            payload.description
        )

    if (
        "is_active"
        in payload.model_fields_set
    ):
        if payload.is_active is None:
            raise AppError(
                422,
                "shift_active_state_required",
                (
                    "Shift active state "
                    "cannot be empty"
                ),
            )

        shift.is_active = (
            payload.is_active
        )

    shift.updated_by_user_id = (
        actor.id
    )

    event_type = (
        ShiftAuditEventType
        .SHIFT_UPDATED
    )

    if (
        original["is_active"] is True
        and shift.is_active is False
    ):
        event_type = (
            ShiftAuditEventType
            .SHIFT_DEACTIVATED
        )

    try:
        _record_shift_event(
            db,
            event_type=event_type,
            context=context,
            actor=actor,
            target_type="shift",
            target_id=shift.id,
            metadata={
                "before": original,
                "after": {
                    "name": shift.name,
                    "start_time": (
                        shift.start_time
                        .isoformat()
                    ),
                    "end_time": (
                        shift.end_time
                        .isoformat()
                    ),
                    "break_minutes": (
                        shift.break_minutes
                    ),
                    "description": (
                        shift.description
                    ),
                    "is_active": (
                        shift.is_active
                    ),
                },
            },
        )

        db.commit()

        db.refresh(
            shift
        )

        return shift

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "shift_conflict",
            (
                "Shift could not be updated "
                "because of a database conflict"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Shift - Delete
# ============================================================


def delete_shift(
    db: Session,
    *,
    shift_id: int,
    actor: User,
    context: AuditContext,
) -> None:
    """Delete an unused shift.

    Once a Shift has assignment/override history, it must be
    deactivated instead of permanently deleted.
    """

    repository = _management_repository(db, actor, PermissionCode.SHIFTS_MANAGE)

    shift = repository.get_shift(shift_id, for_update=True)

    if shift is None:
        raise AppError(
            404,
            "shift_not_found",
            "Shift was not found",
        )

    if repository.shift_has_history(
        shift.id
    ):
        raise AppError(
            409,
            "shift_has_history",
            (
                "This shift already has assignment "
                "or override history. Deactivate it "
                "instead of deleting it."
            ),
        )

    metadata = {
        "name": shift.name,
        "start_time": (
            shift.start_time.isoformat()
        ),
        "end_time": (
            shift.end_time.isoformat()
        ),
    }

    try:
        _record_shift_event(
            db,
            event_type=(
                ShiftAuditEventType
                .SHIFT_DELETED
            ),
            context=context,
            actor=actor,
            target_type="shift",
            target_id=shift.id,
            metadata=metadata,
        )

        repository.delete_shift(
            shift
        )

        db.commit()

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "shift_delete_conflict",
            (
                "Shift could not be deleted "
                "because it is in use"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Assignment - Get
# ============================================================


def get_assignment(
    db: Session,
    *,
    actor: User | None = None,
    assignment_id: int,
) -> ShiftAssignment:
    assignment = (
        _management_repository(db, actor, PermissionCode.SHIFT_ASSIGNMENTS_VIEW).get_assignment(
            assignment_id
        )
    )

    if assignment is None:
        raise AppError(
            404,
            "shift_assignment_not_found",
            "Shift assignment was not found",
        )

    return assignment


# ============================================================
# Assignment - List
# ============================================================


def list_assignments(
    db: Session,
    *,
    actor: User | None = None,
    limit: int,
    cursor_id: int | None = None,
    user_id: int | None = None,
    shift_id: int | None = None,
    active: bool | None = None,
) -> list[ShiftAssignment]:
    return _management_repository(db, actor, PermissionCode.SHIFT_ASSIGNMENTS_VIEW).list_assignments(
        limit=limit,
        cursor_id=cursor_id,
        user_id=user_id,
        shift_id=shift_id,
        active=active,
    )


# ============================================================
# Assignment - Create
# ============================================================


def create_assignment(
    db: Session,
    *,
    payload: ShiftAssignmentCreateRequest,
    actor: User,
    context: AuditContext,
) -> ShiftAssignment:
    repository = _management_repository(db, actor, PermissionCode.SHIFT_ASSIGNMENTS_MANAGE)

    user = repository.get_user(payload.user_id, for_update=True)

    shift = _validate_shift_is_available(
        repository.get_shift(
            payload.shift_id
        )
    )

    _validate_assignment_dates(
        effective_from=(
            payload.effective_from
        ),
        effective_to=(
            payload.effective_to
        ),
    )

    if repository.has_assignment_overlap(
        user_id=payload.user_id,
        effective_from=(
            payload.effective_from
        ),
        effective_to=(
            payload.effective_to
        ),
    ):
        raise AppError(
            409,
            "shift_assignment_conflict",
            (
                "This operator already has an "
                "active shift assignment covering "
                "part or all of this period"
            ),
        )

    assignment = ShiftAssignment(
        user_id=payload.user_id,
        shift_id=payload.shift_id,
        effective_from=(
            payload.effective_from
        ),
        effective_to=(
            payload.effective_to
        ),
        monday_on=payload.monday_on,
        tuesday_on=payload.tuesday_on,
        wednesday_on=(
            payload.wednesday_on
        ),
        thursday_on=(
            payload.thursday_on
        ),
        friday_on=payload.friday_on,
        saturday_on=(
            payload.saturday_on
        ),
        sunday_on=payload.sunday_on,
        is_active=True,
        created_by_user_id=actor.id,
        updated_by_user_id=actor.id,
    )

    try:
        repository.add_assignment(
            assignment
        )

        _record_shift_event(
            db,
            event_type=(
                ShiftAuditEventType
                .ASSIGNMENT_CREATED
            ),
            context=context,
            actor=actor,
            target_type="shift_assignment",
            target_id=assignment.id,
            metadata={
                "employee_user_id": (
                    user.id
                ),
                "employee_no": (
                    user.employee_no
                ),
                "shift_id": shift.id,
                "shift_name": shift.name,
                "effective_from": (
                    assignment
                    .effective_from
                    .isoformat()
                ),
                "effective_to": (
                    assignment
                    .effective_to
                    .isoformat()
                    if assignment.effective_to
                    is not None
                    else None
                ),
                "working_days": {
                    "monday": (
                        assignment.monday_on
                    ),
                    "tuesday": (
                        assignment.tuesday_on
                    ),
                    "wednesday": (
                        assignment.wednesday_on
                    ),
                    "thursday": (
                        assignment.thursday_on
                    ),
                    "friday": (
                        assignment.friday_on
                    ),
                    "saturday": (
                        assignment.saturday_on
                    ),
                    "sunday": (
                        assignment.sunday_on
                    ),
                },
            },
        )

        db.commit()

        db.refresh(
            assignment
        )

        return assignment

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "shift_assignment_conflict",
            (
                "Shift assignment could not "
                "be created because of a "
                "database conflict"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Assignment - Update
# ============================================================


def update_assignment(
    db: Session,
    *,
    assignment_id: int,
    payload: ShiftAssignmentUpdateRequest,
    actor: User,
    context: AuditContext,
) -> ShiftAssignment:
    repository = _management_repository(db, actor, PermissionCode.SHIFT_ASSIGNMENTS_MANAGE)

    assignment = (
        repository.get_assignment(assignment_id, for_update=True)
    )

    if assignment is None:
        raise AppError(
            404,
            "shift_assignment_not_found",
            "Shift assignment was not found",
        )

    if not payload.model_fields_set:
        return assignment

    original = {
        "shift_id": assignment.shift_id,
        "effective_from": (
            assignment.effective_from
            .isoformat()
        ),
        "effective_to": (
            assignment.effective_to
            .isoformat()
            if assignment.effective_to
            is not None
            else None
        ),
        "monday_on": (
            assignment.monday_on
        ),
        "tuesday_on": (
            assignment.tuesday_on
        ),
        "wednesday_on": (
            assignment.wednesday_on
        ),
        "thursday_on": (
            assignment.thursday_on
        ),
        "friday_on": (
            assignment.friday_on
        ),
        "saturday_on": (
            assignment.saturday_on
        ),
        "sunday_on": (
            assignment.sunday_on
        ),
        "is_active": (
            assignment.is_active
        ),
    }

    final_shift_id = (
        payload.shift_id
        if (
            "shift_id"
            in payload.model_fields_set
        )
        else assignment.shift_id
    )

    if final_shift_id is None:
        raise AppError(
            422,
            "shift_assignment_shift_required",
            "Shift is required",
        )

    # ------------------------------------------------------------
    # Only require the shift to be currently active when the
    # assignment is being moved to another shift or reactivated.
    #
    # This still allows historical assignments that reference a
    # now-deactivated shift to remain unchanged.
    # ------------------------------------------------------------

    if (
        "shift_id"
        in payload.model_fields_set
        or (
            "is_active"
            in payload.model_fields_set
            and payload.is_active is True
        )
    ):
        _validate_shift_is_available(
            repository.get_shift(
                final_shift_id
            )
        )

    final_effective_from = (
        payload.effective_from
        if (
            "effective_from"
            in payload.model_fields_set
        )
        else assignment.effective_from
    )

    if final_effective_from is None:
        raise AppError(
            422,
            "shift_assignment_start_required",
            "effective_from is required",
        )

    final_effective_to = (
        payload.effective_to
        if (
            "effective_to"
            in payload.model_fields_set
        )
        else assignment.effective_to
    )

    _validate_assignment_dates(
        effective_from=(
            final_effective_from
        ),
        effective_to=(
            final_effective_to
        ),
    )

    final_is_active = (
        payload.is_active
        if (
            "is_active"
            in payload.model_fields_set
        )
        else assignment.is_active
    )

    if final_is_active is None:
        raise AppError(
            422,
            "shift_assignment_active_required",
            (
                "Assignment active state "
                "cannot be empty"
            ),
        )

    if final_is_active:
        if repository.has_assignment_overlap(
            user_id=assignment.user_id,
            effective_from=(
                final_effective_from
            ),
            effective_to=(
                final_effective_to
            ),
            exclude_assignment_id=(
                assignment.id
            ),
        ):
            raise AppError(
                409,
                "shift_assignment_conflict",
                (
                    "This operator already has "
                    "another active shift assignment "
                    "covering part or all of this "
                    "period"
                ),
            )

    assignment.shift_id = (
        final_shift_id
    )

    assignment.effective_from = (
        final_effective_from
    )

    assignment.effective_to = (
        final_effective_to
    )

    weekday_fields = (
        "monday_on",
        "tuesday_on",
        "wednesday_on",
        "thursday_on",
        "friday_on",
        "saturday_on",
        "sunday_on",
    )

    for field_name in weekday_fields:
        if (
            field_name
            in payload.model_fields_set
        ):
            value = getattr(
                payload,
                field_name,
            )

            if value is None:
                raise AppError(
                    422,
                    "shift_assignment_day_required",
                    (
                        f"{field_name} cannot "
                        "be empty"
                    ),
                )

            setattr(
                assignment,
                field_name,
                value,
            )

    assignment.is_active = (
        final_is_active
    )

    assignment.updated_by_user_id = (
        actor.id
    )

    event_type = (
        ShiftAuditEventType
        .ASSIGNMENT_UPDATED
    )

    if (
        original["is_active"] is True
        and assignment.is_active is False
    ):
        event_type = (
            ShiftAuditEventType
            .ASSIGNMENT_DEACTIVATED
        )

    try:
        _record_shift_event(
            db,
            event_type=event_type,
            context=context,
            actor=actor,
            target_type="shift_assignment",
            target_id=assignment.id,
            metadata={
                "employee_user_id": (
                    assignment.user_id
                ),
                "before": original,
                "after": {
                    "shift_id": (
                        assignment.shift_id
                    ),
                    "effective_from": (
                        assignment
                        .effective_from
                        .isoformat()
                    ),
                    "effective_to": (
                        assignment
                        .effective_to
                        .isoformat()
                        if assignment.effective_to
                        is not None
                        else None
                    ),
                    "monday_on": (
                        assignment.monday_on
                    ),
                    "tuesday_on": (
                        assignment.tuesday_on
                    ),
                    "wednesday_on": (
                        assignment.wednesday_on
                    ),
                    "thursday_on": (
                        assignment.thursday_on
                    ),
                    "friday_on": (
                        assignment.friday_on
                    ),
                    "saturday_on": (
                        assignment.saturday_on
                    ),
                    "sunday_on": (
                        assignment.sunday_on
                    ),
                    "is_active": (
                        assignment.is_active
                    ),
                },
            },
        )

        db.commit()

        db.refresh(
            assignment
        )

        return assignment

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "shift_assignment_conflict",
            (
                "Shift assignment could not "
                "be updated because of a "
                "database conflict"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Assignment - Delete
# ============================================================


def delete_assignment(
    db: Session,
    *,
    assignment_id: int,
    actor: User,
    context: AuditContext,
) -> None:
    """Permanently delete a Shift Assignment.

    A permitted team scheduler can delete an assigned operator’s records, including:

    - future assignments
    - assignments that have already started
    - current assignments
    - historical assignments

    The delete action is still recorded in the audit log before
    the assignment row is removed.
    """

    repository = _management_repository(db, actor, PermissionCode.SHIFT_ASSIGNMENTS_MANAGE)

    assignment = (
        repository.get_assignment(assignment_id, for_update=True)
    )

    if assignment is None:
        raise AppError(
            404,
            "shift_assignment_not_found",
            "Shift assignment was not found",
        )

    metadata = {
        "employee_user_id": (
            assignment.user_id
        ),
        "shift_id": (
            assignment.shift_id
        ),
        "effective_from": (
            assignment.effective_from
            .isoformat()
        ),
        "effective_to": (
            assignment.effective_to
            .isoformat()
            if assignment.effective_to
            is not None
            else None
        ),
        "is_active": (
            assignment.is_active
        ),
    }

    try:
        _record_shift_event(
            db,
            event_type=(
                ShiftAuditEventType
                .ASSIGNMENT_DELETED
            ),
            context=context,
            actor=actor,
            target_type="shift_assignment",
            target_id=assignment.id,
            metadata=metadata,
        )

        repository.delete_assignment(
            assignment
        )

        db.commit()

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "shift_assignment_delete_conflict",
            (
                "Shift assignment could not "
                "be deleted because of a "
                "database conflict"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Day Override - Get
# ============================================================


def get_override(
    db: Session,
    *,
    actor: User | None = None,
    override_id: int,
) -> ShiftDayOverride:
    override = (
        _management_repository(db, actor, PermissionCode.SHIFT_OVERRIDES_VIEW).get_override(
            override_id
        )
    )

    if override is None:
        raise AppError(
            404,
            "shift_override_not_found",
            "Shift override was not found",
        )

    return override


# ============================================================
# Day Override - List
# ============================================================


def list_overrides(
    db: Session,
    *,
    actor: User | None = None,
    limit: int,
    cursor_id: int | None = None,
    user_id: int | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[ShiftDayOverride]:
    if (
        start_date is not None
        and end_date is not None
        and end_date < start_date
    ):
        raise AppError(
            422,
            "invalid_shift_override_date_range",
            (
                "end_date must be greater than "
                "or equal to start_date"
            ),
        )

    return _management_repository(db, actor, PermissionCode.SHIFT_OVERRIDES_VIEW).list_overrides(
        limit=limit,
        cursor_id=cursor_id,
        user_id=user_id,
        start_date=start_date,
        end_date=end_date,
    )


# ============================================================
# Day Override - Create
# ============================================================


def create_override(
    db: Session,
    *,
    payload: ShiftDayOverrideCreateRequest,
    actor: User,
    context: AuditContext,
) -> ShiftDayOverride:
    repository = _management_repository(db, actor, PermissionCode.SHIFT_OVERRIDES_MANAGE)

    user = repository.get_user(payload.user_id, for_update=True)

    _validate_override_configuration(
        override_type=(
            payload.override_type
        ),
        shift_id=(
            payload.shift_id
        ),
    )

    shift = None

    if payload.shift_id is not None:
        shift = _validate_shift_is_available(
            repository.get_shift(
                payload.shift_id
            )
        )

    existing = (
        repository
        .get_override_for_user_date(
            user_id=payload.user_id,
            override_date=(
                payload.override_date
            ),
        )
    )

    if existing is not None:
        raise AppError(
            409,
            "shift_override_conflict",
            (
                "This operator already has a "
                "shift override for this date. "
                "Update the existing override "
                "instead."
            ),
        )

    override = ShiftDayOverride(
        user_id=payload.user_id,
        override_date=(
            payload.override_date
        ),
        override_type=(
            payload.override_type.value
        ),
        shift_id=payload.shift_id,
        reason=payload.reason,
        created_by_user_id=actor.id,
        updated_by_user_id=actor.id,
    )

    try:
        repository.add_override(
            override
        )

        _record_shift_event(
            db,
            event_type=(
                ShiftAuditEventType
                .OVERRIDE_CREATED
            ),
            context=context,
            actor=actor,
            target_type="shift_day_override",
            target_id=override.id,
            metadata={
                "employee_user_id": (
                    user.id
                ),
                "employee_no": (
                    user.employee_no
                ),
                "override_date": (
                    override.override_date
                    .isoformat()
                ),
                "override_type": (
                    override.override_type
                ),
                "shift_id": (
                    override.shift_id
                ),
                "shift_name": (
                    shift.name
                    if shift is not None
                    else None
                ),
                "reason": override.reason,
            },
        )

        db.commit()

        db.refresh(
            override
        )

        return override

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "shift_override_conflict",
            (
                "This operator already has a "
                "shift override for this date"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Day Override - Update
# ============================================================


def update_override(
    db: Session,
    *,
    override_id: int,
    payload: ShiftDayOverrideUpdateRequest,
    actor: User,
    context: AuditContext,
) -> ShiftDayOverride:
    repository = _management_repository(db, actor, PermissionCode.SHIFT_OVERRIDES_MANAGE)

    override = repository.get_override(override_id, for_update=True)

    if override is None:
        raise AppError(
            404,
            "shift_override_not_found",
            "Shift override was not found",
        )

    if not payload.model_fields_set:
        return override

    original = {
        "override_type": (
            override.override_type
        ),
        "shift_id": (
            override.shift_id
        ),
        "reason": (
            override.reason
        ),
    }

    final_override_type_value = (
        payload.override_type
        if (
            "override_type"
            in payload.model_fields_set
        )
        else ShiftOverrideType(
            override.override_type
        )
    )

    if final_override_type_value is None:
        raise AppError(
            422,
            "shift_override_type_required",
            "Override type is required",
        )

    final_shift_id = (
        payload.shift_id
        if (
            "shift_id"
            in payload.model_fields_set
        )
        else override.shift_id
    )

    _validate_override_configuration(
        override_type=(
            final_override_type_value
        ),
        shift_id=(
            final_shift_id
        ),
    )

    if final_shift_id is not None:
        _validate_shift_is_available(
            repository.get_shift(
                final_shift_id
            )
        )

    override.override_type = (
        final_override_type_value.value
    )

    override.shift_id = (
        final_shift_id
    )

    if (
        "reason"
        in payload.model_fields_set
    ):
        override.reason = (
            payload.reason
        )

    override.updated_by_user_id = (
        actor.id
    )

    try:
        _record_shift_event(
            db,
            event_type=(
                ShiftAuditEventType
                .OVERRIDE_UPDATED
            ),
            context=context,
            actor=actor,
            target_type="shift_day_override",
            target_id=override.id,
            metadata={
                "employee_user_id": (
                    override.user_id
                ),
                "override_date": (
                    override.override_date
                    .isoformat()
                ),
                "before": original,
                "after": {
                    "override_type": (
                        override.override_type
                    ),
                    "shift_id": (
                        override.shift_id
                    ),
                    "reason": (
                        override.reason
                    ),
                },
            },
        )

        db.commit()

        db.refresh(
            override
        )

        return override

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "shift_override_conflict",
            (
                "Shift override could not "
                "be updated because of a "
                "database conflict"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Day Override - Delete / Reset To Normal Schedule
# ============================================================


def delete_override(
    db: Session,
    *,
    override_id: int,
    actor: User,
    context: AuditContext,
) -> None:
    repository = _management_repository(db, actor, PermissionCode.SHIFT_OVERRIDES_MANAGE)

    override = repository.get_override(override_id, for_update=True)

    if override is None:
        raise AppError(
            404,
            "shift_override_not_found",
            "Shift override was not found",
        )

    metadata = {
        "employee_user_id": (
            override.user_id
        ),
        "override_date": (
            override.override_date
            .isoformat()
        ),
        "override_type": (
            override.override_type
        ),
        "shift_id": (
            override.shift_id
        ),
        "reason": (
            override.reason
        ),
    }

    try:
        _record_shift_event(
            db,
            event_type=(
                ShiftAuditEventType
                .OVERRIDE_DELETED
            ),
            context=context,
            actor=actor,
            target_type="shift_day_override",
            target_id=override.id,
            metadata=metadata,
        )

        repository.delete_override(
            override
        )

        db.commit()

    except IntegrityError as exc:
        db.rollback()

        raise AppError(
            409,
            "shift_override_delete_conflict",
            (
                "Shift override could not "
                "be deleted because of a "
                "database conflict"
            ),
        ) from exc

    except Exception:
        db.rollback()
        raise


# ============================================================
# Weekly Roster - Base Schedule Calculation
# ============================================================


def _base_roster_day(
    *, schedule_date: date, assignment: ShiftAssignment | None,
    override: ShiftDayOverride | None, today: date | None = None,
) -> ShiftRosterDay:
    """Apply overrides before recurring workdays. Keep historical shift names."""
    shift = None
    if override is not None:
        if override.override_type in (ShiftOverrideType.ON, ShiftOverrideType.SHIFT_CHANGE):
            shift = override.shift
    elif assignment is not None and _assignment_weekday_enabled(assignment, schedule_date):
        shift = assignment.shift

    if shift is not None and schedule_date >= (today or _business_today()):
        if not shift.is_active or shift.start_time == shift.end_time:
            shift = None

    return ShiftRosterDay(
        date=schedule_date,
        weekday=schedule_date.strftime("%A").lower(),
        status=ShiftRosterStatus.ON if shift else ShiftRosterStatus.OFF,
        display="On" if shift else "Off",
        shift_id=shift.id if shift else None,
        shift_name=shift.name if shift else None,
        start_time=shift.start_time if shift else None,
        end_time=shift.end_time if shift else None,
        assignment_id=assignment.id if assignment else None,
        override_id=override.id if override else None,
    )


def get_weekly_roster(
    db: Session, *, week_start: date, actor: User | None = None,
) -> ShiftRosterResponse:
    """Management roster, including operators who still need assignments."""
    repository = _management_repository(db, actor, PermissionCode.SHIFT_ROSTER_VIEW)
    assert actor is not None
    show_leave = actor.role == UserRole.ADMIN.value or PermissionRepository(db).role_has_permission(
        role=actor.role, permission_code=PermissionCode.LEAVE_VIEW.value,
    )
    return _weekly_roster(db, repository, week_start, show_leave=show_leave)


def get_personal_weekly_roster(
    db: Session, *, actor: User, week_start: date | None = None,
) -> ShiftRosterResponse:
    """Only the signed-in operator. No caller-supplied target ID is accepted."""
    if actor is None or not actor.is_active or actor.id is None or actor.role != UserRole.OPERATOR.value:
        raise AppError(403, "insufficient_permissions", "An active operator account is required")
    return _weekly_roster(
        db, ShiftRepository(db, actor=actor), week_start or _business_today(), show_leave=True,
    )


def _weekly_roster(
    db: Session, repository: ShiftRepository, anchor: date, *, show_leave: bool,
) -> ShiftRosterResponse:
    """Build one Monday-Sunday week using bulk reads for the visible operators."""
    monday = anchor - timedelta(days=anchor.weekday())
    try:
        sunday = monday + timedelta(days=6)
    except OverflowError as exc:
        raise AppError(422, "invalid_roster_week", "Week is outside the supported date range") from exc
    users = repository.list_active_users()
    if not users:
        return ShiftRosterResponse(week_start=monday, week_end=sunday, operators=[])

    ids = [user.id for user in users]
    assignments: dict[int, list[ShiftAssignment]] = {}
    for row in repository.list_assignments_between(
        start_date=monday, end_date=sunday, user_ids=ids,
    ):
        assignments.setdefault(row.user_id, []).append(row)
    overrides = {
        (row.user_id, row.override_date): row
        for row in repository.list_overrides_between(
            start_date=monday, end_date=sunday, user_ids=ids,
        )
    }

    # Use the actual approved dates. Leave periods can contain gaps.
    columns = [LeaveRequest.user_id, LeaveRequestDate.leave_date]
    if show_leave:
        columns.extend([LeaveRequest.id, LeaveRequest.leave_type])
    stmt = (
        select(*columns)
        .join(LeaveRequestDate, LeaveRequestDate.leave_request_id == LeaveRequest.id)
        .where(
            LeaveRequest.user_id.in_(ids),
            LeaveRequest.status == LeaveRequestStatus.APPROVED.value,
            LeaveRequestDate.leave_date.between(monday, sunday),
        )
        .order_by(LeaveRequest.id)
    )
    leaves: dict[tuple[int, date], tuple[int | None, LeaveType | None]] = {}
    for entry in db.execute(stmt):
        details = (entry.id, LeaveType(entry.leave_type)) if show_leave else (None, None)
        leaves.setdefault((entry.user_id, entry.leave_date), details)

    today = _business_today()
    dates = [monday + timedelta(days=offset) for offset in range(7)]
    operators = []
    for user in users:
        days = []
        recurring = assignments.get(user.id, [])
        for day in dates:
            key = (user.id, day)
            item = _base_roster_day(
                schedule_date=day, assignment=_find_assignment_for_date(recurring, day),
                override=overrides.get(key), today=today,
            )
            if key in leaves:
                # Preserve the underlying scheduled times for the existing detail view.
                item.leave_request_id, item.leave_type = leaves[key]
                item.status = ShiftRosterStatus.LEAVE
                item.display = _leave_display(item.leave_type) if item.leave_type else "Leave"
            days.append(item)
        operators.append(ShiftRosterOperator(
            user_id=user.id, employee_no=user.employee_no, username=user.username,
            full_name=_safe_user_name(user), department=user.department,
            position=user.position, days=days,
        ))
    operators.sort(key=lambda op: (op.full_name.casefold(), op.employee_no.casefold(), op.user_id))
    return ShiftRosterResponse(week_start=monday, week_end=sunday, operators=operators)
