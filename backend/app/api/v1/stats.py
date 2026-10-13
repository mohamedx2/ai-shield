"""``GET /api/v1/stats`` -- aggregate counters for the dashboards (§19, §20).

Every number here is a real aggregate over the ``security_events`` and
``detections`` tables. Nothing is estimated or defaulted to a plausible value:
an empty database yields zeros, which is the correct answer.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import RateLimitDep
from app.database import get_session
from app.logging_config import get_logger
from app.models import BlockedIp, Detection, ModelVersion, SecurityEvent
from app.schemas.common import ErrorResponse
from app.schemas.detection import StatsResponse

router = APIRouter(prefix="/stats", tags=["stats"])
logger = get_logger(__name__)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get(
    "",
    response_model=StatsResponse,
    summary="Aggregate detection and event statistics",
    responses={500: {"model": ErrorResponse, "description": "Database error"}},
)
async def get_stats(
    session: SessionDep,
    _: RateLimitDep,
    window_minutes: Annotated[int, Query(ge=1, le=1440)] = 60,
    top_n: Annotated[int, Query(ge=1, le=20)] = 10,
) -> StatsResponse:
    """Counts, severity breakdown, top source IPs and the active model.

    Args:
        window_minutes: Rolling window for the "last hour" style figures.
        top_n: How many entries to return in ``top_source_ips``.
    """
    now = datetime.now(tz=UTC)
    window_start = now - timedelta(minutes=window_minutes)
    hour_start = now - timedelta(hours=1)

    total_events = (await session.scalar(select(func.count()).select_from(SecurityEvent))) or 0
    events_last_hour = (
        await session.scalar(
            select(func.count())
            .select_from(SecurityEvent)
            .where(SecurityEvent.timestamp >= hour_start)
        )
        or 0
    )

    total_detections = (await session.scalar(select(func.count()).select_from(Detection))) or 0
    anomalies_total = (
        await session.scalar(
            select(func.count()).select_from(Detection).where(Detection.is_anomaly.is_(True))
        )
        or 0
    )
    anomalies_last_hour = (
        await session.scalar(
            select(func.count())
            .select_from(Detection)
            .where(Detection.is_anomaly.is_(True), Detection.timestamp >= window_start)
        )
        or 0
    )

    severity_rows = (
        await session.execute(
            select(Detection.severity, func.count())
            .where(Detection.timestamp >= window_start)
            .group_by(Detection.severity)
        )
    ).all()
    severity_breakdown = {name: int(count) for name, count in severity_rows}

    critical_last_hour = severity_breakdown.get("CRITICAL", 0)
    high_last_hour = severity_breakdown.get("HIGH", 0)

    active_blocks = (
        await session.scalar(
            select(func.count())
            .select_from(BlockedIp)
            .where(BlockedIp.status == "active", BlockedIp.executed.is_(True))
        )
        or 0
    )

    top_ip_rows = (
        await session.execute(
            select(SecurityEvent.source_ip, func.count().label("n"))
            .where(SecurityEvent.source_ip.is_not(None), SecurityEvent.timestamp >= window_start)
            .group_by(SecurityEvent.source_ip)
            .order_by(func.count().desc())
            .limit(top_n)
        )
    ).all()
    top_source_ips = [{"ip": ip, "events": int(n)} for ip, n in top_ip_rows]

    active_model = await session.scalar(
        select(ModelVersion)
        .where(ModelVersion.is_active.is_(True))
        .order_by(ModelVersion.trained_at.desc())
    )

    avg_latency = await session.scalar(
        select(func.avg(Detection.latency_ms)).where(Detection.timestamp >= window_start)
    )

    return StatsResponse(
        generated_at=now,
        window_minutes=window_minutes,
        total_events=int(total_events),
        events_last_hour=int(events_last_hour),
        total_detections=int(total_detections),
        anomalies_last_hour=int(anomalies_last_hour),
        anomalies_total=int(anomalies_total),
        critical_last_hour=int(critical_last_hour),
        high_last_hour=int(high_last_hour),
        active_blocks=int(active_blocks),
        top_source_ips=top_source_ips,
        severity_breakdown=severity_breakdown,
        active_model=active_model.version if active_model else None,
        model_version=active_model.version if active_model else None,
        avg_inference_latency_ms=round(float(avg_latency), 2) if avg_latency is not None else None,
    )


__all__ = ["router"]
