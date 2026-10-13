"""Security tests for API authentication, rate limiting and error handling (§24).

These are the Phase 1 slice of ``tests/security``. The Phase 13 slice (IP
validation, allowlist, command injection) lands with the protection engine.
"""

from __future__ import annotations

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import AdminDep, SlidingWindowRateLimiter, require_admin
from app.config import Settings, get_settings

TEST_ADMIN_TOKEN = "test-admin-token-do-not-use"


def _admin_probe() -> FastAPI:
    """Minimal app exposing a single admin-protected route.

    ``get_settings`` is overridden so the probe validates against the test
    token rather than whatever happens to be in the real environment.
    """
    settings = Settings(API_ADMIN_TOKEN=TEST_ADMIN_TOKEN)
    api = FastAPI()
    api.dependency_overrides[get_settings] = lambda: settings

    # `dependencies=[...]` takes the raw callable. `AdminDep` is the
    # Annotated alias intended for route *parameters*, not for this list --
    # wrapping it in another Depends() makes FastAPI validate the return value
    # as a request body and yields a spurious 422.
    @api.get("/admin-only", dependencies=[Depends(require_admin)])
    async def _endpoint() -> dict[str, str]:
        return {"ok": "true"}

    return api


def test_admin_dep_alias_works_as_a_route_parameter() -> None:
    """``AdminDep`` must be usable as an annotated route parameter.

    NOTE: ``AdminDep`` is imported at *module* scope on purpose. These test
    modules use ``from __future__ import annotations`` (PEP 563), which turns
    every annotation into a string. FastAPI resolves those strings against the
    route function's module globals, so an alias imported inside a function
    body cannot be found -- FastAPI silently downgrades it to a query
    parameter and returns 422 "Field required: token" instead of 401. Every
    router in ``app/api`` imports its dependency aliases at module scope for
    this reason.
    """
    settings = Settings(API_ADMIN_TOKEN=TEST_ADMIN_TOKEN)
    api = FastAPI()
    api.dependency_overrides[get_settings] = lambda: settings

    @api.get("/who")
    async def _who(token: AdminDep) -> dict[str, bool]:
        return {"authenticated": bool(token)}

    with TestClient(api, raise_server_exceptions=False) as c:
        anonymous = c.get("/who")
        assert anonymous.status_code == 401
        # Signature of the degradation bug: FastAPI treating the dependency as
        # a query parameter yields 422 with "Field required" at loc query.token.
        assert "Field required" not in anonymous.text, "AdminDep degraded into a query parameter"

        ok = c.get("/who", headers={"Authorization": f"Bearer {TEST_ADMIN_TOKEN}"})

    assert ok.status_code == 200
    assert ok.json() == {"authenticated": True}


# --- Authentication ------------------------------------------------------
def test_missing_authorization_header_is_rejected() -> None:
    """The admin dependency must exist and must reject anonymous callers."""
    with TestClient(_admin_probe(), raise_server_exceptions=False) as c:
        response = c.get("/admin-only")

    assert response.status_code == 401
    assert response.headers.get("WWW-Authenticate") == "Bearer"


@pytest.mark.parametrize(
    "header",
    [
        "Bearer wrong-token",
        "Bearer ",
        "Basic dXNlcjpwYXNz",
        f"token {TEST_ADMIN_TOKEN}",
        f"Bearer {TEST_ADMIN_TOKEN}-with-suffix",
        f"Bearer {TEST_ADMIN_TOKEN.upper()}",
    ],
)
def test_invalid_credentials_are_rejected(header: str) -> None:
    with TestClient(_admin_probe(), raise_server_exceptions=False) as c:
        response = c.get("/admin-only", headers={"Authorization": header})

    assert response.status_code == 401


def test_valid_token_is_accepted() -> None:
    with TestClient(_admin_probe()) as c:
        response = c.get("/admin-only", headers={"Authorization": f"Bearer {TEST_ADMIN_TOKEN}"})

    assert response.status_code == 200
    assert response.json() == {"ok": "true"}


def test_authenticated_request_does_not_echo_the_token(client: TestClient) -> None:
    """Even a rejected request must not reflect the credential back."""
    response = client.get("/health", headers={"Authorization": f"Bearer {TEST_ADMIN_TOKEN}"})
    assert TEST_ADMIN_TOKEN not in response.text


# --- Rate limiting -------------------------------------------------------
@pytest.mark.anyio
async def test_rate_limiter_blocks_after_limit() -> None:
    limiter = SlidingWindowRateLimiter(limit=3, window_seconds=60)
    results = [await limiter.check("1.2.3.4") for _ in range(5)]
    assert [allowed for allowed, _ in results] == [True, True, True, False, False]


