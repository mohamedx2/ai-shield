"""Protection engine.

Populated in Phase 13. Phase 1 owns only the *configuration invariants* that
make the engine safe: ``Settings`` refuses to start when ``AUTO_BLOCK_ENABLED``
and ``PROTECTION_MODE`` disagree (see ``app/config.py``).

The non-negotiable rules implemented here in Phase 13, restated so they are
visible at the point of use:

* Never block loopback, link-local, multicast, unspecified or reserved ranges.
* Never block anything covered by TRUSTED_NETWORKS or TRUSTED_IPS.
* Never execute a command in ``monitor`` mode.
* Never pass model- or log-derived text to a shell: argument arrays only,
  ``shell=False``.
* Cooldown per IP, plus a global MAX_BLOCKS_PER_HOUR cap.
* Every attempt is written to ``system_actions`` and ``blocked_ips``.
"""

__all__: list[str] = []
