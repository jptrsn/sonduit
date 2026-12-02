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
    1..16 so the expected orders are not coincidence), the four constant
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

NOT VERIFIED — implemented but not exercised, and why
  - Container build / `docker compose up` and a live HA + MA install — manual
    (human) work per the tests-only device policy (2026-10-12); the stats
    surface is read-only over the local DB and touches no provider, so this is
    not the point of the unit and does not BLOCK it.
  - Whether the deployed image's SQLite driver has `SQLITE_ENABLE_MATH_FUNCTIONS`
    — never probed, deliberately. Nothing here depends on it: the transcendentals
    are Python's (see DECISIONS), so the probe would only confirm what the code
    already guarantees. The one thing that WOULD read it — a SQL-side `log1p`/
    `exp` — was rejected as the design, not deferred.
  - Whether MA's real `media_player` attributes ever carry `media_album_name`
    without `media_artist` (the t16 shape). Not observed from a real player; the
    claim rests on `app/telemetry/resolve.py:63-68`, which sets the two fields
    independently from two independent attributes, so the app cannot rule the row
    out. The test pins what the app may STORE, not what MA may send.
  - `affinity_rows` at library scale — measured once (GATES below) but never
    exercised by a test, and no test asserts any latency budget. The whole-table
    scan is D4's cold-start domain, so it is correct by design and unbounded by
    design.
  - Concurrency: two requests racing a `record()` write across a window edge.
    The shared-`now` property (DECISIONS) is pinned by freezing the clock and
    asserting the lists sum to the count, not by real wall-clock interleaving.

