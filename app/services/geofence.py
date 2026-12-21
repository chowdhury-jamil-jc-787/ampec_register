"""Server-side geofence verification.

The client may show distance for UX, but this service is the authoritative
security/business decision for attendance and guest check-in/out.
"""

import math
from dataclasses import dataclass

from app.core.config import settings
from app.core.exceptions import AppError

EARTH_RADIUS_METERS = 6_371_000.0


@dataclass(frozen=True, slots=True)
class GeofenceResult:
    allowed: bool
    distance_meters: float


def haversine_distance_meters(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1)
        * math.cos(phi2)
        * math.sin(delta_lambda / 2) ** 2
    )

    # Protect against floating-point calculation errors.
    a = max(0.0, min(1.0, a))

    return (
        EARTH_RADIUS_METERS
        * 2
        * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    )


def _valid_coordinates(latitude: float | None, longitude: float | None) -> bool:
    """Validate the configured site and the reported GPS fix identically."""
    return (
        latitude is not None
        and longitude is not None
        and math.isfinite(latitude)
        and math.isfinite(longitude)
        and -90 <= latitude <= 90
        and -180 <= longitude <= 180
    )


def _metres(value: float) -> str:
    """Display whole metres without losing fractional limits."""
    return f"{str(value).removesuffix('.0')}m"


def verify_location(
    latitude: float,
    longitude: float,
    accuracy: float | None,
) -> GeofenceResult:
    """Check the submitted fix against separate accuracy and distance limits."""
    if not settings.geofence_enabled:
        return GeofenceResult(allowed=True, distance_meters=0.0)

    site_latitude = settings.ampec_latitude
    site_longitude = settings.ampec_longitude
    radius = settings.geofence_radius_meters
    max_accuracy = settings.max_gps_accuracy_meters

    # Reject invalid site settings before calculating a distance.
    if (
        site_latitude is None
        or site_longitude is None
        or not _valid_coordinates(site_latitude, site_longitude)
        or not math.isfinite(radius)
        or radius <= 0
        or (
            max_accuracy is not None
            and (not math.isfinite(max_accuracy) or max_accuracy <= 0)
        )
    ):
        raise AppError(
            503,
            "geofence_not_configured",
            "Site geofence is not configured.",
        )

    if not _valid_coordinates(latitude, longitude):
        raise AppError(
            422,
            "invalid_location",
            "A valid GPS location is required.",
        )

    if accuracy is not None and (not math.isfinite(accuracy) or accuracy < 0):
        raise AppError(
            422,
            "gps_accuracy_too_low",
            "Invalid GPS accuracy.",
        )

    # A missing accuracy is permitted only when this check is disabled.
    if max_accuracy is not None and (accuracy is None or accuracy > max_accuracy):
        raise AppError(
            422,
            "gps_accuracy_too_low",
            f"Location accuracy must be within {_metres(max_accuracy)}.",
            {
                "accuracy_meters": accuracy,
                "max_accuracy_meters": max_accuracy,
            },
        )

    distance = haversine_distance_meters(
        latitude,
        longitude,
        site_latitude,
        site_longitude,
    )

    # Compare the complete distance. Only the display value is rounded.
    if distance > radius:
        raise AppError(
            403,
            "outside_geofence",
            f"You must be within {_metres(radius)} of the workplace.",
            {
                "distance_meters": round(distance, 2),
                "allowed_radius_meters": radius,
            },
        )

    return GeofenceResult(allowed=True, distance_meters=distance)
