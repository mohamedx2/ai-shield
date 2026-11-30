# ---------------------------------------------------------------------------
# AI-SHIELD developer Makefile
#
# Target platform is a Linux VPS. On Windows / macOS without `make`, run the
# docker compose commands directly -- every target here is a thin wrapper.
#   make up-dev        ->  docker compose -f docker-compose.yml up -d
# ---------------------------------------------------------------------------
SHELL := /bin/bash
.DEFAULT_GOAL := help

COMPOSE_DEV  := docker compose -f docker-compose.yml
COMPOSE_PROD := docker compose -f docker-compose.yml -f docker-compose.prod.yml
PY           ?= python3
VENV         ?= .venv
BIN          := $(VENV)/bin

# Lab scenario for `make lab`. Must name a key in
# scripts/generate_lab_events.py::SCENARIOS -- `python
# scripts/generate_lab_events.py --list` prints the valid set.
s ?= ssh-bruteforce

# Stdlib-only Python used to run repo scripts inside the compose network.
# The observability ports are deliberately not published to the host, so a
# check that has to talk to Prometheus or Loki runs here rather than locally.
NET_PY := python:3.12-alpine

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2}'

# --- Setup ----------------------------------------------------------------
.PHONY: install
install: ## Install backend runtime dependencies into .venv (no torch yet)
	$(PY) -m venv $(VENV)
	$(BIN)/pip install --upgrade pip
	$(BIN)/pip install -r backend/requirements.txt -r backend/requirements-dev.txt

.PHONY: install-ml
install-ml: ## Install ML/training dependencies (includes PyTorch - large)
	$(BIN)/pip install -r ml/requirements.txt

.PHONY: env
env: ## Create .env from .env.example if missing
	@test -f .env || (cp .env.example .env && echo "created .env -- EDIT IT before use")

.PHONY: secrets
secrets: ## Print strong random secrets to paste into .env
	@$(PY) -c "import secrets; print('POSTGRES_PASSWORD =', secrets.token_urlsafe(32))"
	@$(PY) -c "import secrets; print('API_ADMIN_TOKEN  =', secrets.token_urlsafe(48))"
	@$(PY) -c "import secrets; print('GRAFANA_ADMIN_PASSWORD =', secrets.token_urlsafe(32))"

# --- Docker ---------------------------------------------------------------
.PHONY: up-dev
up-dev: ## Start the development stack (postgres + backend)
	$(COMPOSE_DEV) up -d --build
	$(MAKE) ps

.PHONY: up
up: up-dev ## Alias for up-dev

.PHONY: up-prod
up-prod: ## Start the production stack (adds observability + frontend)
	$(COMPOSE_PROD) up -d --build
	$(MAKE) ps

.PHONY: obs-logs
obs-logs: ## Tail the observability plane only
	$(COMPOSE_PROD) logs -f --tail=100 loki alloy prometheus grafana

.PHONY: obs-verify
obs-verify: ## Assert the observability plane is actually working
	$(COMPOSE_PROD) --profile verify run --rm --no-deps obs-probe

.PHONY: dash-check
dash-check: ## Validate the Grafana dashboards and every PromQL query they use
	docker run --rm --network ai-shield -v $(PWD):/repo:ro -w /repo \
		$(NET_PY) python scripts/check_dashboards.py

.PHONY: obs-down
obs-down: ## Stop only the observability plane, keep the rest up
	$(COMPOSE_PROD) stop loki alloy prometheus grafana node-exporter

.PHONY: down
down: ## Stop the stack, keep volumes
	$(COMPOSE_DEV) down

.PHONY: down-hard
down-hard: ## Stop the stack AND delete volumes (destroys all data)
	$(COMPOSE_DEV) down -v

.PHONY: ps
ps: ## Show service status
	$(COMPOSE_DEV) ps

.PHONY: logs
logs: ## Tail all logs
	$(COMPOSE_DEV) logs -f --tail=100

.PHONY: logs-backend
logs-backend: ## Tail backend logs
	$(COMPOSE_DEV) logs -f --tail=200 backend

.PHONY: health
health: ## Curl every health endpoint
	@echo "--- backend ---";  curl -fsS http://localhost:8000/health || echo "DOWN"
	@echo; echo "--- postgres ---"; $(COMPOSE_DEV) exec -T postgres pg_isready -U ai_shield -d ai_shield

.PHONY: migrate
migrate: ## Apply database migrations
	$(COMPOSE_DEV) run --rm migrate

.PHONY: revision
revision: ## Autogenerate a migration: make revision m="add x"
	@# The image keeps /app root-owned and read-only in production, so a normal
	@# `compose run` cannot write here and the file would die with the container.
	@# Bind-mounting the host directory makes the generated revision land on disk.
	docker run --rm -u 0 \
		--env-file .env \
		-v $(PWD)/backend/alembic:/app/alembic \
		--network ai-shield \
		ai-shield/backend:$(APP_VERSION) \
		alembic revision --autogenerate -m "$(m)"
	$(PY) -m ruff format backend/alembic/versions
	$(PY) -m ruff check --fix backend/alembic/versions

