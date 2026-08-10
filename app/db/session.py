"""Database engine and request-scoped SQLAlchemy sessions."""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings


def _engine_kwargs() -> dict[str, object]:
    # SQLite is used only by CI/tests and does not support QueuePool arguments
    # in exactly the same way as MySQL.
    if settings.database_url and settings.database_url.startswith("sqlite"):
        options: dict[str, object] = {"connect_args": {"check_same_thread": False}}
        if ":memory:" in settings.database_url:
            # Share one in-memory connection across TestClient worker threads.
            options["poolclass"] = StaticPool
        return options
    return {
        "pool_pre_ping": True,
        "pool_recycle": settings.db_pool_recycle_seconds,
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout_seconds,
        "pool_use_lifo": True,
    }


engine: Engine = create_engine(settings.sqlalchemy_url(), **_engine_kwargs())
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


def get_db() -> Generator[Session, None, None]:
    """Provide one SQLAlchemy Session per API request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
