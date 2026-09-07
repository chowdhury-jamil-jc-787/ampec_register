"""Shift Management API schemas.

Contains request/response contracts for:

- Shift CRUD
- Operator shift assignments
- Day overrides
- Weekly operator roster

The backend remains the source of truth for final roster status.

Shift names are generated automatically by the backend from:

    start_time - end_time

Examples:

    08:00 -> 21:00
        8am - 9pm

    09:30 -> 17:30
        9:30am - 5:30pm

    18:00 -> 02:00
        6pm - 2am

Administrators do not manually enter a shift name or shift code.

Approved Leave is merged into the weekly roster later by the service
layer.
"""

from datetime import date, time

from pydantic import Field, field_validator, model_validator

from app.domain.leave_enums import LeaveType
from app.domain.shift_enums import (
    ShiftOverrideType,
    ShiftRosterStatus,
)
from app.schemas.common import APIModel


# ================================================================
# Shift
# ================================================================


class ShiftCreateRequest(APIModel):
    """
    Create a Shift.

    The administrator supplies the Shift times.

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


class ShiftRosterResponse(APIModel):
    week_start: date
    week_end: date

    operators: list[ShiftRosterOperator] = Field(
        default_factory=list
    )