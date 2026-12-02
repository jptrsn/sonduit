# Unit 03 (multi-user-ui-stats / stats-api) — report

UNIT 03 (multi-user-ui-stats: stats-api): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of
    `.ai-dlc/multi-user-ui-stats/unit-03-stats-api.md` (intent 9 D3's three
    self-only, Ingress-dual, zero-MA endpoints and intent D4's human-ratified
    affinity table): `backend/app/db/history.py` gains the six read helpers
    (`window_counts`, `top_artists`, `top_albums`, `top_tracks`, `recent`,
    `affinity_rows`) and the four named constants (`AFFINITY_WINDOW_DAYS` 90,
    `AFFINITY_RECENT_DECAY_DAYS` 30, `AFFINITY_ADDED_DECAY_DAYS` 60,
    `AFFINITY_W` = {rating .45, play .30, recency .15, recency_added .10,
    skip .10}); `backend/app/api/stats.py` is new (router prefix `/api/stats`,
    `GET /summary`, `GET /history`, `GET /affinity`) and `main.py` gains one
    import + one prefix-free `include_router` (the `app/sync/api.py` pattern —
    a second prefix would double it). Every helper is raw SQL through the
    shared `Database` (invariant 5), parameterized, and gated on
    `user_id = :user_id`, which matches NO row whose `user_id` is NULL
    (invariant 36's honest NULL). `log1p`/`exp` are computed in Python beside
    the constants they use, and the window comparison is lexicographic TEXT
    against `now_utc()` (invariant 16) — SQLite's math functions are a
    compile-time option the app image does not guarantee. `main.py` includes
    the router beside the existing surfaces; `test_history.py` loses exactly
    one test, `test_history_ships_the_write_surface_only`, which the frozen
    Scope names as designed to die with this unit (it asserted the absence of
    precisely the reads being shipped), replaced by a positive containment pin
    (`test_history_exports_the_write_and_read_surface`) while the full literal
    `__all__` is pinned once, in the new test file. No schema change
    (`playback_history` shipped at v8 with U1); no frontend (U4/U6 own the
    consumer). Dependencies #45 (U01) and #46 (U02) verified CLOSED on
    `develop` before building: `history.py` with `record`/`KINDS`/`SOURCES`
    and the v8 migration exist, so this unit does not build on an interface
    that does not exist.
  Did you run it:        YES
  What you observed: `cd backend && uv run pytest -q` → **1658 passed, 1
    warning** (baseline on `develop` before any change: 1607 passed; +51 from
    `test_stats_api.py`). Mid-session the same suite read `1655 passed, 3
    skipped` — those three are `test_spa_serving.py`'s un-built-state arms,
    which skip whenever `frontend/dist` exists; the build I produced for the
    frontend non-regression evidence was removed afterwards, so the final run
    exercises all three. New file `tests/test_stats_api.py`
    contributes **51 tests** (31 functions, parametrization included), all green; ruff `check` + `format --check` clean
    over 130 files; `scripts/check_contract_consistency.py --unit
    .ai-dlc/multi-user-ui-stats/unit-03-stats-api.md` → `PASS: 1
    contract-consistency finding(s) across 57 spec documents` (the single WARN
    is the pre-existing `bridge_disabled` corroboration note in intent 5 —
    unrelated). Frontend untouched and still green: `npm run test:unit` 305
    passed, `npm run lint` clean, `npm run build` clean, `npm run test:e2e`
    38 passed. `git diff --name-only` = the five files the frozen Scope names
    plus `.agent/invariants.md` (invariant 37, per the elaboration
    methodology) and this report. Nothing the unit owns is unobservable from
    the test environment → COMPLETE.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA)
  - Ran the 51 tests FIRST against the unmodified tree (the real red run,
    re-executed for this report: `history.py`/`main.py` from the index,
    `app/api/stats.py` deleted) → **50 failed, 1 passed**. Failures were
    `AttributeError` on every helper and 404 on every route. The single pass is
    exactly the one that should pass with no implementation —
    `test_unknown_stats_route_is_a_404`, the known-absent arm. The new
    `test_history.py` pin ran against the unmodified module too: 1 failed (the
    export surface), 55 passed — the retired guard's replacement is red before
    the reads land and the other 55 writer tests never moved. Green only after
    the helpers and the router landed (build steps 1–5 in order).
  - Build step 1 (the corpus): 13 tracks / 33 history rows (22 alice, 5 bob, 4 NULL-user) / 4 ratings through
    the sanctioned `get_or_insert_track` + `set_user_rating` + explicit stamped
    INSERTs, on a clock pinned to `2026-12-01T12:00:00.000000Z` so "a play
    exactly at the window edge" is literal rather than a race with the wall
    clock (the host's clock is hours from the fixture's zero point — without the
    pin the `days=30` boundary arm reads the wrong side). Edge arms: t5 straddles
    the 90-day affinity window (exactly 90 in, 91 out), t6 the 30-day summary
    window (exactly 30 in, 30+1s out), t1's first two plays share one
    microsecond and differ in no field but `source` (so the rowid tie-break is
    OBSERVABLE, not merely stable), t12/t13 share an album name across two
    artists, t6 is the NULL artist/album arm, t4 carries a poisoned
    `tracks.rating = 100` that alice never rated, and 4 rows carry a NULL
    `user_id`.
  - Build step 2 (summary): `GET /api/stats/summary` for alice answered
    `{window_days: 30, plays: 15, skips: 4}` with `top_artists` exactly
    [Ann 6, Bo 2, Zi 2, Cy 1, Ed 1, Fi 1, Yy 1] and `top_albums`
    [Alpha/Ann 6, Beta/Bo 2, Eta/Zi 2, Gamma/Cy 1, Same/Ed 1, Same/Fi 1,
    Theta/Yy 1] — the ties are what give the `count DESC, name ASC` tie-break
    teeth, and the two `Same` rows prove `top_albums` groups on the
    `(album, artist)` pair rather than the name. `top_tracks` ordered
    [t1 5, t3 2, then ids 2, 6, 7, 8, 9, 10, 12, 13 at 1] — the `track_id ASC`
    second tie-break, with the NULL-artist t6 present (D3's nullable
    `artist?`/`album?`) while absent from both name lists.
  - Window boundary, from both sides: at `days=30` t6 reads 1 play (not 0, not
    2); at `days=29` both boundary rows vanish and `plays` drops 15→14; at
    `days=365` `plays` is 18 and Di enters at 2. `window_days` echoes the
    CLAMPED window, so `days=366` → 365 and `days=0` → 1 are observable rather
    than silent.
  - Two-claim control for every stamped-row test (AGENTS.md's
    present-and-absent rule): with the clock restored to the real `now_utc()`,
    a live `history.record(db, "alice", t4, "play", "telemetry")` moved
    `plays` 15→16 and appeared in `/history` with `source: telemetry` and a
    stamp matching the invariant-16 regex — the read path sees what the writer
    writes, not just what the fixture INSERTed.
  - `/history`: a BARE array (not `{"items": …}`), alice's 22 rows only,
    `occurred_at` non-increasing, items exactly the seven frozen keys, all
    three `source` values present, oldest row t5 (the 91-day play). The
    same-microsecond pair came back in write order (`subsonic` then
    `telemetry`, i.e. the later write first) and byte-identically across two
    calls, with `SELECT id … ORDER BY id` confirming the write order the
    tie-break mirrors.
  - Build step 3 (affinity): the independent re-implementation — written from
    intent D4's wording, aggregating the raw rows in Python, with its own
    queries that never `SELECT tracks.rating` — matched the endpoint for
    **every seeded track for both users, all five components and the score, to
    1e-9** (parametrized over both users). Literal-arithmetic pin beside it:
    alice's score for the never-played, unrated, poisoned t4 is exactly
    `0.10 * exp(-200/60)` with the other four components `0.0`, i.e. D4's
    cold-start float and D4's "the never-written column is NOT consulted".
    Per-user pins: t1 carries 0.8 for alice and 0.55 for bob (never an
    average, never the other's), alice's t1 `play` term is exactly 1.0 while
    bob's is 0.0, bob's own max-played t11 is 1.0. Window/skip pins: t5's play
    stamped exactly 90 days back counts (1 window play, `log1p(1)/log1p(5)`)
    while the 91-day one does not, and the 2-play/3-skip t3 hits
    `skip_ratio == 1.0` — the full −0.10 term. Paging: `score DESC` verified
    monotone, t7/t8 tie broken by `track_id ASC`, and `(limit=3,offset=0)`,
    `(3,3)`, `(4,1)`, `(200,9)`, `(5,len)` each equal the corresponding slice
    of the unpaginated order.
  - NULL-user rows (invariant 36): four more honest-NULL plays/skips left all
    three endpoints **byte-identical for all three users** — including
    `max_plays`, which would move every play term at once. The control in the
    same test: the identical INSERT with a real user DOES change the snapshot,
    so the comparison is not vacuous.
  - Build step 4 (isolation + identity): alice `(15, 4)` vs bob `(5, 0)`;
    bob's artists are exactly [Bo, Cy] (no Yy), his albums [Beta, Gamma], his
    track set {t4, t11}; alice's history never contains t11. Affinity lists
    every track for both users (D4's cold-start domain), so isolation there is
    asserted on VALUES: bob's t1 `play` term 0.0, bob's t10 `rating` 0.0,
    alice's t11 `play` 0.0 while bob's is 1.0. Header absent → the default
    user's own rows `[(t9,'skip'), (t2,'play')]`, not alice's, bob's, or the
    NULLs'; a blank (`"   "`) header resolves the same way.
  - Build step 5: zero-MA — after all three routes `mock.requests == []`, and
    the SAME client's `ma.list_providers()` then records a command, so the
    empty list is a claim rather than a broken recorder. Byte-identity —
    `SELECT rowid, * FROM <table> ORDER BY rowid` over all eleven tables
    (including `playback_history`, `user_ratings`, `tracks`) before and after
    six requests for two users: identical, with a `> 40 rows` guard so the dump
    cannot be vacuous. Duality — every route × three parameter sets answered
    200 and byte-identically at the bare path and under
    `X-Ingress-Path: /api/sonduit`; the known-absent arm is separate
    (`/api/sonduit-extra/...` → 404, same URL without the header → 404).
    Clamp matrix (7 arms) asserted at the DATA LAYER by wrapping the helpers
    and reading the arguments the route passed — the only way to see a clamp,
    since the response for `limit=5000` is identical to `limit=200`;
    malformed/negative matrix (10 arms) asserted as FastAPI's own 422 with
    `detail` and no `error` key.
  - Invariant-23 canary (the absence pin): unpatched, each route answers 200;
    with the data helper monkeypatched to raise `ValueError` and
    `raise_server_exceptions = False`, each still answers **500**.
  - Mutated the implementation 39 ways (throwaway harness, sources restored
    from a byte copy and `diff` confirmed clean): window edge `>=`→`>`,
    `recent` order flipped / tie-key flipped, top-lists without the `kind`
    filter, top-list order ignoring COUNT, `top_albums` grouped on the album
    name alone, artist column nulled, NULL-artist filter dropped, `skips`
    counted as `COUNT(*)`, three user-filter removals, `max_plays` computed
    globally instead of per-user, `COALESCE(r.rating, t.rating)` (consulting
    the dead column), rating at the wrong scale, recency from all time instead
    of the window, recency-of-`date_added` for never-played rows, skip term
    added instead of subtracted, `skips / max(plays,1)`, INNER instead of LEFT
    join (losing the cold-start domain), affinity order by id only, `offset`
    ignored, each of the four constants bumped by 1, `AFFINITY_W["play"]`
    bumped, affinity window filter applied to NULL users too, rating join
    de-scoped from the user, seven clamp/prefix/identity mutants in
    `stats.py`, and an app-level `ValueError` handler added to `create_app`.
    ALL 39 CAUGHT — no mutant survived. Two needed a NEW test to catch:
    `top_albums` grouped on the album name alone (fixed by the t12/t13
    same-album-different-artist pair) and identity read from a `user` query
    parameter, which survives every isolation test in the file because both
    users' data is present (fixed by
    `test_a_query_parameter_cannot_claim_identity`, now parametrized over all
    three routes). The app-level-handler mutant is caught only by the canary,
    which is what makes that test load-bearing rather than decorative.
  - `uv run pytest -q tests/test_stats_api.py tests/test_history.py` → 107
    passed. `tests/test_history.py`'s other 55 tests are byte-for-byte
    unmodified; the file's diff is the one retired test and its replacement.
  - Read the frozen contract against the implementation line by line: helper
    signatures and parameter order (including the assertion that track ids are
    1..13 so the expected orders are not coincidence), the four constant
    values and the weight-vs-term key naming, the three routes' parameter
    names/defaults/clamps, all three response shapes key-for-key (asserted with
    `set(item) ==` so an extra key fails too), identity via
    `resolve_user_id(request.headers.get(REMOTE_USER_HEADER))`, ordering rules,
    and the Scope's file list. Every clause has a named test.

DECISIONS
  - Transcendentals in Python, aggregation in SQL. D4's "one SQL pass" is
    honored as one query per request (the two windowed aggregates, the rating
    join and the per-user max in a single CTE statement); `log1p`/`exp` moved to
    Python because `SQLITE_ENABLE_MATH_FUNCTIONS` is a compile-time option the
    app image does not guarantee — the dev host's driver has `pow`, a stock
    `python:3.12-slim` driver may not, and a stats surface that 500s only in
    production is the worst place to find that out. Recorded as invariant 37.
  - `now_utc()` is captured ONCE per `affinity_rows` call and shared by the
    cutoff and every age term, so a component set can never describe two
    different instants.
  - The data layer guards its own bounds (`_check_bounds` raising `ValueError`,
    the `repositories.py` limit/offset precedent) while the route CLAMPS. A
    negative `LIMIT` is SQLite's "no limit" and `days <= 0` an accidentally
    empty window, so the raise closes the direct-call path; the clamp matrix is
    what makes those raises unreachable from HTTP, and both are pinned.
  - No exception handler at all on this router. These routes have no id to
    miss and no state that can be corrupt, so the only refusals are FastAPI's
    own 422s; registering nothing is the strongest reading of invariant 23 and
    is pinned positively by the 500 canary rather than left implied.
  - `/history` and `/affinity` return BARE arrays (the contract's own wording
    and the `list_playlists_route` precedent), not the `{"items", "seed"}`
    envelope U4 uses for surprise — that envelope exists because surprise must
    echo a server-generated seed.
  - The unit-01 guard was retired, not weakened: its positive half (the write
    surface stays exported — invariant 36's one-writer-module fact) moved to
    `test_history.py`, and the literal full `__all__` list is pinned once, in
    the new file, so a future rename trips one test rather than two files.

NOT DONE / FOLLOW-UPS
  - Nothing in scope is outstanding. U4 (surprise) must IMPORT
    `app/db/history.py`'s affinity math rather than restate it (invariant 37);
    U6's `sort=affinity` likewise. Both were the reason the formula lives in the
    data layer with its constants rather than in the route.
  - Performance note for a future large-library run: `affinity_rows` scores the
    whole `tracks` table per request (by design — D4's cold-start domain), so
    the cost is O(library), not O(history). At this app's scale (single HA
    host) that is the right trade for "fresh per request, no stored score, no
    cache"; if a library ever reaches six figures it deserves a measured
    discussion, not a cache added now.
