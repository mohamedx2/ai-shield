"""``system_actions`` -- append-only audit log for every action taken (§16, §18).

This is the traceability backbone. It records what the protection engine
*intended* to do, what it actually did, and any error text returned by the
firewall backend. Attempts in monitor mode are logged here with
``action='MONITOR_ONLY'`` and ``success=True`` -- "we deliberately did nothing"
is a decision worth recording.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JSONB, Base


class SystemAction(Base):
    """One recorded action."""

    __tablename__ = "system_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    action: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        index=True,
        comment="LOG | ALERT | TEMPORARY_BLOCK | UNBLOCK | MONITOR_ONLY",
    )
    target: Mapped[str] = mapped_column(
        String(255), nullable=False, comment="What was acted on: IP, model version, webhook ..."
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    detection_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True, index=True, comment="Originating detection, when applicable"
    )
    duration_ms: Mapped[float | None] = mapped_column(
        Float, nullable=True, comment="Wall-clock duration of the executed command"
    )
    detail: Mapped[dict[str, object]] = mapped_column("detail", JSONB, nullable=False, default=dict)

    __table_args__ = (
        CheckConstraint(
            "action IN ('LOG','ALERT','TEMPORARY_BLOCK','UNBLOCK','MONITOR_ONLY')",
            name="action_valid",
        ),
        Index("ix_system_actions_ts_action", "timestamp", "action"),
    )

    def __repr__(self) -> str:
        return f"<SystemAction {self.action} target={self.target} success={self.success}>"


__all__ = ["SystemAction"]
