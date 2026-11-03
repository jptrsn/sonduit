# Unit 03 (rest-annotation) — report

UNIT 03 (rest-annotation): COMPLETE

GO/NO-GO CHECK
  What it was: The unit's point is that the Subsonic annotation surface —
    search, star/unstar, getStarred, setRating, scrobble, getNowPlaying —
    reads the same `tracks`/`user_ratings` rows the SPA does (invariant 28
    parity), writes only through the sanctioned primitives (search/star/
    rating never touch `tracks`; scrobble submission=true is the invariant-2
    (c)-trigger), never calls Music Assistant (NFR-1), and lands schema v5
    (`user_ratings.starred_at`) idempotently through U1's MIGRATIONS.
  Did you run it: YES
  What you observed: `uv run pytest -q` → 974 passed / 3 skipped (142 new
    unit-03 tests; the 832/3 inherited from U2 untouched — the v4→v5
    version-row pins legitimately gained `5`); plus a personal TestClient
    smoke per step (OBSERVED below). Nothing requires a container (no
    Dockerfile/config change; frontend untouched — frontend gates N/A).

STEPS (three fresh sub-agent sessions; orchestrator ran the backend trio
after each; commits ce7c61d / c2d3295 / c5bec62)
  - Step 1 search (annotation_api.py 179 L, test_subsonic_annotation.py
    74 tests) → `906 passed, 3 skipped`.
  - Step 2 schema v5 + star/rating (schema.py, database.py, repositories.py,
    catalog_api.py, 45 tests + test_db_migrate v5) → `954 passed, 3 skipped`.
  - Step 3 scrobble + now-playing (nowplaying.py 53 L, annotation_api.py
    +80 L, 20 tests) → `974 passed, 3 skipped`.
  Gates at every step and final: `uv run pytest -q` green,
  `uv run ruff check .` → `All checks passed!`,
  `uv run ruff format --check .` → `95 files already formatted`.
  (1 pre-existing Starlette/httpx deprecation warning throughout.)

