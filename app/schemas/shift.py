"""Shift, assignment, override and weekly roster API contracts.

Shift times are local business times. An earlier end time means the next
calendar day. The service resolves approved leave and day overrides.
"""

from datetime import date, datetime, time, timedelta

from pydantic import Field, computed_field, field_validator, model_validator

from app.core.config import settings
from app.domain.leave_enums import LeaveType
from app.domain.shift_enums import (
    ShiftOverrideType,
    ShiftRosterStatus,
)
from app.schemas.common import APIModel


# ================================================================
# Shift
# ================================================================


def validate_shift_window(start: time, end: time, break_minutes: int) -> None:
    """Compare recurring wall-clock times, including shifts crossing midnight."""
    if start.tzinfo is not None or end.tzinfo is not None:
        raise ValueError("Enter local shift times without a timezone offset.")
    if start == end:
        raise ValueError("Shift start and end times must differ.")
    duration = datetime.combine(date.min, end) - datetime.combine(date.min, start)
    if duration < timedelta(0):
        duration += timedelta(days=1)
    if timedelta(minutes=break_minutes) >= duration:
        raise ValueError("Break must be shorter than the shift.")


class ShiftCreateRequest(APIModel):
    """
    Create a Shift.

    An authorized employee supplies the shift times.

    The backend automatically generates the Shift name from:

        start_time
        end_time

    Example:

        start_time = 08:00
        end_time   = 21:00

    Generated name:

        8am - 9pm

    Shift name and Shift code are not entered by the frontend.
    """

    start_time: time

    end_time: time

    break_minutes: int = Field(
        default=0,
        ge=0,
        le=1440,
    )

    description: str | None = Field(
        default=None,
        max_length=5000,
    )

    @field_validator("description")
    @classmethod
    def strip_optional_description(
        cls,
        value: str | None,
    ) -> str | None:
        if value is None:
            return None

        value = value.strip()

        return value or None

    @model_validator(mode="after")
    def validate_times(self):
        validate_shift_window(self.start_time, self.end_time, self.break_minutes)
        return self


