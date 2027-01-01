"""Application configuration loaded from environment variables.

Production secrets live in ``.env`` on cPanel and are never stored in Git.
The settings object is cached once per worker process.
"""

from functools import lru_cache
from typing import Any

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ============================================================
    # Application
    # ============================================================

    app_name: str = "Ampec Register API"
    app_env: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    enable_docs: bool = True
    public_base_url: str = "https://register.ampecportal.com"

    # ============================================================
    # MySQL / MariaDB
    # ============================================================

    database_url: str | None = None
    db_host: str = "127.0.0.1"
    db_port: int = Field(default=3306, ge=1, le=65535)
    db_name: str = "ampec_register"
    db_user: str = "ampec_register"
    db_password: str = ""
    db_charset: str = "utf8mb4"

    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=100)
    db_pool_timeout_seconds: int = Field(default=30, ge=1, le=300)
    db_pool_recycle_seconds: int = Field(default=1800, ge=60, le=86400)

    # ============================================================
    # JWT
    # ============================================================

    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "ampec-register"
    jwt_audience: str = "ampec-register-clients"

    access_token_minutes: int = Field(default=15, ge=1, le=1440)
    refresh_token_days: int = Field(default=30, ge=1, le=365)
    guest_token_hours: int = Field(default=12, ge=1, le=168)

    # ============================================================
    # Geofence - AMPEC Office, Lidcombe, NSW, Australia
    # ============================================================

    geofence_enabled: bool = True

    # Estimated from the marked site map. Set verified coordinates in .env.
    ampec_latitude: float | None = Field(
        default=-33.844498,
        ge=-90,
        le=90,
    )

    ampec_longitude: float | None = Field(
        default=151.043185,
        ge=-180,
        le=180,
    )

    # Maximum distance from the designated office location.
    geofence_radius_meters: float = Field(
        default=25.0,
        gt=0,
        le=5000,
    )

    # Maximum acceptable GPS uncertainty reported by the device.
    max_gps_accuracy_meters: float | None = Field(
        default=30.0,
        gt=0,
        le=5000,
    )

    # ============================================================
    # Operator attendance
    # ============================================================

    # Set EARLY_CLOCK_IN_MINUTES=0 to open clock-in at the shift start.
    # Keep the window shorter than one day for the daily roster lookup.
    early_clock_in_minutes: int = Field(
        default=15,
        ge=0,
        lt=24 * 60,
    )

    # Set LATE_CLOCK_IN_MINUTES=0 to close clock-in at the scheduled finish.
    # This only extends eligibility, never the roster or paid shift duration.
    late_clock_in_minutes: int = Field(default=15, ge=0, lt=24 * 60)

    # ============================================================
    # Business Timezone / HTTP / Proxy
    # ============================================================

    # Attendance business-day decisions MUST use Sydney time.
    # Device timezone and development GPS location must not change
    # attendance business-day calculations.

    business_timezone: str = "Australia/Sydney"

    cors_origins: str = "*"

    trusted_hosts: str = (
        "register.ampecportal.com,"
        "localhost,"
        "127.0.0.1"
    )

    trust_proxy_headers: bool = False

    # ============================================================
    # Distributed Rate Limiting
    # ============================================================

    redis_url: str | None = None
    rate_limit_enabled: bool = True
    rate_limit_fail_open: bool = True

    login_rate_limit: int = Field(
        default=10,
        ge=1,
        le=10000,
    )

    login_rate_window_seconds: int = Field(
        default=60,
        ge=1,
        le=86400,
    )

    guest_register_rate_limit: int = Field(
        default=20,
        ge=1,
        le=10000,
    )

    guest_register_rate_window_seconds: int = Field(
        default=60,
        ge=1,
        le=86400,
    )

    # ============================================================
    # Pagination
    # ============================================================

    default_page_size: int = Field(
        default=50,
        ge=1,
        le=500,
    )

    max_page_size: int = Field(
        default=200,
        ge=1,
        le=1000,
    )

    # ============================================================
    # Validation
    # ============================================================

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret(cls, value: str) -> str:
        if len(value) < 32:
            raise ValueError(
                "JWT_SECRET_KEY must be at least 32 characters"
            )
        return value

    @model_validator(mode="after")
    def validate_geofence_coordinates(self) -> "Settings":
        if (
            self.geofence_enabled
            and (
                self.ampec_latitude is None
                or self.ampec_longitude is None
            )
        ):
            if self.app_env.lower() == "production":
                raise ValueError(
                    "AMPEC_LATITUDE and AMPEC_LONGITUDE are "
                    "required when geofencing is enabled"
                )

        return self

    # ============================================================
    # Parsed Configuration Helpers
    # ============================================================

    @property
    def cors_origin_list(self) -> list[str]:
        value = self.cors_origins.strip()

        if value == "*":
            return ["*"]

        return [
            item.strip()
            for item in value.split(",")
            if item.strip()
        ]

    @property
    def trusted_host_list(self) -> list[str]:
        value = self.trusted_hosts.strip()

        if value == "*":
            return ["*"]

        return [
            item.strip()
            for item in value.split(",")
            if item.strip()
        ]

    # ============================================================
    # Database URL
    # ============================================================

    def sqlalchemy_url(self) -> str | URL:
        """Build a safe SQLAlchemy database URL."""

        if self.database_url:
            return self.database_url

        return URL.create(
            drivername="mysql+pymysql",
            username=self.db_user,
            password=self.db_password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={
                "charset": self.db_charset,
            },
        )

    # ============================================================
    # Safe Diagnostics
    # ============================================================

    def safe_summary(self) -> dict[str, Any]:
        """Return non-secret settings suitable for startup logs."""

        return {
            "app_env": self.app_env,
            "api_v1_prefix": self.api_v1_prefix,
            "business_timezone": self.business_timezone,
            "early_clock_in_minutes": self.early_clock_in_minutes,
            "late_clock_in_minutes": self.late_clock_in_minutes,
            "geofence_enabled": self.geofence_enabled,
            "geofence_radius_meters": self.geofence_radius_meters,
            "max_gps_accuracy_meters": self.max_gps_accuracy_meters,
            "redis_enabled": bool(self.redis_url),
            "db_pool_size": self.db_pool_size,
            "db_max_overflow": self.db_max_overflow,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
