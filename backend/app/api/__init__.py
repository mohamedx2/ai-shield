"""HTTP API layer."""

from app.api.dependencies import require_admin
from app.api.v1 import api_router

__all__ = ["api_router", "require_admin"]
