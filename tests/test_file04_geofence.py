import math
from datetime import time, date, datetime, timezone
from zoneinfo import ZoneInfo
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db.session import engine, SessionLocal
from app.db.base import Base
from app.core.config import settings
from app.core.security import create_access_token
from app.core.exceptions import AppError
from app.models import User, Shift, ShiftDayOverride, Attendance
from app.services import attendance
from app.services.geofence import EARTH_RADIUS_METERS, verify_location


@pytest.fixture(autouse=True)
def site(monkeypatch):
    monkeypatch.setattr(settings, "ampec_latitude", 0.0)
    monkeypatch.setattr(settings, "ampec_longitude", 0.0)
    monkeypatch.setattr(settings, "geofence_radius_meters", 30.0)
    monkeypatch.setattr(settings, "max_gps_accuracy_meters", 30.0)
    monkeypatch.setattr(settings, "geofence_enabled", True)


def north(m):
    return math.degrees(m / EARTH_RADIUS_METERS)


@pytest.mark.parametrize("dist", [0, 5, 29.999, 30, 30.001, 31, 100])
def test_distance(dist):
    if dist <= 30:
        r = verify_location(north(dist), 0, 30)
        assert r.allowed and r.distance_meters == pytest.approx(dist)
    else:
        with pytest.raises(AppError) as e:
            verify_location(north(dist), 0, 1)
        assert e.value.status_code == 403 and e.value.code == "outside_geofence"
        assert e.value.details["allowed_radius_meters"] == 30
        assert e.value.message == "You must be within 30m of the workplace."


@pytest.mark.parametrize("acc", [0, 5, 29.999, 30, 30.0001, 57, None])
def test_accuracy(acc):
    if acc is not None and acc <= 30:
        assert verify_location(north(5), 0, acc).allowed
    else:
        with pytest.raises(AppError) as e:
            verify_location(north(5), 0, acc)
        assert e.value.status_code == 422 and e.value.code == "gps_accuracy_too_low"
        assert e.value.message == "Location accuracy must be within 30m."
        assert e.value.details == dict(accuracy_meters=acc, max_accuracy_meters=30.0)


@pytest.mark.parametrize(
    "lat,lon", [(None, 0), (0, None), (math.nan, 0), (0, math.inf), (-91, 0), (91, 0), (0, -181), (0, 181)]
)
def test_invalid_location(lat, lon):
    with pytest.raises(AppError) as e:
        verify_location(lat, lon, 1)
    assert e.value.code == "invalid_location"


@pytest.mark.parametrize("acc", [math.inf, math.nan, -1])
def test_invalid_accuracy(acc):
    with pytest.raises(AppError) as e:
        verify_location(0, 0, acc)
    assert e.value.code == "gps_accuracy_too_low"


@pytest.mark.parametrize(
    "key,value",
    [
        ("ampec_latitude", None),
        ("ampec_longitude", None),
        ("ampec_latitude", math.nan),
        ("ampec_longitude", 182),
        ("geofence_radius_meters", math.inf),
        ("geofence_radius_meters", 0),
        ("max_gps_accuracy_meters", math.nan),
        ("max_gps_accuracy_meters", -1),
    ],
)
def test_config(key, value, monkeypatch):
    monkeypatch.setattr(settings, key, value)
    with pytest.raises(AppError) as e:
        verify_location(0, 0, 1)
    assert e.value.status_code == 503 and e.value.code == "geofence_not_configured"


def test_distinct_limits(monkeypatch):
    monkeypatch.setattr(settings, "max_gps_accuracy_meters", 12.5)
    assert verify_location(north(28), 0, 11).allowed
    with pytest.raises(AppError) as e:
        verify_location(0, 0, 15)
    assert "within 12.5m." in e.value.message
    monkeypatch.setattr(settings, "max_gps_accuracy_meters", None)
    assert verify_location(north(10), 0, None).allowed
    with pytest.raises(AppError) as e:
        verify_location(north(31), 0, None)
    assert e.value.code == "outside_geofence"
    monkeypatch.setattr(settings, "geofence_enabled", False)
    assert verify_location(north(40), 0, None).allowed


@pytest.mark.parametrize("group", ["attendance", "guests"])
def test_check_in_out(group, monkeypatch):
    assert engine.dialect.name == "sqlite" and engine.url.database == ":memory:"
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    day = date(2026, 12, 21)
    now = datetime(2026, 12, 21, 9, tzinfo=ZoneInfo("Australia/Sydney")).astimezone(timezone.utc).replace(tzinfo=None)
    monkeypatch.setattr(attendance, "utc_now", lambda: now)
    with TestClient(app) as client:
        if group == "guests":
            r = client.post(
                "/api/v1/guests/register", json=dict(full_name="Visitor", company_name="Testing", reason="Meeting")
            )
            assert r.status_code == 200
            token = r.json()["guest_token"]
        else:
            with SessionLocal() as db:
                db.add(
                    User(
                        id=3,
                        username="opr",
                        full_name="Test",
                        role="operator",
                        employee_no="O3",
                        is_active=True,
                        password_hash="unused",
                    )
                )
                db.add(Shift(id=1, name="Morning", start_time=time(6), end_time=time(14)))
                db.add(ShiftDayOverride(user_id=3, override_date=day, override_type="on", shift_id=1))
                db.commit()
            token = create_access_token(3, "operator")[0]
        for route in ("check-in", "check-out"):

            def submit(m, acc):
                return client.post(
                    "/api/v1/" + group + "/" + route,
                    headers={"Authorization": "Bearer " + token},
                    json={"latitude": north(m), "longitude": 0, "accuracy": acc},
                )

            bad = submit(5, 57)
            assert bad.status_code == 422 and bad.json()["error"]["message"] == "Location accuracy must be within 30m."
            far = submit(35, 4)
            assert (
                far.status_code == 403 and far.json()["error"]["message"] == "You must be within 30m of the workplace."
            )
            good = submit(5 if route == "check-in" else 30, 10)
            assert good.status_code == 200 and good.json()["distance_from_site_meters"] == (
                5 if route == "check-in" else 30
            )
    Base.metadata.drop_all(engine)
