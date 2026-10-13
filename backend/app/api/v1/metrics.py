"""``GET /metrics`` -- Prometheus scrape endpoint (§22).

Served on the main app rather than a separate port for Phase 1 simplicity.
``docker-compose.prod.yml`` maps the metrics listener to an internal port
(9101) and does not publish it, so the public surface stays minimal.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.config import Settings, get_settings
from app.schemas.common import ErrorResponse
from app.services.metrics import REGISTRY

router = APIRouter(tags=["metrics"])


@router.get(
    "/metrics",
    response_class=Response,
    summary="Prometheus exposition",
    responses={503: {"model": ErrorResponse, "description": "Metrics are disabled"}},
)
async def prometheus_metrics(
    response: Response, settings: Annotated[Settings, Depends(get_settings)]
) -> Response:
    """Expose counters, gauges and histograms in Prometheus text format.

    This endpoint is unauthenticated by design -- Prometheus cannot present a
    bearer token in a scrape config. It is therefore never bound to a public
    interface, and it exposes no configuration or secret material.
    """
    if not settings.metrics_enabled:
        return Response(
            content=b"# metrics disabled via METRICS_ENABLED=false\n",
            media_type="text/plain; version=0.0.4",
            status_code=503,
        )
    return Response(content=generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)


__all__ = ["router"]
