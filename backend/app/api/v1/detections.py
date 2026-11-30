"""``/api/v1/detections`` -- score flow windows with the deployed model (Phase 8, §19).

``POST`` takes one window of raw flow features, runs the LSTM autoencoder and
classifier, persists the result as a ``detections`` row and updates the
``ai_*`` metrics. It is admin-only: scoring writes to the database.

``GET`` lists the most recent detections, newest first.

When no model is loaded the POST answers 503 with the detector's own reason;
it never fabricates a score.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import AdminDep, RateLimitDep
from app.database import get_session
from app.detection import DetectorService
from app.logging_config import get_logger
from app.models import Detection
from app.schemas.common import ApiModel
from app.schemas.detection import DetectionRead
from app.services import metrics

logger = get_logger(__name__)

router = APIRouter(prefix="/detections", tags=["detections"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]

MAX_WINDOW_ROWS = 512


class DetectionRequest(ApiModel):
    """One window of raw (unscaled) flow features, in the model's column order."""

    window: list[list[float]] = Field(
        min_length=1,
        max_length=MAX_WINDOW_ROWS,
        description="(sequence_length, n_features) raw flow features",
    )
    source_ip: str | None = Field(default=None, max_length=45)
    timestamp: datetime | None = Field(default=None, description="Window end time; now if absent")
    label: str | None = Field(
        default=None, max_length=64, description="Optional ground-truth label, stored in detail"
    )

    @field_validator("window")
    @classmethod
    def _rectangular(cls, value: list[list[float]]) -> list[list[float]]:
        widths = {len(row) for row in value}
        if len(widths) != 1:
            raise ValueError("every row of the window must have the same number of features")
        return value


def _detector(request: Request) -> DetectorService:
    detector: DetectorService | None = getattr(request.app.state, "detector", None)
    if detector is None or not detector.is_ready:
        reason = (
            "detector subsystem not initialised (DETECTOR_ENABLED=false)"
            if detector is None
            else detector.reason
        )
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=reason)
    return detector


@router.post(
    "",
    response_model=DetectionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Score one flow window and persist the detection",
)
async def create_detection(
    payload: DetectionRequest,
    request: Request,
    session: SessionDep,
    _: AdminDep,
) -> DetectionRead:
    detector = _detector(request)
    # numpy ships with the inference extras only; a ready detector implies it is installed.
    import numpy as np

    window = np.asarray(payload.window, dtype=np.float64)
    n_features = len(detector.feature_columns)
    if window.shape != (detector.sequence_length, n_features):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"expected a ({detector.sequence_length}, {n_features}) window, "
                f"got {tuple(window.shape)}"
            ),
        )
    if not np.isfinite(window).all():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="window contains NaN or infinite values",
        )

    started = time.perf_counter()
    try:
        # torch inference is CPU-bound: keep it off the event loop.
        result = await asyncio.to_thread(detector.score, window)
    except Exception as exc:
        metrics.detector_errors_total.labels(stage="inference").inc()
        logger.error("detection.inference_failed", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="inference failed"
        ) from exc
    latency = time.perf_counter() - started

    detail = result.as_detail()
    if payload.label:
        detail["label"] = payload.label
    row = Detection(
        timestamp=payload.timestamp or datetime.now(UTC),
        anomaly_score=result.anomaly_score,
        is_anomaly=result.is_anomaly,
        attack_type=result.attack_type,
        confidence=result.confidence,
        risk_score=result.risk_score,
        severity=result.severity,
        model_version=result.model_version,
        source_ip=payload.source_ip,
        event_count=int(window.shape[0]),
        behavioral_score=0.0,
        latency_ms=round(latency * 1000, 3),
        detail=detail,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)

    version = result.model_version
    metrics.record_detection(outcome="anomaly" if result.is_anomaly else "normal",
                             latency_seconds=latency)
    metrics.inference_total.labels(model="autoencoder", result="ok").inc()
    if detector.has_classifier:
        metrics.inference_total.labels(model="classifier", result="ok").inc()
    if result.is_anomaly:
        metrics.anomaly_total.labels(model_version=version).inc()
    if result.attack_type:
        metrics.attack_classification_total.labels(
            attack_type=result.attack_type, model_version=version
        ).inc()
    metrics.risk_score.observe(result.risk_score)
    metrics.risk_level_total.labels(severity=result.severity).inc()
    metrics.detector_last_success_unixtime.set(time.time())

    return DetectionRead.model_validate(row)


@router.get(
    "",
    response_model=list[DetectionRead],
    summary="Most recent detections, newest first",
)
async def list_detections(
    session: SessionDep,
    _: RateLimitDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    anomalies_only: Annotated[bool, Query()] = False,
) -> list[DetectionRead]:
    query = select(Detection).order_by(Detection.timestamp.desc(), Detection.id.desc()).limit(limit)
    if anomalies_only:
        query = query.where(Detection.is_anomaly.is_(True))
    rows = (await session.scalars(query)).all()
    return [DetectionRead.model_validate(row) for row in rows]


__all__ = ["router"]
