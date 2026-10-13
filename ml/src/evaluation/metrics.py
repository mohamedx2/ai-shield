"""Evaluation metrics and threshold selection.

Every number produced here is measured on held-out data. Nothing is estimated.
The anomaly threshold is *selected* on the validation split and then frozen, so
the test numbers are honest rather than tuned on the test set.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import torch
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
    roc_auc_score,
)

from src.models.lstm import LSTMAutoencoder, LSTMClassifier


def autoencoder_errors(model: LSTMAutoencoder, sequences: np.ndarray) -> np.ndarray:
    """Reconstruction error per window, shape ``(M,)``."""
    if len(sequences) == 0:
        return np.zeros(0, dtype=np.float64)
    model.eval()
    errors: list[np.ndarray] = []
    with torch.no_grad():
        for start in range(0, len(sequences), 512):
            batch = torch.from_numpy(np.ascontiguousarray(sequences[start : start + 512])).float()
            errors.append(model.reconstruction_error(batch).numpy())
    return np.concatenate(errors).astype(np.float64)


def select_threshold(
    benign_errors: np.ndarray,
    all_errors: np.ndarray,
    is_attack: np.ndarray,
    percentiles: list[float],
) -> dict[str, Any]:
    """Pick the operating threshold that maximises validation F1.

    The candidate set is the benign-error quantiles named in the config, which
    ties each candidate to a concrete false-positive budget ("flag the top 1% of
    normal traffic"). The winner is still chosen by F1, so the reported point is
    the best of a defensible set rather than an arbitrary constant.
    """
    if len(benign_errors) == 0:
        raise ValueError("no benign validation windows: cannot select a threshold")

    best: dict[str, Any] | None = None
    for percentile in percentiles:
        threshold = float(np.quantile(benign_errors, percentile / 100.0))
        predicted = all_errors >= threshold
        precision, recall, f1, _ = precision_recall_fscore_support(
            is_attack, predicted, average="binary", zero_division=0
        )
        candidate = {
            "percentile": float(percentile),
            "threshold": threshold,
            "precision": float(precision),
            "recall": float(recall),
            "f1": float(f1),
        }
        if best is None or candidate["f1"] > best["f1"]:
            best = candidate

    assert best is not None
    best["candidates"] = [
        {
            "percentile": float(p),
            "threshold": float(np.quantile(benign_errors, p / 100.0)),
        }
        for p in percentiles
    ]
    return best


def anomaly_metrics(errors: np.ndarray, is_attack: np.ndarray, threshold: float) -> dict[str, Any]:
    """Threshold-dependent and threshold-free anomaly metrics on the test set."""
    predicted = errors >= threshold
    precision, recall, f1, _ = precision_recall_fscore_support(
        is_attack, predicted, average="binary", zero_division=0
    )
    matrix = confusion_matrix(is_attack, predicted, labels=[False, True]).ravel()
    tn, fp, fn, tp = (int(value) for value in matrix)

    result: dict[str, Any] = {
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(f1),
        "true_positives": tp,
        "false_positives": fp,
        "true_negatives": tn,
        "false_negatives": fn,
        "threshold": float(threshold),
        "n_windows": len(errors),
        "n_attack_windows": int(is_attack.sum()),
    }

    # AUCs need both classes present; a degenerate split has no honest value.
    if len(np.unique(is_attack)) > 1:
        result["roc_auc"] = float(roc_auc_score(is_attack, errors))
        result["pr_auc"] = float(average_precision_score(is_attack, errors))
    else:
        result["roc_auc"] = None
        result["pr_auc"] = None
    return result


def classifier_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    class_names: tuple[str, ...],
) -> dict[str, Any]:
    """Accuracy, macro-F1 and a full per-class report for the classifier."""
    labels = list(range(len(class_names)))
    report = classification_report(
        y_true,
        y_pred,
        labels=labels,
        target_names=list(class_names),
        zero_division=0,
        output_dict=True,
    )
    matrix = confusion_matrix(y_true, y_pred, labels=labels).tolist()
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
        "per_class": report,
        "confusion_matrix": matrix,
        "class_names": list(class_names),
    }


def normalise_errors(errors: np.ndarray, scale: float) -> np.ndarray:
    """Map errors to ``[0, 1]`` for the ``anomaly_score`` CHECK constraint.

    Dividing by a benign-error quantile and clipping keeps the mapping monotonic
    (so thresholding still works) and bounded (so the database accepts it). The
    scale is persisted with the checkpoint so the backend reproduces the exact
    stored score.
    """
    if scale <= 0:
        return np.zeros_like(errors, dtype=np.float64)
    return np.clip(errors / scale, 0.0, 1.0)


def choose_error_scale(benign_errors: np.ndarray, quantile: float) -> float:
    """Persisted denominator for :func:`normalise_errors`."""
    if len(benign_errors) == 0:
        return 1.0
    scale = float(np.quantile(benign_errors, quantile / 100.0))
    return scale if scale > 0 else 1.0


def predict_classes(
    model: LSTMClassifier, sequences: np.ndarray, batch_size: int = 512
) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(predicted_ids, confidences)`` for a batch of windows."""
    if len(sequences) == 0:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.float64)
    model.eval()
    ids: list[np.ndarray] = []
    confidences: list[np.ndarray] = []
    with torch.no_grad():
        for start in range(0, len(sequences), batch_size):
            batch = torch.from_numpy(
                np.ascontiguousarray(sequences[start : start + batch_size])
            ).float()
            probabilities = torch.softmax(model(batch), dim=1)
            confidence, predicted = probabilities.max(dim=1)
            ids.append(predicted.numpy())
            confidences.append(confidence.numpy())
    return np.concatenate(ids).astype(np.int64), np.concatenate(confidences).astype(np.float64)


__all__ = [
    "anomaly_metrics",
    "autoencoder_errors",
    "choose_error_scale",
    "classifier_metrics",
    "normalise_errors",
    "predict_classes",
    "select_threshold",
]
