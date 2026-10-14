---
workflow: default
git:
  change_strategy: intent
  auto_merge: true
  auto_squash: false
announcements: []
passes: [dev]
active_pass: "dev"
iterates_on: ""
created: 2026-10-10
status: completed
quality_gates:
  - name: tests
    command: "cd backend && uv run pytest -q"
  - name: lint
    command: "cd backend && uv run ruff check ."
  - name: format-check
    command: "cd backend && uv run ruff format --check ."
---

# Backend Foundation: HA App Scaffold, SQLite Schema, Music Assistant Abstraction

## Problem

Sonduit has no code yet. Every later intent (telemetry, playlists, UI, playback,
Subsonic, HA bridge) depends on a running FastAPI service packaged as a Home
Assistant App, a WAL-mode SQLite database with the canonical schema, and a
reliable abstraction over the Music Assistant API for browsing, searching, and
resolving stream URLs.

## Solution

Stand up the backend as a uv-managed Python package in `backend/`:

- FastAPI application with Ingress-aware base-path handling (`X-Ingress-Path`).
- Home Assistant App packaging: `app/config.yaml` (ingress, homeassistant_api,
  panel settings) + `Dockerfile` (non-root, uv-built slim image).
- aiosqlite connection layer enforcing WAL mode and the spec schema (§4),
  extended per §6 decisions: `user_id` scoping columns, MusicBrainz ID columns,
  `user_ratings` junction table.
- Music Assistant client: provider listing, tree browse, search, artwork URL
  extraction, and stream-URL resolution — the foundation for the playback plan.
- Provider configuration: which MA providers are in scope (default: all active).

Quality gates: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`.

## Domain Model

### Entities

- **Provider**: a Music Assistant music provider instance — Key fields:
  `provider_id`, `domain`, `type` (local/streaming), `name`, `active`.
- **Track (candidate)**: a media item seen in an MA provider, not yet indexed —
  Key fields: `provider`, `provider_item_id`, `title`, `artist`, `album`,
  `duration`, `artwork_url`, `mb_track_id`/`mb_album_id`/`mb_artist_id`.
- **Track (indexed)**: a lazy-inserted row in `tracks` — adds `rating` context
  via `user_ratings`, `play_count`, `skip_count`, `date_added`, `last_played`,
  `last_skipped`, `user_id` scoping.
- **Playlist**: static or smart container — Key fields: `id`, `user_id`,
  `name`, `is_smart`, `rules_json`.
- **User**: a Home Assistant user, identified by `X-Remote-User-Id`; single-user
  installs map to one default user.

### Relationships

- A **Provider** exposes many candidate Tracks (1:n, via `provider_item_id`).
- Indexed **Tracks** are unique per `(provider, provider_item_id)`; cross-provider
  duplicates of the same real-world track are grouped via MusicBrainz IDs at
  query time, not merged in storage.
- **user_ratings** joins a User to a Track (0–100).
- Static playlists join to tracks via **playlist_items** (`position` ordered).
- Smart playlists carry a `rules_json` document compiled to SQL (later intent).

### Data Sources

- **Music Assistant** (REST + WebSocket, port 2291): providers, library browse,
  search, artwork, stream URL generation. Auth via MA access token.
- **Home Assistant Supervisor** (env): `SUPERVISOR_TOKEN`, ingress headers
  (`X-Ingress-Path`, `X-Remote-User-Id`), app config via app options/environment.
- **SQLite** (`sonduit.db` in the app `data` dir): all durable state.

### Data Gaps

- MA stream-URL lifetime and gapless semantics need validation against MA docs
  during unit-03 (affects playback-plan design later).
- MB ID availability varies by provider; fallback matching strategy defined in
  §6 but exercised in a later intent.

## Success Criteria

- [ ] Docker image builds for amd64/aarch64 and the app starts under Supervisor
      configuration (or a local `docker compose` equivalent for dev).
- [ ] `GET /api/health` returns 200 with service + DB status; watchdog URL works.
- [ ] App honors `X-Ingress-Path` for all API and static-asset routes.
- [ ] SQLite opens in WAL mode (`PRAGMA journal_mode` returns `wal`) and the full
      schema (§4 + §6 extensions) is created idempotently on startup.
- [ ] Provider listing, browse, search, and stream-URL resolution work against a
      mocked MA API in tests (no live MA required in CI).
- [ ] Provider scope config defaults to all active MA providers and filters
      browse/search results when restricted.
- [ ] All quality gates pass (tests, ruff check, ruff format).

## Context

- Spec: `project_specification.md` (§1 architecture, §4 schema, §5 step 1, §6
  decisions).
- MA docs indexed in docs-mcp as `music-assistant` (API, providers, metadata,
  audio pipeline); HA app docs as `home-assistant` (ingress, config.yaml,
  security headers).
- Stack locked in §6.3/§6.6: FastAPI + aiosqlite + Pydantic v2; uv for
  environment management; no ORM (raw SQL via aiosqlite keeps pragmas and
  covering indexes explicit).
- Development loop: `docker compose up` with a local MA instance for manual
  verification; CI-style checks are the quality gates above.
