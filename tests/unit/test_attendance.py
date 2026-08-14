"""Unit tests for employee attendance business rules."""

from datetime import date, datetime
from decimal import Decimal

from app.domain.enums import AttendanceStatus
from app.models.attendance import Attendance
from app.services import attendance as attendance_service


def _make_attendance(
    *,
    attendance_id: int = 1,
    user_id: int = 1,
    status: str = AttendanceStatus.CHECKED_IN.value,
    check_in_at: datetime,
    check_out_at: datetime | None = None,
) -> Attendance:
    """
    Create an in-memory Attendance model for unit testing.

    No database connection is required.
    """

    attendance = Attendance(
        user_id=user_id,
        status=status,
        check_in_at=check_in_at,
        check_out_at=check_out_at,
        check_in_latitude=Decimal("-33.8000000"),
        check_in_longitude=Decimal("151.2000000"),
        check_in_accuracy=Decimal("5.00"),
        check_in_distance=Decimal("10.00"),
    )

    attendance.id = attendance_id

    return attendance


def test_completed_session_duration_is_calculated() -> None:
    """
    A completed attendance session should calculate:

        Clock Out - Clock In
    """

    attendance = _make_attendance(
        status=AttendanceStatus.CHECKED_OUT.value,
        check_in_at=datetime(
            2026,
            8,
            14,
            0,
            0,
            0,
        ),
        check_out_at=datetime(
            2026,
            8,
            14,
            8,
            0,
            0,
        ),
    )

    duration = (
        attendance_service
        ._session_duration_seconds(
            attendance,
        )
    )

    assert duration == 8 * 60 * 60


def test_current_day_open_session_duration_uses_current_time() -> None:
    """
    A valid current-day Clock In with no Clock Out should calculate
    duration up to the supplied current time.
    """

    attendance = _make_attendance(
        status=AttendanceStatus.CHECKED_IN.value,
        check_in_at=datetime(
            2026,
            8,
            14,
            1,
            0,
            0,
        ),
    )

    current_time = datetime(
        2026,
        8,
        14,
        2,
        30,
        0,
    )

    duration = (
        attendance_service
        ._session_duration_seconds(
            attendance,
            current_time=current_time,
        )
    )

    assert duration == 90 * 60


def test_explicit_missing_clock_out_has_zero_duration() -> None:
    """
    An unresolved missing Clock Out must NOT continue accumulating
    worked time.

    Until an administrator corrects it:

        duration = 0
    """

    attendance = _make_attendance(
        status=(
            AttendanceStatus
            .MISSING_CLOCK_OUT
            .value
        ),
        check_in_at=datetime(
            2026,
            8,
            13,
            0,
            0,
            0,
        ),
    )

    current_time = datetime(
        2026,
        8,
        14,
        0,
        0,
        0,
    )

    duration = (
        attendance_service
        ._session_duration_seconds(
            attendance,
            current_time=current_time,
        )
    )

    assert duration == 0


def test_previous_business_day_open_session_is_missing() -> None:
    """
    BUSINESS_TIMEZONE is Australia/Sydney.

    Example:

        Clock In UTC:
            2026-08-13 13:30 UTC

        Sydney:
            2026-08-13 23:30

        Current UTC:
            2026-08-13 14:30 UTC

        Sydney:
            2026-08-14 00:30

    The open attendance now belongs to the previous Sydney business
    day and must be treated as Missing Clock Out.
    """

    attendance = _make_attendance(
        status=AttendanceStatus.CHECKED_IN.value,
        check_in_at=datetime(
            2026,
            8,
            13,
            13,
            30,
            0,
        ),
    )

    current_time = datetime(
        2026,
        8,
        13,
        14,
        30,
        0,
    )

    assert (
        attendance_service
        ._is_missing_clock_out(
            attendance,
            current_time=current_time,
        )
        is True
    )


def test_same_business_day_open_session_is_not_missing() -> None:
    """
    An open attendance belonging to the current Sydney business day
    remains a normal active Clock In.
    """

    attendance = _make_attendance(
        status=AttendanceStatus.CHECKED_IN.value,
        check_in_at=datetime(
            2026,
            8,
            14,
            1,
            0,
            0,
        ),
    )

    current_time = datetime(
        2026,
        8,
        14,
        2,
        0,
        0,
    )

    assert (
        attendance_service
        ._is_missing_clock_out(
            attendance,
            current_time=current_time,
        )
        is False
    )


def test_missing_clock_out_is_not_currently_active() -> None:
    """
    missing_clock_out records must never make Android think that the
    employee is currently Clocked In.
    """

    attendance = _make_attendance(
        status=(
            AttendanceStatus
            .MISSING_CLOCK_OUT
            .value
        ),
        check_in_at=datetime(
            2026,
            8,
            13,
            0,
            0,
            0,
        ),
    )

    current_time = datetime(
        2026,
        8,
        14,
        0,
        0,
        0,
    )

    assert (
        attendance_service
        ._is_current_active_session(
            attendance,
            current_time=current_time,
        )
        is False
    )


