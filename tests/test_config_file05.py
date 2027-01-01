import math

import pytest
from pydantic import ValidationError
from app.core.config import Settings
from app.services import geofence


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for k in (
        "EARLY_CLOCK_IN_MINUTES", "LATE_CLOCK_IN_MINUTES", "GEOFENCE_RADIUS_METERS",
        "MAX_GPS_ACCURACY_METERS", "AMPEC_LATITUDE", "AMPEC_LONGITUDE",
    ):
        monkeypatch.delenv(k, raising=False)


def test_defaults():
    cfg = Settings(_env_file=None)
    assert (cfg.geofence_radius_meters, cfg.max_gps_accuracy_meters) == (25.0, 30.0)
    assert (cfg.early_clock_in_minutes, cfg.late_clock_in_minutes) == (15, 15)
    assert (cfg.ampec_latitude, cfg.ampec_longitude) == (-33.844498, 151.043185)
    assert cfg.business_timezone == "Australia/Sydney"
    assert cfg.access_token_minutes == 15
    assert cfg.safe_summary()["early_clock_in_minutes"] == 15
    assert cfg.safe_summary()["late_clock_in_minutes"] == 15
    assert not {"db_password", "jwt_secret_key", "redis_url", "database_url"} & cfg.safe_summary().keys()


@pytest.mark.parametrize(
    "key,bad",
    [
        ("early_clock_in_minutes", -1),
        ("early_clock_in_minutes", 1440),
        ("early_clock_in_minutes", "half"),
        ("early_clock_in_minutes", 1.5),
        ("late_clock_in_minutes", -1),
        ("late_clock_in_minutes", 1440),
        ("late_clock_in_minutes", "half"),
        ("late_clock_in_minutes", 1.5),
        ("geofence_radius_meters", 0),
        ("max_gps_accuracy_meters", -1),
    ],
)
def test_invalid(key, bad):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{key: bad})


def test_dotenv(tmp_path, monkeypatch):
    filename = tmp_path / ".env"
    filename.write_text(
        "GEOFENCE_RADIUS_METERS=15\nMAX_GPS_ACCURACY_METERS=15\nEARLY_CLOCK_IN_MINUTES=5\n"
        "LATE_CLOCK_IN_MINUTES=7\nAMPEC_LATITUDE=-33.9\nAMPEC_LONGITUDE=151.1\n"
    )
    cfg = Settings(_env_file=filename)
    assert (cfg.geofence_radius_meters, cfg.max_gps_accuracy_meters, cfg.early_clock_in_minutes) == (15.0, 15.0, 5)
    assert cfg.late_clock_in_minutes == 7
    assert (cfg.ampec_latitude, cfg.ampec_longitude) == (-33.9, 151.1)
    monkeypatch.setenv("EARLY_CLOCK_IN_MINUTES", "0")
    monkeypatch.setenv("LATE_CLOCK_IN_MINUTES", "0")
    assert Settings(_env_file=filename).early_clock_in_minutes == 0
    assert Settings(_env_file=filename).late_clock_in_minutes == 0


def test_startup_geofence(monkeypatch):
    cfg = Settings(_env_file=None, geofence_enabled=True)
    monkeypatch.setattr(geofence, "settings", cfg)
    assert geofence.verify_location(cfg.ampec_latitude + 0.0002, cfg.ampec_longitude, 30).allowed
    with pytest.raises(geofence.AppError, match="within 30m"):
        geofence.verify_location(cfg.ampec_latitude, cfg.ampec_longitude, 57)
    with pytest.raises(geofence.AppError, match="within 25m"):
        geofence.verify_location(cfg.ampec_latitude + 0.0004, cfg.ampec_longitude, 17)


def test_site_boundary_and_accuracy_are_independent(monkeypatch):
    cfg = Settings(_env_file=None, geofence_enabled=True)
    monkeypatch.setattr(geofence, "settings", cfg)
    for metres in (0.0, 24.99, 25.01, 29.0):
        lat = cfg.ampec_latitude + math.degrees(metres / geofence.EARTH_RADIUS_METERS)
        if metres <= 25:
            assert geofence.verify_location(lat, cfg.ampec_longitude, 30).allowed
        else:
            with pytest.raises(geofence.AppError) as error:
                geofence.verify_location(lat, cfg.ampec_longitude, 5)
            assert error.value.code == "outside_geofence"
    # Avoid floating-point conversion error when checking exact equality.
    monkeypatch.setattr(geofence, "haversine_distance_meters", lambda *args: 25.0)
    assert geofence.verify_location(cfg.ampec_latitude, cfg.ampec_longitude, 30).allowed
