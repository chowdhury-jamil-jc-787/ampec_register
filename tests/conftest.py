"""Test environment must be configured before application modules are imported."""

import os


os.environ["APP_ENV"] = "testing"
os.environ["REDIS_URL"] = ""
# Several fixtures drop and recreate tables. Never inherit a deployment URL.
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ.setdefault(
    "JWT_SECRET_KEY",
    "test-only-secret-key-that-is-longer-than-32-characters",
)
os.environ.setdefault("GEOFENCE_ENABLED", "false")
os.environ.setdefault("TRUSTED_HOSTS", "*")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")

# Attendance business-day calculations must remain consistent with
# production, including Missing Clock Out rollover behaviour.
os.environ.setdefault(
    "BUSINESS_TIMEZONE",
    "Australia/Sydney",
)