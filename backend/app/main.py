"""AI-Shield FastAPI application.

Phase 1 scope: the process boots, connects to PostgreSQL, serves
``/health``, ``/metrics`` and ``/api/v1/stats``, and exposes generated
OpenAPI docs. Detection, alerting and protection are wired in later phases;
their configuration switches already exist and default to off.

Cross-cutting concerns handled here:

* Structured JSON logging (§24)
* Strict, explicit CORS -- no wildcard in production (§24)
* Uniform error envelope so the frontend never has to guess the shape (§19)
* Graceful shutdown that disposes the connection pool (§34)
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.status import HTTP_422_UNPROCESSABLE_CONTENT

from app.api.v1 import api_router, health, metrics
from app.config import Settings, get_settings
from app.database import dispose_engine
from app.detection import DetectorService
from app.logging_config import configure_logging, get_logger
from app.services.metrics import active_model_info, build_info

logger = get_logger(__name__)

DESCRIPTION = """
**AI-Shield** -- deep-learning detection of anomalous and malicious behaviour
in real-time Linux VPS log streams.

### Scope of this deployment

| Subsystem | Phase | Default |
|---|---|---|
| Core API, PostgreSQL, metrics | 1 | **enabled** |
| Loki / Alloy / Prometheus / Grafana | 2 | added via `docker-compose.prod.yml` |
| Log parser & feature engineering | 3-4 | `DETECTOR_ENABLED=false` |
| LSTM autoencoder / classifier | 5-6 | no model deployed yet |
| Detection endpoints | 8-9 | not routed |
| Risk engine | 10 | not routed |
| Dashboard | 11 | `docker-compose.prod.yml` |
| Alerting | 12 | `ALERTS_ENABLED=false` |
| Protection (UFW / Fail2ban) | 13 | **`PROTECTION_MODE=monitor`** |

### Safety posture

The protection engine is **monitor-only by default**. Automatic blocking
requires *both* `AUTO_BLOCK_ENABLED=true` **and** `PROTECTION_MODE=automatic`;
the application refuses to start if the two disagree. Administrative endpoints
require `Authorization: Bearer <API_ADMIN_TOKEN>`.

