---
status: completed
workflow: default
depends_on: [unit-02-rest-catalog]
discipline: backend
---

# Unit 03: Subsonic Annotation — Search, Star, Rating, Scrobble, Now-Playing

Intent D6 + facts 6/8 are normative; the scrobble path is invariant 2's
(c)-trigger (the documented boundary against parked invariant 13 — the
test cites both). Schema v5 (`user_ratings.starred_at`) lands here via
U1's `MIGRATIONS` mechanism. Builds on U1's envelope/auth and U2's
ids/Child shapes (quote verbatim).

## Frozen contract

- **Schema v5** (`MIGRATIONS` version 5):
  `ALTER TABLE user_ratings ADD COLUMN starred_at DATETIME` guarded by a
  `PRAGMA table_info(user_ratings)` check inside the migration runner (the
  idempotence rule: second `migrate()` is a no-op; `test_db_migrate.py`
  extended).
- **Search** (fact 8; LIKE semantics mirror `repositories.list_tracks` —
  the `_like_escape` pattern, case-insensitive ASCII):
  - `search2`/`search3` (`query` required → 10; `artistCount`/
    `artistOffset`/`albumCount`/`albumOffset`/`songCount`/`songOffset`,
    defaults 20/0): partition the single LIKE hit-set —
    artists = distinct `first_seen_artist` over matching rows, albums =
    distinct album ids over matching rows, songs = matching rows;
    `search3` → `{"searchResult3":{"artist":[ArtistID3…],"album":
    [AlbumID3…],"song":[Child…]}}`, `search2` → same under
    `"searchResult2"` (legacy entry shapes: album entries are the same
    AlbumID3 fields — documented thin alias), `search` (deprecated;
    `artist/album/title/any/count/offset`) → `{"searchResult":{…}}`
    song-list-only Child shape. Each partition applies **its own**
    count/offset.
  - Empty query results → `{"…":{"artist":[],"album":[],"song":[]}}`
    (fact 6's empty-value rule), never omitted keys.
- **Star** (fact 8, D6): `star`/`unstar` take repeated `id` (song ids),
  `albumId`, `artistId`; **song ids act**, album/artist ids → error 0
  `"starring albums and artists is not supported"` (repo-level:
  `set_starred(db, track_id, user_id, value: str | None)` — stamps
  `now_utc()` / clears; requires the (track, user) rating row to exist?
  **No** — `INSERT … ON CONFLICT(track_id,user_id) DO UPDATE SET
  starred_at = excluded.starred_at` (rating defaults 0 on insert), track
  must exist → else `LookupError` → the U1-canary-safe path raises
  `SubsonicError(70)`; foreign track ids are unobservable (ids are
  global), missing id → 70.
- `getStarred2` → `{"starred2":{"song":[Child…],"album":[],"artist":[]}}`
  — songs where `user_ratings.starred_at IS NOT NULL` for the credential's
  user, `ORDER BY starred_at DESC, id`; Child now includes `starred`
  (U2 deferred this field — U2's catalog Child gains `starred` here by
  reading the column; U2's tests must stay green — column absent pre-v5
  is impossible post-U3 since migrate() always lands v5). `getStarred` →
  same under `"starred"` key (legacy Child shapes).
- **setRating** (fact 8): `id` (song id; album/artist ids → error 0) +
  `rating` int 0–5 (`0` stores 0; non-int/out-of-range → error 0 message,
  never a crash) → `set_user_rating(db, track_id, user_id, rating*20)`
  (the existing repository primitive — SPA parity: `GET /api/tracks`
  reads the same row back at `rating*20`).
- **scrobble** (fact 8, D6): repeated `id` + parallel-or-single `time`
  (accepted, ignored — stamp is `now_utc()`, invariant 16; recorded
  deviation); `submission` default **true**: true →
  `update_playback_stats(db, id, "played")` per id (invariant 2's (c)-
  trigger; unknown id → `SubsonicError(70)`); false → append to the
  now-playing ring. Response: empty success (fact 8).
- **getNowPlaying** → `{"nowPlaying":{"entry":[{username, minutesAgo
  (int, floor), <Child fields>…}]}}` — entries newest-first, ring
  `maxlen 100` module-level (`nowplaying.py`), single event loop (no
  locks), never persisted (restart clears — honest, documented).
- Stream access never counts (fact 7): no counter writes anywhere in U5's
  redirect paths — U3 pins it as a criterion (observed pre/post play_count).

## Scope

- `backend/app/subsonic/annotation_api.py`, `nowplaying.py`; route module
  + include line in `router.py`; `app/db/repositories.py` gains
  `set_starred` (next to `set_user_rating`, same primitives discipline) +
  a `starred_tracks(db, user_id)` read used by U2's Child
  (`catalog.py` joins it)
- `backend/app/db/schema.py` (`SCHEMA_VERSION = 5`, `MIGRATIONS` v5),
  `database.py` (PRAGMA-guarded column check in the migration runner)
- Tests: `backend/tests/test_subsonic_annotation.py` (+
  `test_db_migrate.py` v5 extension)

## Build steps

(one fresh sub-agent session per step; gates after each)

- **Step 1 — search family** (`annotation_api.py`, tests): partitions,
  paging, empty-shape rule, LIKE-escape regression (`%`/`_` in query
  match literally), zero MA calls.
- **Step 2 — schema v5 + star/rating** (`repositories.set_starred`,
  `catalog.py` starred join, `annotation_api.py`, tests): `starred_at`
  stamps/clears; `userRating ⇄ ×20` SPA parity via `GET /api/tracks`;
  `getStarred2` ordering; album/artist star → 0.
- **Step 3 — scrobble + now-playing** (`nowplaying.py`,
  `annotation_api.py`, tests): (c)-trigger counters, `time` accepted
  and ignored (last_played stamped by `now_utc()`, not `time`),
  submission false → ring observed through `getNowPlaying` minutesAgo,
  unknown id → 70, stream-path counter invariance pinned.

## Completion Criteria

- [ ] `search3` with seeded rows (two artists, two albums, three songs,
      one title containing `%`) returns the three partitions; offsets
      page independently; the `%` row matches literally (LIKE-escape)
      (tests; fact 8).
- [ ] `setRating` 5 → stored 100 observable via `GET /api/tracks`
      (invariant 28's mapping parity); `setRating 0` → 0; `rating=6` /
      `rating=abc` → error 0, row untouched (tests).
- [ ] `star` stamps `starred_at` (UTC-ISO, invariant 16 — assert shape),
      `unstar` clears, `getStarred2` returns exactly the starred set
      ordered; `rating` unchanged by star (star ≠ rating, human Q3)
      (tests; schema v5).
- [ ] `scrobble id=…` (no `submission`) increments `play_count` and
      stamps `last_played`; with `submission=false` counters do **not**
      move and `getNowPlaying` lists the entry with `minutesAgo: 0`;
      multi-id scrobble updates all rows; unknown id → 70 (tests;
      invariant 2 (c), cited; invariant 13 boundary comment) (tests).
- [ ] Zero MA calls on every U3 path (MockMA log) and no `tracks` row
      created by search/scrobble against existing rows (invariant 2;
      scrobble against an **un-indexed** id is the 70, not an insert)
      (tests).
- [ ] v5 migrate idempotent (two runs, one `schema_version` row); v4→v5
      upgrade keeps existing ratings (`test_db_migrate.py`) (tests).
- [ ] Gates: backend trio (frontend N/A).
