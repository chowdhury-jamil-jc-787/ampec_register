import pytest
from pydantic import ValidationError
from app.core.config import Settings, settings
from app.services import attendance, geofence


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for k in ("EARLY_CLOCK_IN_MINUTES", "GEOFENCE_RADIUS_METERS", "MAX_GPS_ACCURACY_METERS"):
        monkeypatch.delenv(k, raising=False)


def test_defaults():
    cfg = Settings(_env_file=None)
    assert (cfg.geofence_radius_meters, cfg.max_gps_accuracy_meters, cfg.early_clock_in_minutes) == (30.0, 30.0, 15)
    assert cfg.business_timezone == "Australia/Sydney"
    assert cfg.access_token_minutes == 15
    assert cfg.safe_summary()["early_clock_in_minutes"] == 15
    assert not {"db_password", "jwt_secret_key", "redis_url", "database_url"} & cfg.safe_summary().keys()


@pytest.mark.parametrize(
    "key,bad",
    [
        ("early_clock_in_minutes", -1),
        ("early_clock_in_minutes", 1440),
        ("early_clock_in_minutes", "half"),
        ("early_clock_in_minutes", 1.5),
        ("geofence_radius_meters", 0),
        ("max_gps_accuracy_meters", -1),
    ],
)
def test_invalid(key, bad):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{key: bad})


def test_dotenv(tmp_path, monkeypatch):
    filename = tmp_path / ".env"
    filename.write_text("GEOFENCE_RADIUS_METERS=15\nMAX_GPS_ACCURACY_METERS=15\nEARLY_CLOCK_IN_MINUTES=5\n")
    cfg = Settings(_env_file=filename)
    assert (cfg.geofence_radius_meters, cfg.max_gps_accuracy_meters, cfg.early_clock_in_minutes) == (15.0, 15.0, 5)
    monkeypatch.setenv("EARLY_CLOCK_IN_MINUTES", "0")
    assert Settings(_env_file=filename).early_clock_in_minutes == 0


def test_startup_geofence(monkeypatch):
    cfg = Settings(_env_file=None, geofence_enabled=True)
    monkeypatch.setattr(geofence, "settings", cfg)
    assert geofence.verify_location(cfg.ampec_latitude + 0.0002, cfg.ampec_longitude, 30).allowed
    with pytest.raises(geofence.AppError, match="within 30m"):
        geofence.verify_location(cfg.ampec_latitude, cfg.ampec_longitude, 57)
    with pytest.raises(geofence.AppError, match="within 30m"):
        geofence.verify_location(cfg.ampec_latitude + 0.0004, cfg.ampec_longitude, 17)
