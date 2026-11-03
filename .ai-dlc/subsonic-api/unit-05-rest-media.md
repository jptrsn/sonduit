---
status: completed
workflow: default
depends_on: [unit-04-rest-playlists]
discipline: backend
---

# Unit 05: Subsonic Media Retrieval — CoverArt Redirect + Signed-URL Stream Redirect

Intent D8 (human Q1/Q6, **media branch re-approved 2026-11-02 as the
WS-signed-URL flow** — the original `?token=` design was verified broken
against HA core 2025.10.2) + facts 7/9/10/11 are normative.
**Redirects only — sonduit never serves bytes** (invariant 9 literal;
invariants 12/§6.4: no licensed-stream serving). Builds on U1–U4 (the
catch-all already answers unmatched paths; U5 adds the last include line).

## Frozen contract

- `getCoverArt(id, size? accepted-and-ignored)`: `id` is a **coverArt id**
  (fact 7) — `ca-tr-<id>` → that row's `artwork_url`; `ca-al-…`/`ca-ar-…`
  → U2's resolution rule (album's lowest-id member / artist's first
  album's cover); missing row / absent `artwork_url` → `SubsonicError(70)`;
  success → **302** with `Location: <artwork_url>` (no body, no bytes
  through sonduit). Non-`ca-` ids (song/album ids sent by legacy clients)
  resolve leniently to the same entity's artwork (documented tolerance —
  pre-OS clients send entity ids, subsonic.org).
