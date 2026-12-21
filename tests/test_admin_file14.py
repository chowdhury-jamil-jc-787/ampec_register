from test_users_file11 import data
from test_attendance_file12 import add
from app.api.v1.endpoints import admin as a
from app.models import Permission, RolePermission, LeaveRequest, LeaveRequestDate
from datetime import datetime, timezone, timedelta
from sqlalchemy import select
import pytest


@pytest.fixture
def records(data):
    repo, u = data
    db = repo.db
    now = datetime.now(timezone.utc)
    day = a._dashboard_business_date(now)
    t = a._dashboard_business_range_utc(day)[0] + timedelta(hours=1)
    for i in [6, 7, 8, 9, 10, 7]:
        add(db, i, t, "checked_out", t + timedelta(hours=1))
    for i in [6, 7, 8, 9, 10]:
        for status in ["approved", "pending", "rejected"]:
            r = LeaveRequest(user_id=i, status=status, submitted_at=t, start_date=day, end_date=day, total_days=1)
            db.add(r)
            db.flush()
            db.add(LeaveRequestDate(leave_request_id=r.id, leave_date=day))
    for code in ["attendance.view", "dashboard.view", "leave.view", "attendance.clock_out"]:
        p = Permission(code=code, name=code)
        db.add(p)
        db.flush()
        for role in ["employee", "operator"]:
            db.add(RolePermission(role=role, permission_id=p.id))
    db.commit()
    return db, u, day


@pytest.mark.parametrize("who,ids,leaves", [(1, [6, 7, 8, 9, 7], 5), (2, [6, 7, 7], 2), (3, [7, 8, 7], 2), (4, [], 0)])
def test_dashboard(records, who, ids, leaves):
    db, u, d = records
    r = a.admin_dashboard(u[who], db)
    assert [x.user_id for x in r.today_attendance] == ids
    assert r.total_clock_in_today == r.total_clock_out_today == len(ids)
    assert r.pending_leave_requests == r.leave_today == len(r.leave_today_users) == leaves
    if who != 1:
        assert {x.user_id for x in r.leave_today_users} == set(ids)


@pytest.mark.parametrize("who,ids", [(1, {6, 7, 8, 9, 10, 12}), (2, {6, 7}), (3, {7, 8}), (4, set())])
def test_payroll(records, who, ids):
    db, u, d = records
    r = a.admin_weekly_attendance_report(u[who], db, d)
    assert {x.user_id for x in r.employees} == ids
    assert r.completed_seconds == 3600 * (len(ids - {12}) + int(7 in ids))
    for x in r.employees:
        if x.user_id == 12:
            continue
        day = x.days[d.isoformat()]
        assert day.leave_attendance_conflict and day.approved_leaves[0].leave_type


@pytest.mark.parametrize("who,ids", [(1, {6, 7, 8, 9, 10}), (2, {6, 7}), (3, {7, 8}), (4, set()), (6, {6})])
def test_calendar(records, who, ids):
    db, u, d = records
    assert {x.user_id for x in a.admin_leave_calendar(u[who], db, d, d).items} == ids


def test_hidden(records):
    db, u, d = records
    db.query(RolePermission).filter_by(
        permission_id=db.scalar(select(Permission.id).filter_by(code="leave.view"))
    ).delete()
    db.commit()
    r = a.admin_dashboard(u[2], db)
    assert not r.leave_today_users and not r.pending_leave_requests
    for x in a.admin_weekly_attendance_report(u[2], db, d).employees:
        day = x.days[d.isoformat()]
        assert day.leave_attendance_conflict and day.approved_leaves[0].leave_type is None


def test_cursor(records):
    db, u, d = records
    cursor = None
    ids = []
    for _ in range(6):
        r = a.list_attendance(u[2], db, 1, cursor, start_date=d, end_date=d)
        ids.extend(x.user_id for x in r.items)
        if not r.has_more:
            break
        cursor = r.next_cursor
    assert ids == [7, 7, 6]


@pytest.mark.parametrize(
    "role,code",
    [
        (6, "dashboard.view"),
        (6, "attendance.view"),
        (1, "attendance.clock_out"),
        (2, "attendance.clock_out"),
        (6, "attendance.clock_out"),
    ],
)
def test_denied(records, role, code):
    from app.core.exceptions import AppError

    db, u, d = records
    with pytest.raises(AppError) as e:
        a.require_permission(code)(db, u[role])
    assert e.value.status_code == 403
