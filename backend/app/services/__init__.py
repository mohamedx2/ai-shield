"""Domain services.

Phase 1 hosts the Prometheus registry only. The detection, alerting and
protection services are added in Phases 8, 12 and 13 respectively.
"""

from app.services.metrics import REGISTRY, record_detection, record_protection_action

__all__ = ["REGISTRY", "record_detection", "record_protection_action"]