class ShiftUpdateRequest(APIModel):
    """
    Partially update a Shift.

    Shift name is not editable directly.

    If either:

        start_time
        end_time

    changes, the service layer recalculates the Shift name using the
    final Start Time and End Time.

    Example:

        Existing:
            8am - 5pm

        PATCH:
            {
                "end_time": "18:00:00"
            }

        Result:
            8am - 6pm

    Shift code is no longer part of the API.
    """

    start_time: time | None = None

    end_time: time | None = None

    break_minutes: int | None = Field(
        default=None,
        ge=0,
        le=1440,
    )

    description: str | None = Field(
        default=None,
        max_length=5000,
    )

    is_active: bool | None = None

    @field_validator("description")
    @classmethod
    def strip_optional_update_description(
        cls,
        value: str | None,
    ) -> str | None:
        if value is None:
            return None

        value = value.strip()

        return value or None

    @model_validator(mode="after")
    def validate_patch(self):
        for field in ("start_time", "end_time", "break_minutes", "is_active"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null.")
        for value in (self.start_time, self.end_time):
            if value is not None and value.tzinfo is not None:
                raise ValueError("Enter local shift times without a timezone offset.")
        if self.start_time is not None and self.end_time is not None:
            validate_shift_window(self.start_time, self.end_time, self.break_minutes or 0)
        return self


class ShiftPublic(APIModel):
    """
    Public Shift representation.

    name is generated automatically by the backend.

    Shift code is intentionally not exposed because the application
    no longer uses Shift codes.
    """

    id: int

    name: str

    start_time: time
    end_time: time

    break_minutes: int

    description: str | None

    is_active: bool

    created_by_user_id: int | None
    updated_by_user_id: int | None

    created_at: object
    updated_at: object


class ShiftListResponse(APIModel):
    items: list[ShiftPublic] = Field(
        default_factory=list
    )

    limit: int
    has_more: bool

    next_cursor_id: int | None = None


# ================================================================
# Shift Assignment
# ================================================================


class ShiftAssignmentCreateRequest(APIModel):
    user_id: int = Field(
        ge=1
    )

    shift_id: int = Field(
        ge=1
    )

    effective_from: date

    effective_to: date | None = None

    monday_on: bool = False
    tuesday_on: bool = False
    wednesday_on: bool = False
    thursday_on: bool = False
    friday_on: bool = False
    saturday_on: bool = False
    sunday_on: bool = False

    @model_validator(mode="after")
    def validate_effective_dates(
        self,
    ):
        if (
            self.effective_to is not None
            and self.effective_to
            < self.effective_from
        ):
            raise ValueError(
                "effective_to must be greater than "
                "or equal to effective_from."
            )

        return self


class ShiftAssignmentUpdateRequest(APIModel):
    shift_id: int | None = Field(
        default=None,
        ge=1,
    )

    effective_from: date | None = None

    effective_to: date | None = None

    monday_on: bool | None = None
    tuesday_on: bool | None = None
    wednesday_on: bool | None = None
    thursday_on: bool | None = None
    friday_on: bool | None = None
    saturday_on: bool | None = None
    sunday_on: bool | None = None

    is_active: bool | None = None

    @model_validator(mode="after")
    def validate_patch(self):
        # Explicit null clears the end date of an ongoing assignment.
        for field in self.model_fields_set - {"effective_to"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null.")
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("effective_to cannot precede effective_from.")
        return self


class ShiftAssignmentPublic(APIModel):
    id: int

    user_id: int
    shift_id: int

    effective_from: date
    effective_to: date | None

    monday_on: bool
    tuesday_on: bool
    wednesday_on: bool
    thursday_on: bool
    friday_on: bool
    saturday_on: bool
    sunday_on: bool

    is_active: bool

    created_by_user_id: int | None
    updated_by_user_id: int | None

    created_at: object
    updated_at: object


class ShiftAssignmentListResponse(APIModel):
    items: list[ShiftAssignmentPublic] = Field(
        default_factory=list
    )

    limit: int
    has_more: bool

    next_cursor_id: int | None = None


# ================================================================
# Shift Day Override
# ================================================================


class ShiftDayOverrideCreateRequest(APIModel):
    user_id: int = Field(
        ge=1
    )

    override_date: date

    override_type: ShiftOverrideType

    shift_id: int | None = Field(
        default=None,
        ge=1,
    )

    reason: str | None = Field(
        default=None,
        max_length=500,
    )

    @field_validator("reason")
    @classmethod
    def strip_override_reason(
        cls,
        value: str | None,
    ) -> str | None:
        if value is None:
            return None

        value = value.strip()

        return value or None

    @model_validator(mode="after")
    def validate_override_shift(
        self,
    ):
        if (
            self.override_type
            in {
                ShiftOverrideType.ON,
                ShiftOverrideType.SHIFT_CHANGE,
            }
            and self.shift_id is None
        ):
            raise ValueError(
                "shift_id is required for "
                "on or shift_change overrides."
            )

        if (
            self.override_type
            == ShiftOverrideType.OFF
            and self.shift_id is not None
        ):
            raise ValueError(
                "shift_id must be empty for "
                "an off override."
            )

        return self


class ShiftDayOverrideUpdateRequest(APIModel):
    override_type: ShiftOverrideType | None = None

    shift_id: int | None = Field(
        default=None,
        ge=1,
    )

    reason: str | None = Field(
        default=None,
        max_length=500,
    )

    @field_validator("reason")
    @classmethod
    def strip_override_update_reason(
        cls,
        value: str | None,
    ) -> str | None:
        if value is None:
            return None

        value = value.strip()

        return value or None

    @model_validator(mode="after")
    def validate_patch(self):
        if "override_type" in self.model_fields_set and self.override_type is None:
            raise ValueError("override_type cannot be null.")
        if self.override_type is not None and "shift_id" in self.model_fields_set:
            if self.override_type == ShiftOverrideType.OFF and self.shift_id is not None:
                raise ValueError("An off override cannot specify a shift.")
            if self.override_type != ShiftOverrideType.OFF and self.shift_id is None:
                raise ValueError("An on or shift change override requires a shift.")
        return self


class ShiftDayOverridePublic(APIModel):
    id: int

    user_id: int
    override_date: date

    override_type: ShiftOverrideType

    shift_id: int | None

    reason: str | None

    created_by_user_id: int | None
    updated_by_user_id: int | None

    created_at: object
    updated_at: object


class ShiftDayOverrideListResponse(APIModel):
    items: list[ShiftDayOverridePublic] = Field(
        default_factory=list
    )

    limit: int
    has_more: bool

    next_cursor_id: int | None = None


# ================================================================
# Weekly Roster
# ================================================================


class ShiftRosterDay(APIModel):
    date: date

    weekday: str

    status: ShiftRosterStatus

    display: str

    shift_id: int | None = None
    shift_name: str | None = None

    start_time: time | None = None
    end_time: time | None = None

    assignment_id: int | None = None
    override_id: int | None = None

    leave_request_id: int | None = None
    leave_type: LeaveType | None = None

    attendance_status: str | None = None

    first_check_in_at: object | None = None
    last_check_out_at: object | None = None

    @computed_field
    @property
    def is_overnight(self) -> bool:
        """Whether the scheduled shift runs into the next local date."""
        return (
            self.status == ShiftRosterStatus.ON
            and self.start_time is not None
            and self.end_time is not None
            and self.end_time < self.start_time
        )


class ShiftRosterOperator(APIModel):
    user_id: int

    employee_no: str
    username: str
    full_name: str

    department: str | None = None
    position: str | None = None

    days: list[ShiftRosterDay] = Field(
        default_factory=list
    )

    @computed_field
    @property
    def scheduled_days(self) -> int:
        """Count workdays after approved leave and day overrides are applied."""
        return sum(day.status == ShiftRosterStatus.ON for day in self.days)


class ShiftRosterResponse(APIModel):
    week_start: date
    week_end: date

    operators: list[ShiftRosterOperator] = Field(
        default_factory=list
    )

    @computed_field
    @property
    def timezone(self) -> str:
        """Business timezone used to interpret roster dates and local times."""
        return settings.business_timezone
