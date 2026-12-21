from test_users_file11 import data
from datetime import date, datetime, time, timedelta
from app.services import shifts as s
from app.models import Permission, RolePermission, AuditEvent, LeaveRequest, LeaveRequestDate
from sqlalchemy import select
import pytest

ctx = s.AuditContext(None, None, None)
d = date(2099, 9, 7)


def grant(db, code, roles=("employee", "operator")):
    p = Permission(name=code, code=code)
    db.add(p)
    db.flush()
    for role in roles:
        db.add(RolePermission(role=role, permission_id=p.id))
    db.commit()


@pytest.fixture
def team(data):
    repo, u = data
    for code in s.PermissionCode:
        if code.value.startswith("shift"):
            grant(repo.db, code.value)
    return repo.db, u


def shift(db, user):
    return s.create_shift(
        db, actor=user, context=ctx, payload=s.ShiftCreateRequest(start_time=time(22), end_time=time(6))
    )


def assign(db, user, i, sid):
    return s.create_assignment(
        db,
        actor=user,
        context=ctx,
        payload=s.ShiftAssignmentCreateRequest(
            user_id=i, shift_id=sid, effective_from=d, monday_on=True, tuesday_on=True
        ),
    )


def override(db, user, i, day, kind="off", sid=None):
    return s.create_override(
        db,
        actor=user,
        context=ctx,
        payload=s.ShiftDayOverrideCreateRequest(user_id=i, override_date=day, override_type=kind, shift_id=sid),
    )


def personal(db, user):
    return s.get_personal_weekly_roster(db, actor=user, week_start=d + timedelta(days=2)).operators[0].days


@pytest.mark.parametrize("who,ids", [(1, {6, 7, 8, 9, 12}), (2, {6, 7}), (3, {7, 8}), (4, set())])
def test_scope(team, who, ids):
    db, u = team
    r = s.get_weekly_roster(db, actor=u[who], week_start=d + timedelta(days=6))
    assert r.week_start == d and r.week_end == d + timedelta(days=6)
    assert {o.user_id for o in r.operators} == ids
    assert all(len(o.days) == 7 and all(x.status == "off" for x in o.days) for o in r.operators)


@pytest.mark.parametrize("who", [1, 2, 5, 10, 11])
def test_personal_restricted(team, who):
    db, u = team
    with pytest.raises(s.AppError):
        personal(db, u[who])


@pytest.mark.parametrize("who", [1, 5, 6, 10, 11])
def test_no_write(team, who):
    db, u = team
    for fn in (lambda: shift(db, u[who]), lambda: assign(db, u[who], 6, 1), lambda: override(db, u[who], 6, d)):
        with pytest.raises(s.AppError) as e:
            fn()
        assert e.value.status_code == 403


@pytest.mark.parametrize("who", [5, 6, 10, 11, None])
def test_no_read(team, who):
    db, u = team
    for fn in (s.list_assignments, s.list_overrides, s.list_shifts):
        with pytest.raises(s.AppError):
            fn(db, limit=10, actor=u.get(who))
    with pytest.raises(s.AppError):
        s.get_weekly_roster(db, actor=u.get(who), week_start=d)


def test_no_grant(data):
    repo, u = data
    with pytest.raises(s.AppError):
        shift(repo.db, u[2])
    with pytest.raises(s.AppError):
        s.get_weekly_roster(repo.db, actor=u[2], week_start=d)
    assert len(personal(repo.db, u[6])) == 7


@pytest.mark.parametrize("target", [1, 2, 3, 8, 9, 10, 99])
def test_outside(team, target):
    db, u = team
    a = shift(db, u[2])
    with pytest.raises(s.AppError):
        assign(db, u[2], target, a.id)
    with pytest.raises(s.AppError):
        override(db, u[2], target, d)


def test_full(team):
    db, u = team
    k = dict(actor=u[2], context=ctx)
    st = shift(db, u[2])
    s.update_shift(db, shift_id=st.id, payload=s.ShiftUpdateRequest(description="Team A"), **k)
    a = assign(db, u[2], 6, st.id)
    assert s.get_assignment(db, actor=u[1], assignment_id=a.id).id == a.id
    assert not s.list_assignments(db, actor=u[3], limit=20)
    with pytest.raises(s.AppError):
        s.get_assignment(db, actor=u[3], assignment_id=a.id)
    with pytest.raises(s.AppError):
        s.update_shift(db, actor=u[3], context=ctx, shift_id=st.id, payload=s.ShiftUpdateRequest(description="changed"))
    with pytest.raises(s.AppError) as e:
        assign(db, u[2], 6, st.id)
    assert e.value.status_code == 409
    s.update_assignment(db, assignment_id=a.id, payload=s.ShiftAssignmentUpdateRequest(tuesday_on=False), **k)
    days = personal(db, u[6])
    assert days[0].start_time == time(22) and days[0].end_time == time(6) and days[1].status == "off"
    assert all(x.status == "off" for x in personal(db, u[7]))
    o = override(db, u[2], 6, d)
    assert personal(db, u[6])[0].status == "off"
    assert not s.list_overrides(db, actor=u[3], limit=10)
    with pytest.raises(s.AppError):
        s.delete_override(db, actor=u[3], context=ctx, override_id=o.id)
    s.update_override(
        db, override_id=o.id, payload=s.ShiftDayOverrideUpdateRequest(override_type="shift_change", shift_id=st.id), **k
    )
    assert personal(db, u[6])[0].status == "on"
    s.delete_override(db, override_id=o.id, **k)
    s.delete_assignment(db, assignment_id=a.id, **k)
    s.delete_shift(db, shift_id=st.id, **k)
    assert len(list(db.scalars(select(AuditEvent)))) == 9


def test_leave(team):
    db, u = team
    st = shift(db, u[2])
    override(db, u[2], 7, d, "on", st.id)
    for day, status in [(d, "approved"), (d + timedelta(days=1), "pending")]:
        l = LeaveRequest(
            user_id=7,
            status=status,
            submitted_at=datetime.now(),
            start_date=day,
            end_date=day,
            total_days=1,
            leave_type="sick_leave",
        )
        db.add(l)
        db.flush()
        db.add(LeaveRequestDate(leave_request_id=l.id, leave_date=day))
    db.commit()
    p = personal(db, u[7])
    assert p[0].status == "leave" and p[0].display == "S/L" and p[0].shift_id == st.id and p[1].status == "off"

    def view():
        r = s.get_weekly_roster(db, actor=u[3], week_start=d)
        r.model_dump_json(warnings="error")
        return next(o.days[0] for o in r.operators if o.user_id == 7)

    assert view().display == "Leave" and view().leave_type is None and view().leave_request_id is None
    grant(db, "leave.view")
    assert view().display == "S/L"
