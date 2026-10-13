"""SQLAlchemy ORM models for AI-Shield.

Importing this package registers every table on ``Base.metadata``, which is
what Alembic autogenerate and ``--help`` introspection rely on.
"""

from app.models.alert import Alert
from app.models.base import NAMING_CONVENTION, Base
from app.models.blocked_ip import BlockedIp
from app.models.detection import Detection
from app.models.enums import (
    ActionType,
    AlertChannel,
    AlertStatus,
    BlockStatus,
    EventType,
    LogSource,
    ModelType,
    Severity,
)
from app.models.model_version import ModelVersion
from app.models.security_event import SecurityEvent
from app.models.system_action import SystemAction

__all__ = [
    "NAMING_CONVENTION",
    "ActionType",
    "Alert",
    "AlertChannel",
    "AlertStatus",
    "Base",
    "BlockStatus",
    "BlockedIp",
    "Detection",
    "EventType",
    "LogSource",
    "ModelType",
    "ModelVersion",
    "SecurityEvent",
    "Severity",
    "SystemAction",
]