.PHONY: db-shell
db-shell: ## Open psql inside the postgres container
	$(COMPOSE_DEV) exec postgres psql -U ai_shield -d ai_shield

# --- Frontend (Phase 11) ---------------------------------------------------
FE := frontend

.PHONY: fe-install
fe-install: ## Install frontend dependencies exactly as the lockfile pins them
	cd $(FE) && npm ci

.PHONY: fe-check
fe-check: ## Lint, typecheck and build the frontend without Docker
	cd $(FE) && npm run lint
	cd $(FE) && npm run typecheck
	cd $(FE) && npm run build

.PHONY: fe-up
fe-up: ## Build and start the console on 127.0.0.1:3001
	$(COMPOSE_PROD) up -d --build frontend
	@echo "console: http://127.0.0.1:$${FRONTEND_PORT:-3001}"

.PHONY: fe-logs
fe-logs: ## Tail the console
	$(COMPOSE_PROD) logs -f --tail=100 frontend

# Deliberately hits every route and greps for the failure text the UI renders.
# A 200 is not enough: the page renders 200 while reporting a dead upstream,
# which is the failure this project keeps hitting, and a status code cannot see
# it.
.PHONY: fe-verify
fe-verify: ## Assert all four routes render real data and leak no server env
	docker run --rm --network ai-shield \
		-v $(PWD)/scripts/check_console.py:/check_console.py:ro \
		$(NET_PY) python /check_console.py

.PHONY: fe-down
fe-down: ## Stop the console
	$(COMPOSE_PROD) stop frontend

# --- Quality --------------------------------------------------------------
.PHONY: test
test: ## Run unit + security tests (no database needed)
	$(BIN)/pytest tests/unit tests/security -q

.PHONY: test-integration
test-integration: ## Run the full suite against the real PostgreSQL, in-container
	docker compose --profile test run --rm tests

.PHONY: test-all
test-all: test test-integration ## Everything

.PHONY: lint
lint: ## Ruff + mypy
	$(BIN)/ruff check backend ml scripts tests
	$(BIN)/ruff format --check backend ml scripts tests
	$(BIN)/mypy

.PHONY: fmt
fmt: ## Auto-format
	$(BIN)/ruff check --fix backend ml scripts tests
	$(BIN)/ruff format backend ml scripts tests

# --- Data & ML (Phase 4+) -------------------------------------------------
.PHONY: download-data
download-data: ## Download public datasets into data/raw
	$(PY) scripts/download_datasets.py --all

.PHONY: prepare
prepare: ## Parse + normalize + feature-engineer a dataset
	$(PY) scripts/prepare_dataset.py --config ml/configs/default.yaml

.PHONY: train-ae
train-ae: ## Train the LSTM autoencoder (Experiment 1)
	$(PY) scripts/train.py --config ml/configs/default.yaml --task autoencoder

.PHONY: train-clf
train-clf: ## Train the LSTM attack classifier (Experiment 2)
	$(PY) scripts/train.py --config ml/configs/default.yaml --task classifier

.PHONY: evaluate
evaluate: ## Evaluate a trained checkpoint and write metrics + plots
	$(PY) scripts/evaluate.py --config ml/configs/default.yaml

.PHONY: model-install
model-install: ## Copy the trained checkpoint into the backend's model volume, then restart it
	docker cp ml/checkpoints/$(or $(v),lstm-cicids2017-v1) ai-shield-backend:/app/ml/checkpoints/
	docker restart ai-shield-backend

.PHONY: replay
replay: ## Score real CIC-IDS2017 windows through the API: make replay f=Wednesday-workingHours.pcap_ISCX.csv n=150
	$(PY) scripts/replay_detections.py --file $(or $(f),Wednesday-workingHours.pcap_ISCX.csv) \
		--windows $(or $(n),150) --mix

.PHONY: lab
lab: ## Inject synthetic lab events into the log pipeline: make lab s=port-scan
	@# Runs in a container on the compose network, not on the host. The host
	@# path /var/log/ai-shield-lab is the one Alloy tails; on a developer
	@# machine that path belongs to the Docker VM, so a host-side run would
	@# write events that nothing ever reads. Writing into a throwaway
	@# container also fails loudly instead of silently landing in the wrong
	@# filesystem, which is what made the first version of this a no-op.
	docker run --rm --network ai-shield \
		-v $(PWD):/repo:ro -v /var/log:/var/log -w /repo \
		$(NET_PY) python scripts/generate_lab_events.py --scenario $(s)

.PHONY: clean
clean: ## Remove Python caches and build artifacts
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	find . -type d -name .pytest_cache -prune -exec rm -rf {} +
	rm -rf .ruff_cache .mypy_cache
