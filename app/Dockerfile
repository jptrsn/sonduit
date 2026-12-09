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

# No USER directive: the runtime user is the base image's root (#86, owner
# fork (a) 2026-12-09). The Supervisor creates the host-side data directory
# as root (`supervisor/apps/app.py` `setup_data`) and bind-mounts it over
# /data with no chown anywhere in the mount path (`supervisor/docker/app.py`),
# and it writes /data/options.json 0600 owned by root
# (`supervisor/utils/json.py`). A uid-1000 runtime therefore cannot create
# the SQLite file under the mount (v1.0.0's `sqlite3.OperationalError: unable
# to open database file`, app state `error` on every Supervised install) and
# cannot read the configured options at all. Root is also the HA add-on
# convention: the base images in the HA app tutorials drop no privileges.
# `mkdir -p /data` stays for the compose and dev-host path; there is nothing
# left to chown, because a bind mount shadows whatever this directory's
# ownership is.
RUN mkdir -p /data

EXPOSE 8099

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8099/api/health', timeout=3)"]

# Entrypoint (as root, like everything above it):
# app/ha_options.py applies /data/options.json — the file the Supervisor
# writes the configured options to (HA app docs, "App script") — to
# the environment, then execs uvicorn in this exact form. A run without
# /data/options.json (dev host) is a no-op: plain env vars, invariants 15/18.
# --no-sync is load-bearing: the venv is baked by a `RUN uv sync` layer that
# ran before COPY backend/, so at runtime uv's freshness check sees a stale
# editable install and attempts a re-sync that would rewrite what the image
# built for itself. The runtime environment is immutable by design; --no-sync
# says exactly that. (Under the v1.0.0 uid-1000 runtime that re-sync died
# with EACCES on the root-owned .venv — a container restart loop found in
# container verification 2026-10-13; #86's root runtime removes the failure
# mode, not the requirement. See invariant 20.)
CMD ["uv", "run", "--frozen", "--no-sync", "python", "-m", "app.ha_options"]
