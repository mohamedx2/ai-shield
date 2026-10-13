"""Shared FastAPI dependencies: authentication and rate limiting (§24).

These live in Phase 1 even though only ``/health`` and ``/metrics`` are routed,
because the protection endpoints in Phase 13 must be *born* authenticated --
retrofitting auth after the fact is how these systems end up with an
unauthenticated firewall endpoint.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings
from app.logging_config import get_logger

logger = get_logger(__name__)

# auto_error=False so a missing header produces our 401 shape, not FastAPI's.
_bearer_scheme = HTTPBearer(auto_error=False, description="Admin API token")

CREDENTIALS_DEP = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)]


def _extract_bearer(credentials: HTTPAuthorizationCredentials | None) -> str | None:
    if credentials is None:
        return None
    if credentials.scheme.lower() != "bearer":
        return None
    token = credentials.credentials.strip()
    return token or None


async def require_admin(
    request: Request,
    credentials: CREDENTIALS_DEP,
    settings: Annotated[Settings, Depends(get_settings)],
) -> str:
    """Reject any request without a valid admin token.

    Timing-safe comparison happens inside :meth:`Settings.admin_token_is_valid`.

    Raises:
        HTTPException: 401 when the token is absent or wrong.
    """
    token = _extract_bearer(credentials)
    if token is None:
        logger.warning(
            "auth.missing_token",
            path=request.url.path,
            client=request.client.host if request.client else None,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                "Missing or malformed Authorization header. Expected: Authorization: Bearer <token>"
            ),
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not settings.admin_token_is_valid(token):
        logger.warning(
            "auth.invalid_token",
            path=request.url.path,
            client=request.client.host if request.client else None,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return token


AdminDep = Annotated[str, Depends(require_admin)]


# IMPORTANT -- how to use these aliases
# ------------------------------------
# The `*Dep` aliases are `Annotated[...]` type aliases. Import them at MODULE
# scope in any router that uses them as route parameters.
#
# Every module in this package uses `from __future__ import annotations`
# (PEP 563), which stores annotations as strings. FastAPI resolves them with
# `typing.get_type_hints` against the *route function's module globals*. An
# alias imported inside a function body is a local, not a global, so
# resolution fails and FastAPI silently degrades the dependency into a query
# parameter -- the route then answers 422 "Field required" instead of 401.
#
# Correct:   from app.api.dependencies import AdminDep   (top of router module)
# Wrong:     def route(token: AdminDep)                  with a local import
#
# In a `dependencies=[...]` list pass the raw callable (`require_admin`),
# not the alias.


def client_ip(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> str:
    """Best-effort client IP honouring exactly ``TRUSTED_PROXY_HOPS`` proxies.

    X-Forwarded-For is attacker-controlled. We walk the list from the right and
    skip only as many entries as there are proxies we actually deployed, so a
    client cannot spoof its address by prepending entries.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if not forwarded or settings.trusted_proxy_hops <= 0:
        return request.client.host if request.client else "unknown"

    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
    if not parts:
        return request.client.host if request.client else "unknown"

    # Each trusted proxy appends exactly one entry for the peer it saw, so
    # with N trusted proxies the real client sits N entries from the right.
    # Anything further left was supplied by the client and is discarded, which
    # is what stops `X-Forwarded-For: 1.1.1.1, 203.0.113.9` from spoofing.
    index = len(parts) - settings.trusted_proxy_hops
    return parts[index] if index >= 0 else parts[0]


class SlidingWindowRateLimiter:
    """In-process sliding-window limiter.

    Deliberately simple and per-process. With a single API replica -- which is
    the documented topology for a monitoring agent -- this is correct. Scaling
    the API horizontally requires moving this to Redis; the interface is kept
    async so that swap is a drop-in.
    """

    __slots__ = ("_hits", "_limit", "_window_seconds")

    def __init__(self, limit: int, window_seconds: int = 60) -> None:
        if limit <= 0:
            raise ValueError("rate limit must be positive")
        self._limit = limit
        self._window_seconds = window_seconds
        self._hits: dict[str, list[float]] = {}

    async def check(self, key: str) -> tuple[bool, int]:
        """Return ``(allowed, remaining)`` and consume one slot when allowed."""
        import time

        now = time.monotonic()
        cutoff = now - self._window_seconds
        recent = [ts for ts in self._hits.get(key, ()) if ts > cutoff]

        if len(recent) >= self._limit:
            self._hits[key] = recent
            return False, 0

        recent.append(now)
        self._hits[key] = recent
        return True, self._limit - len(recent)

    def reset(self) -> None:
        self._hits.clear()


_limiter: SlidingWindowRateLimiter | None = None


def get_rate_limiter(
    settings: Annotated[Settings, Depends(get_settings)],
) -> SlidingWindowRateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = SlidingWindowRateLimiter(settings.api_rate_limit_per_minute)
    return _limiter


RateLimiterDep = Annotated[SlidingWindowRateLimiter, Depends(get_rate_limiter)]


async def rate_limit(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    limiter: RateLimiterDep,
) -> None:
    """Per-client-IP rate limit. Returns 429 once the budget is exhausted."""
    ip = client_ip(request, settings)
    allowed, remaining = await limiter.check(ip)
    if not allowed:
        logger.warning("ratelimit.exceeded", client_ip=ip, path=request.url.path)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
            headers={"Retry-After": "60"},
        )
    request.state.rate_limit_remaining = remaining


RateLimitDep = Annotated[None, Depends(rate_limit)]

__all__: list[str] = [
    "CREDENTIALS_DEP",
    "AdminDep",
    "RateLimitDep",
    "RateLimiterDep",
    "SlidingWindowRateLimiter",
    "client_ip",
    "get_rate_limiter",
    "rate_limit",
    "require_admin",
]
