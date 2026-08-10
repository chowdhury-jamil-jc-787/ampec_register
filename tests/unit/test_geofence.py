from app.core.config import settings
from app.core.exceptions import AppError
from app.services.geofence import haversine_distance_meters, verify_location


def test_haversine_same_point_is_zero() -> None:
    assert haversine_distance_meters(-33.8, 151.2, -33.8, 151.2) == 0


def test_geofence_accepts_nearby_location(monkeypatch) -> None:
    monkeypatch.setattr(settings, "geofence_enabled", True)
    monkeypatch.setattr(settings, "ampec_latitude", -33.800000)
    monkeypatch.setattr(settings, "ampec_longitude", 151.200000)
    monkeypatch.setattr(settings, "geofence_radius_meters", 200.0)
    monkeypatch.setattr(settings, "max_gps_accuracy_meters", 100.0)

    result = verify_location(-33.800100, 151.200100, 10)
    assert result.allowed is True
    assert result.distance_meters < 200


def test_geofence_rejects_location_outside_radius(monkeypatch) -> None:
    monkeypatch.setattr(settings, "geofence_enabled", True)
    monkeypatch.setattr(settings, "ampec_latitude", -33.800000)
    monkeypatch.setattr(settings, "ampec_longitude", 151.200000)
    monkeypatch.setattr(settings, "geofence_radius_meters", 200.0)
    monkeypatch.setattr(settings, "max_gps_accuracy_meters", 100.0)

    try:
        verify_location(-33.810000, 151.210000, 10)
    except AppError as exc:
        assert exc.code == "outside_geofence"
    else:
        raise AssertionError("Expected outside_geofence")
