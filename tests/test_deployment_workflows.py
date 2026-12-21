from datetime import datetime, timedelta, timezone, date

import pytest
from sqlalchemy import select
from app.core.exceptions import AppError
from app.models import AuditEvent, LeaveRequest, ScheduleNotification, TeamAssignment
from app.services import attendance, leave_requests, shifts
from app.schemas.attendance import LocationPayload
from test_users_file11 import data
from test_shifts_file16 import team, grant, assign, shift, ctx, d, override
from test_shifts_file17 import client, base, week, me

teams = base + "teams/"
inbox = "/api/v1/notifications"


def test_assign_and_remove(client):
    c, h = client
    url = teams + "memberships/2/5"
    for i in (2, 4):
        assert c.put(url, headers=h[i]).status_code == 403
    assert c.put(teams + "memberships/4/2", headers=h[1]).status_code == 422
    assert c.put(teams + "memberships/2/6", headers=h[1]).status_code == 422
    first = c.put(url, headers=h[1])
    assert first.status_code == 200, first.text
    assert c.put(url, headers=h[1]).json() == first.json()
    assert {row["operator_id"] for row in c.get(teams + "memberships", headers=h[1]).json()["items"]} == {4, 5}
    assert {row["id"] for row in c.get(teams + "supervisors", headers=h[1]).json()["items"]} == {2, 3, 7}
    assert {
        row["id"] for row in c.get(teams + "operators", headers=h[1], params={"search": "Person 5"}).json()["items"]
    } == {5}
    assert c.delete(url, headers=h[1]).status_code == 204
    assert c.delete(url, headers=h[1]).status_code == 204
    assert c.put(url, headers=h[1]).json()["id"] == first.json()["id"]


def test_inbox(client):
    c, h = client
    sid = c.post(base + "shifts", headers=h[2], json={"start_time": "08:00", "end_time": "17:00"}).json()["id"]
    payload = {"user_id": 4, "shift_id": sid, "effective_from": week, "monday_on": True}
    a = c.post(base + "shift-assignments", headers=h[2], json=payload)
    assert a.status_code == 201
    assert c.post(base + "shift-assignments", headers=h[2], json=payload).status_code == 409
    assert c.get(inbox, headers=h[4]).json()["unread_count"] == 1
    assert c.get(inbox, headers=h[5]).json()["items"] == []
    for who in (1, 2):
        assert c.get(inbox, headers=h[who]).status_code == 403
    assert c.patch(base + f"shifts/{sid}", headers=h[2], json={"end_time": "16:00"}).status_code == 200
    assert c.patch(base + f"shifts/{sid}", headers=h[2], json={"end_time": "16:00"}).status_code == 200
    first = c.get(inbox, headers=h[4], params={"limit": 1}).json()
    assert first["unread_count"] == 2 and first["has_more"]
    event = first["items"][0]
    assert event["event_type"] == "shift_updated" and event["roster_date"] == week
    old = c.get(inbox, headers=h[4], params={"cursor": first["next_cursor"]}).json()
    assert len(old["items"]) == 1 and not old["has_more"]
    assert old["items"][0]["event_type"] == "shift_assignment_created"
    url = f"{inbox}/{event['id']}/read"
    assert c.put(url, headers=h[5]).status_code == 404
    read = c.put(url, headers=h[4]).json()
    assert read["read_at"] and c.put(url, headers=h[4]).json() == read
    assert c.get(inbox, headers=h[4], params={"unread_only": True}).json()["items"] == old["items"]
    assert c.delete(base + "shift-assignments/" + str(a.json()["id"]), headers=h[2]).status_code == 204
    assert c.get(inbox, headers=h[4]).json()["items"][0]["event_type"] == "shift_assignment_deleted"


def test_rollback_inbox(team, monkeypatch):
    db, u = team
    st = shift(db, u[2])

    def fail(*a, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(shifts, "record_event", fail)
    with pytest.raises(RuntimeError):
        assign(db, u[2], 6, st.id)
    assert db.scalar(select(ScheduleNotification)) is None
    assert not shifts.list_assignments(db, actor=u[2], limit=20)


def test_leave_scope(team):
    db, u = team
    grant(db, "leave.view")
    grant(db, "leave.approve")
    items = {}
    for i in (6, 7, 8, 9, 10):
        item = LeaveRequest(
            user_id=i, status="pending", start_date=d, end_date=d, submitted_at=datetime.now(), total_days=1
        )
        db.add(item)
        items[i] = item
    db.commit()
    for who, expected in [(1, [10, 9, 8, 7, 6]), (2, [7, 6]), (3, [8, 7]), (4, []), (6, [6])]:
        rows, _, _ = leave_requests.list_admin_leave_requests(db, actor=u[who], cursor_id=None, limit=20)
        assert [row.user_id for row in rows] == expected
    assert not leave_requests.list_admin_leave_requests(db, actor=u[2], cursor_id=None, limit=1, user_id=8)[0]
    for fn, kwargs in [
        (leave_requests.get_admin_leave_request, {}),
        (leave_requests.get_admin_leave_attachment, dict(attachment_id=999)),
        (leave_requests.approve_leave_request, dict(payload=None, context=ctx)),
    ]:
        with pytest.raises(AppError) as e:
            fn(db, actor=u[2], leave_request_id=items[8].id, **kwargs)
        assert e.value.status_code == 404
    with pytest.raises(AppError) as e:
        leave_requests.approve_leave_request(db, actor=u[6], leave_request_id=items[6].id, payload=None, context=ctx)
    assert e.value.status_code == 403


@pytest.mark.parametrize("seconds,allowed", [(0, True), (65, False), (-30, False), (None, True)])
def test_gps_age(monkeypatch, seconds, allowed):
    cfg = attendance.settings
    monkeypatch.setattr(cfg, "geofence_enabled", True)
    t = datetime.now(timezone.utc) - timedelta(seconds=seconds) if seconds is not None else None
    fix = LocationPayload(latitude=cfg.ampec_latitude, longitude=cfg.ampec_longitude, accuracy=10, captured_at=t)
    if allowed:
        assert attendance._verify_attendance_location(fix).allowed
    else:
        with pytest.raises(AppError) as error:
            attendance._verify_attendance_location(fix)
        assert error.value.code == "stale_location"
