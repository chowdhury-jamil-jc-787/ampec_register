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


def haversine_distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    a = math.sin(delta_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    return EARTH_RADIUS_METERS * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def verify_location(latitude: float, longitude: float, accuracy: float | None) -> GeofenceResult:
    if not settings.geofence_enabled:
        return GeofenceResult(allowed=True, distance_meters=0.0)

    if settings.ampec_latitude is None or settings.ampec_longitude is None:
        raise AppError(503, "geofence_not_configured", "Site geofence is not configured")

    if settings.max_gps_accuracy_meters is not None and accuracy is not None and accuracy > settings.max_gps_accuracy_meters:
        raise AppError(
            422,
            "gps_accuracy_too_low",
            f"Location accuracy must be {settings.max_gps_accuracy_meters:.0f} metres or better",
            {"accuracy_meters": accuracy},
        )

    distance = haversine_distance_meters(
        latitude,
        longitude,
        settings.ampec_latitude,
        settings.ampec_longitude,
    )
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
    return GeofenceResult(allowed=True, distance_meters=distance)
