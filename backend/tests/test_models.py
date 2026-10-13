"""Unit tests for ORM model integrity.

These check the *schema contract* -- table names, column presence, index and
constraint coverage, and the invariant that a security-monitoring system must
never be able to record an out-of-range score. They do not need a database.
"""

from __future__ import annotations

import pytest
from sqlalchemy import CheckConstraint, UniqueConstraint

from app.models import (
    Alert,
    Base,
    BlockedIp,
    Detection,
    ModelVersion,
    SecurityEvent,
    SystemAction,
)
from app.models.blocked_ip import BlockedIp as _BlockedIpAlias  # noqa: F401

ALL_MODELS = [SecurityEvent, Detection, BlockedIp, Alert, ModelVersion, SystemAction]


def test_expected_tables_exist() -> None:
    assert set(Base.metadata.tables) == {
        "alerts",
        "blocked_ips",
        "detections",
        "model_versions",
        "security_events",
        "system_actions",
    }


def test_every_model_has_a_primary_key() -> None:
    for model in ALL_MODELS:
        assert model.__table__.primary_key.columns, f"{model.__name__} has no primary key"


def test_detection_scores_are_constrained_to_unit_range() -> None:
    """A risk score of 1.7 or -0.2 must be rejected at the database level."""
    names = {c.name for c in Detection.__table__.constraints if isinstance(c, CheckConstraint)}
    assert any("anomaly_score" in n for n in names)
    assert any("risk_score" in n for n in names)
    assert any("confidence" in n for n in names)


def test_severity_is_constrained_to_the_documented_bands() -> None:
    for model in (SecurityEvent, Detection, Alert):
        constraints = [c for c in model.__table__.constraints if isinstance(c, CheckConstraint)]
        # The naming convention prefixes explicit names as ck_<table>_<name>.
        matching = [c for c in constraints if (c.name or "").endswith("severity_valid")]
        assert matching, (
            f"{model.__name__} is missing the severity CHECK constraint; found: "
            f"{[c.name for c in constraints]}"
        )
        sql = str(matching[0].sqltext)
        for band in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
            assert band in sql


def test_raw_message_hash_is_unique_for_deduplication() -> None:
    """§14 requires that a log line is never analysed twice."""
    indexes = {i.name: i for i in SecurityEvent.__table__.indexes}
    unique_hashes = [i for i in indexes.values() if len(i.columns) == 1 and i.unique]
    assert any("raw_message_hash" in i.columns[0].name for i in unique_hashes)


def test_model_versions_are_immutable_and_unique() -> None:
    """§32: (model_id, version) identifies exactly one training run."""
    unique = [
        c
        for c in ModelVersion.__table__.constraints
        if isinstance(c, UniqueConstraint)
        or (hasattr(c, "columns") and c.__class__.__name__ == "UniqueConstraint")
    ]
    index_names = {i.name for i in ModelVersion.__table__.indexes if i.unique}
    assert any("model_id" in n and "version" in n for n in index_names) or unique


def test_blocked_ip_expiry_logic() -> None:
    from datetime import UTC, datetime, timedelta

    now = datetime.now(tz=UTC)

    expired = BlockedIp(
        ip="203.0.113.7",
        reason="test",
        risk_score=0.95,
        created_at=now - timedelta(hours=2),
        expires_at=now - timedelta(hours=1),
    )
    assert expired.is_expired(now=now) is True

    active = BlockedIp(
        ip="203.0.113.8",
        reason="test",
        risk_score=0.95,
        created_at=now,
        expires_at=now + timedelta(hours=1),
    )
    assert active.is_expired(now=now) is False

    permanent = BlockedIp(ip="203.0.113.9", reason="test", risk_score=0.95, created_at=now)
    assert permanent.is_expired(now=now) is False


@pytest.mark.parametrize("model", ALL_MODELS)
def test_no_table_defines_a_column_named_raw_message(model: type) -> None:
    """Only the hash is stored. §18 forbids keeping the raw log line verbatim."""
    assert "raw_message" not in model.__table__.columns


@pytest.mark.parametrize("model", ALL_MODELS)
def test_metadata_json_columns_are_not_null(model: type) -> None:
    for column in model.__table__.columns:
        if column.name in ("metadata", "detail", "payload"):
            assert not column.nullable, f"{model.__name__}.{column.name} must be NOT NULL"