Endpoints marked *admin* change system state and are audited in
`system_actions`.
"""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup/shutdown lifecycle."""
    settings: Settings = app.state.settings
    configure_logging(settings)
    logger.info(
        "app.starting",
        version=settings.app_version,
        environment=settings.app_env,
        python_started_at=round(time.time(), 3),
    )
    build_info.info(
        {
            "version": settings.app_version,
            "environment": settings.app_env,
            "log_format": settings.log_format,
            "log_level": settings.log_level,
            # Exported so alert rules can distinguish "the detector is not
            # deployed yet" from "the detector is deployed and stalled".
            # Without this label, AiShieldDetectorStalled would fire forever
            # against a legitimately zero ai_detector_last_success_unixtime.
            "detector": str(settings.detector_enabled).lower(),
            "loki": str(settings.loki_enabled).lower(),
            "alerts": str(settings.alerts_enabled).lower(),
        }
    )

    if settings.protection_mode == "automatic":
        logger.warning(
            "protection.automatic_mode_active",
            backend=settings.block_backend,
            min_risk_score=settings.min_risk_score,
            block_duration_seconds=settings.block_duration_seconds,
            max_blocks_per_hour=settings.max_blocks_per_hour,
        )
    else:
        logger.info("protection.monitor_only", mode=settings.protection_mode)

    # Load the trained detector once, at startup. A missing or unreadable model
    # is reported (and exposed on /api/v1/model and /health) rather than fatal:
    # the API must still serve health, metrics and stats on a deployment whose
    # model volume has not been provisioned yet.
    app.state.detector = None
    if settings.detector_enabled:
        detector = DetectorService.from_settings(settings)
        app.state.detector = detector
        if detector.is_ready:
            active_model_info.info(
                {
                    "version": str(detector.model_version),
                    "threshold": str(detector.threshold),
                    "error_scale": str(detector.error_scale),
                    "classes": ",".join(detector.classes),
                    "sequence_length": str(detector.sequence_length),
                }
            )
            logger.info(
                "detector.ready",
                version=detector.model_version,
                threshold=detector.threshold,
                classes=detector.classes,
            )
        else:
            logger.warning("detector.not_ready", reason=detector.reason)

    try:
        yield
    finally:
        await dispose_engine()
        logger.info("app.stopped")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Application factory. Tests build an app with overridden settings."""
    settings = settings or get_settings()
    configure_logging(settings, force=True)

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=DESCRIPTION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        contact={"name": "AI-Shield", "url": "https://github.com/your-org/ai-shield"},
        license_info={"name": "MIT", "identifier": "MIT"},
    )
    app.state.settings = settings
    app.state.started_at = time.time()

    # Make every `Depends(get_settings)` resolve to *this* app's settings.
    # Without this override the factory argument is silently ignored and the
    # routes read the process-wide cached singleton instead.
    app.dependency_overrides[get_settings] = lambda: settings

    # --- CORS (§24) ------------------------------------------------------
    # An empty list means the CORSMiddleware is not installed at all, which is
    # the correct default for a service that is normally same-origin or
    # consumed by a server-side dashboard.
    if settings.cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_allowed_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
            expose_headers=["X-Request-ID", "X-RateLimit-Remaining"],
            max_age=600,
        )
        logger.info("cors.enabled", origins=settings.cors_allowed_origins)
    else:
        logger.info("cors.disabled", reason="CORS_ALLOWED_ORIGINS is empty")

    # --- Unified error envelope -----------------------------------------
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        logger.warning(
            "http.error",
            path=request.url.path,
            method=request.method,
            status_code=exc.status_code,
            detail=str(exc.detail),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": _code_for_status(exc.status_code),
                    "message": str(exc.detail),
                }
            },
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        logger.warning("http.validation_error", path=request.url.path, errors=exc.errors())
        return JSONResponse(
            status_code=HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request failed validation",
                    # `ctx` can contain a non-serialisable exception object.
                    "fields": [
                        {
                            "location": ".".join(str(p) for p in err["loc"]),
                            "message": err["msg"],
                            "type": err["type"],
                        }
                        for err in exc.errors()
                    ],
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # Log the traceback server-side; never leak internals to the client.
        logger.error(
            "http.unhandled_exception",
            path=request.url.path,
            method=request.method,
            error=str(exc),
            error_type=type(exc).__name__,
            exc_info=True,
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "An internal error occurred. See server logs for details.",
                }
            },
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        request_id = request.headers.get("x-request-id") or f"{id(request):x}"
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.error(
                "http.request_failed",
                method=request.method,
                path=request.url.path,
                duration_ms=duration_ms,
                request_id=request_id,
            )
            raise
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Response-Time-ms"] = str(duration_ms)
        remaining = getattr(request.state, "rate_limit_remaining", None)
        if remaining is not None:
            response.headers["X-RateLimit-Remaining"] = str(remaining)
        logger.info(
            "http.request",
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration_ms,
            request_id=request_id,
        )
        return response

    # Root-level operational endpoints (§19): /health and /metrics are not
    # versioned, so scrapers and orchestrator probes have a stable URL.
    app.include_router(health.router)
    app.include_router(metrics.router)
    # Everything else lives under the versioned prefix.
    app.include_router(api_router, prefix="/api/v1")
    return app


def _code_for_status(status_code: int) -> str:
    return {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        405: "method_not_allowed",
        409: "conflict",
        422: "validation_error",
        429: "rate_limited",
        500: "internal_error",
        503: "service_unavailable",
    }.get(status_code, "error")


app = create_app()

__all__ = ["app", "create_app"]
