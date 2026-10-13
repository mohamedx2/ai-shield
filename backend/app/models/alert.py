"""``alerts`` -- outbound notification attempts (§17, §18).

Alert payloads are stored so an operator can audit exactly what was sent,
including the suppressed case (severity below the configured floor).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JSONB, Base
from app.models.enums import AlertChannel, AlertStatus, Severity


class Alert(Base):
    """One alert delivery attempt."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    detection_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True, index=True, comment="NULL for alerts not tied to a detection"
    )
    severity: Mapped[str] = mapped_column(
        String(16), nullable=False, default=Severity.MEDIUM.value, index=True
    )
    channel: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AlertChannel.WEBHOOK.value
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AlertStatus.SENT.value, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(
        Text, nullable=False, comment="Redacted, never contains secrets"
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        "payload", JSONB, nullable=False, default=dict, comment="Structured alert body"
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("channel IN ('webhook','telegram','email')", name="channel_valid"),
        CheckConstraint("status IN ('sent','failed','suppressed')", name="status_valid"),
        CheckConstraint("severity IN ('LOW','MEDIUM','HIGH','CRITICAL')", name="severity_valid"),
        Index("ix_alerts_ts_severity", "timestamp", "severity"),
    )

    def __repr__(self) -> str:
        return (
            f"<Alert id={self.id} channel={self.channel} status={self.status} sev={self.severity}>"
        )


__all__ = ["Alert"]
