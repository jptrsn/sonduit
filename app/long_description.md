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
| `MA_STREAM_BASE_URL` | API port + 2 (e.g. `http://homeassistant:2293`) | Override for the Music Assistant stream server's base URL. Only needed if the stream server does not run on the API port + 2 (MA's default). |
| `SONDUIT_DATA_DIR` | `/data` when present, else `data/` in the working directory | Where Sonduit keeps its SQLite database (`sonduit.db`) and other persistent state, including the provider scope you configure. The container image sets this to `/data` (the app's persistent data mount). |
