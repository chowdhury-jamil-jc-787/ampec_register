from test_users_file11 import data
from test_attendance_file12 import add, week
from app.services import admin as s
from app.models import Permission, RolePermission, AuditEvent, AttendanceWeeklyRemark
from sqlalchemy import select
import pytest

ctx = s.AuditContext(None, None, None)


@pytest.fixture
def team(data):
    repo, u = data
    db = repo.db
    for code in ["attendance.manage", "attendance.view", "attendance.clock_out"]:
        p = Permission(code=code, name=code)
        db.add(p)
        db.flush()
        for role in ("admin", "employee", "operator"):
            db.add(RolePermission(role=role, permission_id=p.id))
    for i in [6, 7, 8, 9, 10]:
        add(db, i)
    db.commit()
    return db, u


def save(db, actor, i, msg="note"):
    payload = s.AdminAttendanceWeeklyRemarkUpsertRequest(user_id=i, week_start_date=week, remarks=msg)
    return s.save_weekly_attendance_remark(db, actor=actor, context=ctx, payload=payload)


def delete(db, actor, i):
    return s.delete_weekly_attendance_remark(db, actor=actor, user_id=i, context=ctx, week_start_date=week)


@pytest.mark.parametrize("who", [1, 2, 6, 5, 11])
def test_proxy(team, who):
    db, u = team
    a = db.scalar(select(s.Attendance))
    with pytest.raises(s.AppError) as e:
        s.admin_clock_out_attendance(db, attendance_id=a.id, payload=None, actor=u[who], context=ctx)
    assert e.value.status_code == 403 and a.check_out_at is None
    assert db.scalar(select(AuditEvent)) is None


@pytest.mark.parametrize("who,ids", [(1, [6, 7, 8, 9, 10]), (2, [6, 7]), (3, [7, 8]), (4, [])])
def test_read(team, who, ids):
    db, u = team
    args = dict(actor=u[who], week_start_date=week)
    assert [a.user_id for a in s.list_weekly_attendance_sessions(db, **args)] == ids
    assert bool(s.list_weekly_attendance_sessions(db, user_id=8, **args)) == (8 in ids)
    save(db, u[2], 6)
    assert bool(s.list_weekly_attendance_remarks(db, **args)) == (6 in ids)


@pytest.mark.parametrize("who", [5, 6, 11])
def test_read_block(team, who):
    db, u = team
    for fn in (s.list_weekly_attendance_sessions, s.list_weekly_attendance_remarks):
        with pytest.raises(s.AppError) as e:
            fn(db, actor=u[who], week_start_date=week)
        assert e.value.status_code == 403


@pytest.mark.parametrize(
    "who,i,status",
    [(1, 6, 403), (6, 6, 403), (5, 6, 403), (3, 6, 404), (2, 8, 404), (2, 10, 404), (2, 3, 404), (2, 999, 404)],
)
def test_block(team, who, i, status):
    db, u = team
    save(db, u[2], 6)
    for fn in (save, delete):
        with pytest.raises(s.AppError) as e:
            fn(db, u[who], i)
        assert e.value.status_code == status
    assert len(list(db.scalars(select(AuditEvent)))) == 1
    assert db.scalar(select(AttendanceWeeklyRemark)).remarks == "note"


def test_no_grant(data):
    repo, u = data
    for fn in (save, delete):
        with pytest.raises(s.AppError) as e:
            fn(repo.db, u[2], 6)
        assert e.value.status_code == 403
    with pytest.raises(s.AppError):
        s.list_weekly_attendance_sessions(repo.db, actor=u[2], week_start_date=week)


def test_audit(team):
    db, u = team
    a = save(db, u[2], 7)
    assert save(db, u[2], 7, " note ").id == a.id
    assert save(db, u[3], 7, "new").updated_by == 3
    assert delete(db, u[3], 7)
    assert not delete(db, u[3], 7)
    assert [x.event_type.split(".")[-1] for x in db.scalars(select(AuditEvent).order_by(AuditEvent.id))] == [
        "created",
        "updated",
        "deleted",
    ]


def test_rollback(team, monkeypatch):
    db, u = team

    def fail(*args, **kw):
        raise RuntimeError()

    monkeypatch.setattr(s, "record_event", fail)
    with pytest.raises(RuntimeError):
        save(db, u[2], 6)
    assert db.scalar(select(AttendanceWeeklyRemark)) is None
