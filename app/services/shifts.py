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

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError
from app.domain.leave_enums import LeaveType
from app.domain.shift_enums import (
    ShiftAuditEventType,
    ShiftOverrideType,
    ShiftRosterStatus,
)
from app.models.shift import Shift
from app.models.shift_assignment import ShiftAssignment
from app.models.shift_day_override import ShiftDayOverride
from app.models.user import User
from app.repositories.leave_requests import LeaveRequestRepository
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
)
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

    The administrator does not manually enter a Shift name.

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


def get_shift(
    db: Session,
    *,
    shift_id: int,
) -> Shift:
    repository = ShiftRepository(
        db
    )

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
    limit: int,
    cursor_id: int | None = None,
    active: bool | None = None,
) -> list[Shift]:
    return ShiftRepository(
        db
    ).list_shifts(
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

    The administrator supplies only the Shift times and optional
    configuration.

    Example:

        start_time = 08:00
        end_time   = 21:00

    Stored/displayed name:

        8am - 9pm

    Shift code is no longer part of Shift Management.
    """

    repository = ShiftRepository(
        db
    )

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

    repository = ShiftRepository(
        db
    )

    shift = repository.get_shift(
        shift_id
    )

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

    shift.start_time = (
        final_start_time
    )

    shift.end_time = (
        final_end_time
    )

    # ------------------------------------------------------------
    # Name is never manually edited.
    #
    # Always recalculate it from the final times so even an older
    # legacy Shift becomes consistent the next time Admin edits it.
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
        "break_minutes"
        in payload.model_fields_set
    ):
        if payload.break_minutes is None:
            raise AppError(
                422,
                "shift_break_minutes_required",
                (
                    "Shift break minutes "
                    "cannot be empty"
                ),
            )

        shift.break_minutes = (
            payload.break_minutes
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

    repository = ShiftRepository(
        db
    )

    shift = repository.get_shift(
        shift_id
    )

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
    assignment_id: int,
) -> ShiftAssignment:
    assignment = (
        ShiftRepository(
            db
        ).get_assignment(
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
    limit: int,
    cursor_id: int | None = None,
    user_id: int | None = None,
    shift_id: int | None = None,
    active: bool | None = None,
) -> list[ShiftAssignment]:
    return ShiftRepository(
        db
    ).list_assignments(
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
    repository = ShiftRepository(
        db
    )

    user = repository.get_user(
        payload.user_id
    )

    if user is None:
        raise AppError(
            404,
            "shift_assignment_user_not_found",
            "Employee was not found",
        )

    if not user.is_active:
        raise AppError(
            409,
            "shift_assignment_user_inactive",
            (
                "An inactive employee cannot "
                "receive a new shift assignment"
            ),
        )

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
                "This employee already has an "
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
    repository = ShiftRepository(
        db
    )

    assignment = (
        repository.get_assignment(
            assignment_id
        )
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
                    "This employee already has "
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
    repository = ShiftRepository(
        db
    )

    assignment = (
        repository.get_assignment(
            assignment_id
        )
    )

    if assignment is None:
        raise AppError(
            404,
            "shift_assignment_not_found",
            "Shift assignment was not found",
        )

    # ------------------------------------------------------------
    # Historical protection.
    #
    # Once an assignment has started, permanently deleting it would
    # change historical weekly rosters.
    #
    # Admin can still PATCH:
    #
    #     is_active = false
    #
    # or set effective_to.
    #
    # Future assignments can be physically deleted.
    # ------------------------------------------------------------

    if (
        assignment.effective_from
        <= _business_today()
    ):
        raise AppError(
            409,
            "shift_assignment_has_history",
            (
                "This shift assignment has already "
                "started. Deactivate or end the "
                "assignment instead of deleting it."
            ),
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
    override_id: int,
) -> ShiftDayOverride:
    override = (
        ShiftRepository(
            db
        ).get_override(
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

    return ShiftRepository(
        db
    ).list_overrides(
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
    repository = ShiftRepository(
        db
    )

    user = repository.get_user(
        payload.user_id
    )

    if user is None:
        raise AppError(
            404,
            "shift_override_user_not_found",
            "Employee was not found",
        )

    if not user.is_active:
        raise AppError(
            409,
            "shift_override_user_inactive",
            (
                "An inactive employee cannot "
                "receive a new shift override"
            ),
        )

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
                "This employee already has a "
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
                "This employee already has a "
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
    repository = ShiftRepository(
        db
    )

    override = repository.get_override(
        override_id
    )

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
    repository = ShiftRepository(
        db
    )

    override = repository.get_override(
        override_id
    )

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
    *,
    schedule_date: date,
    assignment: ShiftAssignment | None,
    override: ShiftDayOverride | None,
) -> ShiftRosterDay:
    """Calculate On/Off before approved Leave is applied."""

    # ============================================================
    # Day Override
    # ============================================================

    if override is not None:
        override_type = (
            ShiftOverrideType(
                override.override_type
            )
        )

        if (
            override_type
            == ShiftOverrideType.OFF
        ):
            return ShiftRosterDay(
                date=schedule_date,
                weekday=(
                    schedule_date
                    .strftime("%A")
                    .lower()
                ),
                status=(
                    ShiftRosterStatus.OFF
                ),
                display="Off",
                shift_id=None,
                shift_name=None,
                start_time=None,
                end_time=None,
                assignment_id=(
                    assignment.id
                    if assignment is not None
                    else None
                ),
                override_id=override.id,
                leave_request_id=None,
                leave_type=None,
                attendance_status=None,
                first_check_in_at=None,
                last_check_out_at=None,
            )

        shift = override.shift

        return ShiftRosterDay(
            date=schedule_date,
            weekday=(
                schedule_date
                .strftime("%A")
                .lower()
            ),
            status=(
                ShiftRosterStatus.ON
            ),
            display="On",
            shift_id=(
                override.shift_id
            ),
            shift_name=(
                shift.name
                if shift is not None
                else None
            ),
            start_time=(
                shift.start_time
                if shift is not None
                else None
            ),
            end_time=(
                shift.end_time
                if shift is not None
                else None
            ),
            assignment_id=(
                assignment.id
                if assignment is not None
                else None
            ),
            override_id=override.id,
            leave_request_id=None,
            leave_type=None,
            attendance_status=None,
            first_check_in_at=None,
            last_check_out_at=None,
        )

    # ============================================================
    # No Assignment
    # ============================================================

    if assignment is None:
        return ShiftRosterDay(
            date=schedule_date,
            weekday=(
                schedule_date
                .strftime("%A")
                .lower()
            ),
            status=(
                ShiftRosterStatus.OFF
            ),
            display="Off",
            shift_id=None,
            shift_name=None,
            start_time=None,
            end_time=None,
            assignment_id=None,
            override_id=None,
            leave_request_id=None,
            leave_type=None,
            attendance_status=None,
            first_check_in_at=None,
            last_check_out_at=None,
        )

    # ============================================================
    # Assignment Weekday Off
    # ============================================================

    if not _assignment_weekday_enabled(
        assignment,
        schedule_date,
    ):
        return ShiftRosterDay(
            date=schedule_date,
            weekday=(
                schedule_date
                .strftime("%A")
                .lower()
            ),
            status=(
                ShiftRosterStatus.OFF
            ),
            display="Off",
            shift_id=None,
            shift_name=None,
            start_time=None,
            end_time=None,
            assignment_id=assignment.id,
            override_id=None,
            leave_request_id=None,
            leave_type=None,
            attendance_status=None,
            first_check_in_at=None,
            last_check_out_at=None,
        )

    # ============================================================
    # Normal On Day
    # ============================================================

    shift = assignment.shift

    return ShiftRosterDay(
        date=schedule_date,
        weekday=(
            schedule_date
            .strftime("%A")
            .lower()
        ),
        status=(
            ShiftRosterStatus.ON
        ),
        display="On",
        shift_id=(
            assignment.shift_id
        ),
        shift_name=(
            shift.name
            if shift is not None
            else None
        ),
        start_time=(
            shift.start_time
            if shift is not None
            else None
        ),
        end_time=(
            shift.end_time
            if shift is not None
            else None
        ),
        assignment_id=(
            assignment.id
        ),
        override_id=None,
        leave_request_id=None,
        leave_type=None,
        attendance_status=None,
        first_check_in_at=None,
        last_check_out_at=None,
    )


# ============================================================
# Weekly Roster
# ============================================================


def get_weekly_roster(
    db: Session,
    *,
    week_start: date,
) -> ShiftRosterResponse:
    """Return Monday-Sunday weekly operator roster.

    The supplied date may be any date within the desired week.

    The backend normalizes it to Monday.

    Example:

        supplied:
            Thursday 27 Aug 2026

        returned week:
            Monday 24 Aug
            through
            Sunday 30 Aug


    Final status priority:

        1. Approved Leave
        2. Day Override
        3. Normal Assignment
        4. Off
    """

    repository = ShiftRepository(
        db
    )

    leave_repository = (
        LeaveRequestRepository(
            db
        )
    )

    # ------------------------------------------------------------
    # Always normalize to Monday.
    # ------------------------------------------------------------

    normalized_week_start = (
        week_start
        - timedelta(
            days=week_start.weekday()
        )
    )

    week_end = (
        normalized_week_start
        + timedelta(days=6)
    )

    # ============================================================
    # Load Shift Assignments
    # ============================================================

    assignments = (
        repository
        .list_assignments_between(
            start_date=(
                normalized_week_start
            ),
            end_date=week_end,
        )
    )

    # ============================================================
    # Load Day Overrides
    # ============================================================

    overrides = (
        repository
        .list_overrides_between(
            start_date=(
                normalized_week_start
            ),
            end_date=week_end,
        )
    )

    # ------------------------------------------------------------
    # Roster membership comes from Shift Management.
    #
    # Any active user who has:
    #
    # - an assignment intersecting the week, OR
    # - a day override during the week
    #
    # is included.
    #
    # We do NOT use:
    #
    #     User.role == "operator"
    #
    # because role is backend authorization, not the employee's job
    # title.
    # ------------------------------------------------------------

    roster_user_ids = {
        assignment.user_id
        for assignment
        in assignments
    }

    roster_user_ids.update(
        override.user_id
        for override
        in overrides
    )

    if not roster_user_ids:
        return ShiftRosterResponse(
            week_start=(
                normalized_week_start
            ),
            week_end=week_end,
            operators=[],
        )

    users = (
        repository.list_users_by_ids(
            sorted(
                roster_user_ids
            )
        )
    )

    # Only currently active users should appear in the current
    # management roster.
    users = [
        user
        for user in users
        if user.is_active
    ]

    active_user_ids = {
        user.id
        for user in users
    }

    # ============================================================
    # Group Assignments By User
    # ============================================================

    assignments_by_user: dict[
        int,
        list[ShiftAssignment],
    ] = {}

    for assignment in assignments:
        if (
            assignment.user_id
            not in active_user_ids
        ):
            continue

        assignments_by_user.setdefault(
            assignment.user_id,
            [],
        ).append(
            assignment
        )

    # ============================================================
    # Group Overrides By User + Date
    # ============================================================

    overrides_by_key: dict[
        tuple[int, date],
        ShiftDayOverride,
    ] = {}

    for override in overrides:
        if (
            override.user_id
            not in active_user_ids
        ):
            continue

        overrides_by_key[
            (
                override.user_id,
                override.override_date,
            )
        ] = override

    # ============================================================
    # Approved Leave
    #
    # Source of truth:
    #
    #     leave_request_dates
    #
    # Repository method already filters to approved requests.
    # ============================================================

    approved_leave_rows = (
        leave_repository
        .list_approved_dates_between(
            start_date=(
                normalized_week_start
            ),
            end_date=week_end,
        )
    )

    leave_by_key: dict[
        tuple[int, date],
        object,
    ] = {}

    for (
        leave_request,
        leave_date_row,
    ) in approved_leave_rows:
        if (
            leave_request.user_id
            not in active_user_ids
        ):
            continue

        key = (
            leave_request.user_id,
            leave_date_row.leave_date,
        )

        # --------------------------------------------------------
        # Normal application validation prevents multiple approved
        # leaves for one employee/date.
        #
        # setdefault gives defensive protection against malformed
        # legacy/manual database data.
        # --------------------------------------------------------

        leave_by_key.setdefault(
            key,
            leave_request,
        )

    # ============================================================
    # Build Monday-Sunday
    # ============================================================

    week_dates = [
        normalized_week_start
        + timedelta(days=offset)
        for offset in range(7)
    ]

    roster_operators: list[
        ShiftRosterOperator
    ] = []

    for user in users:
        user_assignments = (
            assignments_by_user.get(
                user.id,
                [],
            )
        )

        roster_days: list[
            ShiftRosterDay
        ] = []

        for schedule_date in week_dates:
            assignment = (
                _find_assignment_for_date(
                    user_assignments,
                    schedule_date,
                )
            )

            override = (
                overrides_by_key.get(
                    (
                        user.id,
                        schedule_date,
                    )
                )
            )

            # ----------------------------------------------------
            # Calculate underlying Shift/Override schedule first.
            #
            # This lets a Leave cell still retain the normal
            # shift information, which is useful when Admin taps:
            #
            #     A/L
            #
            # and wants to see:
            #
            #     Normal Shift:
            #     Day Shift 08:00 - 17:00
            # ----------------------------------------------------

            roster_day = (
                _base_roster_day(
                    schedule_date=(
                        schedule_date
                    ),
                    assignment=assignment,
                    override=override,
                )
            )

            # ====================================================
            # Approved Leave Has Highest Display Priority
            # ====================================================

            leave_request = (
                leave_by_key.get(
                    (
                        user.id,
                        schedule_date,
                    )
                )
            )

            if leave_request is not None:
                roster_day.status = (
                    ShiftRosterStatus.LEAVE
                )

                roster_day.display = (
                    _leave_display(
                        leave_request.leave_type
                    )
                )

                roster_day.leave_request_id = (
                    leave_request.id
                )

                # ShiftRosterDay.leave_type expects the LeaveType enum.
                #
                # LeaveRequest stores the database value as a string.
                # Assigning that raw string after the Pydantic model has
                # already been created bypasses validation and causes
                # Pydantic serializer warnings.
                #
                # Convert it explicitly to LeaveType so response
                # serialization remains type-safe.
                roster_day.leave_type = LeaveType(
                    _plain_enum_value(
                        leave_request.leave_type
                    )
                )

            roster_days.append(
                roster_day
            )

        roster_operators.append(
            ShiftRosterOperator(
                user_id=user.id,
                employee_no=(
                    user.employee_no
                ),
                username=(
                    user.username
                ),
                full_name=(
                    _safe_user_name(
                        user
                    )
                ),
                department=(
                    user.department
                ),
                position=(
                    user.position
                ),
                days=roster_days,
            )
        )

    # ------------------------------------------------------------
    # Stable alphabetic order for the Admin weekly table.
    # ------------------------------------------------------------

    roster_operators.sort(
        key=lambda operator: (
            operator.full_name.lower(),
            operator.employee_no.lower(),
            operator.user_id,
        )
    )

    return ShiftRosterResponse(
        week_start=(
            normalized_week_start
        ),
        week_end=week_end,
        operators=(
            roster_operators
        ),
    )