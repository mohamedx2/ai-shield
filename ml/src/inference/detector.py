"""Inference wrapper for a trained autoencoder + classifier pair.

This is the seam between the ML experiment and the backend detector. It loads a
checkpoint directory once and scores windows, producing exactly the fields the
``detections`` row needs: ``anomaly_score``, ``is_anomaly``, ``attack_type``,
``confidence``, ``risk_score`` and ``severity``.

The scaler, class list, threshold and error scale travel with the checkpoint, so
inference cannot silently use a different preprocessing than training did.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch

from src.evaluation.metrics import normalise_errors
from src.features.engineering import FlowScaler
from src.models.lstm import LSTMAutoencoder, LSTMClassifier, load_autoencoder, load_classifier

NORMAL_CLASS = "normal"
DEFAULT_RISK_BANDS = {"medium": 0.30, "high": 0.60, "critical": 0.80}


@dataclass
class DetectionResult:
    """One scored window."""

    anomaly_score: float
    is_anomaly: bool
    attack_type: str | None
    confidence: float | None
    risk_score: float
    severity: str
    reconstruction_error: float
    model_version: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "anomaly_score": self.anomaly_score,
            "is_anomaly": self.is_anomaly,
            "attack_type": self.attack_type,
            "confidence": self.confidence,
            "risk_score": self.risk_score,
            "severity": self.severity,
            "reconstruction_error": self.reconstruction_error,
            "model_version": self.model_version,
        }


def severity_for(score: float, bands: dict[str, float] | None = None) -> str:
    """Map a risk score onto the severity bands the schema stores."""
    limits = bands or DEFAULT_RISK_BANDS
    if score >= limits["critical"]:
        return "CRITICAL"
    if score >= limits["high"]:
        return "HIGH"
    if score >= limits["medium"]:
        return "MEDIUM"
    return "LOW"


class Detector:
    """Scores flow windows with a persisted autoencoder and classifier."""

    def __init__(
        self,
        autoencoder: LSTMAutoencoder,
        classifier: LSTMClassifier | None,
        scaler: FlowScaler,
        class_names: tuple[str, ...],
        threshold: float,
        error_scale: float,
        model_version: str,
        sequence_length: int,
        risk_bands: dict[str, float] | None = None,
    ) -> None:
        self.autoencoder = autoencoder
        self.classifier = classifier
        self.scaler = scaler
        self.class_names = class_names
        self.threshold = threshold
        self.error_scale = error_scale
        self.model_version = model_version
        self.sequence_length = sequence_length
        self.risk_bands = risk_bands or dict(DEFAULT_RISK_BANDS)

    # -- construction ------------------------------------------------------
    @classmethod
    def from_directory(cls, directory: Path, model_version: str) -> Detector:
        """Load every artifact from a checkpoint directory and its manifest."""
        directory = Path(directory)
        manifest_path = directory / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"manifest not found: {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        autoencoder, _ = load_autoencoder(directory / "autoencoder.pt")
        classifier: LSTMClassifier | None = None
        if (directory / "classifier.pt").is_file():
            classifier, _ = load_classifier(directory / "classifier.pt")

        scaler = FlowScaler.load(directory / "scaler.joblib")
        # Every artifact must agree on the input width. A mismatch loads without
        # error and then fails on every real window, so refuse it here, loudly.
        widths = {
            "scaler": len(scaler.feature_names),
            "autoencoder": autoencoder.n_features,
            "manifest": int(manifest.get("n_features", len(scaler.feature_names))),
        }
        if classifier is not None:
            widths["classifier"] = classifier.n_features
        if len(set(widths.values())) != 1:
            raise ValueError(f"checkpoint artifacts disagree on feature count: {widths}")
        return cls(
            autoencoder=autoencoder,
            classifier=classifier,
            scaler=scaler,
            class_names=tuple(manifest["class_names"]),
            threshold=float(manifest["threshold"]),
            error_scale=float(manifest["error_scale"]),
            model_version=model_version,
            sequence_length=int(manifest["sequence_length"]),
            risk_bands=manifest.get("risk_bands"),
        )

    # -- scoring -----------------------------------------------------------
    def _scale(self, features: np.ndarray | pd.DataFrame) -> np.ndarray:
        if isinstance(features, pd.DataFrame):
            frame = features
        else:
            array = np.asarray(features, dtype=np.float64)
            if array.ndim != 2:
                raise ValueError(f"expected a 2-D (T, F) window, got shape {array.shape}")
            frame = pd.DataFrame(array, columns=self.scaler.feature_names)
        return self.scaler.transform(frame)

    def score(self, features: np.ndarray | pd.DataFrame) -> DetectionResult:
        """Score one window of **raw** (unscaled) flows.

        This is the path the backend uses: it holds raw feature values and the
        scaler fitted at training time does the rest.
        """
        return self.score_scaled(self._scale(features))

    def score_scaled(self, scaled: np.ndarray) -> DetectionResult:
        """Score one window that has **already** been through the scaler.

        Kept separate from :meth:`score` so evaluation can feed windows straight
        from the processed arrays without the scaler being applied twice, which
        is exactly the mistake the consistency check exists to catch.
        """
        array = np.asarray(scaled, dtype=np.float32)
        if array.ndim != 2 or array.shape[0] != self.sequence_length:
            raise ValueError(
                f"expected a ({self.sequence_length}, n_features) window, got shape {array.shape}"
            )

        batch = torch.from_numpy(np.ascontiguousarray(array)).float().unsqueeze(0)
        error = float(self.autoencoder.reconstruction_error(batch).item())
        anomaly_score = float(normalise_errors(np.asarray([error]), self.error_scale)[0])
        is_anomaly = error >= self.threshold

        attack_type: str | None = None
        confidence: float | None = None
        if self.classifier is not None:
            with torch.no_grad():
                probabilities = torch.softmax(self.classifier(batch), dim=1)[0]
                index = int(torch.argmax(probabilities).item())
                confidence = float(probabilities[index].item())
            label = self.class_names[index]
            attack_type = None if label == NORMAL_CLASS else label

        risk_score = (
            anomaly_score if is_anomaly else min(anomaly_score, self.risk_bands["medium"] * 0.99)
        )
        return DetectionResult(
            anomaly_score=round(anomaly_score, 6),
            is_anomaly=bool(is_anomaly),
            attack_type=attack_type,
            confidence=None if confidence is None else round(confidence, 6),
            risk_score=round(min(risk_score, 1.0), 6),
            severity=severity_for(risk_score, self.risk_bands),
            reconstruction_error=round(error, 8),
            model_version=self.model_version,
        )


__all__ = ["DEFAULT_RISK_BANDS", "NORMAL_CLASS", "DetectionResult", "Detector", "severity_for"]
