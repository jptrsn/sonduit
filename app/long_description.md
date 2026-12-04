# Sonduit

Media metadata, smart-playlist, and offline-sync engine in front of
Music Assistant. Sonduit owns metadata, playlists, and sync; playback and
output stay with Music Assistant and Home Assistant media player entities.

It browses and searches arbitrary Music Assistant providers (you choose
which active providers the app pulls from — by default all of them),
indexes tracks into a local SQLite database lazily (only what you actually
play, rate, or put on a playlist), and exposes playlists and a sync API to
independent mobile clients.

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
| `MA_ACCESS_TOKEN` | *(empty)* | A long-lived Music Assistant access token (MA UI: Settings → Profile). Sent as `Authorization: Bearer <token>` on every MA call. Leave empty only if your MA install has no token auth. |
| `MA_STREAM_BASE_URL` | *(empty)* → `MA_BASE_URL` with its port + 2 (e.g. `http://homeassistant:2293`) | Override for the derived Music Assistant stream-server base, used for the Subsonic stream/redirect URLs. Leave empty for the `MA_BASE_URL` port+2 default (MA's stream server); set it only when the stream server is reachable elsewhere — e.g. point it at a LAN-reachable address so a Subsonic client can fetch audio. |
| `SONDUIT_DATA_DIR` | `/data` when present, else `data/` in the working directory | Where Sonduit keeps its SQLite database (`sonduit.db`) and other persistent state, including the provider scope you configure. The container image sets this to `/data` (the app's persistent data mount). |

### Dev-only variables

Five variables the backend reads are intentionally **not** app options,
because they are either injected by the Supervisor or only meaningful on a
dev host — a UI field for them would be a footgun, not a feature:
`HA_WS_URL`, `HA_BASE_URL`, and `HA_ACCESS_TOKEN` (the dev-host Home
Assistant WebSocket connection; under the Supervisor the token is the
Supervisor-injected `SUPERVISOR_TOKEN` instead), `SUPERVISOR_TOKEN`
(Supervisor-injected standard, never operator-typed), and `SONDUIT_STATIC_DIR`
(a dev-host override for the served SPA directory). A pinning test
(`test_every_env_var_the_backend_reads_is_a_ui_option_or_dev_only`) enforces
that every environment variable the backend reads is either an app option or
one of these five, so env configuration cannot drift back UI-less.
