from test_shifts_file17 import client, base, week, me
from app.schemas.shift import (
    ShiftCreateRequest,
    ShiftUpdateRequest,
    ShiftAssignmentUpdateRequest,
    ShiftDayOverrideUpdateRequest,
)
from pydantic import ValidationError
import pytest


@pytest.mark.parametrize(
    "start,end,minutes,valid",
    [
        ("22:00", "06:00", 479, True),
        ("22:00", "06:00", 480, False),
        ("08:00", "08:00", 0, False),
        ("08:00", "17:00", 540, False),
        ("08:00", "17:00", 30, True),
        ("08:00Z", "17:00", 10, False),
        ("08:00", "17:00+11:00", 10, False),
        ("23:59", "00:00", 0, True),
        ("23:59", "00:00", 1, False),
    ],
)
def test_time(start, end, minutes, valid):
    for cls in (ShiftCreateRequest, ShiftUpdateRequest):
        data = dict(start_time=start, end_time=end, break_minutes=minutes)
        if valid:
            assert cls(**data).break_minutes == minutes
        else:
            with pytest.raises(ValidationError):
                cls(**data)


@pytest.mark.parametrize(
    "model,values",
    [
        (ShiftUpdateRequest, {"end_time": None}),
        (ShiftUpdateRequest, {"break_minutes": None}),
        (ShiftAssignmentUpdateRequest, {"effective_from": "2026-12-21", "effective_to": "2026-12-20"}),
        (ShiftAssignmentUpdateRequest, {"monday_on": None}),
        (ShiftAssignmentUpdateRequest, {"shift_id": None}),
        (ShiftDayOverrideUpdateRequest, {"override_type": "off", "shift_id": 2}),
        (ShiftDayOverrideUpdateRequest, {"override_type": "on", "shift_id": None}),
        (ShiftDayOverrideUpdateRequest, {"override_type": None}),
    ],
)
def test_invalid_patch(model, values):
    with pytest.raises(ValidationError):
        model(**values)


def test_clear():
    assert ShiftAssignmentUpdateRequest(effective_to=None).model_dump(exclude_unset=True) == {"effective_to": None}
    assert ShiftDayOverrideUpdateRequest(override_type="off", shift_id=None).shift_id is None
    assert ShiftUpdateRequest(description=" ").description is None


def test_http_patch(client):
    c, h = client
    url = base + "shifts"
    req = dict(start_time="22:00", end_time="06:00", break_minutes=60)
    r = c.post(url, headers=h[2], json={**req, "end_time": "22:00"})
    assert r.status_code == 422, r.text
    r = c.post(url, headers=h[2], json=req)
    assert r.status_code == 201, r.text
    url += f"/{r.json()['id']}"
    for body in [{"end_time": "22:00"}, {"end_time": "23:00"}, {"start_time": "05:15"}, {"break_minutes": 480}]:
        r = c.patch(url, headers=h[2], json=body)
        assert r.status_code == 422, r.text
    r = c.get(url, headers=h[1]).json()
    assert (r["start_time"], r["end_time"], r["break_minutes"]) == ("22:00:00", "06:00:00", 60)
    assert c.patch(url, headers=h[2], json={"end_time": "23:00", "break_minutes": 15}).status_code == 200


def test_roster(client):
    c, h = client
    sid = c.post(base + "shifts", headers=h[2], json=dict(start_time="22:00", end_time="06:00")).json()["id"]
    c.post(
        base + "shift-assignments",
        headers=h[2],
        json=dict(user_id=4, shift_id=sid, effective_from=week, monday_on=True, tuesday_on=True),
    )
    c.post(base + "shift-overrides", headers=h[2], json=dict(user_id=4, override_date=week, override_type="off"))
    for url, who in [(me, 4), (base + "shift-roster", 2), (base + "shift-roster", 1)]:
        r = c.get(url, headers=h[who], params={"week_start": week}).json()
        assert r["timezone"] == "Australia/Sydney"
        op = next(x for x in r["operators"] if x["user_id"] == 4)
        assert op["scheduled_days"] == 1 and [x["is_overnight"] for x in op["days"]] == [False, True] + [False] * 5


def test_leave_total():
    from app.schemas.shift import ShiftRosterDay, ShiftRosterOperator

    item = ShiftRosterDay(
        date=week, weekday="monday", display="Leave", status="leave", start_time="22:00", end_time="06:00"
    )
    op = ShiftRosterOperator(user_id=1, username="test", full_name="Test", employee_no="1", days=[item])
    assert op.scheduled_days == 0 and not item.is_overnight
