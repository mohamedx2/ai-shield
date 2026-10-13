"""Repository-wide pytest fixtures.

Lives at the repo root so that both ``backend/tests/`` and ``tests/`` share one
set of fixtures and one set of test credentials.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from app.config import Settings, reset_settings_cache
from app.logging_config import configure_logging
from app.main import create_app


def _resolve_test_password() -> str:
    """Use the real database password when one is available.

    The integration suite runs inside the compose network against the same
    PostgreSQL instance the application uses, so it must authenticate with the
    same credentials. A hardcoded placeholder silently produced 503s on
    ``/health`` while the module-level reachability probe (which reads the real
    environment) still passed, so the tests skipped or failed for the wrong
    reason.

    Outside Docker there is no ``.env`` and no database, and the placeholder is
    used as before so the unit suite still runs.
    """
    password = os.getenv("TEST_POSTGRES_PASSWORD") or os.getenv("POSTGRES_PASSWORD")
    if not password and os.path.exists(".env"):
        password = dotenv_values(".env").get("POSTGRES_PASSWORD")
    return password or "test-only-not-a-real-secret"


# Deterministic, obviously-fake credentials. Never reuse in any real .env.
TEST_ENV = {
    "APP_ENV": "development",
    "POSTGRES_HOST": os.getenv("TEST_POSTGRES_HOST", "postgres"),
    "POSTGRES_DB": os.getenv("TEST_POSTGRES_DB", "ai_shield"),
    "POSTGRES_USER": os.getenv("TEST_POSTGRES_USER", "ai_shield"),
    "POSTGRES_PASSWORD": _resolve_test_password(),
    "API_ADMIN_TOKEN": "test-admin-token-do-not-use",
    "LOG_LEVEL": "WARNING",
    "LOG_FORMAT": "json",
    "CORS_ALLOWED_ORIGINS": "http://localhost:3001",
    # Phase 1 ships monitor-only; several tests assert exactly this.
    "PROTECTION_MODE": "monitor",
    "AUTO_BLOCK_ENABLED": "false",
}


@pytest.fixture(scope="session", autouse=True)
def _configure_logging() -> None:
    configure_logging(Settings(**TEST_ENV), force=True)


@pytest.fixture
def settings() -> Settings:
    return Settings(**TEST_ENV)


@pytest.fixture
def app(settings: Settings):  # type: ignore[no-untyped-def]
    return create_app(settings)


@pytest.fixture
def client(app) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    """In-process HTTP client. No socket is opened and no server is started."""
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TEST_ENV['API_ADMIN_TOKEN']}"}


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> Iterator[None]:
    """Ensure a patched environment cannot leak between tests."""
    yield
    reset_settings_cache()
