"""ASGI entry point used by Uvicorn and local development."""

from app.main import app

__all__ = ["app"]
