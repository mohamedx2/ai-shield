"""Async SQLAlchemy engine, session factory and FastAPI session dependency.

Schema management is handled exclusively by Alembic (``backend/alembic``).
This module deliberately does **not** call ``metadata.create_all``: in
production the schema must be reproducible from versioned migrations, and
auto-creation silently hides drift between the models and the database.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.config import Settings, get_settings
from app.logging_config import get_logger

logger = get_logger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def create_engine(settings: Settings | None = None) -> AsyncEngine:
    """Build a new async engine. Does not register it as the global engine."""
    settings = settings or get_settings()
    return create_async_engine(
        settings.database_url,
        echo=settings.db_echo,
        pool_size=settings.postgres_pool_size,
        max_overflow=settings.postgres_max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args={
            "timeout": settings.db_connect_timeout_seconds,
            "server_settings": {"application_name": settings.app_name},
        },
    )


def get_engine(settings: Settings | None = None) -> AsyncEngine:
    """Return the process-wide engine, creating it on first use."""
    global _engine
    if _engine is None:
        settings = settings or get_settings()
        _engine = create_engine(settings)
        logger.info("database.engine_created", pool_size=settings.postgres_pool_size)
    return _engine


def get_session_factory(settings: Settings | None = None) -> async_sessionmaker[AsyncSession]:
    """Return the process-wide session factory, creating it on first use."""
    global _session_factory
    if _session_factory is None:
        settings = settings or get_settings()
        _session_factory = async_sessionmaker(
            bind=get_engine(settings),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def dispose_engine() -> None:
    """Close all pooled connections. Called on application shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        logger.info("database.engine_disposed")
    _engine = None
    _session_factory = None


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a transactional session.

    The session is rolled back on any exception, so a failed request can never
    leave a half-written security event behind.
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Transactional session for use outside the request cycle (workers, scripts)."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def check_connection(settings: Settings | None = None) -> bool:
    """Round-trip ``SELECT 1``. Returns False instead of raising so /health can report it."""
    from sqlalchemy import text

    settings = settings or get_settings()
    engine = create_engine(settings)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("database.connection_failed", error=str(exc), error_type=type(exc).__name__)
        return False
    finally:
        await engine.dispose()


def build_null_pool_engine(settings: Settings | None = None) -> AsyncEngine:
    """Engine without connection pooling, for one-shot scripts and Alembic."""
    settings = settings or get_settings()
    return create_async_engine(settings.database_url, poolclass=NullPool, echo=settings.db_echo)


__all__ = [
    "build_null_pool_engine",
    "check_connection",
    "create_engine",
    "dispose_engine",
    "get_engine",
    "get_session",
    "get_session_factory",
    "session_scope",
]
