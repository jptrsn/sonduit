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
  What you observed: `uv run pytest -q` → 988 passed / 3 skipped (156 new
    unit-03 tests; the 832/3 inherited from U2 untouched — the v4→v5
    version-row pins legitimately gained `5`; 142 landed across the three
    build steps, +14 across the three review-fix rounds); plus a personal
    TestClient smoke per step (OBSERVED below) and per review round.
    Nothing requires a container (no Dockerfile/config change; frontend
    untouched — frontend gates N/A).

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
  - scrobble `submission` classification (after round-1 review): absent/
    empty/`true`/`1` → counter path (default-true is mandated by fact 8);
    `false`/`0`/any unrecognized spelling → the ring. The initial build let
    unrecognized values (e.g. `0`) reach the counter path — round 1 moved
    the irreversible (c)-trigger behind an explicit true-set so ambiguous
    input never counts a playback. `scrobble` also `require`s `id` after
    round 1 (subsonic.org marks it required; the initial build's empty-id
    ok no-op was removed — only star/unstar keep the pinned empty-id
    success, which the spec leaves optional).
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

## Review round 1
Fresh read-only reviewer (docs-mcp-grounded: subsonic-api, opensubsonic,
fastapi, code-review-guide; diff via `gh pr diff 26`). Verdict:
approve-with-nits — 4 findings, all fixed in commit 0410ac9.
- FINDING F1 (minor): `scrobble` with no `id` answered ok, but subsonic.org
  marks `id` required (sibling `setRating` already 10s). Fixed —
  `require(p, "id")` → 10, pinned with ok-ping control.
- FINDING F2 (minor): unrecognized `submission` (e.g. `0`) reached the
  counter path — an irreversible (c)-trigger write on ambiguous input.
  Fixed — explicit true-set {true,1} → counter, {false,0,unrecognized} →
  ring (fail toward NON-writing); `1` increments pinned.
- FINDING F3 (nit): `query="   "` matched everything while `query=""` → 10.
  Fixed — whitespace-only query → 10 (search2/search3).
- FINDING F4 (nit): multi-id star/scrobble validated all-or-nothing but
  wrote each id in its own transaction (a mid-list failure would commit a
  partial batch). Fixed — loops wrapped in one reentrant `db.transaction()`;
  monkeypatch-rollback tests (raise on 2nd id → 1st write absent).
- GATES re-run (orchestrator): `980 passed, 3 skipped`; ruff clean; 95
  formatted. Dispositions posted (`#issuecomment-6597765325`).

## Review round 2
Fresh reviewer; round-1 fixes verified HOLD (each guard's removal fails
exactly its pin test). Verdict: approve-with-nits — 2 findings, commit 3ee9d96.
- FINDING F5 (minor): the new outer batch frames extend `transaction()`'s
  pass-through reentrancy to await-spanning sites — a *concurrent* request's
  write joining an open batch would roll back with it. Latent (no `tracks`
  deleter exists; identical to the sanctioned D5 precedent). ACCEPTED —
  documented as a CAVEAT appended to invariant 17 (code unchanged), gating
  any future mid-batch failure source on pre-validation or owner-token
  reentrancy.
- FINDING F6 (nit): empty-id star/unstar still opened `BEGIN IMMEDIATE` for
  zero statements. Fixed — `if track_ids:` guard; spied test (non-empty leg
  proves the spy isn't blind).
- GATES re-run: `982 passed, 3 skipped`; ruff clean. Dispositions posted
  (`#issuecomment-6598241283`).

## Review round 3 (final; cap 3)
Fresh reviewer; round-2 fixes verified HOLD; 37 bespoke TestClient probes
over cross-endpoint Child agreement, envelope duality/`.view`/Ingress,
JSONP, repeated/single params, param-collision, apiKey auth on new
endpoints — all clean. Verdict: approve-with-nits — 2 findings, commit 982ecdb.
- FINDING F7 (minor): `starred` appeared only on getStarred(2) Children;
  getAlbum/getSong/getRandomSongs/getMusicDirectory/search3/ring Children
  omitted it though the frozen spec says the catalog Child "gains starred
  here by reading the column" (and OpenSubsonic reference responses show
  starred on song/searchResult2 children). Fixed — every Child producer
  loads the credential's starred map; key gated on non-NULL so U2's
  byte-exact pins stay green (catalog suite unchanged, 66 passed). The
  search FORBIDDEN_KEYS `starred` ban became an honest unstarred-absence +
  starred-presence pin (disclosed sanctioned change).
- FINDING F8 (minor): this report was unamended after the fix commits —
  DEVIATIONS contradicted shipped code (unrecognized-submission/counter,
  scrobble-empty-id no-op — both superseded by round 1) and no
  `## Review round` sections existed per the verification protocol. Fixed
  (orchestrator) — DEVIATIONS corrected here; this section added.
- GATES re-run (orchestrator, final head): `988 passed, 3 skipped, 1
  warning in 42.25s`; `uv run pytest -q tests/test_subsonic_catalog.py` →
  `66 passed` (U2 unchanged); ruff `All checks passed!`; `95 files already
  formatted`. Dispositions posted (`#issuecomment-6600143571`). Review loop
  complete: 8 findings over 3 fresh rounds, all fixed and
  orchestrator-verified (each fix's discriminating test/mutant confirmed).

## Final gates (at PR head `982ecdb`)
  uv run pytest -q:                `988 passed, 3 skipped, 1 warning`
  test_subsonic_catalog.py:        `66 passed` (U2 byte-exact pins green)
  uv run ruff check .:             `All checks passed!`
  uv run ruff format --check .:    `95 files already formatted`
  Frontend gates: N/A (no frontend/ file in the diff). CI (gates +
  frontend + e2e) is the merge gate on the final head.
