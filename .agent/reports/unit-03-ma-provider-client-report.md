# Phase report — unit-03-ma-provider-client

UNIT 03 (ma-provider-client): COMPLETE

## GO/NO-GO CHECK

- What it was: the unit's MA-API verification — confirm the real Music
  Assistant API shape (transport, commands, stream/token flow, artwork)
  before pinning the client to it, per the unit ("validate against
  docs-mcp `music-assistant` API docs", "verified against docs-mcp
  `music-assistant` API pages") and the AGENTS.md fixtures-drift trap.
- Did you run it: YES
- What you observed: docs-mcp `music-assistant` documents only the command
  API (POST /api, message_id/command/args, `Authorization: Bearer <token>`,
  base `http://host:8095/api`); its auto-generated REST reference is not
  indexed, so the MA server source was fetched and read directly (stable
  2.10.6 tarball + `music_assistant_models` 1.1.205 sdist, kept under
  `/var/folders/.../T/opencode/ma-ref/`). Findings, all read from source:
  (1) MA 2.9+/2.10 serves only the command API — the legacy REST routes are
  gone; (2) `music/browse` is path-based (`path: str | None`), not
  provider+item_id; (3) 0 of 186 API commands return a stream URL for an
  arbitrary (provider, item) — `StreamDetails.path` is omitted from client
  serialization, and full-track URLs are queue-session URLs
  (`{stream_base}/single/{session_id}/{queue_id}/{queue_item_id}/
  {player_id}.{quality}`) on the unauthenticated stream server (API port +2,
  session token in the URL validated per request); (4) the item-keyed URL
  MA does provide is `music/tracks/preview` → `/preview?token=<token>`
  (60s TTL) or a provider-hosted absolute URL; (5) artwork: the server
  injects an opaque `proxy_id` into every image on API responses; the
  client fetches `<base>/imageproxy/<proxy_id>`. The client and fixtures
  were built against these findings (invariant 18, blocker B2).

## OBSERVED — actions you took and results you saw

MA client core (step 1, commit `a6becf2`; all MA I/O via httpx
MockTransport, fixtures in `tests/ma_fixtures.py` mirroring the MA 2.10.x
model shapes):

- `test_list_providers_returns_active_and_inactive` → 4 fixture providers
  (local active, spotify active, tidal inactive, chromecast player) all
  returned with `provider_id` = MA `instance_id`, `domain`, `name`, `type`,
  `active` = MA `available`; the recorded request body was
  `{"command": "providers", "message_id": ...}` with
  `Authorization: Bearer test-token` — criterion 1.
- `test_list_providers_music_only_filter` → `provider_type="music"` passed
  through as `args {"provider_type": "music"}`; the music-only subset came
  back — criterion 1 (filter).
- `test_browse_root_lists_browsable_providers` → `browse()` sent
  `music/browse` with empty args and returned one folder per browsable
  provider with browse paths `local--1://`, `spotify--s://` — criterion 2
  (root).
- `test_browse_local_provider_walks_to_tracks` → `browse(provider=LOCAL)`
  resolved to the MA root path `local--1://`; the local top level (folder +
  loose track) and the `local--1://Music` level (the "Midnight City" track)
  walked correctly — criterion 2 (local shape).
- `test_track_candidate_normalization_local` → the local track normalized
  to a `TrackCandidate` with title "Midnight City", artist "M83", album
  "Hurry Up, We're Dreaming", duration 245, `mb_track_id` = the
  `musicbrainz_recordingid` (not the `musicbrainz_trackid`), `mb_album_id`,
  `mb_artist_id`, `uri` `local--1://track/f-1`, and
  `artwork_url` = `http://ma.test:2291/imageproxy/<proxy_id>` — the local
  file path `/media/music/...` was NOT exposed — criterion 2
  (normalization).
- `test_browse_streaming_provider_walks_artists_albums_tracks` → the
  spotify shape walked: top level (Artists/Albums/Tracks/Playlists folders)
  → `spotify--s://artists` (Daft Punk with artwork) →
  `spotify--s://artists/A1` (album with `mb_album_id`) →
  `spotify--s://albums/AL1` (track "Get Lucky": artist from nested
  artists, album from nested album, `mb_track_id` = recording id,
  `mb_album_id`/`mb_artist_id` from nested items, artwork falling back to
  the album image because the track had none) — criterion 2 (streaming
  shape).
- `test_search_returns_combined_results` → `music/search` results flattened
  to one combined list in the order artist, album, track, track, playlist,
  spanning both providers, with MB ids and imageproxy artwork on each —
  criterion 3.
- `test_search_honors_provider_filter` → `provider=SPOTIFY` sent
  `args["providers"] == ["spotify--s"]` to MA; all combined results were
  spotify — criterion 3 (filter).
- `test_get_stream_url_returns_ma_provided_token_url` → `music/tracks/preview`
  was called with `{"provider_instance_id_or_domain": "local--1",
  "item_id": "f-1"}`; MA's relative `/preview?token=eyJ-preview.abc123`
  came back absolutized to `http://ma.test:2291/preview?token=...` with the
  token intact, plus the playback handle `uri = local--1://track/f-1` —
  criterion 4.
- `test_get_stream_url_passthrough_absolute_url` → a provider-hosted
  absolute preview URL (`https://p.scdn.co/...`) passed through unchanged;
  `quality="q128"` was echoed — criterion 4.
- `test_artwork_url_for_album_and_track_items` → album item →
  `imageproxy/<proxy_id>`; track with no images of its own → album art
  fallback; remote-path item with no proxy id → the remote URL; local-path
  item → None — criterion 5.
- `test_ma_http_error_raises_api_error` → MA HTTP 500 surfaced as
  `MAAPIError(status_code=500)`; `test_ma_auth_error_raises_auth_error` →
  401 as `MAAuthenticationError`; `test_ma_unreachable_raises_connection_error`
  → connection refused as `MAConnectionError`; `test_timeout_raises_connection_error`
  → read timeout as `MAConnectionError` ("timed out") — criterion 6, client
  layer.
- `test_no_token_omits_bearer_header` → with an empty token the request
  carried no `Authorization` header — the env-token default is truly
  optional.
- `test_config_from_env` → defaults `http://homeassistant:2291` / no token /
  stream base derived at port+2 (`:2293`); `MA_BASE_URL`/`MA_ACCESS_TOKEN`
  (trailing slash and whitespace stripped) and an explicit
  `MA_STREAM_BASE_URL` override all resolved correctly.

API surface + resilience (step 2, commit `ceb3cf5`; TestClient with a
MockTransport MA client injected via `create_app(ma_client=...)`):

- `test_api_list_providers` → `GET /api/providers` → 200, the three music
  providers, local exactly
  `{"provider_id": "local--1", "domain": "filesystem", "name": "Local
  Files", "type": "music", "active": true}` — criterion 1 over HTTP.
- `test_api_list_providers_ingress_prefix` →
  `GET /ingress/api/providers` + `X-Ingress-Path: /ingress` → 200, same body
  — the MA routes inherit ingress handling (invariants 10/14).
- `test_api_browse_provider_top_level` → `GET /api/providers/local--1/browse`
  → 200 with the `local--1://Music` folder; the recorded MA call was
  `music/browse` with `{"path": "local--1://"}` — criterion 2 over HTTP.
- `test_api_browse_deeper_path` → `?path=local--1://Music` → 200, the track
  with `track.title == "Midnight City"`, an imageproxy `artwork_url`, and
  `artist == "M83"` — criterion 2 (deeper walk).
- `test_api_search_combined_and_filtered` → `GET /api/search?q=midnight` →
  200 combined results from both providers; adding `provider=spotify--s`
  passed `providers: ["spotify--s"]` through to MA — criterion 3 over HTTP.
- `test_api_stream_url` → `GET /api/providers/local--1/items/f-1/stream-url`
  → 200 `{"stream_url": "http://ma.test:2291/preview?token=...", "uri":
  "local--1://track/f-1", "quality": null}`; the recorded MA call was
  `music/tracks/preview` — criterion 4 over HTTP.
- `test_api_stream_url_quality` → `?quality=q320` → echoed back — criterion 4.
- `test_api_search_requires_query` → missing `q` → 422 (FastAPI validation).
- `test_ma_unreachable_returns_503_and_app_keeps_serving` → with a failing
  MA transport, `GET /api/providers` → **503** `{"error": {"type":
  "ma_unavailable", "detail": "could not reach MA: connection refused"}}`,
  and `GET /api/health` → 200 `{"status": "ok", "db": "ok"}` — criterion 6
  (unreachable → 503, app keeps serving).
- `test_ma_http_error_returns_502_and_app_keeps_serving` → MA HTTP 500 →
  `GET /api/search?q=anything` → **502** `{"error": {"type": "ma_error",
  "detail": "MA command 'music/search' failed with HTTP 500: internal
  error"}}`, and `GET /api/health` → 200 — criterion 6 (MA error → 502,
  app keeps serving).
- Both build steps were verified in dedicated git worktrees at each commit:
  at `a6becf2` (client step) `pytest -q` → 71 passed, ruff clean; at
  `ceb3cf5` (API step) → 81 passed, ruff clean.
- No dependency change: `httpx` was already in `backend/pyproject.toml`
  (invariant 11 stack); `uv.lock` untouched.

## NOT VERIFIED — implemented but not exercised, and why

- `docker build` / `docker compose up` (the image shipping the new code):
  manual (human) verification per the tests-only device policy (2026-10-12);
  the code path is exercised through the app factory in tests.
- A real Music Assistant instance: every MA response in this run is
  fixture data shaped against the MA 2.10.6 source — the live API was not
  contacted (no live MA on the dev host). Fixture drift is the residual
  risk; the shapes were read from source, not guessed, and the exact
  commands/args are asserted in the tests so drift fails loudly.
- MA auth against a real token (401/403 from a live server): only the
  fixture-simulated 401 was exercised.
- The 60-second preview-token TTL and the queue-session URL flow itself
  (blocker B2): the command shapes were read from MA source; no playback
  was started.
- `MA_STREAM_BASE_URL` derivation when the base URL has no explicit port
  (falls back to None): the env-var override and the port+2 default were
  exercised; the portless branch only sets `None`, which nothing in v1
  consumes yet (intent 5).
- The `music/search` `limit=50` and the media-type list
  (artist/album/track/playlist/radio) are pinned in the client but not
  asserted in a test beyond the filter test; MA-side behavior beyond the
  fixture is unverified (see above).

## DEVIATIONS — anything not done as the unit specified

- `browse(provider, item_id|None, item_type)` (unit signature) is
  implemented as `browse(provider=None, path=None)`: the unit's premise was
  written before the MA API check, and MA 2.10.x `music/browse` is
  path-based (`path: str | None`) — there is no item_id/item_type parameter
  to send. `browse(provider=X)` descends to the provider's top level (the
  MA root path `X://`); deeper levels use `path`. The API surface is
  accordingly `GET /api/providers/{id}/browse?path=<browse path>` (invariant
  18; criterion 2's walk — provider → artists → albums → tracks — is fully
  exercised, for both a local and a streaming provider).
