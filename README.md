# AI-SHIELD

Real-time anomaly and cyberattack detection for Linux servers, built as a
production-quality academic system around a deep-learning pipeline.

**Status: Phase 1 of 15 complete.** The repository, database schema, container
stack, and API foundation are built and verified. The detection models, log
parser, alerting, and protection engine are intentionally *not* present yet, and
this document does not claim any detection performance, because none has been
measured. See [Roadmap](#phase-1-scope) below.

---

## What exists today

| Area | State |
| --- | --- |
| Repository layout, tooling, CI-ready lint/type config | Done |
| PostgreSQL schema (6 tables, 40 indexes, 13 check constraints) | Done, migrated |
| Alembic migration chain with a verified reversible initial revision | Done |
| FastAPI application: lifespan, structured logging, error handling, request IDs | Done |
| `GET /health`, `GET /metrics`, `GET /api/v1/stats` | Done, tested against real DB |
| Configuration with safety invariants and secret redaction | Done |
| Docker stack (PostgreSQL + backend), non-root, capability-dropped | Done |
| Log parsing, feature engineering, LSTM models, training | **Phase 3-6, not present** |
| Loki/Prometheus/Grafana, alerting, firewall protection | **Phase 2/12/15, not present** |
| Next.js dashboard | **Phase 11, not present** |

The `observability/` directory contains configuration files that are committed
ahead of Phase 2 so the layout is settled. They have **not** been run or
validated, and the production Compose overlay has only been syntax-checked.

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

Current results:

- In-container, real PostgreSQL: **110 passed, 1 skipped**. The skip is the test
  that asserts the unhealthy path, which cannot run while the database is up.
- On the host, no database: **108 passed, 3 skipped**. The three skips are the
  tests that require PostgreSQL.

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
frontend/          Next.js dashboard (Phase 11), not yet implemented
data/              Datasets and processed data, git-ignored
observability/     Loki, Alloy, Prometheus, Grafana (Phase 2)
docs/              Architecture and design notes
scripts/           Operational helpers
tests/             Unit, security, and integration tests
```

---

## Documentation

- [docs/architecture.md](docs/architecture.md) — component design, data model,
  request lifecycle, and the rationale behind the choices that are not obvious.
