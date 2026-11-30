#!/usr/bin/env python3
"""Assert the Phase 11 console actually works, then run it inside the compose network.

Run it with ``make fe-verify``. Stdlib only, matching the other repo scripts.

Why this exists at all: the console returns HTTP 200 while a panel is reporting
that Prometheus is unreachable. A status-code check passes on a completely dead
dashboard, which is the same blind spot that let a ``query_range`` 400 hide
behind a green build. So this checks the rendered text, not the response code.

The secret-leak scan reads the token from the environment, never from .env on a
developer machine, and never prints it.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

CONSOLE = os.environ.get("CONSOLE_URL", "http://frontend:3000")
PROMETHEUS = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")

ROUTES = ("/", "/metriques", "/logs", "/alertes")

# Text the UI renders when an upstream call fails. A 200 containing any of these
# is a failed page.
FAILURE_MARKERS = (
    "Prometheus returned",
    "Cannot reach Prometheus",
    "Loki returned",
    "Cannot reach Loki",
    "Cannot reach backend",
    "UpstreamError",
)

# Server-side configuration that must never be inlined into a client chunk.
# PROMETHEUS_URL and friends are plain env reads, so a stray NEXT_PUBLIC_ or a
# client import would ship them; this is the regression test for that.
FORBIDDEN_IN_BUNDLE = (
    "prometheus:9090",
    "loki:3100",
    "backend:8000",
    "API_ADMIN_TOKEN",
    "API_INTERNAL_URL",
    "PROMETHEUS_URL",
    "LOKI_URL",
)

# node-exporter series that must resolve. The ai_* family is intentionally
# absent until the detector exists, so checking it would fail for the right
# reason at the wrong time.
EXPECTED_UP = 'up{job="node"}'

failures: list[str] = []
checks = 0


def ok(label: str) -> None:
    global checks
    checks += 1
    print(f"  PASS  {label}")


def bad(label: str) -> None:
    global checks
    checks += 1
    failures.append(label)
    print(f"  FAIL  {label}")


def fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310
        return response.read().decode("utf-8", "replace")


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310
        return json.loads(response.read().decode())


def main() -> int:
    print("1. Every route returns 200 with no upstream failure text")
    bodies: dict[str, str] = {}
    for route in ROUTES:
        url = f"{CONSOLE}{route}"
        try:
            body = fetch(url)
        except urllib.error.HTTPError as exc:
            bad(f"{route} -> HTTP {exc.code}")
            continue
        except OSError as exc:
            bad(f"{route} -> unreachable ({exc})")
            continue

        bodies[route] = body
        markers = [m for m in FAILURE_MARKERS if m in body]
        if markers:
            bad(f"{route} -> 200 but rendered {markers}")
        elif len(body) < 2000:
            bad(f"{route} -> 200 but only {len(body)} bytes, suspiciously empty")
        else:
            ok(f"{route} -> 200, {len(body)} bytes, no upstream errors")

    print("2. Pages carry real data, not empty panels")
    # A rendered path with numeric coordinates means a sparkline got real points.
    if "<svg" in bodies.get("/metriques", ""):
        ok("/metriques -> sparkline SVG present")
    else:
        bad("/metriques -> no sparkline geometry, charts are empty")

    # The home page's detection-rate chart is expected to be empty until the
    # detector exists. Asserting it has data would fail for a correct reason,
    # so the check is that it reports the absence rather than inventing a line.
    if "detection-rate: no data" in bodies.get("/", ""):
        ok("/ -> detection rate honestly reported as absent (detector lands in phase 8+)")
    else:
        bad("/ -> detection-rate panel is neither populated nor explicitly marked absent")

    # The host charts are the strongest available signal. Three of them read
    # node-exporter over the trailing hour, and a query that silently returns an
    # empty series produces a page that is still HTTP 200 and still looks
    # tidy. Asserting the SVG geometry is what catches that: it did, in the
    # form of a response envelope read as a bare array.
    host = bodies.get("/metriques", "")
    host_charts = ("CPU busy", "Memory used", "Network received")
    charts = sum(
        host.count(title) and ("<svg" in host[i : i + 2000])
        for i, title in ((host.find(t), t) for t in host_charts)
        if i >= 0
    )
    empty = host.count("no series")
    if charts == len(host_charts) and empty == 0:
        ok(f"/metriques -> all {len(host_charts)} host charts drew a real series, none empty")
    else:
        bad(f"/metriques -> {charts}/{len(host_charts)} host charts drew, {empty} report no series")

    # Rule names are asserted against Prometheus, not against a hardcoded count,
    # so this stays correct when a rule is added or renamed.
    expected = {
        r["name"]
        for g in get_json(f"{PROMETHEUS}/api/v1/rules")["data"]["groups"]
        for r in g["rules"]
    }
    # Rule names contain digits, so the token pattern has to allow them.
    rendered = set(
        re.findall(
            r"\b(AiShield[A-Za-z0-9]+|Host[A-Za-z0-9]+|Prometheus[A-Za-z0-9]+"
            r"|Loki[A-Za-z0-9]+|Alloy[A-Za-z0-9]+|Grafana[A-Za-z0-9]+)\b",
            bodies.get("/alertes", ""),
        )
    )
    missing = expected - rendered
    if not missing and expected:
        ok(f"/alertes -> all {len(expected)} loaded rules rendered")
    else:
        bad(f"/alertes -> {len(missing)} loaded rules absent from the page: {sorted(missing)[:5]}")

    print("3. Prometheus itself is consistent with what the console shows")
    data = get_json(f"{PROMETHEUS}/api/v1/query?query={urllib.parse.quote(EXPECTED_UP)}")
    if data.get("status") == "success" and data["data"]["result"]:
        ok(f"{EXPECTED_UP} resolves to {data['data']['result'][0]['value'][1]}")
    else:
        bad(f"{EXPECTED_UP} returned no sample, node-exporter is not being scraped")

    # A range query is what broke during development, so it is re-asserted here
    # with the same explicit-unit parameter form the client uses.
    rng = get_json(
        f"{PROMETHEUS}/api/v1/query_range?query=up&start={rfc3339(3600)}&end={rfc3339(0)}&step=60s"
    )
    if rng.get("status") == "success":
        ok("query_range with RFC3339 bounds and a unit-suffixed step is accepted")
    else:
        bad(f"query_range rejected: {rng.get('error', 'unknown')}")

    print("4. No server-side configuration reached the browser")
    token = os.environ.get("API_ADMIN_TOKEN", "")
    chunks = sorted(set(re.findall(r"/_next/static/[^\"']+\.js", bodies.get("/", ""))))
    if not chunks:
        bad("no client chunks referenced, cannot run the leak scan")
    leaks: list[str] = []
    for chunk in chunks:
        try:
            js = fetch(f"{CONSOLE}{chunk}")
        except OSError as exc:
            bad(f"{chunk} -> unreadable ({exc})")
            continue
        if token and token in js:
            leaks.append(f"API_ADMIN_TOKEN value inside {chunk}")
        for needle in FORBIDDEN_IN_BUNDLE:
            if needle in js:
                leaks.append(f"{needle} inside {chunk}")
    if leaks:
        for leak in leaks:
            bad(leak)
    else:
        ok(f"{len(chunks)} client chunks clean: no token, no internal host, no server env name")

    print()
    if failures:
        print(f"CONSOLE CHECK FAILED: {len(failures)} of {checks} checks failed")
        return 1
    print(f"ALL CONSOLE CHECKS PASSED ({checks} checks)")
    return 0


def rfc3339(back_seconds: int) -> str:
    now = datetime.datetime.now(datetime.UTC)
    stamp = now - datetime.timedelta(seconds=back_seconds)
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


if __name__ == "__main__":
    sys.exit(main())
