"""Reusable fixed-window rate limiter.

Redis is used when configured so limits are shared across workers/servers.
A bounded in-memory fallback is provided for local development only.
"""

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from fastapi import Request

from app.core.config import settings
from app.core.exceptions import AppError
from app.utils.client_ip import get_client_ip

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class _LocalBucket:
    count: int
    expires_at: float


class RateLimiter:
    def __init__(self) -> None:
        self._redis: Any | None = None
        self._local: dict[str, _LocalBucket] = {}
        self._lock = threading.Lock()
        if settings.redis_url:
            # Lazy import keeps Redis optional on simple cPanel deployments.
            from redis import Redis

            self._redis = Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_timeout=2,
                socket_connect_timeout=2,
            )

    def enforce(self, *, key: str, limit: int, window_seconds: int) -> None:
        if not settings.rate_limit_enabled:
            return
        if self._redis is not None:
            try:
                self._enforce_redis(key=key, limit=limit, window_seconds=window_seconds)
                return
            except Exception:  # Redis/network failure; behavior controlled by setting below.
                logger.exception("Redis rate limiter unavailable")
                if not settings.rate_limit_fail_open:
                    raise AppError(503, "rate_limiter_unavailable", "Rate limiter is temporarily unavailable")
        self._enforce_local(key=key, limit=limit, window_seconds=window_seconds)

    def _enforce_redis(self, *, key: str, limit: int, window_seconds: int) -> None:
        redis_key = f"ampec-register:rate:{key}"
        with self._redis.pipeline() as pipe:
            pipe.incr(redis_key)
            pipe.ttl(redis_key)
            count, ttl = pipe.execute()
        if ttl == -1:
            self._redis.expire(redis_key, window_seconds)
        if int(count) > limit:
            raise AppError(429, "rate_limit_exceeded", "Too many requests. Please try again later")

    def _enforce_local(self, *, key: str, limit: int, window_seconds: int) -> None:
        now = time.monotonic()
        with self._lock:
            # Prevent unbounded growth in development/fallback mode.
            if len(self._local) > 10_000:
                self._local = {k: v for k, v in self._local.items() if v.expires_at > now}
            bucket = self._local.get(key)
            if bucket is None or bucket.expires_at <= now:
                self._local[key] = _LocalBucket(count=1, expires_at=now + window_seconds)
                return
            bucket.count += 1
            if bucket.count > limit:
                raise AppError(429, "rate_limit_exceeded", "Too many requests. Please try again later")


rate_limiter = RateLimiter()


def enforce_login_rate_limit(request: Request) -> None:
    identity = get_client_ip(request) or "unknown"
    rate_limiter.enforce(
        key=f"login:{identity}",
        limit=settings.login_rate_limit,
        window_seconds=settings.login_rate_window_seconds,
    )


def enforce_guest_register_rate_limit(request: Request) -> None:
    identity = get_client_ip(request) or "unknown"
    rate_limiter.enforce(
        key=f"guest-register:{identity}",
        limit=settings.guest_register_rate_limit,
        window_seconds=settings.guest_register_rate_window_seconds,
    )
