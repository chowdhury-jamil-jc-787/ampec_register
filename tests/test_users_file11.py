from datetime import datetime
import pytest
from sqlalchemy import create_engine, event, select, func, update
from sqlalchemy.orm import Session
from sqlalchemy.dialects import mysql
from sqlalchemy.dialects.mysql.mariadb import MariaDBDialect
from app.models import User, TeamAssignment as T, Attendance as A
from app.db.base import Base
from app.repositories.users import UserRepository


@pytest.fixture
def data():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        users = {}
        for i, role in enumerate(
            [
                "admin",
                "employee",
                "employee",
                "employee",
                "employee",
                "operator",
                "operator",
                "operator",
                "operator",
                "operator",
                "admin",
                "operator",
            ],
            1,
        ):
            users[i] = User(
                id=i,
                username=f"person{i}",
                employee_no=f"ID-{i:03}",
                full_name={
                    6: "Zara One",
                    7: "Alex Two",
                    8: "Alex Three",
                    9: "Name_%",
                    10: "Alex Four",
                    12: "James /_%",
                }.get(i, f"Person {i}"),
                role=role,
                access_page="admin",
                is_active=i not in (5, 10, 11),
                password_hash="unused",
            )
        db.add_all(users.values())
        for sup, op, active in [
            (2, 6, True),
            (2, 7, True),
            (2, 8, False),
            (3, 7, True),
            (3, 8, True),
            (5, 6, True),
            (2, 10, True),
            (2, 3, True),
            (2, 1, True),
            (6, 7, True),
        ]:
            db.add(T(supervisor_id=sup, operator_id=op, is_active=active))
        db.commit()
        yield UserRepository(db), users
    engine.dispose()


@pytest.mark.parametrize(
    "i,expected", [(1, [6, 7, 8, 9, 12]), (2, [6, 7]), (3, [7, 8]), (4, []), (5, []), (6, []), (10, []), (11, [])]
)
def test_total_and_details(data, i, expected):
    repo, u = data
    args = {"actor": u[i]}
    assert repo.count_active_operators(**args) == len(expected)
    assert repo.list_active_operator_ids(**args) == expected
    assert [x.id for x in repo.list_active_operators(**args, limit=30)] == expected[::-1]
    ids = [1, 2, 3, 5, 6, 6, 7, 7, 8, 10, 999]
    matches = set(ids) & set(expected)
    assert repo.count_active_operators_by_ids(**args, user_ids=ids) == len(matches)
    assert [x.id for x in repo.list_active_operators_by_ids(**args, user_ids=ids)] == sorted(
        matches, key=lambda x: u[x].full_name
    )
    for j in [1, 2, 3, 6, 7, 8, 9, 10, 12, 999]:
        assert repo.get_active_operator(**args, operator_id=j) == (u[j] if j in expected else None)


def test_search(data):
    repo, u = data

    def ids(text, actor=1):
        return {x.id for x in repo.list_active_operators(actor=u[actor], limit=10, search=text)}

    assert ids(" alex ") == {7, 8}
    assert ids("ALEX", 2) == {7}
    assert ids("Person12") == {12}
    assert ids("id-006") == {6}
    assert ids("ID-008", 2) == set()
    assert ids("%") == {9, 12} and ids("_") == {9, 12} and ids("/_%") == {12}
    assert ids(" ") == {6, 7, 8, 9, 12}


def test_cursor_and_limits(data):
    repo, u = data
    seen = []
    cursor = None
    for _ in range(4):
        page = repo.list_active_operators(actor=u[1], cursor_id=cursor, limit=2)
        if not page:
            break
        seen.extend(x.id for x in page)
        cursor = page[-1].id
    assert not page and seen == [12, 9, 8, 7, 6]
    with pytest.raises(ValueError):
        repo.list_active_operators(actor=u[2], limit=-1)
    assert repo.list_active_operators(actor=u[1], limit=10, cursor_id=0) == []


def test_supervisors(data):
    repo, u = data
    assert [x.id for x in repo.list_active_supervisors(actor=u[1], limit=30)] == [4, 3, 2]
    assert [x.id for x in repo.list_active_supervisors(actor=u[1], cursor_id=4, limit=1)] == [3]
    for i in [2, 3, 5, 7, 11]:
        assert repo.list_active_supervisors(actor=u[i], limit=10) == []


@pytest.mark.parametrize(
    "i,change",
    [(1, {"role": "employee"}), (1, {"is_active": False}), (2, {"is_active": False}), (2, {"role": "operator"})],
)
def test_stale_auth(data, i, change):
    repo, u = data
    repo.db.execute(update(User).where(User.id == i).values(**change).execution_options(synchronize_session=False))
    repo.db.commit()
    assert u[i].is_active
    assert repo.count_active_operators(actor=u[i]) == 0
    assert repo.list_active_supervisors(actor=u[i], limit=20) == []


def test_membership_change(data):
    repo, u = data
    repo.db.execute(update(T).where(T.supervisor_id == 2, T.operator_id == 7).values(is_active=False))
    repo.db.commit()
    assert repo.list_active_operator_ids(actor=u[2]) == [6]
    assert repo.list_active_operator_ids(actor=u[3]) == [7, 8]


def test_aggregates(data):
    repo, u = data
    for i in [6, 6, 7, 8, 9, 1, 2, 10]:
        repo.db.add(
            A(
                user_id=i,
                status="checked_in",
                check_in_at=datetime(2026, 12, 21, 1),
                check_in_latitude=0,
                check_in_longitude=0,
                check_in_distance=0,
            )
        )
    repo.db.commit()
    for i, expected in [(1, (5, 4)), (2, (3, 2)), (3, (2, 2)), (4, (0, 0)), (6, (0, 0))]:
        ids = repo.active_operator_ids_query(actor=u[i])
        stmt = (
            select(func.count(A.id), func.count(func.distinct(A.user_id)))
            .join(User, A.user_id == User.id)
            .where(A.user_id.in_(ids))
        )
        assert tuple(repo.db.execute(stmt).one()) == expected
        for dialect in [mysql.dialect(), MariaDBDialect()]:
            assert "SELECT users.id" in str(stmt.compile(dialect=dialect))


def test_legacy(data):
    repo, u = data
    assert repo.count_active_employees() == 3
    assert repo.count_active_employees_by_ids(user_ids=[1, 2, 2, 3, 5, 6]) == 2
    assert repo.list_active_employee_ids() == [2, 3, 4]
    assert repo.list_active_employees_by_ids(user_ids=[4, 3, 5, 6]) == [u[3], u[4]]
    assert repo.get_by_username("person2") == u[2] and repo.get_by_id(6) == u[6]
    assert repo.list(cursor_id=None, limit=3) == [u[12], u[11], u[10]]


def test_roundtrips(data):
    repo, u = data
    calls = []
    event.listen(repo.db.bind, "before_cursor_execute", lambda *args: calls.append(args[2]))
    assert repo.count_active_operators_by_ids(actor=u[1], user_ids=[]) == 0
    assert repo.list_active_operators_by_ids(actor=u[2], user_ids=[]) == []
    assert calls == []
    assert repo.count_active_operators(actor=u[2]) == 2
    assert len(calls) == 1 and "count(" in calls[0]
