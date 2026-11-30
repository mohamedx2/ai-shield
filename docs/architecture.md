# AI-SHIELD — Architecture

Phase 1 architecture: what is built, why it is shaped this way, and which
decisions are load-bearing. Later phases are described only where a Phase 1
decision constrains them.

---

## 1. Design principles

1. **Honesty over convenience.** An empty database yields zeros. No endpoint
   returns an estimated or plausible-looking figure. No model or metric is
   claimed before it is measured.
2. **Fail closed, not open.** Unsafe combinations prevent startup rather than
   producing a warning in a log nobody reads. The protection engine defaults to
   monitor mode and cannot be half-enabled.
3. **Unprivileged by default.** The API runs as a non-root user with all
   capabilities dropped. Privilege for the future protection engine is opt-in
   and documented, never assumed.
4. **The database is the source of truth.** Schema changes go through Alembic
   only. `metadata.create_all()` is never called: it would silently conceal
   drift between models and the live schema.
5. **Nothing public by default.** Every published port binds to loopback and
   the database publishes none at all.

---

## 2. Component topology (Phase 1)

```
                    host loopback
                         |
                  :8000 (127.0.0.1)
                         |
              +----------+-----------+
              |   FastAPI backend    |   non-root, cap_drop: ALL
              |  (read_only in prod)  |
              +----------+-----------+
                         |
              ai-shield network (bridge)
                         |
              +----------+-----------+
              |     PostgreSQL 17    |   no published port
              +----------------------+

    `migrate` (one-shot Alembic job) must exit 0 before
    `backend` starts: depends_on ... condition: service_completed_successfully
```

### Why migrations are a separate service

Running `alembic upgrade head` in a container entrypoint deadlocks the moment a
second replica starts: both run the migration concurrently and one blocks. A
one-shot service gated by `service_completed_successfully` gives a single,
ordered execution and makes "the schema is current" an explicit precondition of
serving traffic.

### Why PostgreSQL publishes no port

Exposing 5432 is one of the most common ways a VPS is brute-forced shortly
after deployment. The database is reachable only over the internal Compose
network.

The consequence is that host-side tests cannot reach it, so the integration
suite runs in a `test`-profile container inside that same network
(`make test-integration`). This is a feature: it keeps the port closed *and*
exercises the real database instead of a SQLite substitute with different type
semantics.

---

## 3. Data model

Six tables, 40 indexes, 13 check constraints.

| Table | Purpose |
| --- | --- |
| `security_events` | Normalized, redacted log events. Append-only. |
| `detections` | One row per analysed window: scores, severity, model version. |
| `blocked_ips` | Ledger of block *intents*, including refused ones. |
| `alerts` | Alert delivery attempts and their outcome. |
| `model_versions` | Provenance for every checkpoint: data, hyper-parameters, metrics. |
| `system_actions` | Audit trail of every action the system took and whether it worked. |

### Constraint choices

- **`CHECK` constraints on every enumerated column.** Severity, status, channel,
  action, model type, and split strategy are validated by the database, not only
  by Pydantic. An invalid value cannot enter through a direct SQL client, a
  future service, or a bug in application code.
- **`CHECK (score >= 0.0 AND score <= 1.0)`** on `anomaly_score`, `confidence`,
  `risk_score`, and `behavioral_score`. A normalized score outside `[0, 1]` is a
  bug, and the database should say so immediately rather than letting it
  propagate into a dashboard.
- **A partial-style composite index on `blocked_ips (status, expires_at)`**
  because expiring blocks is the only query the protection engine runs on a
  schedule. Single-column indexes on `status`, `risk_score`, and `ip` serve
  different access paths and are kept.
- **A unique index on `security_events.raw_message_hash`** for deduplication.
  This is the ingestion hot path, so it is a unique index rather than a plain
  one, and there is no redundant secondary index on the same column.

### Two design points worth calling out

