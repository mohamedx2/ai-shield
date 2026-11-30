"""``/api/v1/detections``: auth, honest 503 without a model, input validation."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import detections
from app.config import Settings, get_settings
from app.database import get_session

TOKEN = "test-admin-token-do-not-use"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
WINDOW = [[0.0] * 78 for _ in range(30)]


def _app() -> FastAPI:
    settings = Settings(API_ADMIN_TOKEN=TOKEN)
    api = FastAPI()
    api.include_router(detections.router, prefix="/api/v1")
    api.dependency_overrides[get_settings] = lambda: settings

    async def _no_db():  # the paths under test never reach the database
        yield None

    api.dependency_overrides[get_session] = _no_db
    api.state.detector = None
    return api


def test_post_requires_admin_token() -> None:
    with TestClient(_app(), raise_server_exceptions=False) as c:
        r = c.post("/api/v1/detections", json={"window": WINDOW})
    assert r.status_code == 401


def test_post_without_model_is_an_honest_503() -> None:
    with TestClient(_app(), raise_server_exceptions=False) as c:
        r = c.post("/api/v1/detections", json={"window": WINDOW}, headers=AUTH)
    assert r.status_code == 503
    assert "DETECTOR_ENABLED" in r.json()["detail"]


def test_ragged_window_is_rejected() -> None:
    ragged = [[0.0] * 78, [0.0] * 77]
    with TestClient(_app(), raise_server_exceptions=False) as c:
        r = c.post("/api/v1/detections", json={"window": ragged}, headers=AUTH)
    assert r.status_code == 422


def test_routes_take_no_spurious_query_parameters() -> None:
    """Regression guard for the Depends(alias) bug class (architecture.md §4)."""
    spec = _app().openapi()
    post_params = spec["paths"]["/api/v1/detections"]["post"].get("parameters", [])
    assert post_params == []
    get_params = {p["name"] for p in spec["paths"]["/api/v1/detections"]["get"]["parameters"]}
    assert get_params == {"limit", "anomalies_only"}
