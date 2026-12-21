from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.core.config import settings
from app.core.security import create_access_token, create_guest_token
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models.user import User
from app.models.attendance import Attendance
from app.core.time import utc_now
from app.services import attendance as service

root = "/api/v1/attendance"
loc = {"latitude": -33.88, "longitude": 151.04, "accuracy": 8.0}
today = datetime.now(ZoneInfo(settings.business_timezone)).date()
endpoints = [
    ("get", "/status"),
    ("post", "/check-in"),
    ("post", "/check-out"),
    ("get", "/history"),
    ("get", f"/history/{today}"),
]


def headers(user):
    if user == "guest":
        token = create_guest_token(1)[0]
    elif user is None:
        return {}
    else:
        token = create_access_token(user, "operator" if user in (1, 2) else "employee")[0]
    return {"Authorization": "Bearer " + token}


@pytest.fixture()
def client():
    assert engine.dialect.name == "sqlite" and engine.url.database == ":memory:"
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        for i, role in enumerate(["admin", "employee", "operator", "operator", "operator"], 1):
            db.add(
                User(
                    id=i,
                    username="u" + str(i),
                    employee_no=str(i),
                    full_name="User " + str(i),
                    role=role,
                    password_hash="unused",
                    is_active=i != 5,
                )
            )
        from app.models import Shift, ShiftAssignment
        from datetime import time

        db.add(Shift(id=1, name="Day", start_time=time(0), end_time=time(23, 59, 59)))
        db.add(
            ShiftAssignment(
                user_id=3,
                shift_id=1,
                effective_from=today - timedelta(days=2),
                monday_on=True,
                tuesday_on=True,
                wednesday_on=True,
                thursday_on=True,
                friday_on=True,
                saturday_on=True,
                sunday_on=True,
            )
        )
        db.commit()
    with TestClient(app) as c:
        yield c
    Base.metadata.drop_all(engine)


@pytest.mark.parametrize("method,path", endpoints)
@pytest.mark.parametrize("actor,expected", [(1, 403), (2, 403), (5, 401), (None, 401), ("guest", 401)])
def test_blocked(client, actor, expected, method, path):
    r = client.request(method, root + path, headers=headers(actor), **({"json": loc} if method == "post" else {}))
    assert r.status_code == expected
    if expected == 403:
        assert r.json()["error"]["code"] == "insufficient_permissions"
    with SessionLocal() as db:
        assert db.query(Attendance).count() == 0


def test_personal_flow(client):
    auth = headers(3)
    assert client.get(root + "/status", headers=auth).json()["checked_in"] is False
    r = client.post(root + "/check-in", headers=auth, json=loc)
    assert r.status_code == 200
    record = r.json()["attendance"]
    assert record["user_id"] == 3
    assert client.post(root + "/check-in", headers=auth, json=loc).status_code == 409
    assert client.get(root + "/status", headers=auth).json()["active_attendance"]["id"] == record["id"]
    other = headers(4)
    assert client.get(root + "/status?user_id=3", headers=other).json()["checked_in"] is False
    assert client.get(root + "/history?user_id=3", headers=other).json()["items"] == []
    assert client.get(root + f"/history/{today}?user_id=3", headers=other).json()["sessions"] == []
    assert client.post(root + "/check-out", headers=other, json=loc).status_code == 409
    assert client.post(root + "/check-out", headers=auth, json=loc).json()["attendance"]["id"] == record["id"]
    assert client.get(root + "/status", headers=auth).json()["checked_in"] is False
    assert client.get(root + "/history", headers=auth).json()["items"][0]["completed_session_count"] == 1
    assert client.get(root + f"/history/{today}", headers=auth).json()["sessions"][0]["status"] == "checked_out"


def test_rollover_and_cursor(client, monkeypatch):
    auth = headers(3)
    old = utc_now() - timedelta(days=1)
    with monkeypatch.context() as m:
        m.setattr(service, "utc_now", lambda: old)
        assert client.post(root + "/check-in", headers=auth, json=loc).status_code == 200
    assert client.get(root + "/status", headers=auth).json()["checked_in"] is False
    assert client.post(root + "/check-in", headers=auth, json=loc).status_code == 200
    page = client.get(root + "/history?limit=1", headers=auth).json()
    assert page["has_more"] and page["next_before_date"] == str(today)
    last = client.get(root + "/history?limit=1&before_date=" + page["next_before_date"], headers=auth).json()
    assert not last["has_more"] and last["items"][0]["missing_clock_out_count"] == 1
    assert last["items"][0]["total_worked_seconds"] == 0


def test_validation(client):
    h = headers(3)
    assert client.get(root + "/history?limit=0", headers=h).status_code == 422
    assert client.get(root + "/history?limit=101", headers=h).status_code == 422
    assert client.post(root + "/check-in", headers=h, json={**loc, "latitude": 99}).status_code == 422
    assert client.get(root + "/history/invalid-date", headers=h).status_code == 422
