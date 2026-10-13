#!/usr/bin/env python3
"""Validate ``.env`` without printing any secret values.

Run this before ``docker compose up``. It performs the same checks the
application performs at startup, so a misconfiguration is reported here with a
readable message instead of as a container that crash-loops.

    python scripts/check_env.py
    python scripts/check_env.py --env .env

Exit codes: ``0`` configuration is usable, ``1`` at least one blocking problem.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

PLACEHOLDERS = {
    "change-me-in-production",
    "changeme",
    "secret",
    "password",
    "admin",
}

GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
DIM = "\033[2m"
RESET = "\033[0m"


def load_env_file(path: Path) -> dict[str, str]:
    """Minimal .env reader. Does not override variables already exported."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", default=".env", help="path to the .env file")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="treat warnings (placeholder secrets in development) as failures",
    )
    args = parser.parse_args()

    env_path = Path(args.env)
    if not env_path.is_absolute():
        env_path = REPO_ROOT / env_path

    file_values = load_env_file(env_path)
    for key, value in file_values.items():
        os.environ.setdefault(key, value)

    errors: list[str] = []
    warnings: list[str] = []

    # --- File presence ----------------------------------------------------
    if not env_path.exists():
        errors.append(f"{env_path.name} not found. Run: cp .env.example .env && make secrets")
        for message in errors:
            print(f"{RED}ERROR{RESET}  {message}")
        return 1

    # --- Import the real settings so the app's own validators run ---------
    try:
        from app.config import Settings
    except ImportError as exc:
        print(f"{RED}ERROR{RESET}  cannot import app.config: {exc}")
        print(f"{DIM}       run: pip install -r backend/requirements.txt{RESET}")
        return 1

    try:
        settings = Settings()
    except Exception as exc:
        print(f"{RED}ERROR{RESET}  configuration is invalid:\n")
        print(f"  {exc}")
        print(f"\n{DIM}Every message above names the offending variable.{RESET}")
        return 1

    # --- Credential quality ----------------------------------------------
    def check_secret(name: str, value: str) -> None:
        if not value:
            errors.append(f"{name} is empty")
            return
        if value.lower() in PLACEHOLDERS:
            message = f"{name} still holds the placeholder value {value!r}"
            (errors if settings.is_production else warnings).append(message)
        elif len(value) < 24:
            message = f"{name} is only {len(value)} characters; use at least 24"
            (errors if settings.is_production else warnings).append(message)

    check_secret("POSTGRES_PASSWORD", settings.postgres_password.get_secret_value())
    check_secret("API_ADMIN_TOKEN", settings.api_admin_token.get_secret_value())
    if not settings.is_production:
        check_secret("GRAFANA_ADMIN_PASSWORD", os.environ.get("GRAFANA_ADMIN_PASSWORD", ""))

    # --- Safety posture (§16) ---------------------------------------------
    print()
    print(f"{DIM}Protection posture{RESET}")
    print(f"  mode              = {settings.protection_mode}")
    print(f"  auto_block        = {settings.auto_block_enabled}")
    print(f"  backend           = {settings.block_backend}")
    print(f"  min_risk_score    = {settings.min_risk_score}")
    print(f"  block_duration_s  = {settings.block_duration_seconds}")
    print(f"  max_blocks/hour   = {settings.max_blocks_per_hour}")
    if settings.auto_block_enabled:
        warnings.append(
            "AUTO_BLOCK_ENABLED is TRUE. The protection engine will execute real "
            "firewall commands. Confirm this is a lab host."
        )

    # --- Subsystems (§35) -------------------------------------------------
    print(f"\n{DIM}Enabled subsystems{RESET}")
    for label, enabled in (
        ("detector", settings.detector_enabled),
        ("loki", settings.loki_enabled),
        ("alerts", settings.alerts_enabled),
        ("metrics", settings.metrics_enabled),
    ):
        marker = f"{GREEN}on{RESET}" if enabled else f"{DIM}off{RESET}"
        print(f"  {label:<10} {marker}")

    if settings.detector_enabled and not settings.loki_enabled:
        errors.append("DETECTOR_ENABLED=true requires LOKI_ENABLED=true")
        if settings.alerts_enabled and not (
            settings.alert_webhook_url or settings.alert_telegram_bot_token
        ):
            errors.append(
                "ALERTS_ENABLED=true but neither ALERT_WEBHOOK_URL nor "
                "ALERT_TELEGRAM_BOT_TOKEN is set"
            )

    # --- Exposed surface (§23) -------------------------------------------
    print(f"\n{DIM}Published ports{RESET}")
    for var, port, service in (
        ("BACKEND_BIND_ADDRESS", 8000, "backend"),
        ("GRAFANA_BIND_ADDRESS", 3000, "grafana"),
        ("FRONTEND_BIND_ADDRESS", 3001, "frontend"),
    ):
        address = os.environ.get(var, "127.0.0.1")
        # S104: comparing against the literal is the whole point of the check.
        is_public = address == "0.0.0.0"  # noqa: S104
        exposure = f"{YELLOW}public{RESET}" if is_public else f"{DIM}localhost{RESET}"
        print(f"  {service:<10} :{port:<6} {exposure}")
        if is_public and not settings.is_production:
            warnings.append(
                f"{var}=0.0.0.0 publishes {service} on all interfaces without a "
                "TLS reverse proxy in front"
            )

    print("\n  postgres       internal only (no published port)")
    print("  loki           internal only")
    print("  prometheus     internal only")

    # --- Report -----------------------------------------------------------
    for message in warnings:
        print(f"\n{YELLOW}WARN{RESET}   {message}")
    for message in errors:
        print(f"{RED}ERROR{RESET}  {message}")

    print()
    if errors:
        print(f"{RED}FAILED{RESET}  {len(errors)} blocking problem(s).")
        return 1
    if warnings and args.strict:
        print(f"{RED}FAILED{RESET}  --strict: {len(warnings)} warning(s) treated as errors.")
        return 1
    if warnings:
        print(f"{GREEN}OK{RESET}      usable, with {len(warnings)} warning(s).")
    else:
        print(f"{GREEN}OK{RESET}      configuration is valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