- `get_stream_url` returns the item-keyed **preview token URL**
  (`music/tracks/preview`), not a full-track stream URL: the unit's
  criterion ("returns the URL MA provides, including any token flow the API
  docs prescribe") assumed MA provides a per-item stream URL — current MA
  (2.10.x) has no such command (0 of 186 API commands; verified from
  source). The preview token URL is the URL MA does provide for a
  (provider, item) pair, it uses the token flow the docs describe, and it
  is short-lived (60s TTL) — so the response also carries the MA item `uri`
  as the playback handle. Full-track playback URLs are queue-session URLs
  minted at playback start; that flow is deferred to intent 5 (blocker B2,
  invariant 18). This is a premise correction, not a scope change — the
  seam, the resilience, and the response contract the later intents rely
  on are all in place.
- `get_artwork_url(provider, item)` is a synchronous method on the client
  (artwork extraction needs no MA round-trip; the proxy_id/remote-path
  logic is pure) — the unit lists it as a client capability, not as a
  remote call.
- The API returns 503 for MA-unreachable and 502 for MA error responses
  (the unit says "structured 502/503 errors" without assigning which is
  which); unreachable→503 (service unavailable) and upstream-error→502
  (bad gateway) is the conventional split. Both bodies are
  `{"error": {"type": ..., "detail": ...}}`.
- `list_providers` takes an optional `provider_type` (passed through to
  MA); the API endpoint filters to `"music"`. The unit's signature
  `list_providers()` still works (default = all types).

## GATES

`uv run pytest -q` (verbatim tail, final tree at `ceb3cf5`):

```
........................................................................ [ 88%]
.........                                                                [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/fastapi/testclient.py:1
  /Users/oblivious/Documents/sonduit/backend/.venv/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture/warnings.html
81 passed, 1 warning in 0.46s
```

`uv run ruff check .` (verbatim tail):

```
All checks passed!
```

`uv run ruff format --check .` (verbatim tail):

```
30 files already formatted
```

## UNKNOWN — behaviour you could not explain

- none. (The single pytest warning is the pre-existing starlette TestClient
  deprecation inside `fastapi/testclient.py`, unchanged from U1/U2. MA's
  `music/browse` root response uses the provider *domain* — not the
  instance_id — in the folder's `provider` field; that is MA's own shape
  (see `mass.py`), mirrored in the fixtures, and the client normalizes on
  `instance_id`/`path` where it matters.)

## ASSUMPTIONS

- Env var names (the unit says "env override" without naming them):
  `MA_BASE_URL` (default `http://homeassistant:2291`, per the unit),
  `MA_ACCESS_TOKEN` (default empty → no Bearer header),
  `MA_STREAM_BASE_URL` (default: base URL port +2, MA's stream-server
  default). Recorded in invariant 18.
- MA version pinned for verification: 2.10.6 (latest stable on the
  `dev`-branch repo at verification time); the command API shape is
  stable across 2.8.0–2.10.x (spot-checked: 2.9.2 and 2.8.0 are
  command-only as well).
- `TrackCandidate.artist` joins multiple artist names with `/` — MA's own
  `Track.artist_str` convention; the `tracks.artist` column is a TEXT
  column (invariant 2's write path), so a join string is the storable form.
- `mb_track_id` anchors on `musicbrainz_recordingid` (MA's `Track.mbid`
  uses the recording id); `musicbrainz_trackid` (the track's reference
  within an album) is intentionally not used as the anchor.
- `TrackCandidate` carries exactly the `tracks` table fields (invariant 2)
  plus `uri` (the MA item URI — needed by the playback plan; not stored).
- Search media types: artist/album/track/playlist/radio, limit 50 —
  sonduit's catalog scope; genres/podcasts/audiobooks are not cataloged.
- The `stream-url` route uses an `{item_id:path}` converter: MA local-file
  item ids can contain path separators.

## BLOCKERS

- B2 opened (full-track stream URLs require the queue flow in MA 2.10.x —
  intent 5 must build full playback URLs via `player_queues/play_media` +
  queue session, not via a per-item stream-URL command). B1 remains open
  and untouched.
