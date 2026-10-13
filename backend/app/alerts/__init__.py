"""Alerting subsystem.

Populated in Phase 12. Supports webhook, Telegram and (optional) SMTP.
All outbound payloads pass through the shared redactor so that no alert body
can ever contain a password, token or API key (§17, §33).
"""

__all__: list[str] = []
