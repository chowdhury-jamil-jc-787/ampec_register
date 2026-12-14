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


def verify_location(
    latitude: float,
    longitude: float,
    accuracy: float | None,
) -> GeofenceResult:

    # Preserve explicitly disabled geofence behaviour.
    if not settings.geofence_enabled:
        return GeofenceResult(
            allowed=True,
            distance_meters=0.0,
        )

    # Verify that the office location is configured.
    if (
        settings.ampec_latitude is None
        or settings.ampec_longitude is None
    ):
        raise AppError(
            503,
            "geofence_not_configured",
            "Site geofence is not configured",
        )

    # Reject missing, invalid or non-finite GPS coordinates.
    if (
        latitude is None
        or longitude is None
        or not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        raise AppError(
            422,
            "invalid_location",
            "Valid GPS latitude and longitude are required",
        )

    max_accuracy = settings.max_gps_accuracy_meters

    # Reject invalid GPS accuracy values.
    if accuracy is not None and (
        not math.isfinite(accuracy)
        or accuracy < 0
    ):
        raise AppError(
            422,
            "gps_accuracy_too_low",
            "GPS accuracy must be a valid non-negative number",
        )

    # Reject missing or insufficient GPS accuracy.
    if max_accuracy is not None and (
        accuracy is None
        or accuracy > max_accuracy
    ):
        raise AppError(
            422,
            "gps_accuracy_too_low",
            f"Location accuracy must be {max_accuracy:.0f} metres or better",
            {
                "accuracy_meters": accuracy,
            },
        )

    # Calculate the actual distance from the configured office location.
    distance = haversine_distance_meters(
        latitude,
        longitude,
        settings.ampec_latitude,
        settings.ampec_longitude,
    )

    # Enforce the configured radius before rounding the distance.
    if distance > settings.geofence_radius_meters:
        raise AppError(
            403,
            "outside_geofence",
            "You must be on-site to perform this action",
            {
                "distance_meters": round(distance, 2),
                "allowed_radius_meters": settings.geofence_radius_meters,
            },
        )

    return GeofenceResult(
        allowed=True,
        distance_meters=distance,
    )