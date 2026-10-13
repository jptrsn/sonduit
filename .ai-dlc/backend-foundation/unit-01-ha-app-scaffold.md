---
status: completed
workflow: default
depends_on: []
discipline: backend
---

# Unit 01: HA App Scaffold & FastAPI Shell

Stand up the uv-managed Python project in `backend/` and the Home Assistant App
packaging in `app/`, so the service can build, start, and answer health checks
both in Docker and in local dev.

## Scope

- `backend/pyproject.toml` (uv project): fastapi, uvicorn, aiosqlite, pydantic,
  httpx; dev deps: pytest, pytest-asyncio, ruff. `uv.lock` committed.
- FastAPI app factory with a `/api` router prefix and Ingress base-path handling
  (read `X-Ingress-Path`, serve static assets + API under it).
- `GET /api/health` → `{status: "ok", db: "ok"|"unavailable"}` (DB check wired
  once unit-02 lands; returns "unavailable" until then).
- `app/config.yaml`: name "Sonduit", slug `sonduit`, arch [amd64, aarch64],
  `ingress: true`, `homeassistant_api: true`, `startup: services`, panel
  icon/title, watchdog URL, `map` for writable `data` dir, `image:` + version.
- `app/Dockerfile`: python:3.12-slim, uv sync --frozen from `backend/`, non-root
  user, expose ingress port (8099), health endpoint.
- `docker-compose.yml` at repo root for local dev (app + volume for `data/`).
- ruff + pytest configured in `pyproject.toml` so the quality gates work.

## Completion Criteria

- [ ] `cd backend && uv sync` succeeds from a clean checkout; `uv.lock` present.
- [ ] `docker compose up` builds the image and the app process stays up; logs
      show startup. **Manual (human) verification — excluded from unattended
      runs (tests-only device policy, decided 2026-10-12); must be listed in
      the phase report's NOT VERIFIED section.**
- [ ] `GET /api/health` returns 200 JSON (db: "unavailable" pre unit-02).
- [ ] Requesting with `X-Ingress-Path: /api/sonduit` serves the app under that
      prefix (verified by test or curl against compose).
- [ ] `app/config.yaml` validates against the HA app schema (required keys,
      ingress flag, watchdog) — verified by inspection against home-assistant
      docs in docs-mcp.
- [ ] Quality gates pass: pytest, ruff check, ruff format.
