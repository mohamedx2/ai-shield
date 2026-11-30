"""API v1 router.

Mounted by ``app.main`` at ``/api/v1``. Phase 1 exposes ``/stats``. The
remaining routers listed in §19 land in their respective phases and are
registered here as they appear:

* Phase 3  -> ``events``      (log parser + normalized event store)
* Phase 8  -> ``detections``  (inference results)
* Phase 8  -> ``model``       (active model info)  -- routed below
* Phase 9  -> ``attacks``     (classifier breakdowns)
* Phase 13 -> ``protection``  (block / unblock, admin-only)

Registering a router only when its subsystem exists is deliberate: an
endpoint that returns 501 with an explanation beats an endpoint that returns
made-up data.
"""

from fastapi import APIRouter

from app.api.v1 import detections, model, stats

api_router = APIRouter()
api_router.include_router(stats.router)
api_router.include_router(model.router)
api_router.include_router(detections.router)

__all__ = ["api_router"]
