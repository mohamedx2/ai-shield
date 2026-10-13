"""Request/response schemas for the protection engine (§16, §19)."""

from __future__ import annotations

from datetime import datetime

from pydantic import Field, field_validator

from app.schemas.common import ApiModel


class BlockRequest(ApiModel):
    """Body of ``POST /api/v1/protection/block`` (admin only)."""

    ip: str = Field(
        description="IP to block. Validated and normalized server-side; "
        "loopback, private, link-local and reserved ranges are always rejected."
    )
    reason: str = Field(min_length=3, max_length=500)
    duration_seconds: int | None = Field(
        default=None,
        ge=1,
        le=86400,
        description="Override of BLOCK_DURATION_SECONDS. Omit to use the configured value.",
    )
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
    detection_id: int | None = None

    @field_validator("ip")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class BlockResult(ApiModel):
    ip: str
    status: str = Field(description="active | expired | unblocked | failed | rejected")
    executed: bool = Field(description="True only if a firewall command really ran")
    reason: str
    mode: str = Field(description="monitor | automatic")
    message: str


class UnblockRequest(ApiModel):
    ip: str
    reason: str = Field(default="manual unblock", min_length=1, max_length=500)

    @field_validator("ip")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()


class UnblockResult(ApiModel):
    ip: str
    status: str
    executed: bool
    mode: str
    message: str


class BlockedIpRead(ApiModel):
    id: int
    ip: str
    reason: str
    risk_score: float
    attack_type: str | None
    detection_id: int | None
    created_at: datetime
    expires_at: datetime | None
    released_at: datetime | None
    status: str
    backend: str
    executed: bool
    backend_output: str | None


__all__ = [
    "BlockRequest",
    "BlockResult",
    "BlockedIpRead",
    "UnblockRequest",
    "UnblockResult",
]
