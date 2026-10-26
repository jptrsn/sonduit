---
status: completed
workflow: default
depends_on: []
discipline: backend
---

# Unit 01: Library Catalog + Rating API (`GET /api/tracks`, `PUT /api/tracks/{id}/rating`)

The backend half of US-03/US-04 (FR-1.2, FR-1.3): the two routes the
SPA needs that the merged backend does not have (intent "Backend gap"
section). Both thin routes over existing repositories
(`list_tracks`, `set_user_rating` in `app/db/repositories.py`) — no new
repository code, no schema delta, no MA calls, no change to the D7
playlist contract. Error model follows the structured
`{"error": {"type", "detail"}}` convention with app-level handlers
registered for **specific** exception classes only (invariant 23, the
providers.py pattern); validation uses standard pydantic 422s.

The intent's D4 pins the row shape (the D7 item shape minus `position`)
and the data sources; D7 pins identity (server-side resolution only);
D2's resolver is unit-02's — this unit does not touch static serving.

## Scope

- `backend/app/api/tracks.py` — `router` + models +
  `register_track_error_handlers(application)`:
  - `TrackNotFound(LookupError)` exception.
  - `GET /tracks` → `{"items": [TrackOut, …], "total": int}`. Query
    params: `q` (optional, the title/artist/album search term — the
    repository's `_SEARCH_FILTER`), `limit` (int, 1..1000, default 50),
    `offset` (int ≥ 0, default 0). Body: the owner's tracks via
    `list_tracks(db, user, search=q, limit, offset)` — rows projected to
    the D4 shape: `id, provider, provider_item_id, title, artist, album,
    duration, artwork_url, play_count, skip_count, rating (the owner's,
    COALESCE → 0), date_added, last_played, last_skipped` (no `mb_*`, no
    `position`). `total` = the repository's count.
  - `PUT /tracks/{track_id}/rating`, body `{"rating": int}` →
    `{"track_id": int, "rating": int}` (200). Per-user via
    `resolve_user_id(request.headers.get(REMOTE_USER_HEADER))`
    (invariant 7); writes through `set_user_rating(db, track_id, user,
    rating)` — the (b) trigger path; a missing track id → `TrackNotFound`
    (404, no existence-leak concern: track ids are not user-scoped, the
    404 is a plain "no such row"); out-of-range / non-int `rating`
    (incl. bool) → standard pydantic 422 (the model uses `StrictInt`
    ge=0 le=100; the repository re-validates).
  - Handler registration: `TrackNotFound` → 404
    `{"error": {"type": "track_not_found", "detail": …}}`. No
    base-class handlers (invariant 23); `ValueError`s from the
    repository (impossible here — the model validates first) are not
    handled at app level.
  - The `user`/`db` request helpers mirror `app/api/playlists.py`'s
    `_user`/`_db`.
- `backend/app/main.py` — include the router under `/api` and call
  `register_track_error_handlers` (follow the existing registration
  lines; nothing else changes).
- Tests: `backend/tests/test_tracks_api.py` (the `conftest.client`
  fixture — temp DB, mocked MA, HA scrubbed; DB assertions through
  `client.app.state.db` where the behaviour lives below the HTTP surface).
- No changes to `app/db/`, `app/playlists/`, `app/ma/`. No schema
  changes. No new dependencies.

## Build steps

(The overnight pipeline builds one step per build step, gates green
after each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — `GET /tracks`**
  (`app/api/tracks.py` — model + list route + `TrackOut`, `app/main.py`
  router wiring, `tests/test_tracks_api.py`): paged catalog reads,
  search, owner's rating join, per-user scoping. Covers criteria 1–3.
- **Step 2 — `PUT /tracks/{id}/rating` + handlers + ingress duality**
  (extend `app/api/tracks.py` — rating route +
  `register_track_error_handlers`, `app/main.py` handler registration,
  extend `tests/test_tracks_api.py`): the (b) write path, error shapes,
  and Ingress parity for both routes. Covers criteria 4–8.

## Completion Criteria

- [ ] `GET /api/tracks`: empty DB → `{"items": [], "total": 0}`; after
      seeding 250 tracks (via `get_or_insert_track` on
      `client.app.state.db`), default page → 50 rows (the repo's
      `date_added DESC, id DESC` order) and `total` 250; `limit=200`
      + `offset=200` → the remaining 50 rows; `limit=0`, `limit=1001`,
      `offset=-1` → 422 (tests).
- [ ] `GET /api/tracks?q=` search: a seeded title/artist/album term
      returns exactly the matching rows with a correct `total`; a `%`/`_`
      in `q` matches literally (the `_like_escape` semantics — no LIKE
      wildcarding); empty/blank `q` → unfiltered (tests).
- [ ] Per-user rating in the list: with two users rated the same track
      differently (`set_user_rating` for user A=80, user B=20), a
      request with `X-Remote-User-Id: A` shows 80 and without the header
      (default user) shows 0 (COALESCE) — the list is owner-scoped on the
      rating only, the row set is global (tests).
- [ ] `PUT /api/tracks/{id}/rating`: valid rating → 200 with the echo
      body and a `user_ratings` row for the resolved user (assert via
      `client.app.state.db`); re-PUT updates the same row (no duplicate);
      rating 0 and 100 accepted; 101, -1, `12.0`, `"80"`, `true` → 422
      with no DB write (tests).
- [ ] `PUT` per-user: user A rating 80 does not change what user B reads
      from `GET /api/tracks` (B still sees 0); missing header → default
      user (invariant 7) (tests).
- [ ] `PUT` for a non-existent track id → 404 `track_not_found` with the
      structured error body `{"error": {"type": "track_not_found",
      "detail": …}}`; `GET /api/tracks` is unaffected (tests).
- [ ] The rating write touches **only** `user_ratings`: after a PUT, the
      referenced `tracks` row is byte-identical (no `date_added`
      rewrite, no metadata change) and the (b) trigger is satisfied by
      construction — the row already exists (invariant 3) (tests).
- [ ] Ingress: `GET /api/tracks` and `PUT /api/tracks/{id}/rating` answer
      identically at the bare path and under an `X-Ingress-Path` prefix
      (invariant 14) (tests).
- [ ] Quality gates pass: pytest, ruff check, ruff format.
