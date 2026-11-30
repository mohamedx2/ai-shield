# AI-SHIELD

[![CI](https://github.com/mohamedx2/ai-shield/actions/workflows/ci.yml/badge.svg)](https://github.com/mohamedx2/ai-shield/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-6f529e.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776ab?logo=python&logoColor=white)
![PyTorch](https://img.shields.io/badge/PyTorch-LSTM-ee4c2c?logo=pytorch&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ed?logo=docker&logoColor=white)

Real-time anomaly and cyberattack detection for Linux servers, built as a
production-quality academic system around a deep-learning pipeline.

Two LSTM networks trained on CIC-IDS2017: an autoencoder that learns normal
traffic and flags what deviates, and a classifier that names the attack. They
are served by a FastAPI service, recorded in PostgreSQL, monitored with
Prometheus, Loki and Grafana, and shown in a Next.js console.

**Status:** the data pipeline, models, detection API, observability plane and
console are built and verified (phases 1-6, 8, 11 of 15). The log parser,
protection engine and alert delivery are not built yet. Every figure in this
document was measured; see [Running the trained detector](#running-the-trained-detector).

---

## What exists today

| Area | State |
| --- | --- |
| Repository layout, tooling, CI (lint, tests, build) | Done |
| PostgreSQL schema (6 tables, 40 indexes, 13 check constraints) | Done, migrated |
| Alembic migration chain with a verified reversible initial revision | Done |
| FastAPI application: lifespan, structured logging, error handling, request IDs | Done |
| `GET /health`, `GET /metrics`, `GET /api/v1/stats`, `GET /api/v1/model` | Done, tested against real DB |
| Configuration with safety invariants and secret redaction | Done |
| Docker stack, non-root, capability-dropped | Done |
| CIC-IDS2017 preprocessing, LSTM autoencoder + classifier, training, evaluation | Phases 3-6, **done and evaluated** |
| `POST/GET /api/v1/detections`: live scoring, persisted, `ai_*` metrics | Phase 8, **running and verified** |
| Observability plane (Loki, Alloy, Prometheus, node-exporter, Grafana) | Phase 2, **running and verified** |
| 29 alert rules + 2 provisioned Grafana dashboards | Phase 2, **running and verified** |
| Next.js detection console (4 pages) on `127.0.0.1:3001` | Phase 11, **running and verified** |
| Log parser, protection engine, firewall integration, alert delivery | **Phases 9-15, not present** |

The `ai_*` detection metrics are incremented by `POST /api/v1/detections`.
Protection and alert-delivery counters stay at zero until those subsystems land.

### Observability verification

`make obs-verify` is a set of assertions, not a demo. It fails if a scrape
target is down, if a rule group is not evaluating, if backend metrics do not
reach Prometheus, or if a line written to the lab log does not come back out of
Loki. That last check is the one that matters — a log pipeline that accepts
writes and never returns them looks healthy and is worse than none.

The plane was verified end to end on a running stack: 6 scrape targets up, 29
rule groups evaluating, both Grafana datasources provisioned, both dashboards
loaded, and 28 synthetic lab events confirmed queryable in Loki after being
written to disk. The full record, including the ten bugs that only appeared
once the thing actually ran, is in `docs/architecture.md` §9.

Not yet true, and not claimed: host log collection from `/var/log/auth.log` and
friends only matches on a real Linux host — those files do not exist in the
Docker Desktop VM. Loki retains 14 days, not 30. Nothing in the observability
plane is published to the host; only the backend, Grafana and the console are
bound, all to `127.0.0.1`.

### Console verification

`make fe-verify` drives the console over HTTP and reads the rendered markup. A
200 is not treated as success: the console renders a perfectly good page while a
panel reports that Prometheus is unreachable, and that is the failure mode this
project keeps hitting. So the check asserts what is on the page — that all three
host charts drew a real series, that every rule Prometheus has loaded appears,
and that no client chunk contains the admin token or an internal hostname.

That check found a real bug the browser never showed: `/api/v1/query` and
`/api/v1/query_range` wrap their payload in a `{resultType, result}` envelope,
and the client read it as a bare array. Every scalar and every chart silently
became an empty series while all four pages returned 200.

The console is unauthenticated by design and bound to loopback only. It proxies
read-only observability data behind the same host boundary as Grafana; there is
no login, and none is wanted for a single-operator box. Moving
`FRONTEND_BIND_ADDRESS` off `127.0.0.1` publishes a read-only view of the
detection pipeline to the network, so do not do it without putting an
authenticating proxy in front.

Not yet true, and not claimed, for the console: it has no view of the database
contents beyond the aggregate `/api/v1/stats` counts, and the `ai_*` panels read
"0" or "—" because the detector that would increment them lands in Phases 8-13.

### Running the trained detector

The LSTM checkpoint `lstm-cicids2017-v1` is served by the API once the backend
is built with PyTorch and the checkpoint is in its model volume:

```bash
# .env: INSTALL_INFERENCE=true and DETECTOR_ENABLED=true
make up-prod                 # builds the backend with CPU-only torch
make model-install           # copies ml/checkpoints/lstm-cicids2017-v1 into the container
curl http://127.0.0.1:8000/api/v1/model     # loaded: true, threshold 0.957
make replay                  # scores real CIC-IDS2017 windows through POST /api/v1/detections
python scripts/replay_detections.py --file Friday-WorkingHours-Afternoon-DDos.pcap_ISCX.csv \
    --like-training --stride 5 --windows 100
```

`POST /api/v1/detections` (admin token) scores one 30×78 window, stores it in
`detections` and updates the `ai_*` metrics; `GET /api/v1/detections` lists the
latest. The console's Statut page shows them under "Détections récentes".

Measured on the running stack: with the training-time cleaning and sampling
applied (`--like-training`), the predicted class matches the label on 88/100
port-scan, 98/100 DDoS and 87/100 DoS windows, consistent with the offline
evaluation. On raw consecutive flows (`make replay`) the classifier mostly
answers "normal": training windows were built from flows sub-sampled to 40,000
per capture file, so raw contiguous traffic is out of distribution. This
train/serve skew is a known limitation, not a deployment fault.

---

## Phase 1 scope

The whole project is developed in 15 phases, and each is reviewed before the
next begins. Phase 1 establishes the foundation only:

1. **Repository** — monorepo layout, dependency pinning, lint/format/type config.
2. **Database** — schema for events, detections, blocks, alerts, model versions,
   and system actions, managed exclusively by Alembic.
3. **API** — application factory, health/readiness, Prometheus metrics, and real
   aggregate statistics.
4. **Infrastructure** — Docker images, Compose stack, secret handling.

Everything above is verified. Nothing below is claimed:

- No trained model, checkpoint, or dataset ships with this repository.
- No accuracy, precision, recall, or latency figure appears anywhere, because
  none has been measured yet. `/api/v1/stats` returns real aggregates and honest
  zeros on an empty database rather than plausible-looking placeholder values.

---

## Requirements

- Docker Engine 27+ with Compose v2
- Python 3.12+ (3.13 works; 3.12 is what the image uses)
- GNU Make for the shortcuts below. On Windows without WSL, run the underlying
  `docker compose` commands directly — the Makefile is a thin wrapper.

---

## Quick start

```bash
cp .env.example .env          # then replace every CHANGE_ME placeholder
python scripts/check_env.py    # validates without printing secret values
docker compose up -d --build
curl http://127.0.0.1:8000/health
```

Generate strong secrets instead of inventing them:

```bash
make secrets
```

`check_env.py` reports the protection posture, which subsystems are enabled,
and whether any port is exposed beyond loopback. It is safe to run in CI: it
never prints a secret value.

---

## Verifying the stack

```bash
make up-dev            # postgres + migrate + backend
make ps                # service status
make health            # curl every health endpoint
make db-shell          # psql inside the postgres container

make test              # unit + security tests, no database required
make test-integration  # full suite against real PostgreSQL, in-container
make lint              # ruff check + ruff format --check + mypy
```

`make test-integration` runs the suite inside the Compose network. This is
deliberate: PostgreSQL publishes **no** host port, so it is unreachable from the
host, and the integration tests must exercise the real database rather than a
SQLite substitute.

Current results, and the exact command that produces each number:

| Command | Collected from | Result |
| --- | --- | --- |
| `make test` | `tests/unit` + `tests/security` | **47 passed** |
| `pytest` (default `testpaths`) | the above plus `backend/tests` | **108 passed, 3 skipped** |
| `make test-integration` | same, in-container, real PostgreSQL | **110 passed, 1 skipped** |

The three host skips are in `backend/tests/test_api_health.py` and all report
`PostgreSQL is not reachable`. That is accurate rather than incidental:
PostgreSQL publishes no host port by design, so the host genuinely cannot reach
it. The single in-container skip is the test that asserts the unhealthy path,
which cannot pass while the database is up.

### Verifying the observability plane

```bash
make up-prod        # full stack, adds Loki / Alloy / Prometheus / Grafana
make obs-verify     # assert the observability plane is actually working
make dash-check     # assert the dashboards and their PromQL are valid
make lab            # inject synthetic events into the log pipeline
make lab s=port-scan
make obs-logs       # tail the observability services
```

`obs-verify` and `dash-check` run in containers on the Compose network, for the
same reason the integration tests do: Loki and Prometheus publish no host port.
`make lab` also runs in a container, and the reason matters — the host path
`/var/log/ai-shield-lab` that Alloy tails belongs to the Docker Desktop VM, so
running the generator on the host writes events nothing ever reads.

Both `obs-verify` and `dash-check` are gates, not demos. They exit non-zero
when something is wrong, so they are usable in CI as-is.

### Common tasks

```bash
make migrate                 # alembic upgrade head
make revision m="add x"      # autogenerate a new migration
make down                    # stop, keep data
make down-hard               # stop and DELETE ALL DATA
```

`make revision` bind-mounts `backend/alembic` into a throwaway container as
root. This is required: the image deliberately keeps `/app` root-owned, so a
plain `compose run` cannot write there and the generated file would vanish with
the container.

---

## API

Interactive docs at `http://127.0.0.1:8000/docs` (bound to loopback).

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/health` | none | Readiness. 200 when PostgreSQL answers, 503 otherwise. |
| `GET` | `/metrics` | none | Prometheus exposition, `ai_*` namespace. |
| `GET` | `/api/v1/stats` | none, rate limited | Real aggregates from the database. |

`/health` reports each component separately. Components that are switched off
report `disabled` rather than being silently omitted, so a degraded deploy is
distinguishable from a healthy one with optional features.

---

## Security posture

These are enforced in code and configuration, not just documented:

- **The API is not internet-facing by default.** The backend binds to
  `127.0.0.1:8000`. Put a TLS-terminating reverse proxy in front and widen
  `BACKEND_BIND_ADDRESS` deliberately.
- **PostgreSQL has no published port.** Exposing 5432 is one of the most common
  ways a VPS gets brute-forced shortly after deployment.
- **The container runs as a non-root user** (UID 10001) with `cap_drop: [ALL]`
  and `no-new-privileges`. `NET_ADMIN`, which the future protection engine would
  need to invoke `ufw`, is deliberately **not** granted.
- **Monitor mode is the default.** `PROTECTION_MODE=monitor` and
  `AUTO_BLOCK_ENABLED=false`. The application refuses to start if those two
  disagree, so a half-configured blocking setup cannot reach production.
- **Only SHA-256 hashes of raw log lines are stored**, which is what makes
  duplicate suppression work without retaining secrets from the logs.
- Secrets are `SecretStr` and redacted from logs and settings dumps.

---

## Repository layout

```
backend/           FastAPI service, SQLAlchemy models, Alembic migrations
ml/                Training and experimentation (Phase 3-6), torch not yet installed
frontend/          Next.js detection console (Phase 11), 4 pages, server-rendered
data/              Datasets and processed data, git-ignored
observability/     Loki, Alloy, Prometheus, node-exporter, Grafana (Phase 2)
docs/              Architecture and design notes
scripts/           Operational helpers, including the verification gates
tests/             Unit, security, and integration tests
```

---

## Documentation

- [docs/architecture.md](docs/architecture.md) — component design, data model,
  request lifecycle, and the rationale behind the choices that are not obvious.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup and
the checks a change must pass, and the [Code of Conduct](CODE_OF_CONDUCT.md).
Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) © 2026 AI-SHIELD contributors.
