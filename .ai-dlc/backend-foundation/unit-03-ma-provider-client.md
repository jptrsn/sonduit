---
status: completed
workflow: default
depends_on: [unit-02-sqlite-database]
discipline: backend
---

# Unit 03: Music Assistant Provider Abstraction

The client layer over Music Assistant: connect, enumerate providers, browse the
library tree, search, and resolve stream URLs + artwork. Everything talks to MA
through this module; no other code imports httpx for MA calls.

## Scope

- `backend/app/ma/` module:
  - Config: MA base URL (default `http://homeassistant:2291` — resolve the
    actually-deployed MA instance; env override) + access token (MA allows
    token auth; validate against docs-mcp `music-assistant` API docs).
  - Async client (httpx):
    - `list_providers()` → `[{provider_id, domain, name, type, active}]`
    - `browse(provider, item_id|None, item_type)` → children (artists/albums/
      tracks/playlists) with metadata fields we store (title, artist, album,
      duration, artwork, MB IDs when present).
    - `search(query, provider=None)` → cross-provider results.
    - `get_stream_url(provider, provider_item_id, quality=None)` → stream URL
      (or stream token flow if MA requires it — verify in docs during build).
    - `get_artwork_url(provider, item)` → URL for artwork.
  - Normalizer: MA media-item dict → `TrackCandidate` pydantic model.
- API surface (thin): `GET /api/providers`, `GET /api/providers/{id}/browse`,
  `GET /api/search?q=…`, `GET /api/providers/{id}/items/{item_id}/stream-url`
  (internal-use; the public playback plan comes in intent 5).
- Tests run against a **mocked MA server** (httpx MockTransport / fixture
  recordings) — no live MA in CI.

## Completion Criteria

- [ ] `list_providers` returns active+inactive providers with correct fields
      (mocked).
- [ ] `browse` walks provider → artists → albums → tracks with correct
      normalization into `TrackCandidate` (mocked, fixture data covers a local
      and a streaming provider).
- [ ] `search` returns combined results and honors an optional provider filter
      (mocked).
- [ ] `get_stream_url` returns the URL MA provides, including any token flow the
      API docs prescribe; verified against docs-mcp `music-assistant` API pages.
- [ ] Artwork URL extraction works for album and track items (mocked).
- [ ] MA unreachable → API endpoints return structured 502/503 errors, app keeps
      serving (resilience test).
- [ ] Quality gates pass: pytest, ruff check, ruff format.
