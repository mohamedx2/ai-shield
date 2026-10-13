"""Response schemas for ``security_events``."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from app.schemas.common import ApiModel


class SecurityEventRead(ApiModel):
    id: int
    timestamp: datetime
    ingested_at: datetime
    source: str
    service: str
    host: str
    event_type: str
    source_ip: str | None
    username: str | None
    status: str | None
    severity: str
    raw_message_hash: str = Field(description="SHA-256 digest; the raw line is not stored")
    message: str | None
    metadata: dict[str, Any] = Field(default_factory=dict)


__all__ = ["SecurityEventRead"]
