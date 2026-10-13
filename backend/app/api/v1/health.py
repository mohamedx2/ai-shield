"""``GET /health`` -- liveness and dependency health (§19).

Two distinct concerns, deliberately kept in one endpoint because the operator
needs both in one glance and a monitoring agent needs a single 200/503:

* **Liveness**: is the process up? (answered by the process existing)
* **Readiness**: can it do useful work? (database reachable, models loaded)

The endpoint returns ``503`` only when the database is unreachable -- a
degraded-but-alive service is reported as ``degraded`` with 200, so that an
uptime monitor does not restart a process that is merely waiting for
PostgreSQL to finish a failover.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.config import Settings, get_settings
from app.database import check_connection
from app.logging_config import get_logger
from app.schemas.common import ComponentHealth, HealthResponse

router = APIRouter(tags=["health"])
logger = get_logger(__name__)

_STARTED_AT = time.monotonic()


def _uptime() -> float:
    return round(time.monotonic() - _STARTED_AT, 3)


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Service and dependency health",
    responses={503: {"description": "A required dependency is down"}},
)
async def health(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    """Report process health plus each dependency's status.

    Not authenticated: an orchestrator health probe has no credentials, and
    this payload is intentionally free of anything sensitive. The ``features``
    block only echoes boolean enablement flags; ``protection`` reports the mode
    and the effective limits, never a token.
    """
    components: list[ComponentHealth] = []

    db_started = time.perf_counter()
    db_ok = await check_connection(settings)
    db_ms = round((time.perf_counter() - db_started) * 1000, 2)

    components.append(
        ComponentHealth(
            name="postgres",
            status="ok" if db_ok else "down",
            detail="connected" if db_ok else "connection failed; see backend logs",
            latency_ms=db_ms,
        )
    )

    if settings.loki_enabled:
        components.append(
            ComponentHealth(
                name="loki",
                # Phase 9 adds the real probe. Until then, report the
                # configured state honestly rather than claiming "ok".
                status="disabled",
                detail="enabled but not probed until Phase 9",
            )
        )
    else:
        components.append(
            ComponentHealth(name="loki", status="disabled", detail="LOKI_ENABLED=false")
        )

    detector = getattr(request.app.state, "detector", None)
    if not settings.detector_enabled:
        components.append(
            ComponentHealth(name="detector", status="disabled", detail="DETECTOR_ENABLED=false")
        )
    elif detector is not None and detector.is_ready:
        components.append(
            ComponentHealth(name="detector", status="ok", detail=f"model {detector.model_version}")
        )
    else:
        # Enabled but not loaded: a "down" component, which degrades /health.
        components.append(
            ComponentHealth(
                name="detector",
                status="down",
                detail=detector.reason if detector is not None else "detector not initialised",
            )
        )

    overall = "ok" if db_ok else "down"
    if db_ok and any(c.status == "down" for c in components):
        overall = "degraded"
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    payload = HealthResponse(
        status=overall,
        app=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        uptime_seconds=_uptime(),
        timestamp=datetime.now(tz=UTC),
        components=components,
        features={
            "detector": settings.detector_enabled,
            "loki": settings.loki_enabled,
            "alerts": settings.alerts_enabled,
            "metrics": settings.metrics_enabled,
        },
        protection={
            "mode": settings.protection_mode,
            "auto_block_enabled": settings.auto_block_enabled,
            "backend": settings.block_backend,
            "min_risk_score": settings.min_risk_score,
            "block_duration_seconds": settings.block_duration_seconds,
            "max_blocks_per_hour": settings.max_blocks_per_hour,
        },
    )
    logger.info("health.checked", status=overall, postgres=db_ok, uptime_s=_uptime())
    return payload


__all__ = ["router"]
