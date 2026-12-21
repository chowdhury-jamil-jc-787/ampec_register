from app.main import app
from app.api.v1.router import router
from app.api.v1.endpoints import shifts
from fastapi import FastAPI
import warnings


def test_roster_routes():
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message="Duplicate Operation ID.*")
        paths = app.openapi()["paths"]
    assert paths["/api/v1/shift-roster/me"]["get"]["tags"] == ["Operator Roster"]
    assert "/api/v1/admin/shift-roster/me" not in paths
    assert "/api/v1/shift-roster" not in paths
    assert "get" in paths["/api/v1/admin/shift-roster"]


def test_preserve_management():
    original = FastAPI()
    original.include_router(shifts.router, prefix="/api/v1/admin")
    paths = app.openapi()["paths"]
    ops = [(path, method) for path, ops in original.openapi()["paths"].items() for method in ops]
    assert len(ops) == 16
    assert all(method in paths[path] for path, method in ops)
