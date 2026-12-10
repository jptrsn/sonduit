---
status: completed
workflow: default
depends_on: [unit-04-file-meta]
discipline: backend
---

# Unit 05: Sync File Redirect — Signed 302 over the Frozen Listener Seam

The download half of §6.4/FR-3.1: the client GETs the file; sonduit answers
**302 to HA's signed URL, verbatim** — the inherited intent-6 fact 11 flow
(`media_source/resolve_media` over `HAEventListener.call`), which U1 made
reachable. Invariant 9's literal: no bytes, no body, no sonduit-composed
query, no token. **Resume is HA's** (the fact-6 Range-capable
`FileResponse`): sonduit never re-resolves mid-download.

## Frozen contract

- `GET /api/sync/file/{track_id}` (in `app/sync/api.py`):
  `authenticate_sync` FIRST (invariant 25); `track_id` must parse as int
  (else 404 `track_not_found` — the URL path param carries no 422 story);
  the row must exist AND the requesting user must have it in at least one
  of their playlists (sync is playlist-scoped — a row with no owner
  membership for this user is `sync_unreachable` 403, so sync download
  cannot enumerate the whole catalog); then
  `ma.get_item_by_uri` → U1 `eligible(item)`:
  - None → 404 `{"error": {"type": "file_not_syncable", "detail": "<the
    manifest reason: not_local_file | not_media_served | file_missing>"}}`
    (reason = the same classifier the manifest uses — ONE source).
  - eligible → the signed leg: reuse the **existing**
    `media_api._signed_url` mechanism — extracted into
    `app/sync/file_meta.py`? NO: extracted into `app/ha/media_signing.py`
    (new) `async def signed_media_url(request, item_dict) -> str | None`,
    shared by `media_api` (its module caches move with it, semantics
    byte-identical: bounded 256, TTL 3600, success-only) and this route;
    `media_api` re-imports and its frozen tests stay green UNCHANGED (the
    extraction must not change any observable — the reviewer's mutation
    check applies here). None-returning branches (no listener / HA failure)
    → 503 `{"error": {"type": "ha_unreachable"}}`.
  - 302 `Location` = HA's signed URL verbatim; no body; no other headers
    set beyond what Starlette composes.
- Counters: every branch writes ZERO rows (redirects are counter-free —
  the intent-6 fact-7 rule, re-pinned here).
- `app/sync/file_meta.py` gains nothing. `media_api.py` does NOT import
  `signed_media_url`: it re-imports the verbatim-moved raising names
  (`_signed_url`, `_cache_put`, `_ITEM_CACHE`, `_SIGNED_CACHE`) from
  `app.ha.media_signing` and its body is unchanged — the frozen tests pin
  the `SubsonicError(0, ...)` envelope on the signed leg. Its diff shows
  import lines only. `signed_media_url(request, item_dict) -> str | None`
  is the SYNC ROUTE's adapter: `eligible(item, scan_root=...)` → compose
  `media_content_id` → `_signed_url`, every failure arm (no listener /
  listener raises / malformed success) mapped to `None`, which the route
  renders as the bare 503. The route's `ma.get_item_by_uri` goes through
  the moved `_ITEM_CACHE`/`_cache_put` — the route holds no second cache.
- Membership probe (invariant 5 keeps SQL in `app/db`): exactly ONE
  `app/db` change this intent — `track_in_user_playlists(db, user_id,
  track_id) -> bool`, an indexed static probe (`playlist_items JOIN
  playlists ON playlists.id = playlist_items.playlist_id WHERE
  playlists.user_id = ? AND playlist_items.track_id = ?`) short-circuited
  on hit; smart playlists evaluated via the unit-01 compiler only on
  miss. Row-exists source is `app/db.repositories.get_track_by_id`
  (global): 404 is strictly absent-from-`tracks` (byte-identical to the
  non-int-parse arm); 403 `sync_unreachable` is row-present with no
  membership in ANY of the user's playlists, answered BEFORE any MA call,
  its two sub-arms (nobody-owns / only-others-own) byte-identical.

## Scope

`app/ha/media_signing.py`, the `media_api` import switch (the four
re-imported names above — import lines only; `test_subsonic_media.py` is
UNMODIFIED in this unit's diff, its TTL pin already retargeted to
`app.ha.media_signing` on develop at `b09cbff`), the file route in
`app/sync/api.py`, `app/db/repositories.py` (`track_in_user_playlists`
only), `backend/tests/test_sync_file_redirect.py`. NOT in
scope: scrobbles, config.yaml, docs.

## Build steps

1. Extract `signed_media_url` from `media_api` (move `_ITEM_CACHE`/
   `_SIGNED_CACHE`/`_cache_put`/`_signed_url` verbatim — the existing
   media tests, including the cache/TTL/byte-equal pins, must pass with
   ZERO edits to their assertions; report the mutation observation: break
   the TTL line → a pin fails).
2. `test_sync_file_redirect.py`: eligible row (user-owned playlist) → 302,
   Location byte-equal MockHA's signed URL, exactly one
   `music/item_by_uri` + one `media_source/resolve_media` per (item,
   window); cached second request; row-not-found vs no-membership arms are
   distinguishable (404 vs 403) and neither leaks another user's
   membership beyond that; non-eligible arms carry the manifest reason.
3. Failure arms: `app.state.ha_listener = None` → 503 `ha_unreachable`;
   listener raises (send-window) → same 503; malformed MockHA success → 503.
4. Byte-identity: full-DB dump identical across a successful redirect
   (invariant 2); duality pins (bare + `X-Ingress-Path`); unauthenticated →
   401 (U2 gate).

## Completion Criteria

- 302 Location byte-equal, verbatim, no sonduit query/token anywhere (the
  invariant-9 literal assertion pattern from intent 6's U5, reused);
  exactly-one-calls + TTL cache pins green.
- Membership scoping pins (cross-user 403, no-existence-leak preserved
  between 404 arms); every failure branch structured-body, never a 500.
- The extraction pin: `media_api`'s frozen test file green UNMODIFIED
  (diff shows the import line only); mutation note in the report.
- Full suite + ruff clean; B2 tripwire green (the redirect composes
  nothing — HA's URL is carried).
