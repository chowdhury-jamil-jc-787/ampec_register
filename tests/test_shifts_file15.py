from test_users_file11 import data
from datetime import date, time, timedelta
from app.repositories.shifts import ShiftRepository as R
from app.models import Shift, ShiftAssignment as A, ShiftDayOverride as O
from app.core.exceptions import AppError
from sqlalchemy import select, update
from sqlalchemy.dialects import mysql
import pytest

d = date(2026, 12, 21)
k = dict(start_date=d, end_date=d + timedelta(days=6))


def shift(i):
    return Shift(id=i, name="Night" + str(i), start_time=time(22), end_time=time(6))


@pytest.fixture
def roster(data):
    repo, u = data
    db = repo.db
    db.add_all([shift(i) for i in range(1, 5)])
    db.flush()
    for i in [1, 2, 6, 7, 8, 9, 10]:
        db.add(A(id=i, user_id=i, shift_id=2 if i == 6 else 1, effective_from=d, effective_to=d if i == 6 else None))
        db.add(O(id=i, user_id=i, override_date=k["end_date"], override_type="off"))
    db.add(A(id=20, user_id=7, shift_id=1, effective_from=d, is_active=False))
    db.commit()
    return db, u


@pytest.mark.parametrize(
    "who,ids", [(1, [6, 7, 8, 9]), (2, [6, 7]), (3, [7, 8]), (4, []), (6, [6]), (7, [7]), (12, [])]
)
def test_scope(roster, who, ids):
    db, u = roster
    r = R(db, actor=u[who])
    assert {x.id for x in r.list_active_users()} == set(ids) | ({12} if who in (1, 12) else set())
    assert {x.id for x in r.list_users_by_ids(list(range(1, 12)))} == set(ids)
    assert {x.id for x in r.list_users_with_assignment_between(**k)} == set(ids)
    assert [x.user_id for x in r.list_assignments_between(**k)] == ids
    assert [x.user_id for x in r.list_overrides_between(**k)] == ids
    assert not r.list_assignments_between(**k, user_ids=[])
    assert not r.list_overrides_between(**k, user_ids=[])
    assert [x.user_id for x in r.list_overrides_between(**k, user_ids=[7, 8, 8])] == [i for i in ids if i in (7, 8)]
    assert [x.id for x in r.list_assignments(active=True)] == ids[::-1]
    assert [x.id for x in r.list_overrides(**k)] == ids[::-1]
    for i in (1, 2, 6, 7, 8, 9, 10):
        for val in [
            r.get_user(i),
            r.get_assignment(i),
            r.get_override(i),
            r.list_assignments(user_id=i),
            r.list_overrides(user_id=i),
            r.list_user_assignments(i),
            r.find_assignment_for_user_date(user_id=i, schedule_date=d),
            r.get_override_for_user_date(user_id=i, override_date=k["end_date"]),
        ]:
            assert bool(val) == (i in ids)
    assert bool(r.get_assignment(20)) == (who in (1, 2, 3))
    assert bool(r.list_assignments(active=False)) == (who in (1, 2, 3))
    for stmt in (r._assignments(), r._users(), r._overrides()):
        assert " IN (SELECT " in str(stmt.compile(dialect=mysql.dialect()))


@pytest.mark.parametrize("who,i", [(1, 6), (6, 6), (2, 8), (2, 10), (2, 3), (4, 6), (3, 6), (5, 6), (11, 6)])
def test_denied(roster, who, i):
    db, u = roster
    r = R(db, actor=u[who])
    for fn in (
        lambda: r.get_user(i, for_update=True),
        lambda: r.add_assignment(A(user_id=i, shift_id=1, effective_from=d)),
        lambda: r.add_override(O(user_id=i, override_date=d, override_type="off")),
        lambda: r.has_assignment_overlap(user_id=i, effective_from=d, effective_to=None),
    ):
        with pytest.raises(AppError):
            fn()
    if i != 3:
        with pytest.raises(AppError):
            r.delete_assignment(db.get(A, i))
        with pytest.raises(AppError):
            r.delete_override(db.get(O, i))
        assert db.get(A, i) and db.get(O, i)


@pytest.mark.parametrize("who", [1, 6, 11, None])
def test_no_write(roster, who):
    db, u = roster
    r = R(db, actor=u.get(who))
    with pytest.raises(AppError):
        r.add_shift(shift(10))
    with pytest.raises(AppError):
        r.get_shift(3, for_update=True)
    with pytest.raises(AppError):
        r.delete_shift(db.get(Shift, 3))


def test_editor(roster):
    db, u = roster
    r = R(db, actor=u[2])
    assert r.get_shift(2, for_update=True)
    with pytest.raises(AppError):
        r.get_shift(1, for_update=True)
    assert r.shift_has_history(1)
    assert not r.shift_has_history(4)
    assert r.get_user(6, for_update=True)
    assert r.has_assignment_overlap(user_id=6, effective_from=d, effective_to=None)
    assert not r.has_assignment_overlap(user_id=6, effective_from=d + timedelta(days=1), effective_to=None)
    assert r.has_assignment_overlap(user_id=7, effective_from=d - timedelta(days=1), effective_to=d)
    assert not r.has_assignment_overlap(user_id=7, effective_from=d, effective_to=d, exclude_assignment_id=7)
    a = r.add_assignment(A(user_id=6, shift_id=2, effective_from=d + timedelta(days=1)))
    o = r.add_override(O(user_id=7, override_date=d, override_type="off"))
    assert r.get_assignment(a.id, for_update=True) == a and r.get_override(o.id, for_update=True) == o
    r.delete_assignment(a)
    r.delete_override(o)
    assert r.get_assignment(a.id) is None and r.get_override(o.id) is None
    r.delete_shift(r.add_shift(shift(10)))
    db.rollback()


def test_cursor(roster):
    db, u = roster
    r = R(db, actor=u[2])
    for fn in (r.list_assignments, r.list_overrides):
        cur = None
        out = []
        for _ in range(5):
            rows = fn(cursor_id=cur, limit=1)
            if not rows:
                break
            cur = rows[0].id
            out.append(cur)
        assert out == ([20, 7, 6] if fn == r.list_assignments else [7, 6])


def test_stale(roster):
    db, u = roster
    r = R(db, actor=u[2])
    from app.models import TeamAssignment as T

    db.execute(update(T).where(T.supervisor_id == 2).values(is_active=False))
    assert not r.list_assignments() and not r.list_overrides()
    with pytest.raises(AppError):
        r.get_user(7, for_update=True)


def test_missing(roster):
    db, u = roster
    r = R(db)
    for fn in (r.list_assignments, r.list_active_users, r.list_overrides, r.list_shifts):
        with pytest.raises(AppError):
            fn()
