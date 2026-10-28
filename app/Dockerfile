# Frontend build stage (intent 4 D2): node 24 builds the SPA reproducibly
# against the committed package-lock.json (npm ci — D9's anchor). The
# output is copied into the final stage at /app/frontend/dist — exactly the
# path resolve_static_dir() prefers (invariant 24). The uv layer order and
# the CMD below are unchanged (invariant 20's pinning test).
FROM node:24-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim

# Required on the Dockerfile itself when the image is not built by the Home
# Assistant builder actions (home-assistant-apps docs, "App Dockerfile").
# BUILD_VERSION is the build arg the builder passes; the default matches
# app/config.yaml `version` for manual builds.
ARG BUILD_VERSION=1.0.0
LABEL io.hass.version="$BUILD_VERSION" \
    io.hass.type="app" \
    io.hass.arch="aarch64|amd64"

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app/backend
ENV UV_LINK_MODE=copy \
    SONDUIT_DATA_DIR=/data

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

COPY backend/ ./

# The SPA build (D2): /app/backend/app/main.py's resolve_static_dir()
# computes repo root as parents[2] = /app and serves /app/frontend/dist.
COPY --from=frontend /build/dist /app/frontend/dist

RUN useradd --uid 1000 --create-home sonduit \
    && mkdir -p /data \
    && chown sonduit:sonduit /data
USER sonduit

EXPOSE 8099

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8099/api/health', timeout=3)"]

# Entrypoint (runs as the sonduit user, like everything above it):
# app/ha_options.py applies /data/options.json — the file the Supervisor
# writes the configured options to (HA app docs, "App script") — to
# the environment, then execs uvicorn in this exact form. A run without
# /data/options.json (dev host) is a no-op: plain env vars, invariants 15/18.
# --no-sync is load-bearing: the venv is baked by a root-owned RUN layer and
# `uv sync` ran before COPY backend/, so at runtime (uid 1000) uv's
# freshness check sees a stale editable install and attempts a re-sync that
# dies with EACCES on the root-owned .venv (container restart loop, found in
# container verification 2026-10-13). The runtime environment is immutable
# by design; --no-sync says exactly that. See invariant 20.
CMD ["uv", "run", "--frozen", "--no-sync", "python", "-m", "app.ha_options"]