OBSERVED — actions you took and results you saw (tests + personal TestClient)
  - Criterion 1 (search3 partitions + LIKE-escape): personal smoke — seeded
    artists Alpha/Beta, albums AAlbum/BAlbum, titles "50% Love"/"A_B
    Song"/"Plain"; `search3 query="50"` → song [50% Love], album [AAlbum],
    artist [Alpha]; `query="%"` → ONLY the `50%` row and `query="_"` → ONLY
    the `A_B` row (an unescaped LIKE would match everything — the
    `_like_escape`+`ESCAPE '\'` mirror, tests assert both); partitions page
    independently (songCount=1&songOffset=1 moves only songs; tests);
    `search` `title=`/`artist=`/`album=` search only the named column (a
    query matching an artist name returns nothing via `title=` — teeth),
    `any=` ORs the three; empty → all three keys `[]` on search2/search3/
    search; `query` absent → 10; garbage/negative counts → 10 (U2
    ASCII-digit strictness); search2 ≡ search3 byte-for-byte minus key.
  - Criterion 2 (setRating ×20 SPA parity): setRating 5 → raw
    `user_ratings.rating`==100 AND `GET /api/tracks` (X-Remote-User-Id)
    returns rating 100 (invariant 28 mapping, observed live: id 1 rating
    80 for rating=4); 0→0; 3→60; `rating=6`/`abc`/`-1`/`3.5` → error-0
    envelope, seeded row UNTOUCHED (no ValueError crash).
  - Criterion 3 (star ⇄ rating, v5): star stamps `starred_at` fixed-width
    `...Z` (invariant 16 shape); unstar → NULL; a fresh (track,user) star
    creates the row with rating 0 (no prior row needed); star does NOT move
    rating and rating does NOT move the stamp, asserted both orders (human
    Q3). `getStarred2` → `{"starred2":{"song":[…],"album":[],"artist":[]}}`
    in `starred_at DESC, track_id` order, each Child carries `starred`;
    foreign-user stars invisible (invariant 6).
  - Criterion 4 (scrobble + now-playing): observed live — `scrobble
    submission=false` left `play_count`/`last_played` dict-equal to the
    seeded baseline (fact-7 counters frozen) AND `getNowPlaying` listed the
    entry with `minutesAgo: 0`, `username` "alice", full Child keys;
    `scrobble` (no submission) incremented play_count on each of two ids
    and stamped last_played NOT the supplied `time=100000` (1970-sentinel —
    the accepted-and-ignored deviation); the ring was NOT fed by
    submission=true (mutually exclusive); mixed `[valid, tr-999999]` → 70
    with the valid row's stats unchanged (all-or-nothing, no lazy insert —
    invariant 2); `al-`→0 (song-only), `tr-x`→70; multi-id moved both rows.
  - Criterion 4 cont. (getNowPlaying shape): newest-first (A then B → [B,A]),
    `minutesAgo` floor (150 s → 2, not round/ceil → 3), maxlen 100 (105
    appends → 100, oldest evicted), empty ring → `{"nowPlaying":{"entry":
    []}}` (never omitted).
  - Criterion 5 (zero-MA + invariant 2): every U3 path (search/star/unstar/
    getStarred/setRating/scrobble-false/getNowPlaying) — own `MockMA()`
    client, `mock.requests == []` after the startup `providers`-reconcile
    clear precedent; `tracks` byte-identical pre/post on all non-scrobble-
    submitted paths; on scrobble submission=true only `play_count`/
    `last_played` differ (the sanctioned (c)-trigger — test compares the
    other columns equal per row); scrobble against `tr-999999` is the 70,
    never an insert.
  - Criterion 6 (v5 migrate idempotent): `Database(path).migrate()` twice →
    `schema_version` rows exactly `[4, 5]` (observed), `PRAGMA
    table_info(user_ratings)` includes `starred_at`; second migrate() a
    no-op with data intact; a v4-shaped file (rows [3,4], no column)
    upgrades keeping existing user_ratings rows.
  - Auth: unauthenticated (valid u/v/c, no credential) → 40 on every new
    method (search/star/unstar/getStarred/getStarred2/setRating/scrobble/
    getNowPlaying), each with a same-test ok-ping control (two-claim rule).

DEVIATIONS — things you did that the unit spec didn't ask for
  - scrobble `time` accepted-and-ignored (stamp is always `now_utc()`):
    MANDATED recorded deviation (spec line 61), not an improvisation.
  - `scrobble submission` values outside {absent,true,false} take the
    counter path (default-true reading of fact 8); empty id list is the
    success no-op (star's pinned idiom). Both unpinned by the spec.
  - `minutesAgo` floor implemented as `int(total_seconds() // 60)` per
    fact 8; the orchestrator's own brief example "120 min → 2" was a typo
    (120 s → 2 is the real floor case) — the formula is authoritative,
    flagged by the fix agent and ratified by the orchestrator.
  - `nowplaying` exposes no stamp-setter; the floor test reaches the private
    `_RING` for manipulation (exposing a setter in prod code would be the
    worse deviation); ring shared at module level → an autouse `clear()`
    fixture isolates tests.
  - Star/rating `al-`/`ar-` shapes → error 0 refusal (spec line 40 "album/
    artist ids → error 0"), `ca-`/garbage → 70 — the orchestrator corrected
    the step-2 agent's initial pin (had star id=al- → 70, setRating ca- → 0)
    test-first.
  - `catalog_api.py` gained the starred-map loader + optional `starred`
    Child key (U3-C7 mandates it); `test_repo_priorities.py` one-line
    version-row mirror (same sanctioned v5 class as test_db_migrate).

NOT VERIFIED (manual/human work)
  - None — no criterion requires a container or a live MA. (Ring
    restart-clear is documented and pinned structurally — no DB import —
    rather than with a faked restart.)

UNKNOWN — behaviour you could not explain
  - none.
