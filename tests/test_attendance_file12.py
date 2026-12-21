from test_users_file11 import data
from app.models import Attendance as A, ActiveAttendance as Link
from app.repositories.attendance import AttendanceRepository as R
from app.core.exceptions import AppError
from datetime import date, datetime, timedelta
import pytest

day = date(2026, 10, 4)
week = day - timedelta(days=4)
t = datetime(2026, 10, 3, 14)


def add(db, i, at=t, status="checked_in", out=None):
    a = A(
        user_id=i,
        check_in_at=at,
        check_out_at=out,
        status=status,
        check_in_latitude=0,
        check_in_longitude=0,
        check_in_distance=0,
    )
    db.add(a)
    db.flush()
    return a


@pytest.mark.parametrize("who,ids", [(1, [6, 7, 8, 9]), (2, [6, 7]), (3, [7, 8]), (4, []), (5, []), (6, []), (11, [])])
def test_dash(data, who, ids):
    repo, u = data
    db = repo.db
    r = R(db, actor=u[who])
    for i in range(1, 11):
        a = add(db, i)
        db.add(Link(user_id=i, attendance_id=a.id))
        add(db, i, t - timedelta(hours=1), "checked_out", t)
        add(db, i, t + timedelta(hours=22), "checked_out", t + timedelta(hours=23))
    k = dict(business_date=day)
    assert r.count_clock_ins_on_business_day(**k) == 2 * len(ids)
    assert r.count_clock_outs_on_business_day(**k) == len(ids)
    assert r.list_user_ids_checked_in_on_business_day(**k) == ids
    assert r.count_users_checked_in_on_business_day(**k) == len(ids)
    assert r.count_active_on_business_day(**k) == len(ids)
    assert [a.user_id for a in r.list_active_on_business_day(**k)] == ids
    assert [a.user_id for a in r.list_sessions_clocked_in_on_business_day(**k)] == ids * 2
    assert len(r.list_all(cursor_id=None, limit=100, start_date=day, end_date=day)) == 2 * (len(ids) + 5 * (who == 1))


def test_history(data):
    repo, u = data
    db = repo.db
    for i in [2, 6, 8, 7, 10]:
        add(db, i, status="missing_clock_out")
    r = R(db, actor=u[2])
    assert [a.user_id for a in R(db, actor=u[1]).list_for_pay_week(week_start_date=week)] == [2, 6, 7, 8, 10]
    assert [a.user_id for a in r.list_for_pay_week(week_start_date=week)] == [6, 7]
    assert not r.list_for_pay_week(week_start_date=week, user_id=8)
    for fn in [r.list_all, r.list_missing_clock_out]:
        first = fn(cursor_id=None, limit=1)
        assert first[0].user_id == 7
        assert [a.user_id for a in fn(cursor_id=first[0].id, limit=1)] == [6]
    assert r.count_missing_clock_out_for_user(user_id=8) == 0
    assert r.count_missing_clock_out_for_user(user_id=6) == 1
    with pytest.raises(AppError):
        R(db).list_all(cursor_id=None, limit=1)


@pytest.mark.parametrize("who,target", [(1, 6), (2, 8), (2, 10), (6, 7), (5, 6), (3, 6), (2, 1), (2, 3)])
def test_denied(data, who, target):
    repo, u = data
    r = R(repo.db, actor=u[who])
    k = dict(week_start_date=week, user_id=target)
    with pytest.raises(AppError):
        r.save_weekly_remark(**k, actor_id=who, remarks="hello")
    with pytest.raises(AppError):
        r.delete_weekly_remark(**k)


def test_remarks(data):
    repo, u = data
    r = R(repo.db, actor=u[2])
    k = dict(week_start_date=week, user_id=6)
    with pytest.raises(AppError):
        r.save_weekly_remark(**k, actor_id=3, remarks="hello")
    a = r.save_weekly_remark(**k, actor_id=2, remarks=" hello ")
    assert a.remarks == "hello"
    assert R(repo.db, actor=u[1]).list_weekly_remarks(week_start_date=week) == [a]
    assert not R(repo.db, actor=u[3]).get_weekly_remark(**k)
    assert r.save_weekly_remark(**k, actor_id=2, remarks="changed").remarks == "changed"
    assert r.delete_weekly_remark(**k)
    assert not r.delete_weekly_remark(**k)
