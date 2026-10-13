"""``security_events`` -- the normalized, redacted log event (§7, §18).

Privacy contract (§33): ``message`` is passed through the redactor before it
reaches this table, and ``raw_message_hash`` is a SHA-256 digest of the *raw*
line. The digest supports exact-duplicate suppression (§14) without keeping a
second copy of the log text.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JSONB, Base
from app.models.enums import EventType, LogSource, Severity


class SecurityEvent(Base):
    """One normalized log line."""

    __tablename__ = "security_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # Event time as reported by the log source, not ingestion time.
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
        comment="Event time from the log source (timezone-aware)",
    )
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )

    source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=LogSource.UNKNOWN.value,
        comment="Log stream: auth | syslog | nginx | docker | lab | unknown",
    )
    service: Mapped[str] = mapped_column(
        String(64), nullable=False, default="unknown", comment="sshd | nginx | docker | ..."
    )
    host: Mapped[str] = mapped_column(String(255), nullable=False, default="unknown")

    event_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default=EventType.UNKNOWN.value,
        index=True,
        comment="Normalized event type from the §7 taxonomy",
    )
    source_ip: Mapped[str | None] = mapped_column(
        String(45), nullable=True, index=True, comment="Client IP, IPv6-safe length"
    )
    username: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)

    severity: Mapped[str] = mapped_column(
        String(16), nullable=False, default=Severity.LOW.value, index=True
    )

    raw_message_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="SHA-256 of the raw line; duplicate suppression key",
    )
    message: Mapped[str | None] = mapped_column(Text, nullable=True, comment="Redacted message")
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        comment="Parser-extracted fields, redacted",
    )

    __table_args__ = (
        CheckConstraint("severity IN ('LOW','MEDIUM','HIGH','CRITICAL')", name="severity_valid"),
        # Deduplication must be fast: the detector checks the newest slice of
        # this table on every poll.
        Index("ix_security_events_ts_ip", "timestamp", "source_ip"),
        Index("ix_security_events_hash_unique", "raw_message_hash", unique=True),
    )

    def __repr__(self) -> str:
        return (
            f"<SecurityEvent id={self.id} type={self.event_type} "
            f"ip={self.source_ip} ts={self.timestamp.isoformat()}>"
        )


__all__ = ["SecurityEvent"]
