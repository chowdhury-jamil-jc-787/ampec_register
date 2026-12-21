import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session
from app.api.v1.endpoints import shifts
from app.api.v1.router import router
from app.db.base import Base
from app.db.session import get_db
from app.core.exceptions import register_exception_handlers
from app.core.security import create_access_token
from app.models import User, TeamAssignment
from test_shifts_file16 import grant

me = "/api/v1/shift-roster/me"
base = "/api/v1/admin/"
week = "2099-09-07"


@pytest.fixture
def client():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    auth = {}
    with Session(engine, expire_on_commit=False) as db:
        for i, role in enumerate(["admin", "employee", "employee", "operator", "operator", "operator", "employee"], 1):
            db.add(
                User(
                    id=i,
                    username=f"user{i}",
                    employee_no=f"NO{i}",
                    full_name=f"Person {i}",
                    role=role,
                    access_page="admin",
                    is_active=i != 6,
                    password_hash="unused",
                )
            )
            auth[i] = {"Authorization": "Bearer " + create_access_token(i, role)[0]}
        db.flush()
        for sup, op in [(2, 4), (3, 5)]:
            db.add(TeamAssignment(supervisor_id=sup, operator_id=op, is_active=True))
        for code in shifts.PermissionCode:
            if code.value.startswith("shift"):
                grant(db, code.value)
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(router, prefix="/api/v1")

    def session():
        with Session(engine, expire_on_commit=False, autoflush=False) as db:
            yield db

    app.dependency_overrides[get_db] = session
    with TestClient(app) as c:
        yield c, auth
    engine.dispose()


@pytest.mark.parametrize("i,code", [(1, 403), (2, 403), (3, 403), (4, 200), (5, 200), (6, 401), (None, 401)])
def test_personal(client, i, code):
    c, h = client
    r = c.get(me, headers=h.get(i, {}), params={"user_id": 5, "week_start": "2099-09-10"})
    assert r.status_code == code, r.text
    if code == 200:
        assert r.headers["cache-control"] == "private, no-store"
        assert r.json()["week_start"] == week
        ops = r.json()["operators"]
        assert [o["user_id"] for o in ops] == [i] and len(ops[0]["days"]) == 7
        assert all(day["status"] == "off" for day in ops[0]["days"])


@pytest.mark.parametrize("i,ids", [(1, [4, 5]), (2, [4]), (3, [5]), (7, [])])
def test_team(client, i, ids):
    c, h = client
    r = c.get(base + "shift-roster", headers=h[i], params={"week_start": week})
    assert r.status_code == 200, r.text
    assert [o["user_id"] for o in r.json()["operators"]] == ids


@pytest.mark.parametrize("path", ["shift-roster", "shifts", "shift-assignments", "shift-overrides"])
def test_operator_block(client, path):
    c, h = client
    assert c.get(base + path, headers=h[4], params={"week_start": week}).status_code == 403


def test_default(client):
    c, h = client
    assert c.get(me, headers=h[4]).status_code == 200
    assert c.get(me, headers=h[4], params={"week_start": "bad"}).status_code == 422
    assert c.get(me, headers=h[4], params={"week_start": "9999-12-31"}).status_code == 422
    assert [x["name"] for x in c.get("/openapi.json").json()["paths"][me]["get"]["parameters"]] == ["week_start"]


def test_roundtrip(client):
    c, h = client
    shift = {"start_time": "22:00:00", "end_time": "06:00:00"}
    for i in (1, 4):
        assert c.post(base + "shifts", headers=h[i], json=shift).status_code == 403

    def create(path, body):
        r = c.post(base + path, headers=h[2], json=body)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    sid = create("shifts", shift)
    aid = create("shift-assignments", dict(user_id=4, shift_id=sid, effective_from=week, monday_on=True))

    def monday():
        return c.get(me, headers=h[4], params={"week_start": week}).json()["operators"][0]["days"][0]

    assert monday()["start_time"] == "22:00:00"
    oid = create("shift-overrides", dict(user_id=4, override_date=week, override_type="off"))
    assert monday()["status"] == "off"
    for path, key in [("shifts", sid), ("shift-assignments", aid), ("shift-overrides", oid)]:
        url = base + path
        for i in (1, 2):
            assert [row["id"] for row in c.get(url, headers=h[i]).json()["items"]] == [key]
            assert c.get(f"{url}/{key}", headers=h[i]).json()["id"] == key
        if path != "shifts":
            assert c.get(url, headers=h[3], params={"user_id": 4}).json()["items"] == []
            assert c.get(f"{url}/{key}", headers=h[3]).status_code == 404
            assert c.delete(f"{url}/{key}", headers=h[3]).status_code == 404
        assert c.delete(f"{url}/{key}", headers=h[1]).status_code == 403
    assert c.delete(base + f"shift-overrides/{oid}", headers=h[2]).status_code == 204
    assert monday()["status"] == "on"
    assert c.delete(base + f"shift-assignments/{aid}", headers=h[2]).status_code == 204
    assert monday()["status"] == "off"
    assert c.delete(base + f"shifts/{sid}", headers=h[2]).status_code == 204
