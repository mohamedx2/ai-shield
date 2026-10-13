"""Detection inference subsystem -- the seam between the API and the models.

The trained LSTM autoencoder and classifier live in the :mod:`src` ML package
(under ``ml/``), which needs torch. The API image can be built *without* torch
(``INSTALL_INFERENCE=false``), so the import of that package is deferred to
:meth:`DetectorService.load`. A missing heavyweight dependency then degrades to
"no model loaded" instead of crashing the whole application at import time.

Nothing here invents a detection: with no checkpoint the service reports
``is_ready=False`` and a reason, and the API says so honestly.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.config import Settings
from app.logging_config import get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids importing torch at runtime
    import numpy as np

    from src.inference.detector import Detector

logger = get_logger(__name__)

MANIFEST_NAME = "manifest.json"


@dataclass(frozen=True)
class WindowDetection:
    """One scored window, shaped for a ``detections`` row.

    A plain dataclass rather than the ML ``DetectionResult`` so the API layer
    does not import the ML package (and therefore torch) just to read a score.
    """

    anomaly_score: float
    is_anomaly: bool
    attack_type: str | None
    confidence: float | None
    risk_score: float
    severity: str
    reconstruction_error: float
    model_version: str

    def as_detail(self) -> dict[str, Any]:
        """The per-model breakdown persisted in ``detections.detail``."""
        return {
            "reconstruction_error": self.reconstruction_error,
            "model_version": self.model_version,
        }


class DetectorService:
    """Owns the loaded models and exposes scoring plus readiness metadata."""

    def __init__(
        self,
        model_dir: Path,
        sequence_length: int,
        model_version: str | None = None,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.sequence_length = sequence_length
        self.model_version = model_version
        self.reason = "not loaded"
        self._detector: Detector | None = None

    # -- readiness ---------------------------------------------------------
    @property
    def is_ready(self) -> bool:
        return self._detector is not None

    @property
    def has_classifier(self) -> bool:
        return self._detector is not None and self._detector.classifier is not None

    @property
    def threshold(self) -> float | None:
        return None if self._detector is None else float(self._detector.threshold)

    @property
    def error_scale(self) -> float | None:
        return None if self._detector is None else float(self._detector.error_scale)

    @property
    def classes(self) -> list[str]:
        return [] if self._detector is None else list(self._detector.class_names)

    @property
    def feature_columns(self) -> list[str]:
        return [] if self._detector is None else list(self._detector.scaler.feature_names)

    # -- lifecycle ---------------------------------------------------------
    def _resolve_directory(self) -> Path | None:
        """Find the checkpoint directory to load.

        An explicit version is honoured strictly (a typo must not silently fall
        back to some other model). With no version configured, the newest
        checkpoint directory wins, which is the convenient default for a laptop.
        """
        if self.model_version:
            candidate = self.model_dir / self.model_version
            return candidate if (candidate / MANIFEST_NAME).is_file() else None
        candidates = sorted(path.parent for path in self.model_dir.glob(f"*/{MANIFEST_NAME}"))
        return candidates[-1] if candidates else None

    def load(self) -> bool:
        """Load the checkpoint. Returns ``True`` on success, never raises."""
        directory = self._resolve_directory()
        if directory is None:
            wanted = f" for version {self.model_version!r}" if self.model_version else ""
            self.reason = f"no checkpoint with a {MANIFEST_NAME} under {self.model_dir}{wanted}"
            logger.info("detector.no_checkpoint", model_dir=str(self.model_dir))
            return False

        try:
            manifest = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self.reason = f"unreadable manifest in {directory}: {exc}"
            logger.error("detector.manifest_unreadable", directory=str(directory), error=str(exc))
            return False

        version = str(manifest.get("model_version") or directory.name)

        try:
            from src.inference.detector import Detector
        except ImportError as exc:  # torch / ml package absent in this image
            self.reason = f"inference dependencies not installed: {exc}"
            logger.warning("detector.dependencies_missing", error=str(exc))
            return False

        try:
            self._detector = Detector.from_directory(directory, version)
        except Exception as exc:  # corrupt or mismatched artifacts
            self.reason = f"failed to load {directory}: {type(exc).__name__}: {exc}"
            logger.error("detector.load_failed", directory=str(directory), error=str(exc))
            return False

        self.model_version = version
        self.sequence_length = int(self._detector.sequence_length)
        self.reason = "loaded"
        logger.info(
            "detector.loaded",
            version=version,
            threshold=self.threshold,
            classes=self.classes,
            has_classifier=self.has_classifier,
        )
        return True

    # -- scoring -----------------------------------------------------------
    def score(self, window: np.ndarray) -> WindowDetection:
        """Score one raw ``(sequence_length, n_features)`` window."""
        if self._detector is None:
            raise RuntimeError("detector is not loaded")
        result = self._detector.score(window)
        return WindowDetection(
            anomaly_score=result.anomaly_score,
            is_anomaly=result.is_anomaly,
            attack_type=result.attack_type,
            confidence=result.confidence,
            risk_score=result.risk_score,
            severity=result.severity,
            reconstruction_error=result.reconstruction_error,
            model_version=result.model_version,
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> DetectorService:
        """Build a service from application settings and attempt a load."""
        service = cls(
            model_dir=Path(settings.model_dir),
            sequence_length=settings.sequence_length,
            model_version=settings.active_autoencoder_version,
        )
        service.load()
        return service


__all__ = ["DetectorService", "WindowDetection"]
