"""FastAPI application factory and middleware/router registration."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.health import router as health_router
from app.api.v1.router import router as api_v1_router
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware

configure_logging(settings.debug)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info(
        "ampec_register_starting",
        extra={
            "request_id": "startup"
        },
    )

    logger.info(
        "runtime_settings=%s",
        settings.safe_summary(),
        extra={
            "request_id": "startup"
        },
    )

    yield

    logger.info(
        "ampec_register_stopping",
        extra={
            "request_id": "shutdown"
        },
    )


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "Employee time and guest monitoring API for Ampec."
    ),
    docs_url=(
        "/docs"
        if settings.enable_docs
        else None
    ),
    redoc_url=(
        "/redoc"
        if settings.enable_docs
        else None
    ),
    openapi_url=(
        "/openapi.json"
        if settings.enable_docs
        else None
    ),
    lifespan=lifespan,
)

# ================================================================
# Middleware
# ================================================================

# RequestContextMiddleware is pure ASGI and intentionally lightweight
# because every API request passes through it.
app.add_middleware(
    RequestContextMiddleware
)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=(
        settings.trusted_host_list
    ),
)

# ================================================================
# CORS
#
# Browser clients send an OPTIONS preflight request before certain
# cross-origin API calls.
#
# This is especially important for:
#
#     PATCH
#     DELETE
#
# Example:
#
#     OPTIONS /api/v1/admin/shifts/6
#
#     Access-Control-Request-Method: DELETE
#
# DELETE must therefore be included in allow_methods. Otherwise
# Starlette CORSMiddleware rejects the preflight request with:
#
#     400 Bad Request
#
# before the actual DELETE request ever reaches the FastAPI endpoint.
# ================================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=(
        settings.cors_origin_list
    ),
    allow_credentials=(
        settings.cors_origin_list
        != ["*"]
    ),
    allow_methods=[
        "GET",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
        "OPTIONS",
    ],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Request-ID",
    ],
)

# ================================================================
# Exception Handlers
# ================================================================

register_exception_handlers(
    app
)

# ================================================================
# Routers
# ================================================================

app.include_router(
    health_router
)

app.include_router(
    api_v1_router,
    prefix=settings.api_v1_prefix,
)