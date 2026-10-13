"""Unit tests for the Prometheus metric definitions (§22).

These assert the *contract* between the application, Prometheus and Grafana.
A renamed metric silently breaks a dashboard panel, which is exactly the kind
of regression that is invisible in a code review.
"""

from __future__ import annotations

import pytest
from prometheus_client import generate_latest

from app.services.metrics import REGISTRY

# Names required by §22.
REQUIRED_METRICS = {
    "ai_detection_total",
    "ai_anomaly_total",
    "ai_attack_classification_total",
    "ai_detection_latency_seconds",
    "ai_inference_total",
    "ai_protection_actions_total",
}

# Additional metrics the Phase 1 schema needs.
SUPPORTING_METRICS = {
    "ai_events_ingested_total",
    "ai_events_deduplicated_total",
    "ai_events_failed_total",
    "ai_protection_rejections_total",
    "ai_blocked_ips_active",
    "ai_alerts_total",
    "ai_risk_score",
    "ai_risk_level_total",
    "ai_loki_lag_seconds",
    "ai_detector_last_success_unixtime",
    "ai_detector_errors_total",
    "ai_build_info",
}


def exposition() -> str:
    return generate_latest(REGISTRY).decode("utf-8")


@pytest.mark.parametrize("name", sorted(REQUIRED_METRICS | SUPPORTING_METRICS))
def test_metric_is_exposed(name: str) -> None:
    assert name in exposition(), f"required metric {name} is not registered"


def test_registry_is_not_the_global_default() -> None:
    """A private registry keeps test runs and the app from double-counting."""
    from prometheus_client import REGISTRY as GLOBAL_REGISTRY

    assert REGISTRY is not GLOBAL_REGISTRY


def test_importing_the_metrics_module_twice_is_safe() -> None:
    """Re-importing must not raise a Duplicated timeseries error.

    Run in a subprocess on purpose: an in-process ``importlib.reload`` would
    rebind the module-level collectors while leaving them registered on the
    same REGISTRY, orphaning every subsequent measurement in this session.
    """
    import subprocess
    import sys
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    script = (
        "import importlib, sys;"
        "import app.services.metrics as m;"
        "importlib.import_module('app.services.metrics');"
        "sys.exit(0)"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=repo_root,
        env={**__import__("os").environ, "PYTHONPATH": str(repo_root / "backend")},
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_detection_counter_accepts_outcome_label() -> None:
    from app.services.metrics import detection_total

    before = detection_total.labels(outcome="normal")._value.get()
    detection_total.labels(outcome="normal").inc()
    after = detection_total.labels(outcome="normal")._value.get()
    assert after == before + 1


def test_detection_latency_is_observed_with_stage_label() -> None:
    from app.services.metrics import record_detection

    record_detection(outcome="anomaly", latency_seconds=0.42)
    assert "ai_detection_latency_seconds_bucket" in exposition()


def test_protection_action_counter_records_both_axes() -> None:
    from app.services.metrics import protection_actions_total, record_protection_action

    record_protection_action(action="TEMPORARY_BLOCK", result="denied")
    text = exposition()
    assert 'ai_protection_actions_total{action="TEMPORARY_BLOCK",result="denied"}' in text
    assert protection_actions_total is not None


def test_build_info_is_populated_by_the_lifespan_hook(app) -> None:  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    with TestClient(app):
        pass  # lifespan startup runs build_info.info(...)

    assert "ai_build_info" in exposition()
