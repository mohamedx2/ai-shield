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

.PHONY: lab
lab: ## Inject synthetic lab events: make lab s=ssh-bruteforce
	$(PY) scripts/generate_lab_events.py --scenario $(s)

.PHONY: clean
clean: ## Remove Python caches and build artifacts
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	find . -type d -name .pytest_cache -prune -exec rm -rf {} +
	rm -rf .ruff_cache .mypy_cache
