# syntax=docker/dockerfile:1.7
# ---------------------------------------------------------------------------
# AI-Shield backend.
#
# Build stages:
#   builder  -> compile/install wheels into a self-contained virtualenv
#   runtime  -> slim image, non-root user, no build toolchain
#
# Build args:
#   INSTALL_INFERENCE=false  -> add CPU-only PyTorch (Phase 5+, ~800MB extra)
#
# Non-root is mandatory here: the protection engine shells out to `ufw` in
# automatic mode (Phase 13), and keeping the process unprivileged by default
# means that misconfiguration cannot silently grant root to the API.
# ---------------------------------------------------------------------------
ARG PYTHON_VERSION=3.12


# --- Stage 1: dependencies ------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VIRTUAL_ENV=/opt/venv

RUN python -m venv "$VIRTUAL_ENV"
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

WORKDIR /build

COPY backend/requirements.txt backend/requirements-inference.txt ./

# CPU-only torch index keeps the CUDA/nvidia wheels (~1.7GB) out of the image.
# torch comes from that index on its own; everything else stays on PyPI. Pointing
# the whole install at the torch index (--index-url) cannot resolve fastapi & co.
ARG INSTALL_INFERENCE=false
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt && \
    if [ "$INSTALL_INFERENCE" = "true" ]; then \
        pip install --index-url https://download.pytorch.org/whl/cpu \
            "$(grep -E '^torch==' requirements-inference.txt)" && \
        pip install -r requirements-inference.txt; \
    fi


# --- Stage 2: runtime -----------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/app:/app/ml

# curl is needed by the Compose healthcheck; tini gives us correct signal
# handling so SIGTERM actually reaches uvicorn and the lifespan shutdown runs.
RUN apt-get update \
    && apt-get install --no-install-recommends -y \
        curl \
        tini \
        libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Unprivileged runtime account. Fixed UID/GID so bind-mounted model files can
# be chowned deterministically.
RUN groupadd --gid 10001 aishield \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin aishield

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app

# Application code, owned by root and read-only to the runtime user.
COPY --chown=root:root backend/app/      ./app/
COPY --chown=root:root backend/alembic/  ./alembic/
COPY --chown=root:root backend/alembic.ini ./alembic.ini

# The ML inference package (imported as `src`) loads and runs the checkpoints.
# Only pure-Python source goes in; its heavy dependency (torch) is installed
# solely when INSTALL_INFERENCE=true, so this stays off the non-inference image.
COPY --chown=root:root ml/src/ ./ml/src/

# Writable state the service owns: model cache and report output.
RUN mkdir -p /app/ml/checkpoints /app/data \
    && chown -R aishield:aishield /app/ml /app/data

USER aishield:aishield

EXPOSE 8000 9101

# Uses urllib so the image needs no extra tooling to self-check.
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD python -c "import sys,urllib.request,json; \
r=urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4); \
sys.exit(0 if r.status==200 else 1)"

ENTRYPOINT ["/usr/bin/tini", "--"]
# Proxy headers are deliberately NOT trusted here (`--forwarded-allow-ips "*"`
# would let any client spoof its source address). Client IP resolution is
# handled by app/api/dependencies.py:client_ip() using TRUSTED_PROXY_HOPS.
# Logging is configured by app.logging_config during the lifespan hook, which
# replaces uvicorn's handlers so every line is JSON.
CMD ["uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--no-server-header", \
     "--timeout-keep-alive", "15", \
     "--access-log"]


# --- Stage 3: tests --------------------------------------------------------
# Integration tests need a live PostgreSQL, but the database is deliberately
# unpublished so it is unreachable from the host. Running them in this stage
# inside the compose network keeps that port closed while still exercising the
# real database rather than SQLite.
FROM runtime AS test

USER root
COPY backend/requirements-dev.txt /build/requirements-dev.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r /build/requirements-dev.txt
COPY backend/tests/ /app/tests/
COPY tests/ /app/tests_shared/
COPY conftest.py pyproject.toml /app/

# The test user is the same unprivileged account the service runs as, so a
# permission problem in CI surfaces here instead of in production.
USER aishield:aishield

# pytest wants to write ./.pytest_cache, but /app is root-owned on purpose.
ENV PYTEST_ADDOPTS="-p no:cacheprovider"

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "-m", "pytest", "tests", "tests_shared", "-q"]