**`blocked_ips` records intent, not just success.** A row is written for every
decision to block, including in monitor mode where the status is `failed` and
`backend_output` explains that nothing was executed. A reader can always
distinguish "we decided not to block" from "we tried and it failed". Without
this, the absence of a row is ambiguous and the audit trail is worthless.

**`model_versions` stores measured metrics only.** The column comment says
"Measured, never estimated". This is the single most important column for an
academic project: it makes an unverifiable performance claim structurally
impossible to record.

### The `Integer`-as-boolean trap

Two columns were originally declared `Mapped[bool]` on an `Integer` column.
Python-level tests passed, the schema was created, and the bug only surfaced
when a real query ran against real PostgreSQL:

```
argument of IS TRUE must be type boolean, not type integer
```

Because the annotation said `bool`, SQLAlchemy emitted `IS TRUE`, which
PostgreSQL rejects for an integer column. Both `detections.is_anomaly` and
`blocked_ips.executed` are now genuine `Boolean` columns. The lesson is that
type-level tests cannot substitute for integration tests, and this is precisely
why the suite runs against real PostgreSQL.

---

## 4. Application structure

```
backend/app/
  main.py            application factory, lifespan, middleware, error handling
  config.py          typed settings, safety invariants, secret redaction
  database.py        async engine, session factory, connection probe
  logging_config.py  structlog JSON configuration
  models/            SQLAlchemy ORM (one module per table)
  schemas/           Pydantic request/response contracts
  api/
    dependencies.py  auth, rate limiting, client IP resolution
    v1/              routers
  services/          metrics and shared services
```

### The application factory

`create_app(settings)` exists so tests can build an app with explicit settings
instead of inheriting ambient environment variables. A module-level singleton
made it possible for a test to pass while the process was configured entirely
differently — a class of bug that is invisible until deployment.

### Middleware order

Request-ID assignment, timing, and access logging wrap CORS, which wraps the
routes. The ordering matters: the request ID must exist before anything can
log, and the access log must record the final status code.

### Dependency aliases and a real bug

`*Dep` names are `Annotated[...]` type aliases, and they must be used as
parameter annotations. `Depends(RateLimitDep)` is wrong: FastAPI treats the
alias itself as the dependency callable, it accepts `**kwargs`, and FastAPI
silently promotes those to **required query parameters**. The result was a
`/api/v1/stats` endpoint that demanded `?args=&kwargs=` and returned 422 to
every legitimate caller.

The route still appeared correctly in the OpenAPI path list, and the existing
test only asserted the path existed, so nothing caught it until a live request.
The regression tests added in response assert on the *parameters* of the
generated OpenAPI spec, not merely on the presence of the path.

Related: with `from __future__ import annotations`, these aliases must be
imported at module scope. A function-local import makes the annotation a string
that FastAPI cannot resolve, degrading it into an unannotated parameter.

### Client IP resolution

`TRUSTED_PROXY_HOPS` controls how many proxies to strip from `X-Forwarded-For`.
The default is `0`, so the header is ignored entirely. Trusting forwarded
headers without knowing the proxy topology lets any client spoof its source
address, which would defeat IP-based blocking.

---

## 5. Configuration

Settings are a single validated `Settings` object. Notable behaviour:

- **CSV lists are accepted in both forms.** `CORS_ALLOWED_ORIGINS=a,b` and
  `["a","b"]` both work. pydantic-settings JSON-decodes complex types by
  default, which rejects `10.0.0.0/8` before any splitting validator runs;
  `NoDecode` opts these fields out. Supporting both forms avoids a confusing
  class of deployment failure, because Kubernetes `listOfStrings` and several
  secret managers emit JSON while a hand-written `.env` is nearly always CSV.
- **Safety invariants are enforced at construction.** An inconsistent
  `PROTECTION_MODE` / `AUTO_BLOCK_ENABLED` pair raises rather than warns.
