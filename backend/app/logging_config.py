"""Structured logging (JSON in production, coloured console in development).

The backend emits one JSON object per line so that Loki can parse and query
log fields directly instead of running regexes over rendered text (§21).
"""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog

from app.config import Settings, get_settings

_configured = False


def _console_renderer() -> Any:
    return structlog.dev.ConsoleRenderer(colors=sys.stdout.isatty())


def configure_logging(settings: Settings | None = None, *, force: bool = False) -> None:
    """Idempotently configure stdlib logging + structlog.

    Args:
        settings: Settings to use. Defaults to the process-wide singleton.
        force: Reconfigure even if already configured (used by tests).
    """
    global _configured
    if _configured and not force:
        return

    settings = settings or get_settings()
    level = getattr(logging, settings.log_level, logging.INFO)

    # Uvicorn installs its own handlers; route them through the root logger so
    # access logs and application logs share one JSON format.
    shared: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if settings.log_format == "console" and not settings.is_production:
        renderer: Any = _console_renderer()
    else:
        renderer = structlog.processors.JSONRenderer()

    structlog.configure(
        processors=[
            *shared,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True

    _configured = True


def get_logger(name: str | None = None, **initial: Any) -> structlog.stdlib.BoundLogger:
    """Return a bound structlog logger."""
    return structlog.stdlib.get_logger(name, **initial)


__all__ = ["configure_logging", "get_logger"]
