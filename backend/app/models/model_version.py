"""``model_versions`` -- the MLOps model registry (§32).

Nothing here is ever updated in place. Retraining a model inserts a new row
with a new ``version``; the previously deployed row keeps ``is_active=False``
forever. This is what makes "which weights produced detection #4711?" a
question with a real answer.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import JSONB, Base
from app.models.enums import ModelType


class ModelVersion(Base):
    """Immutable record of one training run."""

    __tablename__ = "model_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    model_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True, comment="Stable family id, e.g. lstm-autoencoder"
    )
    version: Mapped[str] = mapped_column(
        String(128), nullable=False, index=True, comment="e.g. lstm-autoencoder-v1"
    )
    model_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ModelType.AUTOENCODER
    )

    dataset: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        comment="Dataset A/B/C identifier + split, e.g. loghub-hdfs:test",
    )
    trained_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    hyperparameters: Mapped[dict[str, Any]] = mapped_column(
        "hyperparameters", JSONB, nullable=False, default=dict
    )
    metrics: Mapped[dict[str, Any]] = mapped_column(
        "metrics", JSONB, nullable=False, default=dict, comment="Measured, never estimated"
    )
    threshold: Mapped[dict[str, Any]] = mapped_column(
        "threshold", JSONB, nullable=False, default=dict, comment="Method + value + selection stats"
    )
    split_strategy: Mapped[str] = mapped_column(
        String(64), nullable=False, default="temporal", comment="temporal | stratified | random"
    )
    git_commit: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="NULL when built outside a git checkout"
    )
    artifact_path: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="Path to the .pt checkpoint and preprocessing artifacts"
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True, comment="Currently deployed"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "model_type IN ('lstm_autoencoder','lstm_classifier',"
            "'gru_autoencoder','gru_classifier')",
            name="model_type_valid",
        ),
        CheckConstraint(
            "split_strategy IN ('temporal','stratified','random')", name="split_strategy_valid"
        ),
        Index("uq_model_versions_model_id_version", "model_id", "version", unique=True),
        Index("ix_model_versions_active", "model_type", "is_active"),
    )

    def __repr__(self) -> str:
        return f"<ModelVersion {self.version} type={self.model_type} active={self.is_active}>"


__all__ = ["ModelVersion"]