- **Secrets are `SecretStr`** and are redacted from logs and settings dumps.
- **Settings are process-wide and cached**, with a reset hook for tests.

`scripts/check_env.py` validates configuration without ever printing a secret.
It reports protection posture, enabled subsystems, and port exposure, which
makes it useful as a deployment pre-flight check and in CI.

---

## 6. Migrations

One revision exists: `e292a945e93c`, the initial schema. It was autogenerated
against the live database, then verified three ways:

1. **No drift** — `alembic check` reports no pending operations, so the ORM
   models and the live schema agree exactly.
2. **Reversible** — `alembic downgrade base` removes all six tables and
   `upgrade head` recreates them cleanly.
3. **Typed correctly** — every boolean column is a real PostgreSQL `boolean`.

Migrations are never edited after being applied. A mistake is fixed by adding a
new revision.

### The Dockerfile ordering constraint

The `test` stage is the last stage in `backend/Dockerfile`, which makes it the
**default** build target. `migrate` and `backend` therefore pin
`target: runtime` explicitly. Without that pin they would silently install dev
dependencies in production.

---

## 7. Observability (Phase 2, running and verified)

Prometheus metrics are defined and exported with an `ai_` prefix covering
detections, anomalies, attack classifications, latency, risk distribution,
ingestion, deduplication, protection actions, blocks, alerts, and Loki lag.

`ai_detector_last_success_unixtime` is deliberately separate from the counters.
A counter cannot distinguish "no anomalies occurred" from "the detector has
not run in an hour", and that difference is exactly what an operator needs
during an incident.

The plane is started by the `docker-compose.prod.yml` overlay and asserted by
`make obs-verify`, which is a set of assertions rather than a demo: it fails
if a scrape target is down, if a rule group is not evaluating, if the backend's
metrics do not reach Prometheus, or if a line written to the lab log does not
come back out of Loki. The last check is the one that matters — a log pipeline
that accepts writes and never returns them is worse than no pipeline, because
it looks healthy.

### What the components actually do

| Component | Role | Notable constraint found while running it |
| --- | --- | --- |
| Prometheus 3.15 | Scrapes backend, node-exporter, Alloy, itself, Loki, Grafana | Needs `--web.enable-remote-write-receiver` for Alloy's push; 29 alert rules in `rules/` |
| Alloy 1.20 | Tails host and lab logs, pushes to Loki; scrapes and remote-writes its own and the host's metrics | HCL2 has no `#` comment; `prometheus.exporter.self` must be declared, not referenced as a builtin |
| Loki 3.7.8 | Single-binary log storage, 14-day retention | Distroless image: no shell, so it cannot be health-checked from inside itself |
| Grafana | Datasources and dashboards provisioned from disk | Starts with zero datasources and no error if provisioning is absent |
| node-exporter | Host metrics | `rslave` propagation fails on Docker Desktop |

### Deliberate limits

- **Retention is 14 days, not 30.** The comment that claimed 30 days next to
  `retention_period: 336h` was wrong; 336h is two weeks. Loki is not the
  forensic store — the database is.
- **Nothing is published to the host.** PostgreSQL, Loki, Prometheus and
  node-exporter have no host port mapping. Only the backend (`8000`) and
  Grafana (`3000`) are bound, and both to `127.0.0.1`. Checks that need to talk
  to Prometheus or Loki therefore run inside the Compose network, which is why
  `make obs-verify` and `make dash-check` use a container.
- **Host log collection is only meaningful on Linux.** `/var/log/auth.log` and
  friends do not exist in the Docker Desktop VM, so those Alloy sources match
  nothing on a developer machine. That is expected, not a fault; the lab log
  source is the one that is verifiable anywhere.
- **The `ai_*` counters are registered but not yet incremented.** The detection
  and protection paths land in Phases 8-13. The detection dashboard therefore
  reads "No data" on a Phase 2 deployment, and each panel says so in its
  description instead of carrying an invented baseline.

