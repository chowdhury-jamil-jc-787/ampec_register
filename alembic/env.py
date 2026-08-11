"""Alembic migration environment for Ampec Register.

This module configures Alembic to use the same SQLAlchemy engine
as the main FastAPI application.

Why:
- Keeps application and migration database configuration identical.
- Avoids rebuilding database URLs manually.
- Correctly handles passwords containing special characters.
- Prevents Alembic and FastAPI from connecting with different credentials.
"""

from logging.config import fileConfig

from alembic import context

# Import the SQLAlchemy metadata containing all application models.
from app.db.base import Base

# Reuse the exact production/development engine used by FastAPI.
from app.db.session import engine

# Import models so SQLAlchemy registers every table with Base.metadata.
import app.models  # noqa: F401


# Alembic Config object.
config = context.config


# Configure Python logging from alembic.ini when available.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)


# Alembic uses this metadata when creating/comparing migrations.
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """
    Run migrations without opening a live database connection.

    Alembics generates SQL statements using the application's
    configured database URL.
    """

    context.configure(
        url=engine.url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """
    Run migrations using a live database connection.

    The application's existing SQLAlchemy engine is reused here,
    guaranteeing that Alembic uses exactly the same database
    credentials and connection settings as FastAPI.
    """

    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()