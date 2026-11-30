"""Tests for the detection inference service and ``GET /api/v1/model``.

The model-loading tests need torch and the ML package (``src``), which are only
present in an ``INSTALL_INFERENCE=true`` image. They skip cleanly otherwise, so
the default unit suite still runs on a laptop without the ML dependencies.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.detection import DetectorService

N_FEATURES = 3
SEQ_LEN = 8
VERSION = "test-model-v1"


def _build_checkpoint(root: Path) -> Path:
    """Write a tiny, valid checkpoint directory and return it."""
    pytest.importorskip("torch")
    pytest.importorskip("src.inference.detector")

    import numpy as np
    import pandas as pd

    from src.features.engineering import FlowScaler
    from src.models.lstm import LSTMAutoencoder, LSTMClassifier, save_checkpoint

    rng = np.random.default_rng(0)
    columns = [f"f{index}" for index in range(N_FEATURES)]
    train = pd.DataFrame(rng.random((64, N_FEATURES)) * 5.0, columns=columns)
    scaler = FlowScaler.fit(train, kind="standard", clip_quantile=0.999)

    directory = root / VERSION
    directory.mkdir(parents=True, exist_ok=True)
    scaler.save(directory / "scaler.joblib")

    autoencoder = LSTMAutoencoder(n_features=N_FEATURES, hidden_size=8, latent_size=4)
    save_checkpoint(
        autoencoder,
        directory / "autoencoder.pt",
        {
            "n_features": N_FEATURES,
            "hidden_size": 8,
            "latent_size": 4,
            "num_layers": 1,
            "dropout": 0.0,
        },
    )

    classifier = LSTMClassifier(
        n_features=N_FEATURES, n_classes=2, hidden_size=8, num_layers=1, dropout=0.0
    )
    save_checkpoint(
        classifier,
        directory / "classifier.pt",
        {
            "n_features": N_FEATURES,
            "n_classes": 2,
            "hidden_size": 8,
            "num_layers": 1,
            "dropout": 0.0,
        },
    )

    (directory / "manifest.json").write_text(
        json.dumps(
            {
                "model_version": VERSION,
                "class_names": ["normal", "dos"],
                "feature_columns": columns,
                "n_features": N_FEATURES,
                "sequence_length": SEQ_LEN,
                "stride": 2,
                "synthetic": True,
                "seed": 0,
                "threshold": 0.5,
                "error_scale": 1.0,
            }
        ),
        encoding="utf-8",
    )
    return directory


# --- service -------------------------------------------------------------
def test_service_reports_reason_when_no_checkpoint(tmp_path: Path) -> None:
    service = DetectorService(tmp_path, sequence_length=SEQ_LEN)
    assert service.load() is False
    assert service.is_ready is False
    assert "no checkpoint" in service.reason
    assert service.threshold is None
    assert service.classes == []


def test_service_loads_and_scores_a_window(tmp_path: Path) -> None:
    _build_checkpoint(tmp_path)
    import numpy as np

    service = DetectorService(tmp_path, sequence_length=SEQ_LEN, model_version=VERSION)
    assert service.load() is True
    assert service.is_ready is True
    assert service.threshold == pytest.approx(0.5)
    assert service.classes == ["normal", "dos"]
    assert service.sequence_length == SEQ_LEN

    window = np.random.default_rng(1).random((SEQ_LEN, N_FEATURES))
    result = service.score(window)
    assert 0.0 <= result.anomaly_score <= 1.0
    assert 0.0 <= result.risk_score <= 1.0
    assert result.severity in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
    assert result.model_version == VERSION


def test_service_raises_when_scoring_without_a_model(tmp_path: Path) -> None:
    np = pytest.importorskip("numpy")  # absent from the API-only test image

    service = DetectorService(tmp_path, sequence_length=SEQ_LEN)
    with pytest.raises(RuntimeError):
        service.score(np.zeros((SEQ_LEN, N_FEATURES)))


# --- GET /api/v1/model ----------------------------------------------------
def test_model_endpoint_reports_not_loaded_by_default(client: TestClient) -> None:
    response = client.get("/api/v1/model")
    assert response.status_code == 200
    body = response.json()
    assert body["loaded"] is False
    assert body["reason"] is not None
    assert body["classes"] == []
    assert body["threshold"] == {}


def test_model_endpoint_reports_loaded_when_service_present(tmp_path: Path, app) -> None:  # type: ignore[no-untyped-def]
    _build_checkpoint(tmp_path)
    service = DetectorService(tmp_path, sequence_length=SEQ_LEN, model_version=VERSION)
    assert service.load() is True

    with TestClient(app) as client:
        app.state.detector = service
        response = client.get("/api/v1/model")

    assert response.status_code == 200
    body = response.json()
    assert body["loaded"] is True
    assert body["autoencoder_version"] == VERSION
    assert body["classifier_version"] == VERSION
    assert body["classes"] == ["normal", "dos"]
    assert body["threshold"]["value"] == pytest.approx(0.5)
    assert body["reason"] is None


# --- /health readiness ----------------------------------------------------
def test_health_reports_detector_disabled(client: TestClient) -> None:
    body = client.get("/health").json()
    detector = next(c for c in body["components"] if c["name"] == "detector")
    assert detector["status"] == "disabled"


__all__: list[str] = []