---

## 8. Phase 1 verification record

| Check | Result |
| --- | --- |
| `ruff check` | Pass |
| `ruff format --check` | Pass |
| `mypy` | Pass, 31 source files |
| `make test` (`tests/unit` + `tests/security`) | 47 passed |
| `pytest` default paths (adds `backend/tests`) | 108 passed, 3 skipped |
| Full suite (container, real PostgreSQL) | 110 passed, 1 skipped |
| `docker compose config` (dev / test profile / prod overlay) | All valid |
| `alembic check` | No drift |
| `alembic downgrade base` then `upgrade head` | Clean |
| `/health` | 200, components reported individually |
| `/metrics` | 200, all `ai_*` metrics present |
| `/api/v1/stats` | 200, real aggregates, verified against inserted rows |
| Data round-trip | Insert event + detection, aggregates reflected them, cleanup verified |

### Bugs found by running the thing

Recorded because they justify the test infrastructure:

1. `Depends(alias)` silently turned route dependencies into required query
   parameters, breaking `/api/v1/stats` at runtime.
2. `Integer`-backed boolean columns produced invalid SQL against PostgreSQL.
3. The integration tests used a hardcoded placeholder password while the
   reachability probe used the real one, so they skipped or failed for the wrong
   reason.
4. The production Compose overlay had an invalid `cap_add` and a duplicated
   `security_opt` key, and would not parse at all.
5. A redundant secondary index on `security_events.raw_message_hash` duplicated
   the unique index on the same column.

---

## 9. Phase 2 verification record

Everything below was observed on a running stack, not inferred from the
configuration. `make obs-verify` is the script that produces most of it.

| Check | Result |
| --- | --- |
| `make obs-verify` | All checks passed |
| Component reachability (Loki, Prometheus, Grafana, backend) | All answered |
| Prometheus scrape targets | 6 up, 0 down |
| Alert rules loaded and evaluating | 29 groups, 29 healthy, 0 in error |
| `rule_files` present in the live Prometheus config | Confirmed via `/api/v1/status/config` |
| Grafana datasources provisioned | Prometheus `ai-shield-prometheus`, Loki `ai-shield-loki` |
| Backend metrics reaching Prometheus | `ai_build_info` stored, `up{job="ai-shield-backend"} = 1` |
| node-exporter metrics reaching Prometheus | `node_memory_MemTotal_bytes` stored |
| Log pipeline, end to end | A line written to the lab log came back out of `{stream="lab"}` |
| `make lab s=ssh-bruteforce` | 28 events written; confirmed queryable in Loki |
| Loki ingestion discards | 0 for any reason except the deliberate `greater_than_max_sample_age` guard |
| `make dash-check` | 2 dashboards valid, 24 PromQL expressions parse |
| Dashboards provisioned by Grafana | Both present in the `AI-Shield` folder |
| `promtool check rules` | 29 rules, 0 errors |
| `alloy fmt` | Clean |

### Bugs found by running the observability plane

None of these were visible from reading the files; every one of them produced
a silently empty dashboard rather than an error.

1. `prometheus.relabel` with `forward_to = []` discarded **every** host metric.
   The agent looked healthy and node-exporter simply never arrived.
2. The `rules/` directory the Compose file and `prometheus.yml` both referenced
   did not exist, so all 29 alert rules were silently absent.
3. Grafana had no provisioning at all. It starts with zero datasources and
   exits 0, so dashboards would have rendered empty panels forever.
4. Alloy's config used `#` comments. HCL2 uses `//`, and the file failed to
   parse at the first one.
5. `local.file` was used to ship logs. It exports `content` and has no
   `targets` argument; logs need `loki.source.file`.
6. `prometheus.exporter.self` was referenced as if it were a builtin. It is not
   — it must be declared with a label, then referenced as `.label.targets`.
7. `tail_from_end = true` on the lab log made Alloy start at end-of-file and
   skip every event written before it noticed the file.
