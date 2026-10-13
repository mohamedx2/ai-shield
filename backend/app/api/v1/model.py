"""``GET /api/v1/model`` -- the active detection model and its readiness (§19).

Reports what is actually deployed. When no model is loaded it says so and why,
and never invents metrics: a dashboard that shows an empty "model" panel is
correct, a dashboard that shows a plausible threshold that was never trained is
not.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import RateLimitDep
from app.config import Settings, get_settings
from app.detection import DetectorService
from app.schemas.model import ActiveModelInfo

router = APIRouter(prefix="/model", tags=["model"])


def get_detector(request: Request) -> DetectorService | None:
    """Return the detector service wired in the lifespan, or ``None``."""
    return getattr(request.app.state, "detector", None)


@router.get(
    "",
    response_model=ActiveModelInfo,
    summary="Active model versions, threshold and readiness",
)
async def get_active_model(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    _: RateLimitDep,
) -> ActiveModelInfo:
    detector = get_detector(request)
    if detector is None or not detector.is_ready:
        reason = (
            "detector subsystem not initialised (DETECTOR_ENABLED=false)"
            if detector is None
            else detector.reason
        )
        return ActiveModelInfo(
            loaded=False,
            autoencoder_version=None,
            classifier_version=None,
            model_dir=settings.model_dir,
            sequence_length=settings.sequence_length,
            classes=[],
            threshold={},
            reason=reason,
        )

    return ActiveModelInfo(
        loaded=True,
        autoencoder_version=detector.model_version,
        classifier_version=detector.model_version if detector.has_classifier else None,
        model_dir=settings.model_dir,
        sequence_length=detector.sequence_length,
        classes=detector.classes,
        threshold={
            "value": detector.threshold,
            "error_scale": detector.error_scale,
        },
        reason=None,
    )


__all__ = ["get_detector", "router"]
