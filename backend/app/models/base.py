"""Declarative base and shared column types.

All timestamps are timezone-aware (``TIMESTAMP WITH TIME ZONE``) because the
detector correlates events across two independent clocks: Loki's log time and
the API's own ingestion time. Naive timestamps in that comparison silently
produce 0- or 4-hour errors.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Explicit constraint names keep Alembic autogenerate from inventing new ones
# on every run, which otherwise produces empty no-op migrations.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Base class for every AI-Shield table."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    # SQLAlchemy reads this to map `dict[str, Any]` annotations to JSONB.
    # Annotated ClassVar is required so it is not treated as a mapped column.
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        dict[str, Any]: JSONB,
    }


# Reusable column helpers -------------------------------------------------


def utcnow_column() -> Mapped[datetime]:
    """Server-side ``now()``; avoids clock skew between app and database."""
    return mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )


__all__ = ["JSONB", "NAMING_CONVENTION", "Base", "utcnow_column"]