8. Loki 3.x rejects `querier.timeout` and `querier.max_query_parallelism`;
   they moved to `limits_config`. The whole config failed to load.
9. Alloy could not write its own data volume: the volume is owned by uid 473
   and `cap_drop: ALL` removes `CAP_DAC_OVERRIDE`, so not even root could
   create `/var/lib/alloy/data`.
10. A committed Loki healthcheck could only ever fail: the image is distroless
    and has no shell, `wget`, or `curl` to run one with.

### How the verification is run

```bash
make up-prod      # start the full stack
make obs-verify   # assert the plane works
make dash-check   # assert the dashboards and their PromQL are valid
make lab          # inject synthetic events into the log pipeline
```

`obs-verify` and `dash-check` run in containers on the Compose network because
the observability ports are intentionally not published to the host.

---

## 10. Detection console (Phase 11, running and verified)

A server-rendered Next.js application, four routes, bound to `127.0.0.1:3001`.
It exists because Prometheus, Loki and the backend publish no host port, and the
answer to that is not to open one.

### Why it is server-rendered

The console holds no client-side data layer. Prometheus and Loki are reachable
only from inside the Compose network, and `API_ADMIN_TOKEN` never leaves the
Node process. Every privileged read happens during render on the server, and the
browser receives HTML.

This is asserted, not assumed. `make fe-verify` downloads all eight client
chunks and greps them for the token value, `prometheus:9090`, `loki:3100`,
`backend:8000`, and the server environment variable names. All eight are clean.

### Routes

| Route | Reads | Shows |
| --- | --- | --- |
| `/` | Prometheus, backend | Component health, scrape targets, rule state, detector and host status |
| `/metriques` | Prometheus | The 19-metric contract in `metrics.py` compared against the TSDB, plus three node-exporter charts |
| `/logs` | Loki | A LogQL explorer over a fixed set of selectors and windows |
| `/alertes` | Prometheus | All loaded rules with state, evaluation errors, and group inventory |

### The bug the browser could not show

`/api/v1/query` and `/api/v1/query_range` do not return a bare array. They return
`{resultType, result: [...]}`, and `/api/v1/rules` returns `{groups: [...]}`. The
first two were typed as bare arrays, so `data[0]` was `undefined` on every call.

The failure was invisible: `scalar()` catches its own errors and returns null,
the pages have no unhandled rejection, and all four routes returned HTTP 200 with
tidy, deliberate-looking dashes. Only the rendered markup showed it — a check for
`<path d="M` inside each chart found that one chart drew and five did not.

Two related findings came out of the same investigation:

- A range query with `step=60` over one hour was rejected by Prometheus 3.15
  with "exceeded maximum resolution of 11,000 points". The value is reaching a
  duration parser whose unit is not documented, and the complaint only makes
  sense if 60 was read as milliseconds. Sending bounds as RFC3339 and the step as
  `60s` is accepted unambiguously, so that is what the client does now.
- `UpstreamError` reported only the status code and the path. The real reason was
  in the response body the whole time, and discarding it is what turned a
  two-minute diagnosis into a long one. The body is now kept.

### Security posture

The console has no authentication. It is bound to loopback and proxies
read-only observability data behind the same host boundary as Grafana, which is
the correct trade for a single-operator box and an incorrect one for anything
else. `FRONTEND_BIND_ADDRESS` is the switch that would change that, and the
Compose comment says what has to be in front of it if it is ever moved.

The container runs read-only, drops every capability, and runs as uid 1000.

### How the verification is run

```bash
make fe-check    # lint, typecheck and build the frontend
make fe-up       # build and start the console
make fe-verify   # assert all four routes render real data and leak nothing
```

`fe-verify` fails the build if a page returns 200 while rendering an upstream
error, if a host chart is empty, if a loaded alert rule is missing from the
page, or if a client chunk contains server-side configuration.

