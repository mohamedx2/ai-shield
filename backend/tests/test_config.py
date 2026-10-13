"""Unit tests for configuration loading, validation and secret redaction."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings

BASE = {
    "APP_ENV": "development",
    "POSTGRES_PASSWORD": "unit-test-password",
    "API_ADMIN_TOKEN": "unit-test-token",
}


def settings(**overrides: object) -> Settings:
    return Settings(**{**BASE, **overrides})


# --- Happy path -----------------------------------------------------------
def test_defaults_are_monitor_only() -> None:
    """§16: the safe posture must be what you get by doing nothing."""
    s = settings()
    assert s.protection_mode == "monitor"
    assert s.auto_block_enabled is False
    assert s.detector_enabled is False
    assert s.alerts_enabled is False
    assert s.loki_enabled is False


def test_csv_env_values_are_split() -> None:
    s = settings(
        CORS_ALLOWED_ORIGINS="http://localhost:3001, https://ops.example.com",
        TRUSTED_NETWORKS="10.0.0.0/8, 192.168.0.0/16",
    )
    assert s.cors_allowed_origins == ["http://localhost:3001", "https://ops.example.com"]
    assert s.trusted_networks == ["10.0.0.0/8", "192.168.0.0/16"]


def test_json_array_env_values_still_parse() -> None:
    """NoDecode must not break the JSON form some deploy tools emit."""
    s = settings(CORS_ALLOWED_ORIGINS='["https://a.example.com", "https://b.example.com"]')
    assert s.cors_allowed_origins == ["https://a.example.com", "https://b.example.com"]


def test_whitespace_and_empty_csv_entries_are_dropped() -> None:
    s = settings(TRUSTED_NETWORKS=" 10.0.0.0/8 , ,192.168.0.0/16 ")
    assert s.trusted_networks == ["10.0.0.0/8", "192.168.0.0/16"]


def test_lists_can_still_be_passed_as_real_lists() -> None:
    s = settings(TRUSTED_NETWORKS=["10.0.0.0/8"], API_ADMIN_TOKENS=["a", "b"])
    assert s.trusted_networks == ["10.0.0.0/8"]
    assert s.api_admin_tokens == ["a", "b"]


def test_empty_csv_becomes_empty_list() -> None:
    s = settings(CORS_ALLOWED_ORIGINS="")
    assert s.cors_allowed_origins == []


def test_database_url_encodes_special_characters() -> None:
    """A password containing '@' or ':' must not corrupt the DSN."""
    s = settings(POSTGRES_PASSWORD="p@ss:w/rd")
    url = s.database_url
    assert "p%40ss%3Aw%2Frd" in url
    assert url.startswith("postgresql+asyncpg://ai_shield:")


# --- Risk engine invariants ---------------------------------------------
def test_risk_weights_must_sum_to_one() -> None:
    with pytest.raises(ValidationError, match=r"must sum to 1\.0"):
        settings(
            RISK_WEIGHT_ANOMALY=0.5,
            RISK_WEIGHT_CONFIDENCE=0.3,
            RISK_WEIGHT_BEHAVIORAL=0.5,
        )


def test_risk_thresholds_must_increase() -> None:
    with pytest.raises(ValidationError, match="strictly increasing"):
        settings(RISK_THRESHOLD_MEDIUM=0.6, RISK_THRESHOLD_HIGH=0.4, RISK_THRESHOLD_CRITICAL=0.8)


# --- Protection safety (§16) --------------------------------------------
def test_auto_block_without_automatic_mode_is_rejected() -> None:
    with pytest.raises(ValidationError, match="requires PROTECTION_MODE=automatic"):
        settings(PROTECTION_MODE="monitor", AUTO_BLOCK_ENABLED="true")


def test_automatic_mode_without_auto_block_is_rejected() -> None:
    with pytest.raises(ValidationError, match="requires AUTO_BLOCK_ENABLED=true"):
        settings(PROTECTION_MODE="automatic", AUTO_BLOCK_ENABLED="false")


def test_both_flags_together_is_accepted() -> None:
    s = settings(PROTECTION_MODE="automatic", AUTO_BLOCK_ENABLED="true")
    assert s.protection_mode == "automatic"
    assert s.auto_block_enabled is True


def test_invalid_trusted_network_is_rejected() -> None:
    with pytest.raises(ValidationError, match="invalid CIDR"):
        settings(TRUSTED_NETWORKS="10.0.0.0/8,not-a-cidr")


def test_invalid_trusted_ip_is_rejected() -> None:
    with pytest.raises(ValidationError, match="invalid IP address"):
        settings(TRUSTED_IPS="999.1.1.1")


# --- Production hardening (§24) -----------------------------------------
def test_production_rejects_placeholder_secrets() -> None:
    with pytest.raises(ValidationError, match="POSTGRES_PASSWORD is still the placeholder"):
        settings(APP_ENV="production", POSTGRES_PASSWORD="change-me-in-production")


def test_production_rejects_placeholder_admin_token() -> None:
    with pytest.raises(ValidationError, match="API_ADMIN_TOKEN is still the placeholder"):
        settings(APP_ENV="production", API_ADMIN_TOKEN="change-me-in-production")


def test_production_rejects_wildcard_cors() -> None:
    with pytest.raises(ValidationError, match="must not contain"):
        settings(APP_ENV="production", CORS_ALLOWED_ORIGINS="*")


def test_production_accepts_real_secrets() -> None:
    s = settings(APP_ENV="production", CORS_ALLOWED_ORIGINS="https://ops.example.com")
    assert s.is_production is True


# --- Validation -----------------------------------------------------------
@pytest.mark.parametrize("level", ["DEBUG", "info", "Warning", "ERROR"])
def test_log_level_is_case_insensitive(level: str) -> None:
    assert settings(LOG_LEVEL=level).log_level == level.upper()


def test_bad_log_level_is_rejected() -> None:
    with pytest.raises(ValidationError):
        settings(LOG_LEVEL="CHATTY")


def test_non_positive_sequence_length_is_rejected() -> None:
    with pytest.raises(ValidationError, match="positive integer"):
        settings(SEQUENCE_LENGTH="0")


# --- Secrets (§33) --------------------------------------------------------
def test_redacted_dict_never_exposes_secrets() -> None:
    s = settings()
    redacted = s.redacted_dict()
    assert redacted["postgres_password"] == "***"
    assert redacted["api_admin_token"] == "***"
    serialised = repr(redacted)
    assert "unit-test-password" not in serialised
    assert "unit-test-token" not in serialised


def test_admin_token_validation_is_exact() -> None:
    s = settings()
    assert s.admin_token_is_valid("unit-test-token")
    assert not s.admin_token_is_valid("unit-test-toke")
    assert not s.admin_token_is_valid("UNIT-TEST-TOKEN")
    assert not s.admin_token_is_valid("")


def test_admin_token_rotation_accepts_every_configured_token() -> None:
    s = settings(API_ADMIN_TOKENS="old-token, older-token")
    assert s.admin_token_is_valid("unit-test-token")
    assert s.admin_token_is_valid("old-token")
    assert s.admin_token_is_valid("older-token")
    assert not s.admin_token_is_valid("newest-token")


def test_severity_rank_ordering() -> None:
    s = settings()
    ranks = [s.severity_rank(x) for x in ("LOW", "MEDIUM", "HIGH", "CRITICAL")]
    assert ranks == sorted(ranks)
    assert ranks == [0, 1, 2, 3]
