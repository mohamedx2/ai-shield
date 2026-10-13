"""Schemas for the model registry and detection input (§10, §19)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field, field_validator

from app.schemas.common import ApiModel


class ModelVersionRead(ApiModel):
    id: int
    model_id: str
    version: str
    model_type: str
    dataset: str
    trained_at: datetime
    hyperparameters: dict[str, Any]
    metrics: dict[str, Any]
    threshold: dict[str, Any]
    split_strategy: str
    git_commit: str | None
    artifact_path: str | None
    is_active: bool


class ActiveModelInfo(ApiModel):
    """Payload of ``GET /api/v1/model``.

    In Phase 1 no model has been trained, so this reports
    ``loaded=False`` with an explicit reason. It never invents metrics.
    """

    loaded: bool
    autoencoder_version: str | None
    classifier_version: str | None
    model_dir: str
    sequence_length: int
    classes: list[str] = Field(default_factory=list)
    threshold: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = Field(
        default=None, description="Why no model is loaded, when loaded=False"
    )


class DetectionTestRequest(ApiModel):
    """Body of ``POST /api/v1/detection/test``.

    Accepts raw, unparsed log lines so the parser + feature pipeline can be
    exercised end to end without a running Loki. Available from Phase 3.
    """

    lines: list[str] = Field(min_length=1, max_length=1000)
    source: str = Field(default="lab", max_length=32)
    run_inference: bool = Field(
        default=False, description="Also run the models. Returns 503 until Phase 8."
    )

    @field_validator("lines")
    @classmethod
    def _reject_blank(cls, value: list[str]) -> list[str]:
        cleaned = [line for line in value if line.strip()]
        if not cleaned:
            raise ValueError("no non-empty log lines supplied")
        return cleaned


__all__ = ["ActiveModelInfo", "DetectionTestRequest", "ModelVersionRead"]