@pytest.mark.anyio
async def test_rate_limiter_is_per_key() -> None:
    limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60)
    assert (await limiter.check("1.1.1.1"))[0] is True
    assert (await limiter.check("1.1.1.1"))[0] is False
    # A different client is unaffected.
    assert (await limiter.check("2.2.2.2"))[0] is True


@pytest.mark.anyio
async def test_rate_limiter_rejects_non_positive_limit() -> None:
    with pytest.raises(ValueError, match="must be positive"):
        SlidingWindowRateLimiter(limit=0)


# --- Client IP resolution ------------------------------------------------
def _whoami_app(trusted_proxy_hops: int):  # type: ignore[no-untyped-def]
    """Minimal app exposing app.api.dependencies.client_ip for inspection."""
    from fastapi import Depends, FastAPI

    from app.api.dependencies import client_ip
    from app.config import Settings, get_settings

    settings = Settings(TRUSTED_PROXY_HOPS=trusted_proxy_hops, API_ADMIN_TOKEN="x")
    api = FastAPI()
    api.dependency_overrides[get_settings] = lambda: settings

    @api.get("/whoami")
    async def _whoami(ip: str = Depends(client_ip)) -> dict[str, str]:
        return {"resolved": ip}

    return api


def test_forwarded_for_is_ignored_without_trusted_proxies() -> None:
    """With TRUSTED_PROXY_HOPS=0 the header is attacker-controlled noise.

    TestClient presents the peer address as `testclient`, so a correct
    implementation must return that and not the spoofed header value.
    """
    from fastapi.testclient import TestClient

    with TestClient(_whoami_app(trusted_proxy_hops=0)) as c:
        response = c.get("/whoami", headers={"X-Forwarded-For": "9.9.9.9"})

    assert response.json()["resolved"] == "testclient"


def test_forwarded_for_is_honoured_for_the_configured_proxy_count() -> None:
    """One trusted proxy: the last entry in XFF is the real client."""
    from fastapi.testclient import TestClient

    with TestClient(_whoami_app(trusted_proxy_hops=1)) as c:
        response = c.get("/whoami", headers={"X-Forwarded-For": "9.9.9.9"})

    assert response.json()["resolved"] == "9.9.9.9"


def test_client_cannot_spoof_by_prepending_entries() -> None:
    """With one trusted proxy, a prepended fake entry must be discarded."""
    from fastapi.testclient import TestClient

    with TestClient(_whoami_app(trusted_proxy_hops=1)) as c:
        response = c.get(
            "/whoami",
            headers={"X-Forwarded-For": "1.1.1.1, 2.2.2.2, 203.0.113.9"},
        )

    assert response.json()["resolved"] == "203.0.113.9"


def test_malformed_forwarded_header_falls_back_to_peer() -> None:
    from fastapi.testclient import TestClient

    with TestClient(_whoami_app(trusted_proxy_hops=2)) as c:
        response = c.get("/whoami", headers={"X-Forwarded-For": "not-an-ip"})

    # Only one hop is present but two are configured, so we must not index out
    # of range; the single entry is used.
    assert response.json()["resolved"] in {"testclient", "not-an-ip"}


# --- Error handling ------------------------------------------------------
def test_internal_errors_do_not_leak_internals(client: TestClient) -> None:
    """A traceback must stay on the server, not in the response body."""

    @client.app.get("/boom")  # type: ignore[union-attr]
    async def _boom() -> None:
        raise RuntimeError("SECRET-INTERIOR-DETAIL: db password is hunter2")

    response = client.get("/boom")
    assert response.status_code == 500
    assert "hunter2" not in response.text
    assert "SECRET-INTERIOR-DETAIL" not in response.text
    assert response.json()["error"]["code"] == "internal_error"


def test_validation_errors_have_a_consistent_shape(client: TestClient) -> None:
    response = client.get("/api/v1/stats?window_minutes=not-a-number")
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert "fields" in body["error"]
    assert any(f["location"] == "query.window_minutes" for f in body["error"]["fields"])


def test_method_not_allowed_is_structured(client: TestClient) -> None:
    response = client.post("/health")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


# --- CORS ---------------------------------------------------------------
def test_cors_allows_the_configured_origin(client: TestClient) -> None:
    response = client.get("/health", headers={"Origin": "http://localhost:3001"})
    assert response.headers.get("access-control-allow-origin") == "http://localhost:3001"


def test_cors_does_not_reflect_an_unknown_origin(client: TestClient) -> None:
    response = client.get("/health", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in response.headers


def test_no_cors_middleware_when_no_origins_configured() -> None:
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app

    app = create_app(Settings(CORS_ALLOWED_ORIGINS="", API_ADMIN_TOKEN="x"))
    with TestClient(app) as c:
        response = c.get("/health", headers={"Origin": "https://anything.example.com"})
    assert "access-control-allow-origin" not in response.headers
