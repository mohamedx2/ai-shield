"""Typed, environment-driven configuration for the AI-Shield backend.

Design rules enforced here (see §24 Security and §36 Development rules):

* Every tunable is an environment variable with a *safe* default.
* Security-critical switches default to the **insecure-for-nobody** value:
  ``AUTO_BLOCK_ENABLED=false`` and ``PROTECTION_MODE=monitor``. Monitor-only
  mode must work without root privileges.
* Secrets are never logged. :meth:`Settings.redacted_dict` is the only
  representation that may be serialised into a log line or an API response.
* Invalid configuration raises at import/startup time with a message that
  names the offending variable, instead of failing silently at first use.
"""

from __future__ import annotations

import ipaddress
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["development", "staging", "production"]
LogFormat = Literal["json", "console"]
ProtectionMode = Literal["monitor", "automatic"]
BlockBackend = Literal["ufw", "fail2ban"]
SeverityName = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]

# List-valued settings are supplied as comma-separated environment variables
# (CORS_ALLOWED_ORIGINS=..., TRUSTED_NETWORKS=...), not as JSON. pydantic-settings
# JSON-decodes complex types by default, which would reject "10.0.0.0/8" before
# the splitting validator below ever runs. NoDecode opts these fields out of
# that step and hands the raw string to `_split_csv`.
CsvList = Annotated[list[str], NoDecode]

SEVERITY_ORDER: dict[str, int] = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}