- `stream`/`download(id)` (params `maxBitRate`/`format`/`timeOffset`/
  `estimateContentLength` accepted-and-ignored — no transcoding exists):
  1. `parse_song_id` → row (missing → 70).
  2. `uri = f"{provider}://track/{provider_item_id}"`;
     `item = await ma.get_item_by_uri(uri)` — **exactly one call per
     item**, cached in-process (bounded insertion-ordered dict ≤ 256,
     pop-first eviction). `None` (MA 404) → 70.
  3. `url = item.get("url")` (fact 10). If `isinstance(url, str) and
     url.startswith("/media/")` → derive
     `media_content_id = f"media-source://media_source/{url[len('/media/'):]}"`
     (HA's own `{source_dir_id}/{location}` split, fact 11) and call the
     WS command `{"type": "media_source/resolve_media",
     "media_content_id": …}` over **`app.state.ha_listener`** (the
     existing authenticated `HAEventListener` — fact 11; no new
     connection, no token in any URL). The command's result `{"url":
     <signed absolute URL>, "mime_type": …}` → **302** with
     `Location: <url>` verbatim. Signed-URL cache: same bounded dict
     (keyed by `uri`), TTL default **3600 s** — well under HA's
     `CONTENT_AUTH_EXPIRY_TIME = 3600 * 24` (fact 11; HA's frontend
     caches 23 h for the same reason). Expired entry re-resolves.
  4. `app.state.ha_listener` is `None` (no resolvable HA token,
     invariant 21) → `SubsonicError(0, "Home Assistant is not connected
     — file playback requires it", help_url=…)`.
  5. **Anything else** (non-`/media/` path, `smb://`/`nfs://` URIs,
     streaming-provider item, non-str, empty) → `SubsonicError(0,
     "this file is not served by Home Assistant — playback of this item
     is delegated to Music Assistant", help_url=…)`.
  - **No counter writes** on any stream/download path (fact 7's OS rule;
    U3 pinned it — re-pin here over the redirect path).
- `HAEventListener` (backend/app/ha/listener.py) gains a **public
  `async def call(self, message: dict) -> Any`**: sends
  `{**message, "id": next}` on the live session and returns the matching
  reply's `result`, raising `HACommandError` on `result: false`/error
  frames; **safe to call concurrently from request handlers while the
  subscribe loop runs** (id-correlated pending table — the existing
  private `_call` busy-reads the socket at bootstrap only; the public
  path must not starve `_dispatch`). `None`/not-connected → raises
  (callers map to D8's error 0). No behavior change to
  `start`/`stop`/subscription/bootstrap.
- **`HAConfig` is untouched** — no `base_url` field, no `HA_BASE_URL`
  env, **no new `app/config.yaml` option in this unit** (`SUBSONIC_*`
  options are U1's). `test_ha_config.py` stays green unmodified.
- `backend/tests/ma_fixtures.py` (extend-only): `LOCAL_TRACK` gains
  `"url": "/media/local/Music/daft-punk/one.flac"`; add
  `LOCAL_TRACK_OUTSIDE` with `"url": "/share/nas/music/two.flac"`;
  `SPOTIFY_TRACK` gains `"url": None`. `MockMA`
  `music/item_by_uri` dispatch extended to answer the new fixture ids.
  **Existing fixture behaviour otherwise frozen** — the whole suite
  green is the regression criterion.
- `backend/tests/ha_ws_mock.py` (extend-only, "do not re-derive" header
  stays): `MockHAServer` answers `media_source/resolve_media` —
  configurable result (default `{"url":
  "http://ha.local:8123/media/local/Music/daft-punk/one.flac?sign=<sig
  nature>&iss=x&exp=<ts>", "mime_type": "audio/flac"}`), records the
  last request payload for assertions.
- `backend/app/subsonic/media_api.py` + final include line in `router.py`.

## Scope

- `backend/app/subsonic/media_api.py` + include line in `router.py`
- `backend/app/ha/listener.py` (public `call()` only)
- Tests: `backend/tests/test_subsonic_media.py`; `test_ha_listener.py`
  extension (public `call()`: concurrent with events, error reply);
  `ha_ws_mock.py` + `ma_fixtures.py` extensions

## Build steps

(one fresh sub-agent session per step; gates after each)

- **Step 1 — getCoverArt** (`media_api.py`, `tests/test_subsonic_media.py`):
  `ca-tr`/`ca-al`/`ca-ar` 302 targets, lenient entity-id tolerance, 70
  shapes, size ignored.
- **Step 2 — public `HAEventListener.call`** (`listener.py`,
  `test_ha_listener.py` extension, `ha_ws_mock.py` extension): id
  correlation under concurrency, error frames → `HACommandError`,
  subscription loop unaffected.
- **Step 3 — stream/download + caches + fixtures** (`media_api.py`,
  `ma_fixtures.py`, tests): the five-way branch (302 / listener-None
  error 0 / honest error 0 / 70 / cache-hit single item-by-uri + single
  resolve), media_content_id derivation assertion (request payload seen
  by MockHA), TTL expiry re-resolve, counter invariance (fact 7).

## Completion Criteria

- [ ] `getCoverArt(ca-tr-<seeded>)` → 302, `Location` byte-equal the
      seeded row's `artwork_url`; album/artist ids resolve through the
      D4 rule; unknown / no-artwork → 70; `size` ignored (tests).
- [ ] `stream`/`download` for the seeded `/media/local/…` file item:
      MockHA receives `media_source/resolve_media` with
      `media_content_id == "media-source://media_source/local/Music/
      daft-punk/one.flac"` (exact derivation asserted) and the response
      is **302** with `Location` byte-equal to MockHA's configured signed
      `url` — sonduit adds no query of its own, **no token appears in
      any sonduit-composed URL** (tests; fact 11).
- [ ] `/share/nas/…` item, `smb://`-style url, `None` url (spotify
      fixture), MA-404 (`item_by_uri` → None), missing row → the
      error-0/70 split per D8 with the exact messages; `ha_listener`
      `None` → the "not connected" error 0; all at HTTP 200 envelopes
      (tests; facts 9/10/11).
- [ ] Caches observed: two `stream` calls for one item ⇒ MockMA gets
      **one** `music/item_by_uri` and MockHA **one** resolve (command
      logs); a second item is uncached; with the TTL monkeypatched
      expired, the next call re-resolves (tests).
- [ ] `play_count`/`last_played` byte-identical before/after stream +
      download on every branch (fact 7, invariant 9-adjacent) (tests).
- [ ] Public `HAEventListener.call`: a call issued while
      `state_changed` events are being injected returns its `result` and
      the events are still delivered to the pipeline (no starvation);
      an error frame raises `HACommandError`; `HAConfig` and
      `test_ha_config.py` untouched (git-clean check) (tests;
      invariants 15/21 unmodified).
- [ ] The full backend suite green with the extended fixtures —
      existing MockMA/ha_ws_mock consumers (intent-1–5 tests)
      byte-identical behaviour (regression) (tests).
- [ ] Gates: backend trio; frontend untouched (N/A).
- [ ] NOT VERIFIED items recorded for the report: real HA issuing a
      signed URL and serving the bytes (Range) is container/operator-
      side — optional manual (human) smoke read-only; signed-URL host
      reachability (`get_url(hass)` operator config); real
      Subsonic-client conformance (Symfonium/Ultrasonic/DSub) never
      claimed from tests.
