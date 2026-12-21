import pytest
from sqlalchemy import create_engine, select, event, func, inspect
from sqlalchemy.orm import Session, configure_mappers
from sqlalchemy.dialects import mysql
from sqlalchemy.dialects.mysql.mariadb import MariaDBDialect
from sqlalchemy.schema import CreateTable, CreateIndex
from sqlalchemy.exc import IntegrityError
from app import models
from app.db.base import Base
from app.models import User, TeamAssignment as T


@pytest.fixture()
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def enable_fks(conn, rec):
        conn.execute("PRAGMA foreign_keys = ON")

    Base.metadata.create_all(engine)
    with Session(engine) as s:
        for i, role in enumerate(["admin", "employee", "employee", "operator", "operator"], 1):
            s.add(
                User(
                    id=i, username=f"u{i}", employee_no=f"no{i}", full_name=f"U {i}", role=role, password_hash="unused"
                )
            )
        s.commit()
        yield s
    engine.dispose()


def test_registration():
    configure_mappers()
    assert len(models.__all__) == len(set(models.__all__))
    assert "TeamAssignment" in models.__all__
    assert Base.metadata.tables["team_assignments"] is T.__table__
    assert {getattr(models, n).__tablename__ for n in models.__all__} == set(Base.metadata.tables)


@pytest.mark.parametrize("dialect", [mysql.dialect(), MariaDBDialect()])
def test_ddl(dialect):
    ddl = str(CreateTable(T.__table__).compile(dialect=dialect))
    assert "BIGINT NOT NULL AUTO_INCREMENT" in ddl
    # The project uses the DATETIME(6) variant for the mysql dialect.
    # Both timestamps must match User on each dialect.
    for name in ("created_at", "updated_at"):
        timestamp = User.__table__.c[name].type.compile(dialect=dialect)
        assert timestamp == ("DATETIME(6)" if dialect.name == "mysql" else "DATETIME")
        assert f"{name} {timestamp} NOT NULL" in ddl
    assert "UNIQUE (supervisor_id, operator_id)" in ddl and "CHECK (supervisor_id <> operator_id)" in ddl
    assert ddl.count("REFERENCES users (id)") == 4 and ddl.count("ON DELETE SET NULL") == 2
    assert all(len(c.name) <= 64 for c in T.__table__.constraints)
    assert len(T.__table__.indexes) == 2
    for idx in T.__table__.indexes:
        assert len(idx.name) <= 64 and "CREATE INDEX" in str(CreateIndex(idx).compile(dialect=dialect))


def test_relations(db):
    row = T(supervisor_id=2, operator_id=4, created_by_user_id=1, updated_by_user_id=1)
    db.add(row)
    db.commit()
    assert row.is_active and row.created_at and row.updated_at and row.id
    assert row.supervisor.id == 2 and row.operator.id == 4
    assert row.created_by.id == 1 and row.updated_by.id == 1


def test_multiple_supervisors(db):
    db.add_all([T(supervisor_id=a, operator_id=b) for a, b in ((2, 4), (3, 4), (3, 5))])
    db.commit()
    assert set(db.scalars(select(T.supervisor_id).where(T.operator_id == 4))) == {2, 3}
    assert set(db.scalars(select(T.operator_id).where(T.supervisor_id == 3))) == {4, 5}


@pytest.mark.parametrize("a,b", [(4, 4), (None, 4), (2, None), (99, 4), (2, 99)])
def test_bad_reference(db, a, b):
    db.add(T(supervisor_id=a, operator_id=b))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    assert db.scalar(select(func.count()).select_from(T)) == 0


@pytest.mark.parametrize("active", [True, False])
def test_unique_pair(db, active):
    db.add(T(supervisor_id=2, operator_id=4, is_active=active))
    db.commit()
    db.add(T(supervisor_id=2, operator_id=4))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    assert db.scalar(select(func.count()).select_from(T)) == 1


def test_reactivate(db):
    row = T(supervisor_id=2, operator_id=4, created_by_user_id=1)
    db.add(row)
    db.commit()
    original = (row.id, row.created_at)
    row.is_active = False
    row.updated_by_user_id = 1
    db.commit()
    assert db.scalar(select(T).where(T.is_active.is_(True))) is None
    row.is_active = True
    db.commit()
    assert (row.id, row.created_at) == original and row.updated_at >= row.created_at
    assert db.scalar(select(T).where(T.is_active.is_(True))) is row


def test_creator_removed(db):
    row = T(supervisor_id=2, operator_id=4, created_by_user_id=1, updated_by_user_id=1)
    db.add(row)
    db.commit()
    db.delete(db.get(User, 1))
    db.commit()
    assert row.created_by_user_id is None and row.updated_by_user_id is None
    assert row.operator_id == 4 and row.supervisor_id == 2


def test_indexes(db):
    indexes = inspect(db.bind).get_indexes("team_assignments")
    assert {tuple(i["column_names"]) for i in indexes} == {
        ("supervisor_id", "is_active", "id"),
        ("operator_id", "is_active", "id"),
    }
