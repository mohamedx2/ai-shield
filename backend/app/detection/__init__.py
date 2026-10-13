"""Detection subsystem.

Phase 8 hosts the inference service: the model runner that turns a window of
features into an anomaly score and attack class. Log parsing and the rolling
sequence buffer (Phase 3-4, 9) feed it; the trained weights come from ``ml/``.
"""

from app.detection.service import DetectorService, WindowDetection

__all__ = ["DetectorService", "WindowDetection"]
