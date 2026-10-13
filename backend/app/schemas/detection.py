"""Response schemas for ``detections``."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from app.schemas.common import ApiModel


class DetectionRead(ApiModel):
    id: int
    timestamp: datetime
    sequence_start: datetime | None
    anomaly_score: float = Field(ge=0.0, le=1.0)
    is_anomaly: bool
    attack_type: str | None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    behavioral_score: float = Field(ge=0.0, le=1.0)
    risk_score: float = Field(ge=0.0, le=1.0)
    severity: str
    model_version: str
    source_ip: str | None
    event_count: int = Field(ge=0)
    latency_ms: float | None
    detail: dict[str, Any] = Field(default_factory=dict)


class StatsResponse(ApiModel):
    """Payload of ``GET /api/v1/stats``."""

    generated_at: datetime
    window_minutes: int = Field(ge=1)
    total_events: int
    events_last_hour: int
    total_detections: int
    anomalies_last_hour: int
    anomalies_total: int
    critical_last_hour: int
    high_last_hour: int
    active_blocks: int
    top_source_ips: list[dict[str, Any]] = Field(default_factory=list)
    severity_breakdown: dict[str, int] = Field(default_factory=dict)
    active_model: str | None = None
    model_version: str | None = None
    avg_inference_latency_ms: float | None = None


__all__ = ["DetectionRead", "StatsResponse"]
