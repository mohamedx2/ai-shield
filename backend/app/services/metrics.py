"""Prometheus instrumentation for the AI-Shield detection service (§22).

The metric names here are the contract with ``observability/prometheus`` and
with the Grafana dashboard, so they are defined once, in one registry, and
never redefined elsewhere.

Phase 1 registers the counters and gauges but nothing increments them yet --
they are wired up in Phases 8-13 as the code paths that actually produce
detections and protection actions land. A metric that exists but is never
incremented is honest; a metric that is fabricated to make a dashboard look
busy is not.
"""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, Info

# Dedicated registry so importing the app never mutates prometheus_client's
# global default registry (which would break tests and duplicate metrics).
REGISTRY = CollectorRegistry(auto_describe=True)

PREFIX = "ai"

# --- Detection pipeline (§22) --------------------------------------------
detection_total = Counter(
    f"{PREFIX}_detection_total",
    "Total inference windows evaluated by the detector.",
    labelnames=("outcome",),  # normal | anomaly | error
    registry=REGISTRY,
)

anomaly_total = Counter(
    f"{PREFIX}_anomaly_total",
    "Windows whose anomaly score exceeded the deployed threshold.",
    labelnames=("model_version",),
    registry=REGISTRY,
)

attack_classification_total = Counter(
    f"{PREFIX}_attack_classification_total",
    "Attack-class predictions emitted by the LSTM classifier.",
    labelnames=("attack_type", "model_version"),
    registry=REGISTRY,
)

inference_total = Counter(
    f"{PREFIX}_inference_total",
    "Individual model forward passes, including per-window sub-calls.",
    labelnames=("model", "result"),
    registry=REGISTRY,
)

detection_latency_seconds = Histogram(
    f"{PREFIX}_detection_latency_seconds",
    "End-to-end latency of a detection window (parse + features + models + persist).",
    labelnames=("stage",),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=REGISTRY,
)

# --- Risk engine (§15) ----------------------------------------------------
risk_score = Histogram(
    f"{PREFIX}_risk_score",
    "Distribution of computed risk scores.",
    buckets=(0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0),
    registry=REGISTRY,
)

risk_level_total = Counter(
    f"{PREFIX}_risk_level_total",
    "Detections bucketed by severity band.",
    labelnames=("severity",),
    registry=REGISTRY,
)

# --- Log ingestion (§6, §9) ----------------------------------------------
events_ingested_total = Counter(
    f"{PREFIX}_events_ingested_total",
    "Normalized log events accepted from the log source.",
    labelnames=("source", "event_type"),
    registry=REGISTRY,
)

events_deduplicated_total = Counter(
    f"{PREFIX}_events_deduplicated_total",
    "Events skipped because their raw-line hash was already processed.",
    registry=REGISTRY,
)

events_failed_total = Counter(
    f"{PREFIX}_events_failed_total",
    "Events that could not be parsed or persisted.",
    labelnames=("source", "reason"),
    registry=REGISTRY,
)

# --- Protection engine (§16) ---------------------------------------------
protection_actions_total = Counter(
    f"{PREFIX}_protection_actions_total",
    "Defensive actions attempted by the protection engine.",
    labelnames=("action", "result"),  # action=TEMPORARY_BLOCK, result=success|denied|failed
    registry=REGISTRY,
)

protection_rejections_total = Counter(
    f"{PREFIX}_protection_rejections_total",
    "Block requests refused by a safety rule (private IP, allowlist, rate cap).",
    labelnames=("rule",),
    registry=REGISTRY,
)

blocked_ips_active = Gauge(
    f"{PREFIX}_blocked_ips_active",
    "Currently active IP blocks.",
    registry=REGISTRY,
)

# --- Alerting (§17) -------------------------------------------------------
alerts_total = Counter(
    f"{PREFIX}_alerts_total",
    "Alert delivery attempts.",
    labelnames=("channel", "status"),
    registry=REGISTRY,
)

# --- Ingestion pipeline health -------------------------------------------
loki_lag_seconds = Gauge(
    f"{PREFIX}_loki_lag_seconds",
    "Seconds between the newest event timestamp and wall clock.",
    registry=REGISTRY,
)

detector_last_success_unixtime = Gauge(
    f"{PREFIX}_detector_last_success_unixtime",
    "Unix time of the last successful detection cycle; 0 if never.",
    registry=REGISTRY,
)

detector_errors_total = Counter(
    f"{PREFIX}_detector_errors_total",
    "Detection-cycle failures.",
    labelnames=("stage",),
    registry=REGISTRY,
)

# --- Build / model provenance (MLOps, §32) --------------------------------
build_info = Info(
    f"{PREFIX}_build",
    "Static build and deployment information.",
    registry=REGISTRY,
)

active_model_info = Info(
    f"{PREFIX}_active_model",
    "Currently deployed model versions and their anomaly threshold.",
    registry=REGISTRY,
)


def record_detection(*, outcome: str, latency_seconds: float | None = None) -> None:
    """Increment the detection counters for one evaluated window."""
    detection_total.labels(outcome=outcome).inc()
    if latency_seconds is not None:
        detection_latency_seconds.labels(stage="window_total").observe(latency_seconds)


def record_protection_action(*, action: str, result: str) -> None:
    """Increment the protection action counter."""
    protection_actions_total.labels(action=action, result=result).inc()


__all__ = [
    "REGISTRY",
    "active_model_info",
    "alerts_total",
    "anomaly_total",
    "attack_classification_total",
    "blocked_ips_active",
    "build_info",
    "detection_latency_seconds",
    "detection_total",
    "detector_errors_total",
    "detector_last_success_unixtime",
    "events_deduplicated_total",
    "events_failed_total",
    "events_ingested_total",
    "inference_total",
    "loki_lag_seconds",
    "protection_actions_total",
    "protection_rejections_total",
    "record_detection",
    "record_protection_action",
    "risk_level_total",
    "risk_score",
]