DEVIATIONS — anything not done as the unit specified
  - None to the frozen contract. Two judgement calls inside it, both pinned:
    (1) "One SQL pass" (intent D4's wording) is read as one STATEMENT for the
    aggregation, with `log1p`/`exp` in Python beside the constants they use. The
    alternative reading — the whole formula in SQL — needs
    `SQLITE_ENABLE_MATH_FUNCTIONS`, a compile-time option the app image does not
    guarantee. Declared in the PR body; the reviewer read it and did not treat it
    as a disagreement needing a fork.
    (2) D4's parenthetical `score ∈ [−0.10, 1.0]` is NOT a range this code can
    produce, because `skip_ratio = skips/(1+plays)` is unbounded. The FORMULA is
    the normative half and the code follows it exactly; measured arms on this
    head: never-played with 5 skips → `−0.4037`, 1 play with 20 skips → `−0.4646`.
    Left as-is deliberately: clamping to D4's bracket would change the formula the
    unit froze. Inert for U4, which weights with
    `max(affinity_score, 0.05)`. Recorded here so the divergence from the
    parenthetical is not rediscovered later as a bug.
  - No exception handler is registered on this router at all. These routes have
    no id to miss and no state that can be corrupt, so the only refusals are
    FastAPI's own 422s; registering nothing is the strongest reading of invariant
    23 and is pinned positively by the 500 canary.

GATES
  `cd backend && uv run pytest -q`:
    1670 passed, 1 warning in 207.40s (0:03:27)
    (baseline on `develop` before any change: 1607 passed; round 0 shipped +51,
     round 1 adds +12 over that)
  `uv run pytest -q tests/test_stats_api.py`:
    63 passed, 1 warning in 8.81s
  `uv run ruff check .`:
    All checks passed!
  `uv run ruff format --check .`:
    130 files already formatted
  `python3 scripts/check_contract_consistency.py --unit
   .ai-dlc/multi-user-ui-stats/unit-03-stats-api.md`:
    WARN A corroboration: `bridge_disabled` names a response/shape field but
    occurs in exactly one file (.ai-dlc/ha-media-player-bridge/intent.md) while
    sitting beside a corroborated sibling sharing its stem — check it against the
    sibling fields declared in the same shape, or drop it
    PASS: 1 contract-consistency finding(s) across 57 spec documents
    (the one WARN is the pre-existing `bridge_disabled` note in intent 5, which
    predates this unit and is not in this unit's scope; no new finding.)
  Scale probe for the affinity cost claim (host-run script, not a test — deleted
  after measuring): 100k tracks / 400k history rows ⇒
    affinity_rows(limit=50) TOTAL 2.08s | SQL pass 0.52s | Python terms 1.26s
      of which _age_days x100000 (two calls per row): 0.60s
    So the SQL is the minority of the cost and the per-row Python term loop
    dominates; roughly half of that is re-parsing the SAME `now` stamp once per
    row. That is the first thing to cache if a library ever reaches six figures
    (see BLOCKERS) — recorded as a number, not an optimization, because a
    six-figure library does not exist yet and caching a score would break D4's
    "fresh per request, no stored score".

UNKNOWN — behaviour you could not explain
  - Nothing outstanding. Two things were surprising and are now explained rather
    than assumed: (a) deleting `_TOP_ALBUMS`' tie-break cannot fail any test
    because SQLite's `GROUP BY` builds a B-tree keyed on the grouping expressions
    and already emits groups in key order — confirmed by running the query with
    and without the clause against an equal-count fixture and diffing the rows;
    (b) deleting `_RECENT`'s `h.id DESC` likewise cannot fail, because the
    backward scan of `idx_playback_history_user_time` yields rowid DESC anyway.
    Both are now pinned as written clauses; see round 1.

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - `plays` counts `kind='play'` rows and `skips` counts `kind='skip'` rows, and
    a skip is never a play. The contract names both counts; it does not say a
    skip might also be counted as a play, and U2's writer emits them as separate
    rows, so counting rows by `kind` is the reading that assumes nothing.
  - The top-lists rank plays only (skips never rank). D3's word is "top", and the
    alternative — net of skips — would make `plays` on a top-list row mean
    something other than the count field of the same response. Pinned by the
    3-skip/t2-plays arm.
  - "Within `W = 90 days`" (D4) and D3's window are CLOSED at both edges, so a
    row stamped exactly `days` before now is IN. Both sides of the edge are
    asserted, not just the near one.
  - `artist`/`album` nullability in the responses mirrors the columns (`| None`),
    because the writer can store either NULL. The reviewer's round-1 probe
    confirms this is load-bearing for `TopAlbumOut.artist`, not decorative.
  - The three routes are self-only via `resolve_user_id` and take no identity
    from a query parameter. The contract says self-only; forbidding the
    query-parameter route is the minimal way to make that a fact rather than a
    tendency (invariant 33 forbids it on the sync surface for the same reason).

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - None open.
  - Performance note for a future large-library run: `affinity_rows` scores the
    whole `tracks` table per request (by design — D4's cold-start domain), so the
    cost is O(library), not O(history). Measured above: ~2.1s at 100k tracks on
    this host, dominated by the Python term loop. At this app's scale (single HA
    host) that is the right trade for "fresh per request, no stored score, no
    cache"; at six figures it deserves a measured discussion, not a cache added
    now. The `idx_playback_history_user_time` index serves the windowed
    aggregates; the per-row term cost is not index-addressable.
  - Forward obligation (invariant 37, newly appended in this PR and awaiting
    human sign-off per the review contract): U4's sampler and U6's
    `sort=affinity` must IMPORT `app/db/history.py`'s affinity math rather than
    restate it. Both units are unbuilt, so the clause binds the future, not this
    diff — which is exactly why it is recorded rather than left implied.

## Review round 1

Head reviewed: `5c963eb`. Verdict: CHANGES REQUESTED — 2 majors, 4 minors, plus
four items stated for the record. Every finding was reproduced locally as a
mutant before being acted on, including the reviewer's own probe recipes.

- FINDING 1 (major, `top_tracks` per-track identity untested): fixed. Seed t14
  ("Same Title", Ga, 5 plays) and t15 ("Same Title", Ho, 3 plays) — the title
  analogue of the existing t12/t13 album-name pair — plus
  `test_top_tracks_groups_on_the_track_not_the_title`, which asserts BOTH rows
  with their own counts. `GROUP BY t.title` now fails 4 tests (was: 1658 green);
  `GROUP BY t.artist` fails 3; `GROUP BY h.source, h.track_id` fails 3;
  `GROUP BY t.album, h.track_id` fails 1.
- FINDING 2 (major, `_TOP_ALBUMS` tie-break asserted nowhere): fixed, by the
  clause-pin route the finding itself offered as the alternative — and with
  evidence that the fixture route cannot work. I built the reviewer's suggested
  arm (equal-count pairs `Aaa`/`Zz` and `Zzz`/`Aa`, one play each) and ran the
  query with and without the clause: **the rows are identical**, because SQLite
  emits `GROUP BY` groups in key order (both plans read `USE TEMP B-TREE FOR
  GROUP BY` / `... FOR ORDER BY`). No fixture can distinguish them; a fixture
  would be a test that cannot fail. Added
  `test_the_documented_ordering_clause_is_written_into_the_sql`, parametrized over
  all four top-list/`recent` clauses, on the
  `tests/test_rules_compile.py:354` precedent, plus the ordered-list assertion on
  the equal-count tail (which does catch a lost `COUNT(*)` or a swapped key).
  Mutants now caught, with the number of failing tests: clause deleted (1),
  `artist` key deleted (1), keys swapped (3), `artist` flipped DESC (3),
  `GROUP BY` reduced to `t.album` (3) or to `t.artist` (1).
  **Five mutants in this family are caught by the clause pin and by nothing
  else** — deleting the whole `_TOP_ALBUMS` tie-break, deleting only its
  `artist` key, reducing `_TOP_ALBUMS`' `GROUP BY` to `t.artist`, adding a
  redundant `t.album` to `_TOP_TRACKS`' `GROUP BY`, and deleting `_RECENT`'s
  `h.id DESC`. That is the evidence that the clause pin is not decorative: it is
  the only test that can fail for those five, precisely because SQLite's own
  ordering makes them invisible to any assertion over returned rows.
- FINDING 3 (minor, `TopAlbumOut.artist` nullability unexercised): fixed. Seed
  t16 (`artist=NULL, album='Orphan Album'`) — the shape
  `app/telemetry/resolve.py:63-68` produces when `media_artist` is blank — and
  assert `{"album": "Orphan Album", "artist": None, "plays": 1}`. Making the
  field a required `str` now fails 19 tests (was: 51 green with a live 500).
  The seeding loop now sets `artist` and `album` independently, mirroring the
  production resolver, instead of only setting `album` when `artist` was present.
- FINDING 4 (minor, docstring claims one resolved window; the four helpers each
  called `now_utc()`): fixed as the finding suggested — keyword-only
  `now: str | None = None` on `window_counts`/`top_artists`/`top_albums`/
  `top_tracks` (direct-call path and the bounds test untouched), captured once in
  `summary_route`. Resolved through `history.now_utc` rather than imported by
  name, so the fixture's frozen clock stays authoritative — importing the
  function directly would give the route a clock the suite cannot freeze. Two
  tests, deliberately paired: one asserts the PROPERTY (clock replaced with one
  that advances a second per call; with four independent readings t6's
  exactly-at-edge play lands inside `window_counts`' window and outside
  `top_tracks`', so the lists stop summing to `plays`), the other counts one
  reading per route (`/history` takes none — `recent` has no window). Reverting
  the fix fails 2 tests; giving `affinity_rows`' cutoff a second reading fails 1.
- FINDING 5 (minor, stale hand-derived prose): fixed. "13 plays" → 24 (the
  assertion always said 15; the prose predated t12/t13), "ids at 1..11" → 1..16
  with the arms enumerated, the omitted ids 12/13 named, and every count re-derived
  from the corpus by script rather than by eye (24 plays / 4 skips at 30 days, 23
  at 29, 27 at 365; alice's history rows 22 → 31).
- FINDING 6 (minor, mandatory verification-protocol fields absent): fixed. The
  report had `GO/NO-GO CHECK`, `OBSERVED`, `DECISIONS`, `NOT DONE / FOLLOW-UPS`
  and lost the protocol's tail — `NOT VERIFIED`, `DEVIATIONS`, `GATES`,
  `UNKNOWN`, `ASSUMPTIONS`, `BLOCKERS` — which is a template truncation, not an
  evidence gap. All six restored (the two manual items the PR body carried only
  in prose now live in `NOT VERIFIED`, and the un-probed
  `SQLITE_ENABLE_MATH_FUNCTIONS` question is stated as an explicit non-probe with
  its reason); `NOT DONE / FOLLOW-UPS` folded into `BLOCKERS`.
- Non-blocking, done: `recent`'s rowid tie-break pinned as a written clause (and
  recorded as UNKNOWN-resolved: deleting it cannot fail any test, flipping it
  fails 3); D4's `[−0.10, 1.0]` parenthetical divergence documented in
  `DEVIATIONS` with two measured arms; the affinity cost claim given real numbers
  in `GATES` (2.08s at 100k tracks, Python terms dominating) beside the
  "six figures" note in `BLOCKERS`.
- Non-blocking, not done: invariant 37's clause (c) stays as written and still
  needs human eyes — that is the reviewer's call to make, not mine to pre-empt.
- GATES re-run tails: see the GATES section above (all re-run after these edits;
  1670 passed / ruff clean / 130 files already formatted / contract PASS).
- OBSERVED additions (behaviour changed): the four summary helpers gained the
  keyword-only `now`; `summary_route` now takes one clock reading per request
  instead of four. No response shape, status code, or default changed — the
  responses are byte-identical to round 0 for every request in the suite, which is
  what `test_all_three_endpoints_write_nothing` and the shape pins continue to
  assert.
- Mutant tally correction: round 0's OBSERVED line claims "ALL 39 CAUGHT — no
  mutant survived". That was true of the 39 mutants it enumerates, and false as a
  coverage claim — findings 1 and 2 are two classes that suite does not contain.
  Round 1 adds 19 further mutants — the four `top_tracks` groupings, the six
  `top_albums` grouping/order variants, the three `recent`/`top_tracks`/`top_artists`
  tie-break edits, `affinity`'s `ORDER BY t.id` swap, `COALESCE(r.rating, t.rating)`,
  the affinity cutoff's second clock reading, `TopAlbumOut.artist` made required
  (19 failures, from a live 500), and reverting the shared-`now` fix — and all 19
  are caught. The honest statement is therefore that the 58 mutants enumerated
  across the two rounds are caught, not that the suite is mutant-complete.
