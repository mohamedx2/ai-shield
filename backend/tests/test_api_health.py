"""Unit tests for the /health, /metrics and /api/v1/stats endpoints.

Tests that require PostgreSQL are marked ``integration`` and skip cleanly when
no database is reachable, so the unit suite runs on a laptop with no Docker.
"""

from __future__ import annotations

import asyncio
from functools import lru_cache

import pytest

# Shared fixture env, imported so the reachability probe authenticates exactly
# like the app under test. Probing with the real .env while the app used
# different credentials made these tests skip or fail for the wrong reason.
from conftest import TEST_ENV
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import check_connection


@lru_cache(maxsize=1)
def db_available() -> bool:
    """Probe PostgreSQL once per session so collection stays fast."""
    try:
        return asyncio.run(check_connection(Settings(**TEST_ENV)))
    except Exception:
        return False


requires_db = pytest.mark.skipif(
    not db_available(), reason="PostgreSQL is not reachable; run `make up-dev` first"
)


# --- /health -------------------------------------------------------------
def test_health_reports_503_when_database_is_down(client: TestClient) -> None:
    """A process that cannot reach PostgreSQL is not ready to serve traffic."""
    if db_available():
        pytest.skip("PostgreSQL is reachable; this test asserts the failure path")

    response = client.get("/health")
    assert response.status_code == 503

    body = response.json()
    assert body["status"] == "down"
    assert body["app"] == "AI-Shield"
    assert body["environment"] == "development"
    assert body["uptime_seconds"] >= 0

    postgres = next(c for c in body["components"] if c["name"] == "postgres")
    assert postgres["status"] == "down"


@requires_db
def test_health_reports_ok_when_all_dependencies_are_up(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200

    body = response.json()
    assert body["status"] == "ok"

    postgres = next(c for c in body["components"] if c["name"] == "postgres")
    assert postgres["status"] == "ok"
    assert postgres["latency_ms"] is not None


def test_health_does_not_require_authentication(client: TestClient) -> None:
    """An orchestrator probe has no credentials; the payload is non-sensitive."""
    assert client.get("/health").status_code in (200, 503)


def test_health_reports_protection_posture(client: TestClient) -> None:
    body = client.get("/health").json()
    protection = body["protection"]
    assert protection["mode"] == "monitor"
    assert protection["auto_block_enabled"] is False
    assert protection["min_risk_score"] == 0.90
    assert protection["max_blocks_per_hour"] == 10


def test_health_features_reflect_disabled_subsystems(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["features"]["detector"] is False
    assert body["features"]["loki"] is False
    assert body["features"]["alerts"] is False
    assert body["features"]["metrics"] is True


def test_health_never_leaks_credentials(client: TestClient) -> None:
    raw = client.get("/health").text
    assert "test-only-not-a-real-secret" not in raw
    assert "test-admin-token-do-not-use" not in raw


# --- /metrics ------------------------------------------------------------
def test_metrics_endpoint_serves_prometheus_format(client: TestClient) -> None:
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]

    body = response.text
    # The §22 metric contract must exist even before anything increments it.
    for name in (
        "ai_detection_total",
        "ai_anomaly_total",
        "ai_attack_classification_total",
        "ai_detection_latency_seconds",
        "ai_inference_total",
        "ai_protection_actions_total",
    ):
        assert name in body, f"missing required metric: {name}"


def test_metrics_can_be_disabled(client: TestClient) -> None:
    from app.config import Settings
    from app.main import create_app

    app = create_app(Settings(METRICS_ENABLED="false"))
    with TestClient(app) as disabled_client:
        response = disabled_client.get("/metrics")
    assert response.status_code == 503
    assert "disabled" in response.text


# --- /api/v1/stats -------------------------------------------------------
@requires_db
def test_stats_returns_real_aggregates(client: TestClient) -> None:
    response = client.get("/api/v1/stats")
    assert response.status_code == 200

    body = response.json()
    for key in (
        "generated_at",
        "total_events",
        "total_detections",
        "anomalies_total",
        "active_blocks",
        "severity_breakdown",
        "top_source_ips",
    ):
        assert key in body, f"missing stat: {key}"

    # These are counts: they must be integers, never fabricated floats.
    assert isinstance(body["total_events"], int)
    assert isinstance(body["total_detections"], int)
    assert body["total_events"] >= 0


@requires_db
def test_stats_validates_window_bounds(client: TestClient) -> None:
    assert client.get("/api/v1/stats?window_minutes=0").status_code == 422
    assert client.get("/api/v1/stats?window_minutes=100000").status_code == 422
    assert client.get("/api/v1/stats?top_n=0").status_code == 422


# --- API surface ---------------------------------------------------------
def test_openapi_document_is_generated(client: TestClient) -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200

    spec = response.json()
    assert spec["info"]["title"] == "AI-Shield"
    assert "/health" in spec["paths"]
    assert "/metrics" in spec["paths"]
    assert "/api/v1/stats" in spec["paths"]


def test_docs_are_served(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200


def test_unknown_path_returns_structured_404(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_every_response_carries_request_id(client: TestClient) -> None:
    response = client.get("/health")
    assert "X-Request-ID" in response.headers
    assert "X-Response-Time-ms" in response.headers


def test_supplied_request_id_is_echoed(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Request-ID": "trace-abc-123"})
    assert response.headers["X-Request-ID"] == "trace-abc-123"


# --- Dependency wiring ----------------------------------------------------
# A `Depends(...)` applied to an `Annotated` alias rather than the raw callable
# makes FastAPI treat the alias itself as the dependency function. It accepts
# **kwargs, so FastAPI silently promotes them to required query parameters and
# the route starts demanding `?args=&kwargs=` at runtime. The route still looks
# fine in the OpenAPI path list, which is why these tests assert on the
# *parameters* of the generated spec instead.
EXPECTED_QUERY_PARAMS: dict[str, set[str]] = {
    "/api/v1/stats": {"window_minutes", "top_n"},
    "/health": set(),
    "/metrics": set(),
}


def test_no_route_leaks_dependency_kwargs_as_query_params(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()

    for path, expected in EXPECTED_QUERY_PARAMS.items():
        operation = spec["paths"][path]["get"]
        declared = {
            param["name"] for param in operation.get("parameters", []) if param.get("in") == "query"
        }
        assert declared == expected, (
            f"{path} declares query params {sorted(declared)}, expected {sorted(expected)}"
        )


def test_stats_route_does_not_require_args_or_kwargs(client: TestClient) -> None:
    """Regression: `Depends(RateLimitDep)` on an alias broke this exact call."""
    response = client.get("/api/v1/stats")
    assert response.status_code != 422, response.text

    body = response.json()
    if response.status_code == 200:
        # A validation error here would mean the response model, not the query.
        assert "total_events" in body
    else:
        # A 500 is legitimate without a database; a 422 never is.
        assert body["error"]["code"] == "internal_error"
