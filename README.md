# Sonduit

A containerized [Home Assistant](https://www.home-assistant.io/) App (sidecar
service) that sits in front of [Music Assistant](https://music-assistant.io/):
a media metadata, smart-playlist, and offline-sync engine. Playback and output
are handled entirely by Music Assistant and Home Assistant media player
entities — Sonduit only owns metadata, playlists, and sync.

**MVP candidate.** The full v1 intent sequence (backend foundation, lazy
indexing + telemetry, playlist engine, Ingress UI, playback-plan API,
Subsonic API, HA media-player bridge, local-file sync, multi-user stats) is
constructed and merged on `develop`. Remaining MVP tails are the human smoke
checklists (`docs/ha-bridge.md`, the container build under the tests-only
policy, and the operator duties noted below).

## Features

- **Library & browsing** — provider-agnostic track/album/artist browsing,
  search, and a virtualized three-pane React/MUI UI served under the HA
  Ingress path.
- **Smart playlists** — a JSON rule grammar compiled to SQL, plus static
  playlists, per-user CRUD, and a rule editor in the UI. Optionally mirrored
  into MA builtin playlists so they appear in the HA media browser
  (`SONDUIT_MA_PLAYLIST_MIRROR`, opt-in).
- **Playback plans** — provider-agnostic plans resolved through Music
  Assistant; playback delegates to `player_queues/play_media`, so stream URLs
  stay MA's business.
- **Subsonic-compatible API** — `/rest/*` envelope, auth, catalog,
  annotations/star/rating/scrobble/now-playing, playlists, and media
  redirects, for clients like Symfonium.
- **HA media-player bridge** — `sonduit_command` WebSocket events for
  `play_playlist` / `sync_playlists`, and `sonduit_playback` events for HA
  automations. Copy-paste automations in `docs/ha-bridge.md`.
- **Offline sync** — versioned per-playlist manifests and signed-302 file
  redirects over the HA media map, for local-library files
  (`docs/offline-sync.md`).
- **Per-user stats & discovery** — playback history (server- and
  client-reconciled), listening stats, an affinity score, and a weighted
  "Surprise me" sampler.
- **Multi-user** — per-user playlists, ratings, history, and stats;
  single-user installs simply see one user.

## Architecture

```
Home Assistant ──WS──▶ app/ha/        (event listener + command transport)
React/MUI SPA  ─HTTP─▶ app/api/       (FastAPI, /api/*)   app/subsonic/ (/rest/*)
Subsonic apps  ─HTTP─▶      │          app/sync/ (offline sync)
Music Assistant ◀────────── app/ma/   (websocket client)
                     SQLite (WAL)     app/db/ — schema + migrations
```

- Backend: FastAPI + aiosqlite (WAL) + Pydantic v2, uv-managed, in
  `backend/`.
- Frontend: React + Vite + MUI SPA in `frontend/`, built into the image and
  served by FastAPI under the Ingress path.
- The image entrypoint (`app/ha_options.py`) applies the Supervisor's
  `/data/options.json` to the environment before execing uvicorn.

## Repository layout

| Path | Contents |
|---|---|
| `backend/` | FastAPI app (`backend/app/`), tests (`backend/tests/`), uv project |
| `frontend/` | React SPA (Vite + MUI), unit + Playwright e2e tests |
| `app/` | HA App packaging: `config.yaml` (manifest/options), `Dockerfile` |
| `repository.yaml` | HA **app repository** manifest — makes this repo addable as a store source |
| `docs/` | HA bridge automations + smoke checklist, offline-sync guide, factory docs |
| `project_specification.md` | The spec: architecture, schema, design decisions |
| `.ai-dlc/` | Intent + unit specs (the build chain behind each feature) |
| `.agent/` | Invariants, blockers, verification protocol, phase reports |
| `docker-compose.yml` | Standalone dev/deploy compose file |

## Install on Home Assistant

This repository is an HA **app repository** (`repository.yaml` at the root,
`app/` holding the app manifest), so it installs from the Home Assistant
store. Requires Home Assistant OS/Supervised and the
[Music Assistant](https://music-assistant.io/) app or add-on installed and
onboarded.

[![Open your Home Assistant instance and show the add app repository dialog.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fjptrsn%2Fsonduit)

1. **Add the repository** — open the badge above (or Settings → Apps →
   ⋮ → **Repositories** → **Add**) and add
   `https://github.com/jptrsn/sonduit`. The Supervisor clones the repo and
   lists a **Sonduit** section. What you type is what identifies and locates
   the source — the hash keys on it as typed (lowercased first, so
   capitalisation is free) and git clones from it, less an optional `#branch`
   suffix. So a trailing slash or a `#branch` makes it a *different* source:
   paste rather than retype.
2. **Install** — open the new **Sonduit** section in the store and install the
   app. The image pulls from `ghcr.io/jptrsn/sonduit` (see the note below).
3. **Configure** — after install, set the options in
   Settings → Apps → Sonduit → Configuration. Every option, its default and
   why it matters is in the [option table](#as-a-home-assistant-app-the-real-target)
   below; the full first-install runbook with recommended values and a smoke
   checklist is `docs/install-ha.md` (lands with unit U06 of this intent).

**Availability note:** the store path also needs the image to be built and
published at `ghcr.io/jptrsn/sonduit` with the ghcr package public — that is
the rest of this intent (U03's build pipeline; package visibility is an
operator duty per intent F10, tracked in the distribution-duties issue). Until
it lands the store entry cannot install, so use the Compose path below to run
Sonduit today.

## Running

### As a Home Assistant App (the real target)

Requires the Music Assistant add-on. Point the Supervisor at this repo's
add-on source, then configure:

| Option | Default | Notes |
|---|---|---|
| `MA_BASE_URL` | `http://homeassistant:2291` | Music Assistant base URL |
| `MA_ACCESS_TOKEN` | — | **Optional** — long-lived MA token, or use **Connect to Music Assistant** on the app's Status page (`docs/ma-auth.md`). A non-blank option overrides the stored sign-in credential |
| `MA_STREAM_BASE_URL` | — | MA **stream-server** base (queue-session audio URLs); empty = `MA_BASE_URL` port + 2. No redirect composes a URL from it yet — Subsonic `stream`/`download` 302 to HA's signed `/media` URL |
| `SONDUIT_DATA_DIR` | `/data` | SQLite location |
| `SUBSONIC_USERNAME` / `SUBSONIC_PASSWORD` / `SUBSONIC_API_KEYS` | — | Bootstrap the single Subsonic credential row |
| `SONDUIT_INGRESS_ALLOWLIST` | — | **Operator duty:** set to `172.30.32.2` plus any sync-client IP before exposing ingress (`docs` in `app/config.yaml`) |
| `SONDUIT_HA_PLAYBACK_EVENTS` | `"true"` | Gate `sonduit_playback` events (metadata leaves the container) |
| `SONDUIT_MA_PLAYLIST_MIRROR` | `"false"` | Opt-in mirror of playlists into MA builtin playlists |
| `SONDUIT_SYNC_MEDIA_PATH` | — | Container path of the read-only media map mount |
| `SONDUIT_MA_LOCAL_PATH` | — | MA's local-library scan root (enables offline sync) |

Five further variables the backend reads are deliberately **not** options:
`HA_WS_URL` / `HA_BASE_URL` / `HA_ACCESS_TOKEN` (the dev-host HA WebSocket
connection — under the Supervisor the token is the Supervisor-injected
`SUPERVISOR_TOKEN` instead), `SUPERVISOR_TOKEN` (Supervisor-injected standard),
and `SONDUIT_STATIC_DIR` (dev-host SPA directory override). They are
Supervisor-injected or dev-host-only, so a UI field would be a footgun; the
packaging pin test in `backend/tests/test_app_packaging.py` fails on any backend
env read that is neither an option above nor one of these five.

### With Docker Compose (dev / standalone)

```sh
docker compose up --build   # UI + API on http://localhost:8099
```

### Local development

```sh
# backend
cd backend && uv sync --frozen
uv run uvicorn app.main:app --reload

# frontend (separate shell)
cd frontend && npm ci
npm run dev
```

The app talks to Music Assistant at `MA_BASE_URL` and Home Assistant via the
Supervisor websocket when available; in tests both are mocked.

## Testing / quality gates

```sh
cd backend  && uv run pytest -q && uv run ruff check . && uv run ruff format --check .
cd frontend && npm run test:unit && npm run lint && npm run build && npm run test:e2e
```

Music Assistant and Home Assistant are mocked in the suite
(`httpx` MockTransport, `MockMA`, `MockHAServer`). Container builds and the
live-HA smoke checklist (`docs/ha-bridge.md`) are manual verification.

## License

MIT — see [LICENSE](LICENSE).
