"""Enumerated string values stored in the database.

These are plain ``str`` columns with a CHECK constraint rather than native
PostgreSQL ``ENUM`` types: adding a value to a native enum requires
``ALTER TYPE`` and a lock, which is painful in a monitoring system that must
keep ingesting while it upgrades. CHECK constraints give the same integrity
guarantee with a cheap, online migration.
"""

from __future__ import annotations

from enum import StrEnum


class Severity(StrEnum):
    """Risk severity bands, from §15."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class EventType(StrEnum):
    """Normalized log event types, from §7."""

    SSH_FAILED_LOGIN = "ssh_failed_login"
    SSH_SUCCESS_LOGIN = "ssh_success_login"
    SSH_INVALID_USER = "ssh_invalid_user"
    SUDO_COMMAND = "sudo_command"
    NGINX_REQUEST = "nginx_request"
    NGINX_4XX = "nginx_4xx"
    NGINX_5XX = "nginx_5xx"
    DOCKER_ERROR = "docker_error"
    SYSTEM_ERROR = "system_error"
    CONNECTION_ATTEMPT = "connection_attempt"
    UNKNOWN = "unknown"


class LogSource(StrEnum):
    """Which log stream an event was read from."""

    AUTH = "auth"
    SYSLOG = "syslog"
    NGINX = "nginx"
    DOCKER = "docker"
    LAB = "lab"
    UNKNOWN = "unknown"


class BlockStatus(StrEnum):
    ACTIVE = "active"
    EXPIRED = "expired"
    UNBLOCKED = "unblocked"
    FAILED = "failed"


class AlertChannel(StrEnum):
    WEBHOOK = "webhook"
    TELEGRAM = "telegram"
    EMAIL = "email"


class AlertStatus(StrEnum):
    SENT = "sent"
    FAILED = "failed"
    SUPPRESSED = "suppressed"


class ActionType(StrEnum):
    """Defensive actions the protection engine may take (§16)."""

    LOG = "LOG"
    ALERT = "ALERT"
    TEMPORARY_BLOCK = "TEMPORARY_BLOCK"
    UNBLOCK = "UNBLOCK"
    MONITOR_ONLY = "MONITOR_ONLY"


class ModelType(StrEnum):
    AUTOENCODER = "lstm_autoencoder"
    CLASSIFIER = "lstm_classifier"
    GRU_AUTOENCODER = "gru_autoencoder"
    GRU_CLASSIFIER = "gru_classifier"


__all__ = [
    "ActionType",
    "AlertChannel",
    "AlertStatus",
    "BlockStatus",
    "EventType",
    "LogSource",
    "ModelType",
    "Severity",
]