def test_current_day_checked_in_session_is_active() -> None:
    """
    A valid current-day checked_in attendance should still be
    considered active.
    """

    attendance = _make_attendance(
        status=AttendanceStatus.CHECKED_IN.value,
        check_in_at=datetime(
            2026,
            8,
            14,
            1,
            0,
            0,
        ),
    )

    current_time = datetime(
        2026,
        8,
        14,
        2,
        0,
        0,
    )

    assert (
        attendance_service
        ._is_current_active_session(
            attendance,
            current_time=current_time,
        )
        is True
    )


def test_missing_clock_out_session_serialization() -> None:
    """
    Attendance history must clearly identify a missing Clock Out.

    Android should receive:

        status = missing_clock_out
        check_out_at = null
        duration = 0
        is_active = false
        is_missing_clock_out = true
    """

    attendance = _make_attendance(
        attendance_id=100,
        status=(
            AttendanceStatus
            .MISSING_CLOCK_OUT
            .value
        ),
        check_in_at=datetime(
            2026,
            8,
            13,
            0,
            0,
            0,
        ),
    )

    current_time = datetime(
        2026,
        8,
        14,
        0,
        0,
        0,
    )

    item = (
        attendance_service
        ._attendance_session_to_dict(
            attendance,
            current_time=current_time,
        )
    )

    assert item["id"] == 100

    assert (
        item["status"]
        == "missing_clock_out"
    )

    assert item["check_out_at"] is None

    assert item["duration_seconds"] == 0

    assert item["duration_minutes"] == 0

    assert item["duration_display"] == "0m"

    assert item["is_active"] is False

    assert (
        item["is_missing_clock_out"]
        is True
    )


def test_day_summary_excludes_missing_clock_out_duration(
    monkeypatch,
) -> None:
    """
    Daily total must include completed sessions but exclude unresolved
    Missing Clock Out sessions.

    Example:

        08:00 -> 12:00 = 4 hours
        15:00 -> Missing = 0 hours

        Total worked = 4 hours
        Missing count = 1
    """

    fixed_now = datetime(
        2026,
        8,
        13,
        22,
        30,
        0,
    )

    monkeypatch.setattr(
        attendance_service,
        "utc_now",
        lambda: fixed_now,
    )

    completed = _make_attendance(
        attendance_id=1,
        status=AttendanceStatus.CHECKED_OUT.value,
        check_in_at=datetime(
            2026,
            8,
            12,
            22,
            0,
            0,
        ),
        check_out_at=datetime(
            2026,
            8,
            13,
            2,
            0,
            0,
        ),
    )

    missing = _make_attendance(
        attendance_id=2,
        status=(
            AttendanceStatus
            .MISSING_CLOCK_OUT
            .value
        ),
        check_in_at=datetime(
            2026,
            8,
            13,
            5,
            0,
            0,
        ),
    )

    summary = (
        attendance_service
        ._build_day_summary(
            date(
                2026,
                8,
                13,
            ),
            [
                completed,
                missing,
            ],
            include_sessions=True,
        )
    )

    assert summary["session_count"] == 2

    assert (
        summary["completed_session_count"]
        == 1
    )

    assert (
        summary["missing_clock_out_count"]
        == 1
    )

    assert (
        summary["has_missing_clock_out"]
        is True
    )

    assert (
        summary["open_session_count"]
        == 0
    )

    assert (
        summary["currently_checked_in"]
        is False
    )

    assert (
        summary["total_worked_seconds"]
        == 4 * 60 * 60
    )

    assert (
        summary["total_worked_minutes"]
        == 240
    )

    assert (
        summary["total_worked_display"]
        == "4h 00m"
    )

    assert len(
        summary["sessions"]
    ) == 2

    missing_item = next(
        item
        for item in summary["sessions"]
        if item["id"] == 2
    )

    assert (
        missing_item["is_missing_clock_out"]
        is True
    )

    assert (
        missing_item["duration_seconds"]
        == 0
    )


def test_corrected_missing_session_contributes_duration() -> None:
    """
    After admin correction, the attendance becomes checked_out and
    should contribute its real duration normally.
    """

    attendance = _make_attendance(
        status=AttendanceStatus.CHECKED_OUT.value,
        check_in_at=datetime(
            2026,
            8,
            13,
            0,
            0,
            0,
        ),
        check_out_at=datetime(
            2026,
            8,
            13,
            8,
            15,
            0,
        ),
    )

    duration = (
        attendance_service
        ._session_duration_seconds(
            attendance
        )
    )

    assert duration == (
        (8 * 60 * 60)
        + (15 * 60)
    )