# Sonduit

Media metadata, smart-playlist, and offline-sync engine in front of
Music Assistant. Sonduit owns metadata, playlists, and sync; playback and
output stay with Music Assistant and Home Assistant media player entities.

It browses and searches arbitrary Music Assistant providers (you choose
which active providers the app pulls from — by default all of them),
indexes tracks into a local SQLite database lazily (only what you actually
play, rate, or put on a playlist), and exposes playlists and a sync API to
independent mobile clients.

## Installing

Install it from the Home Assistant store by adding this repository as an app
source — [https://github.com/jptrsn/sonduit](https://github.com/jptrsn/sonduit)
(Settings → Apps → ⋮ → **Repositories** → Add, then install the **Sonduit**
section it creates). Home Assistant OS/Supervised and a working Music
Assistant install are required. Paste rather than retype the URL: what you
type is the identifier the Supervisor hashes and the address it clones from
(capitalisation is free — it lowercases first — but a trailing slash or a
`#branch` suffix makes it a different source).

## Configuration

Sonduit is configured through environment variables, all with sane
defaults for a standard Home Assistant + Music Assistant Supervisor
install. In an app install, the MA and data-dir settings are also
exposed as app options (Settings → Apps → Sonduit): the Supervisor
stores them in `/data/options.json`, and on startup the app applies
every non-empty option as the environment variable of the same name.
Clearing an option to empty leaves the environment default in effect.

| Variable | Default | Description |
|---|---|---|
| `MA_BASE_URL` | `http://homeassistant:2291` | Base URL of your Music Assistant instance. Sonduit talks to its command API at `{MA_BASE_URL}/api`. |
| `MA_ACCESS_TOKEN` | *(empty)* | **Optional** — a long-lived Music Assistant access token (MA UI: Settings → Profile), **or use Connect in the app**: leave it empty and press **Connect to Music Assistant** on the app's Status page to sign in at Music Assistant and store a credential in the app database instead. When set, it is sent as `Authorization: Bearer <token>` on every MA call and overrides the stored sign-in credential. |
| `MA_STREAM_BASE_URL` | *(empty)* → `MA_BASE_URL` with its port + 2 (e.g. `http://homeassistant:2293`) | Base URL of the Music Assistant **stream server** — the base MA serves its queue-session audio URLs from. Leave empty for the `MA_BASE_URL` port+2 derivation (MA's default); set it only when the stream server is reachable at some other address. Note: no Sonduit redirect composes a URL from it today — the Subsonic `stream`/`download` endpoints answer 302 with Home Assistant's signed `/media` URL — so setting it changes what the app reports, not yet what a client fetches. |
| `SONDUIT_DATA_DIR` | `/data` when present, else `data/` in the working directory | Where Sonduit keeps its SQLite database (`sonduit.db`) and other persistent state, including the provider scope you configure. The container image sets this to `/data` (the app's persistent data mount). |

### Dev-only variables

Five variables the backend reads are intentionally **not** app options,
because they are either injected by the Supervisor or only meaningful on a
dev host — a UI field for them would be a footgun, not a feature:
`HA_WS_URL`, `HA_BASE_URL`, and `HA_ACCESS_TOKEN` (the dev-host Home
Assistant WebSocket connection; under the Supervisor the token is the
Supervisor-injected `SUPERVISOR_TOKEN` instead), `SUPERVISOR_TOKEN`
(Supervisor-injected standard, never operator-typed), and `SONDUIT_STATIC_DIR`
(a dev-host override for the served SPA directory). A pinning test in
`backend/tests/test_app_packaging.py` enforces that every environment variable
the backend reads is either an app option or one of these five, so env
configuration cannot drift back UI-less.
