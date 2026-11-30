"""Validate the provisioned Grafana dashboards against the real stack.

Two things get checked, because both fail silently in normal use:

1. The dashboard files are valid JSON. A malformed file is skipped by Grafana's
   provisioner without an error, so the dashboard simply never appears.
2. Every PromQL expression parses. Grafana stores a bad expression happily and
   only reports it when someone opens the panel, so an unreadable query is
   indistinguishable from a quiet metric until that moment.

Expressions are sent to the running Prometheus rather than parsed locally, so
what is validated here is exactly what Prometheus will run later.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DASHBOARD_DIR = Path(__file__).resolve().parent.parent / "observability" / "grafana" / "dashboards"

# Prometheus is deliberately not published to the host, so this normally runs
# on the compose network. The override exists for the case where a developer
# has bound 9090 locally and does not want to start a throwaway container.
PROMETHEUS = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090").rstrip("/")

# Checked once, up front, rather than ignored. PROMETHEUS_URL is operator input;
# without this, a `file://` value would turn a PromQL validation step into a
# local file read and report the result as a passing check.
if not PROMETHEUS.startswith(("http://", "https://")):
    msg = f"PROMETHEUS_URL must be http(s), got {PROMETHEUS!r}"
    raise SystemExit(msg)


def promql_syntax_ok(expression: str) -> tuple[bool, str]:
    """Ask Prometheus to parse an expression. Returns (ok, detail)."""
    query = urllib.parse.urlencode({"query": expression})
    url = f"{PROMETHEUS}/api/v1/query?{query}"
    try:
        with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310
            body = json.load(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        return False, f"HTTP {exc.code}: {detail[:200]}"
    except urllib.error.URLError as exc:
        return False, f"cannot reach Prometheus: {exc.reason}"

    if body.get("status") != "success":
        return False, str(body.get("error"))[:200]
    # Prometheus reports a bad expression as a 200 with status "error", so the
    # check above is load-bearing rather than defensive.
    return True, ""


def walk_panels(panels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return every panel, descending into collapsed rows."""
    found: list[dict[str, Any]] = []
    for panel in panels:
        found.append(panel)
        if panel.get("type") == "row" and panel.get("panels"):
            found.extend(walk_panels(panel["panels"]))
    return found


def main() -> int:
    if not DASHBOARD_DIR.is_dir():
        print(f"FAIL  dashboard directory missing: {DASHBOARD_DIR}")
        return 1

    files = sorted(DASHBOARD_DIR.glob("*.json"))
    if not files:
        print(f"FAIL  no dashboards in {DASHBOARD_DIR} -- the provider has nothing to load")
        return 1

    failures = 0
    checked_exprs = 0

    for path in files:
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"  FAIL  {path.name}: cannot read ({exc})")
            failures += 1
            continue

        # Grafana tolerates a __comment key but the file must still be an
        # object; a JSON array here would be silently unusable.
        try:
            dashboard = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"  FAIL  {path.name}: invalid JSON -- {exc}")
            failures += 1
            continue

        if not isinstance(dashboard, dict):
            print(
                f"  FAIL  {path.name}: top level must be an object, got {type(dashboard).__name__}"
            )
            failures += 1
            continue

        for required in ("title", "uid", "panels", "schemaVersion"):
            if required not in dashboard:
                print(f"  FAIL  {path.name}: missing '{required}'")
                failures += 1

        panels = walk_panels(dashboard.get("panels", []))
        targets = 0
        file_failures = 0

        for panel in panels:
            for target in panel.get("targets", []):
                expression = target.get("expr")
                if not expression:
                    continue
                targets += 1
                ok, detail = promql_syntax_ok(expression)
                checked_exprs += 1
                if not ok:
                    print(f"  FAIL  {path.name} / panel '{panel.get('title')}': {expression}")
                    print(f"        {detail}")
                    file_failures += 1

        status = "PASS" if file_failures == 0 else "FAIL"
        print(
            f"  {status}  {path.name}: {len(panels)} panels, "
            f"{targets} queries, uid={dashboard.get('uid')}"
        )
        failures += file_failures

    print()
    if failures:
        print(f"{failures} dashboard problem(s) found.")
        return 1
    print(f"All {len(files)} dashboard(s) valid; {checked_exprs} PromQL expression(s) parse.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
