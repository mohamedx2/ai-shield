"""``detections`` -- one ML inference result over one event window (§18)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JSONB, Base
from app.models.enums import Severity


class Detection(Base):
    """An anomaly score, an optional attack class and the resulting risk score.

    ``model_version`` records the *deployed* model identifier, never a mutable
    "latest" pointer, so a detection row can always be reproduced against the
    exact weights that produced it (§32).
    """

    __tablename__ = "detections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, comment="Window end time"
    )

    anomaly_score: Mapped[float] = mapped_column(
        Float, nullable=False, comment="Normalized autoencoder reconstruction error in [0, 1]"
    )
    is_anomaly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    attack_type: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True, comment="Classifier label, NULL when NORMAL"
    )
    confidence: Mapped[float | None] = mapped_column(
        Float, nullable=True, comment="Softmax confidence of attack_type in [0, 1]"
    )

    risk_score: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    severity: Mapped[str] = mapped_column(
        String(16), nullable=False, default=Severity.LOW.value, index=True
    )

    model_version: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, comment="e.g. lstm-autoencoder-v1"
    )
    source_ip: Mapped[str | None] = mapped_column(String(45), nullable=True, index=True)
    event_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="Events in the analysed sequence"
    )

    # The dominant source IP of the window, kept separate from source_ip so a
    # dashboard can attribute a detection without re-reading the sequence.
    behavioral_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, comment="Rule-based behavioural component of the risk"
    )
    sequence_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    latency_ms: Mapped[float | None] = mapped_column(
        Float, nullable=True, comment="Wall-clock inference time for this window"
    )
    detail: Mapped[dict[str, object]] = mapped_column(
        "detail", JSONB, nullable=False, default=dict, comment="Per-model score breakdown"
    )

    __table_args__ = (
        CheckConstraint(
            "anomaly_score >= 0.0 AND anomaly_score <= 1.0", name="anomaly_score_range"
        ),
        CheckConstraint("risk_score >= 0.0 AND risk_score <= 1.0", name="risk_score_range"),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)",
            name="confidence_range",
        ),
        CheckConstraint("severity IN ('LOW','MEDIUM','HIGH','CRITICAL')", name="severity_valid"),
        Index("ix_detections_ts_severity", "timestamp", "severity"),
        Index("ix_detections_ts_model", "timestamp", "model_version"),
    )

    def __repr__(self) -> str:
        return (
            f"<Detection id={self.id} anomaly={self.anomaly_score:.3f} "
            f"risk={self.risk_score:.3f} severity={self.severity}>"
        )


__all__ = ["Detection"]