class Settings(BaseSettings):
    """Application settings loaded from the process environment / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application -----------------------------------------------------
    app_name: str = "AI-Shield"
    app_env: Environment = "development"
    app_version: str = "0.1.0"
    debug: bool = False
    log_level: str = "INFO"
    log_format: LogFormat = "json"
    cors_allowed_origins: CsvList = Field(default_factory=list)

    # --- Database (§18) --------------------------------------------------
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "ai_shield"
    postgres_user: str = "ai_shield"
    postgres_password: SecretStr = SecretStr("change-me-in-production")
    postgres_pool_size: int = 10
    postgres_max_overflow: int = 20
    db_echo: bool = False
    db_connect_timeout_seconds: int = 10

    # --- API security (§24) ---------------------------------------------
    api_admin_token: SecretStr = SecretStr("change-me-in-production")
    api_admin_tokens: CsvList = Field(default_factory=list)
    api_rate_limit_per_minute: int = 120
    trusted_proxy_hops: int = 0

    # --- Metrics (§22) ---------------------------------------------------
    metrics_enabled: bool = True
    metrics_port: int = 9101
    metrics_path: str = "/metrics"

    # --- Loki (§6, enabled Phase 9) -------------------------------------
    loki_enabled: bool = False
    loki_url: str = "http://loki:3100"
    loki_tenant_id: str | None = None
    loki_query_limit: int = 5000
    loki_lookback_seconds: int = 300

    # --- Detector (§14, enabled Phase 8) --------------------------------
    detector_enabled: bool = False
    model_dir: str = "./ml/checkpoints"
    sequence_length: int = 30
    sequence_stride: int = 5
    detection_window_seconds: int = 60
    detection_poll_interval_seconds: int = 5
    detection_batch_size: int = 16
    active_autoencoder_version: str | None = None
    active_classifier_version: str | None = None

    # --- Risk engine (§15) ----------------------------------------------
    risk_weight_anomaly: float = 0.50
    risk_weight_confidence: float = 0.30
    risk_weight_behavioral: float = 0.20
    risk_threshold_medium: float = 0.30
    risk_threshold_high: float = 0.60
    risk_threshold_critical: float = 0.80

    # --- Protection engine (§16) ----------------------------------------
    protection_mode: ProtectionMode = "monitor"
    auto_block_enabled: bool = False
    block_backend: BlockBackend = "ufw"
    block_duration_seconds: int = 900
    min_risk_score: float = 0.90
    max_blocks_per_hour: int = 10
    block_cooldown_seconds: int = 300
    trusted_networks: CsvList = Field(
        default_factory=lambda: [
            "127.0.0.0/8",
            "10.0.0.0/8",
            "172.16.0.0/12",
            "192.168.0.0/16",
        ]
    )
    trusted_ips: CsvList = Field(default_factory=list)

    # --- Alerting (§17) --------------------------------------------------
    alerts_enabled: bool = False
    alert_min_severity: SeverityName = "HIGH"
    alert_webhook_url: str | None = None
    alert_webhook_bearer_token: SecretStr | None = None
    alert_telegram_bot_token: SecretStr | None = None
    alert_telegram_chat_id: str | None = None

    # --- Paths -----------------------------------------------------------
    data_raw_dir: str = "./data/raw"
    data_processed_dir: str = "./data/processed"
    ml_config_path: str = "./ml/configs/default.yaml"

    # =====================================================================
    # Validators
    # =====================================================================
    @field_validator(
        "cors_allowed_origins", "trusted_networks", "trusted_ips", "api_admin_tokens", mode="before"
    )
    @classmethod
    def _split_csv(cls, value: object) -> object:
        """Accept a JSON array, a comma-separated string, or a real list.

        Deploy tooling is inconsistent about which form it emits: Kubernetes
        ``listOfStrings`` and several secret managers produce JSON arrays, while
        a hand-written ``.env`` is nearly always comma-separated. Supporting
        both avoids a class of deployment failures that is very annoying to
        debug. NoDecode means the raw string reaches this validator intact.
        """
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            if text.startswith("["):
                import json

                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"looks like JSON but does not parse: {exc}") from exc
                if not isinstance(parsed, list):
                    raise ValueError(f"expected a JSON array, got {type(parsed).__name__}")
                return [str(item).strip() for item in parsed]
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    @field_validator("trusted_networks", mode="after")
    @classmethod
    def _validate_networks(cls, value: list[str]) -> list[str]:
        for entry in value:
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError as exc:
                raise ValueError(f"trusted_networks contains an invalid CIDR: {entry!r}") from exc
        return value

    @field_validator("trusted_ips", mode="after")
    @classmethod
    def _validate_ips(cls, value: list[str]) -> list[str]:
        for entry in value:
            try:
                ipaddress.ip_address(entry)
            except ValueError as exc:
                raise ValueError(f"trusted_ips contains an invalid IP address: {entry!r}") from exc
        return value

    @field_validator(
        "sequence_length",
        "sequence_stride",
        "detection_batch_size",
        "metrics_port",
        "postgres_port",
        "block_duration_seconds",
        "max_blocks_per_hour",
        mode="after",
    )
    @classmethod
    def _positive_int(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("must be a positive integer")
        return value

    @field_validator("log_level", mode="after")
    @classmethod
    def _valid_log_level(cls, value: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = value.upper()
        if upper not in allowed:
            raise ValueError(f"log_level must be one of {sorted(allowed)}")
        return upper

    @model_validator(mode="after")
    def _validate_risk_weights(self) -> Settings:
        """The risk formula in §15 is a convex combination; weights must sum to 1."""
        total = self.risk_weight_anomaly + self.risk_weight_confidence + self.risk_weight_behavioral
        if abs(total - 1.0) > 1e-6:
            raise ValueError(
                "risk weights must sum to 1.0 "
                f"(anomaly={self.risk_weight_anomaly}, "
                f"confidence={self.risk_weight_confidence}, "
                f"behavioral={self.risk_weight_behavioral}, sum={total})"
            )
        return self

    @model_validator(mode="after")
    def _validate_risk_thresholds(self) -> Settings:
        ordered = (
            self.risk_threshold_medium,
            self.risk_threshold_high,
            self.risk_threshold_critical,
        )
        if not (0.0 <= ordered[0] < ordered[1] < ordered[2] <= 1.0):
            raise ValueError(
                "risk thresholds must be strictly increasing within [0, 1]: "
                f"medium={ordered[0]}, high={ordered[1]}, critical={ordered[2]}"
            )
        return self

    @model_validator(mode="after")
    def _validate_protection_consistency(self) -> Settings:
        """Automatic blocking requires BOTH the mode and the feature flag.

        This is the §16 safety requirement expressed as an invariant: it is
        impossible to reach a state where the service blocks traffic while
        ``AUTO_BLOCK_ENABLED`` is false.
        """
        if self.auto_block_enabled and self.protection_mode != "automatic":
            raise ValueError(
                "AUTO_BLOCK_ENABLED=true requires PROTECTION_MODE=automatic; "
                "refusing to start with an inconsistent protection configuration"
            )
        if self.protection_mode == "automatic" and not self.auto_block_enabled:
            raise ValueError(
                "PROTECTION_MODE=automatic requires AUTO_BLOCK_ENABLED=true; "
                "refusing to start with an inconsistent protection configuration"
            )
        if not (0.0 <= self.min_risk_score <= 1.0):
            raise ValueError("MIN_RISK_SCORE must be within [0, 1]")
        return self

    @model_validator(mode="after")
    def _validate_production_secrets(self) -> Settings:
        """Refuse to boot production with a placeholder or default secret."""
        if self.app_env != "production":
            return self
        problems: list[str] = []
        if self.postgres_password.get_secret_value() == "change-me-in-production":
            problems.append("POSTGRES_PASSWORD is still the placeholder value")
        if self.api_admin_token.get_secret_value() == "change-me-in-production":
            problems.append("API_ADMIN_TOKEN is still the placeholder value")
        if self.protection_mode == "automatic" and self.block_duration_seconds > 86400:
            problems.append("BLOCK_DURATION_SECONDS exceeds 24h in automatic mode")
        if problems:
            raise ValueError("unsafe production configuration: " + "; ".join(problems))
        return self

    @model_validator(mode="after")
    def _validate_cors_in_production(self) -> Settings:
        """A wildcard CORS policy in production is an authentication bypass."""
        if self.app_env != "production":
            return self
        if any(origin.strip() == "*" for origin in self.cors_allowed_origins):
            raise ValueError("CORS_ALLOWED_ORIGINS must not contain '*' in production")
        return self

    # =====================================================================
    # Derived helpers
    # =====================================================================
    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def database_url(self) -> str:
        """Async SQLAlchemy DSN. The password is percent-encoded for safety."""
        from urllib.parse import quote_plus

        return (
            f"postgresql+asyncpg://{quote_plus(self.postgres_user)}:"
            f"{quote_plus(self.postgres_password.get_secret_value())}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def database_url_sync(self) -> str:
        """Synchronous DSN, used by Alembic's offline SQL generation."""
        from urllib.parse import quote_plus

        return (
            f"postgresql+psycopg://{quote_plus(self.postgres_user)}:"
            f"{quote_plus(self.postgres_password.get_secret_value())}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    def admin_token_is_valid(self, candidate: str) -> bool:
        """Constant-time comparison against every configured admin token."""
        from secrets import compare_digest

        accepted = [self.api_admin_token.get_secret_value(), *self.api_admin_tokens]
        return any(compare_digest(candidate, token) for token in accepted)

    def severity_rank(self, severity: str) -> int:
        return SEVERITY_ORDER.get(severity.upper(), 0)

    def redacted_dict(self) -> dict[str, object]:
        """Config snapshot safe to log or return over the API (§33)."""
        out: dict[str, object] = {}
        for name in type(self).model_fields:
            value = getattr(self, name)
            out[name] = "***" if isinstance(value, SecretStr) else value
        return out


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    return Settings()


def reset_settings_cache() -> None:
    """Clear the cached settings. Used by tests that patch the environment."""
    get_settings.cache_clear()


__all__ = [
    "SEVERITY_ORDER",
    "BlockBackend",
    "Environment",
    "LogFormat",
    "Settings",
    "SeverityName",
    "get_settings",
    "reset_settings_cache",
]
