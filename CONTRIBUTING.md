# Contributing to AI-SHIELD

Thanks for your interest in improving AI-SHIELD. This guide covers how to set up
the project, the checks a change must pass, and how to submit it.

## Development setup

Requirements: Docker Engine 27+ with Compose v2, Python 3.12+, Node 22+, GNU Make.

```bash
git clone https://github.com/mohamedx2/ai-shield.git
cd ai-shield
cp .env.example .env            # then replace every CHANGE_ME placeholder
make secrets                    # prints strong random values to paste into .env
python -m venv .venv && .venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt
make up-prod                    # full stack: API, PostgreSQL, observability, console
```

The console is served on `http://127.0.0.1:3001`, the API on `http://127.0.0.1:8000`.
See the README for running the trained detector.

## Before you open a pull request

Run the same checks as CI:

```bash
make lint                       # ruff check, ruff format --check, mypy
make test                       # unit + security tests, no database needed
make test-integration           # full suite against real PostgreSQL, in-container
cd frontend && npm run lint && npm run typecheck && npm run build
```

Every check must pass. CI runs them on each pull request.

## Guidelines

- **Measured, never estimated.** Do not add a metric, score or figure that was not
  produced by running the code. Placeholder numbers are not accepted.
- **Fail closed.** Unsafe configurations must refuse to start, not log a warning.
- **Schema changes go through Alembic.** Add a new revision; never edit an applied one.
- **Tests come with behaviour.** A bug fix includes a test that fails without it.
- **Keep secrets out of git.** `.env`, datasets and model checkpoints are ignored on purpose.

## Commit and pull request style

- One logical change per pull request, with a short imperative title
  (for example `Add rate limit to detections endpoint`).
- Describe what changed, why, and how you verified it.
- Link the issue it closes (`Closes #12`).

## Reporting bugs and security issues

Open a [bug report](https://github.com/mohamedx2/ai-shield/issues/new/choose) for
ordinary bugs. For vulnerabilities, follow [SECURITY.md](SECURITY.md) and do not
open a public issue.
