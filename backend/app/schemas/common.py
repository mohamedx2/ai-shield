"""Shared response envelopes."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    """Base for every response model: forbid unknown fields on input."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")


class ErrorDetail(ApiModel):
    code: str = Field(description="Stable machine-readable error code")
    message: str = Field(description="Human-readable, safe to display")


class ErrorResponse(ApiModel):
    error: ErrorDetail


class PageMeta(ApiModel):
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=500)
    offset: int = Field(ge=0)


class Page[T](ApiModel):
    """Paginated list envelope."""

    items: list[T]
    meta: PageMeta


class ComponentHealth(ApiModel):
    """Health of one dependency."""

    name: str
    status: str = Field(description="ok | degraded | down | disabled")
    detail: str | None = None
    latency_ms: float | None = None


class HealthResponse(ApiModel):
    """Payload of ``GET /health``."""

    status: str = Field(description="ok | degraded | down")
    app: str
    version: str
    environment: str
    uptime_seconds: float
    timestamp: datetime
    components: list[ComponentHealth] = Field(default_factory=list)
    features: dict[str, bool] = Field(
        default_factory=dict, description="Which subsystems are enabled in this deployment"
    )
    protection: dict[str, Any] = Field(
        default_factory=dict, description="Redacted protection-engine posture (§16)"
    )


__all__ = [
    "ApiModel",
    "ComponentHealth",
    "ErrorDetail",
    "ErrorResponse",
    "HealthResponse",
    "Page",
    "PageMeta",
]
