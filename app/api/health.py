"""Unversioned liveness/readiness endpoints for monitoring and deployment."""

from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import DBSession
from app.core.config import settings
from app.core.exceptions import AppError

router = APIRouter(tags=["Health"])


@router.get("/")
def root() -> dict[str, object]:
    return {
        "success": True,
        "project": "Ampec Register",
        "service": settings.app_name,
        "environment": settings.app_env,
        "api_version": "v1",
    }


@router.get("/health/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
def readiness(db: DBSession) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise AppError(503, "database_unavailable", "Database is not ready") from exc
    return {"status": "ready", "database": "ok"}


# Backward-compatible short health endpoint used by the current cPanel smoke test.
@router.get("/health")
def health(db: DBSession) -> dict[str, str]:
    return readiness(db)
