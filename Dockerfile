# syntax=docker/dockerfile:1.7
# Super Atoms web/worker image.
# One image serves three roles via Kubernetes `command`:
#   web      default entrypoint -> uvicorn app.main:app on :8000
#   worker   command: ["python", "-m", "app.worker"]
#   migrate  command: ["python", "-m", "app.db", "setup"]
# No secrets are baked into the image; all configuration comes from env/ConfigMap/Secret.

ARG PYTHON_VERSION=3.13
ARG NODE_VERSION=22

# ---- Stage 1: frontend static build (S0-02) --------------------------------
FROM node:${NODE_VERSION}-bookworm-slim AS frontend-builder
RUN corepack enable && corepack prepare pnpm@10.11.0 --activate
WORKDIR /src/frontend
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

# ---- Stage 2: Python dependencies (S0-01) ----------------------------------
# pyproject.toml sets [tool.uv] package = false: there is no project build step,
# and Alembic config lives in pyproject.toml [tool.alembic] (no alembic.ini).
FROM python:${PYTHON_VERSION}-slim-bookworm AS python-builder
# Pinned uv is not required for runtime; `latest` keeps uv.lock compatibility.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY app/ ./app/
COPY alembic/ ./alembic/
COPY skills/ ./skills/
# app/domain/profile.py loads the shared capability profile at import time, so
# the web/worker image must carry it alongside the Python package.
COPY builder_sandbox/profiles/ ./builder_sandbox/profiles/
# Re-run after copying code so runtime deps match the final tree; app code is
# imported from PYTHONPATH=/app (package = false, nothing to install).
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# ---- Stage 3: runtime ------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/app \
    DATA_DIR=/data \
    PORT=8000 \
    FRONTEND_DIST_DIR=/app/frontend-dist
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app \
 && mkdir -p /app /data \
 && chown -R app:app /app /data
WORKDIR /app
COPY --from=python-builder /opt/venv /opt/venv
COPY --from=python-builder /app /app
COPY --from=frontend-builder /src/frontend/dist /app/frontend-dist
USER app
EXPOSE 8000
VOLUME ["/data"]
ENTRYPOINT ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
