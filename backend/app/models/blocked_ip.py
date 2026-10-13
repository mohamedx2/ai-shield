"""``blocked_ips`` -- the defensive-action ledger (§16, §18).

A row is written for every *intent*, including in ``monitor`` mode. In monitor
mode the row has ``status='failed'`` and ``backend_output`` recording that no
command was executed -- this keeps the audit trail honest, because a reader
can always tell the difference between "we decided not to block" and "we tried
and it failed".
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.enums import BlockStatus


class BlockedIp(Base):
    """A single IP block, temporary or permanent."""

    __tablename__ = "blocked_ips"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ip: Mapped[str] = mapped_column(
        String(45), nullable=False, index=True, comment="Canonical text form of the address"
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    attack_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detection_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True, index=True, comment="Detection that triggered the block"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True, comment="NULL = permanent"
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=BlockStatus.ACTIVE.value, index=True
    )
    backend: Mapped[str] = mapped_column(
        String(16), nullable=False, default="ufw", comment="ufw | fail2ban"
    )
    executed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, comment="True only if a firewall command really ran"
    )
    backend_output: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="Captured stdout/stderr or the monitor-mode reason"
    )

    __table_args__ = (
        CheckConstraint("status IN ('active','expired','unblocked','failed')", name="status_valid"),
        CheckConstraint("risk_score >= 0.0 AND risk_score <= 1.0", name="risk_score_range"),
        Index("ix_blocked_ips_active", "status", "expires_at"),
    )

    def is_expired(self, *, now: datetime | None = None) -> bool:
        """True when this block's TTL has elapsed."""
        if self.expires_at is None:
            return False
        return (now or datetime.now(tz=self.created_at.tzinfo)) >= self.expires_at

    def __repr__(self) -> str:
        return f"<BlockedIp ip={self.ip} status={self.status} expires_at={self.expires_at}>"


__all__ = ["BlockedIp"]
