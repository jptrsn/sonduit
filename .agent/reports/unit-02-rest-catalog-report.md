# Unit 02 (rest-catalog) — report

UNIT 02 (rest-catalog): COMPLETE

GO/NO-GO CHECK
  What it was: The unit's point is that the Subsonic catalog (ID3 family
    + legacy aliases + album lists) is a deterministic, query-time read
    model over `tracks` — same rows ⇒ byte-equal ids, cross-provider MB
    collapse without any storage merge (invariant 4), zero Music Assistant
    calls (NFR-1), and the fact-6 payload rules (required keys present,
    non-existent columns absent).
  Did you run it: YES
  What you observed: `uv run pytest -q` → 832 passed / 3 skipped (87 new
    unit-02 tests green; the 745/3 inherited from U1 untouched; 68 at the
    build steps, +19 across the three review-fix rounds); plus a personal
    TestClient smoke per step (OBSERVED below). Nothing in this unit
    requires a container (no Dockerfile/config change; frontend untouched —
    frontend gates N/A per the unit's quality gates).

STEPS (three fresh sub-agent sessions; orchestrator ran the backend trio
after each; commits a62596e / ebfd0c1 / 4acb009)
  - Step 1 ids+views (ids.py 89 L, catalog.py 233 L, test_subsonic_ids.py
    21 tests) → `766 passed, 3 skipped`.
  - Step 2 ID3 routes (catalog_api.py 253 L, test_subsonic_catalog.py
    27 tests, router.py +2 lines) → `793 passed, 3 skipped`.
  - Step 3 legacy+lists (catalog_api.py +20 handlers/helpers,
    test_subsonic_catalog.py +21 cases) → `814 passed, 3 skipped`.
  Gates at every step and final: `uv run pytest -q` green,
  `uv run ruff check .` → `All checks passed!`,
  `uv run ruff format --check .` → `92 files already formatted`.
  (1 pre-existing Starlette/httpx deprecation warning throughout.)

OBSERVED — actions you took and results you saw (tests + personal TestClient)
  - Completion criterion 1 (fact-6 required fields + pairing): personal
    smoke on a 2-provider fixture — AlbumID3 keys
    `{id, name, artist, artistId, songCount, duration, created, playCount,
    userRating, musicBrainzId}`, Child keys
    `{id, parent, isDir, title, album, artist, playCount, created, albumId,
    artistId, type, mediaType, duration}` — every Child `type:"music"` +
    `mediaType:"song"`; no `track/year/genre/size/suffix/bitRate/
    discNumber/position/starred` key anywhere (recursive walk in tests).
    `getMusicFolders` → exactly `{"musicFolder":[{"id":1,"name":"Sonduit"}]}`;
    `getGenres` → `{"genre":[]}`.
  - Criterion 2 (cross-provider collapse): spotify `s1` + local `l1`
    sharing `mb_album_id=MBAL`/`mb_artist_id=MART` → ONE album
    `al-mb-MBAL songCount=2 duration=200` (Σ), ONE artist `ar-mb-MART
    albumCount=1`; `SELECT count(*) FROM tracks` = 2 rows still separate
    (invariant 4 asserted at the rows, Step 1 test).
  - Criterion 3 (determinism): ids are pure sha1 over `normalize`d content
    — Step 1 tests pin byte-equal ids across two calls AND across a second
    fresh `client` (own TestClient re-observed `al-mb-*`/`ar-mb-*` stable
    across calls).
  - Criterion 4 (list orders): personal smoke with three albums (Apple/
    Banana under Alpha, Zebra under Beta; date_added 02/03/01; one row
    play_count 7) — `alphabeticalByName` → Apple, Banana, Zebra;
    `alphabeticalByArtist` → Apple, Banana, Zebra (artist-keyed);
    `newest` → Apple(03), Banana(02), Zebra(01) (created DESC; tie→id DESC
    pinned in tests); `frequent` → Zebra, Apple, Banana; tests pin all six
    orders incl. `highest` `[5,3,3,1,None]` (unrated last) and `random`
    (membership+count only, per ruling C10). `starred`/`recent`/`byYear`/
    `byGenre`/nonsense → code 0 (observed all five); type absent → 10.
  - Criterion 5 (size): observed `size=0` → HTTP 200 `[]`; `size` absent →
    10 rows cap; `size=1&offset=1` → exactly the second album; clamp
    [1,500] pinned on `_parse_size` (501/9999→500, "abc"/"-1"→10) and
    membership/count on real responses.
  - Criterion 6 (legacy agreement): `getIndexes` album id
    `al-0fd8125d9832c45b` → `getMusicDirectory` children **==** `getAlbum`
    `song` list byte-for-byte (dict equality, personal probe `True`);
    artist directory → `[{al-…, True, 1}, {al-…, True, 1}]` (name,id)
    ordered; `lastUpdated` 1772323200000 == seeded
    `2026-03-01T00:00:00.000000Z` epoch-ms; `ignoredArticles == "The An A
    A "`; index letters from the album-ARTIST (Alpha→'A', Beta→'B').
  - Criterion 7 (zero-MA + read-only): own `MockMA()` client app; personal
    probe filtered the startup `providers` reconcile (precedent
    test_ma_api) → endpoint-path MA calls `[]` on all twelve catalog
    endpoints; `tracks` dump byte-identical pre/post (tests).
  - Criterion 8 (errors): unknown `ar-mb-nope`/`al-mb-nope`/`tr-99999` →
    70; foreign `al-mb-MBAL` to getSong → 70; wrong password on getIndexes
    → 40; unauthenticated (no u) → 10 at dispatch (U1 R3 precedence —
    observed, not a defect).
  - Rating rulings exercised live: 80 → userRating 4 (Child and album
    Σ-average), unrated Child omits the key; album Σ play_count 5 present,
    Σ 0 omitted (test).

DEVIATIONS — things you did that the unit spec didn't ask for
  - router.py's catalog import carries `# noqa: E402` (mid-file import is
    forced: catalog_api imports the `Handler` alias from router — the merge
    line is the only acyclic placement). Two lines added, position as ruled.
  - `size=""`/`offset=""` → 10 (blank treated as non-integer; spec silent;
    Step 3 surfaced it via a surviving mutant).
  - `tr-07` → 7 accepted (plain decimal; pinned by test).
  - getIndexes album entries reuse the AlbumID3 builder verbatim (the
    spec's `…` left the key set open — reuse guarantees cross-family
    agreement; pinned by test).
  - getArtists (name, id) order is codepoint order (spec names no
    collation; pinned by test with a don't-"tidy"-to-locale comment).

NOT VERIFIED (manual/human work)
  - None — no criterion of this unit requires a container or a live MA.

UNKNOWN — behaviour you could not explain
  - none.

## Review round 1
Fresh read-only reviewer (docs-mcp-grounded: subsonic-api, opensubsonic,
fastapi, code-review-guide; diff via `gh pr diff 25`). Verdict:
request-changes — 9 findings.
- FINDING F1 (major): owner-join `WHERE ur.user_id = ?` had no discriminating
  test — deleting the clause left the suite green while foreign-user
  `user_ratings` rows are writable today via the SPA. Fixed (f89aa0c):
  foreign-rating-invisible-on-Child + foreign-member-excluded-from-album-mean
  + default-user-counts control; mutant (drop WHERE) fails 2 tests.
- FINDING F2 (minor): half-up rounding matrix {10,20,40,60,80,100} could not
  tell half-up from `round()`. Fixed — 50→3 and 90→5 added (the true
  discriminators); `round()` mutant fails.
- FINDING F3 (minor): report claimed wrong-password 40 on step-3 endpoints
  but tests used p=None. Fixed — `p="wrong-password"` legs on getIndexes +
  getAlbumList2.
- FINDING F4 (minor): artist-bucket MB re-derived per candidate (quadratic).
  Fixed — MB cached on append mirroring the album path; ids byte-identical
  (3000-trial equivalence in round 2).
- FINDING F5 (minor): getArtists/getIndexes index LETTERS were
  first-appearance of a codepoint sort (e.g. `# A D B`). Fixed — letters
  sorted alphabetically, within-letter order preserved; one pinned
  expectation updated (disclosed).
- FINDING F6 (minor): `albumCount` on artist-directory children is
  prescribed verbatim by the frozen spec (line 62). REJECTED as code — spec-
  owned; escalated to human. No change.
- FINDING F7 (nit): report/PR said 68 new tests, count was 69. Fixed.
- FINDING F8 (nit): dead `ArtistGroup.first_album_id`. Fixed — removed.
- FINDING F9 (nit): `*_RANDOM_SIZE`/`ISO_FIXED_WIDTH` names. Fixed —
  `DEFAULT_LIST_SIZE`/`MAX_LIST_SIZE`/`STAMP_FORMAT`.
- GATES re-run (orchestrator): `818 passed, 3 skipped`; ruff clean; 92
  formatted. Dispositions posted (`#issuecomment-6594816741`).

## Review round 2
Fresh reviewer; round-1 fixes verified HOLD (mutation runs + 3000-trial
MB-cache equivalence). Verdict: approve-with-nits — 3 findings.
- FINDING F10 (minor): six ID3 handlers (getArtist/getAlbum/getSong/
  getGenres/getSongsByGenre/getRandomSongs) had no unauthenticated test —
  stubbing `authenticate` in getSong passed the whole suite. Fixed (efce3c6):
  parametrized 40-loop over the remaining keys with ok-ping controls;
  auth-gate mutant fails [getSong].
- FINDING F11 (nit): `_stars` matrix docstring named 20/60 (not the real
  50/90) as banker's discriminators. Fixed — corrected (50/90 load-bearing);
  plus two adjacent mis-citations (test:865 fixture comment,
  catalog_api docstring) corrected by the orchestrator in the same commit.
- FINDING F12 (nit): random draws followed the view read — a lazy-insert
  row between the two autocommit reads made a drawn id unresolvable and
  silently shorted the list. Fixed — draw before view read (still two
  autocommit reads, invariant 17; WHY-comment added).
- GATES re-run: `824 passed, 3 skipped`; ruff clean. Dispositions posted
  (`#issuecomment-6595369596`).

## Review round 3 (final; cap 3)
Fresh reviewer; round-2 fixes verified HOLD. Fresh adversarial pass
(exception surface, param collisions, JSONP, `.view`/trailing-slash/Ingress
duality, empty-DB on all twelve — all run against TestClient by the
reviewer). Verdict: approve-with-nits — 1 finding.
- FINDING F13 (nit): `_parse_size`/`_parse_offset` used bare `int()`, so
  `١٢٣`/`1_0`/`" 5 "`/`+5` were accepted (HTTP 200) where the protocol says
  malformed → 10. Fixed (c30d3b0): ASCII-decimal-digit guard before `int()`
  (no strip — whitespace/signed rejected), 8 red-first tests; existing
  clamp/default/reject tests pass UNCHANGED.
- `highest` list type absent from subsonic.org's table but in fact 8 /
  opensubsonic — frozen-spec territory, recorded, no action.
- GATES re-run: `832 passed, 3 skipped, 1 warning in 38.17s`; ruff
  `All checks passed!`; `92 files already formatted`. Dispositions posted
  (`#issuecomment-6595855558`). Review loop complete: 13 findings over 3
  fresh rounds, all fixed and orchestrator-verified (each fix's discriminating
  mutant run confirmed).

## Final gates (at PR head `c30d3b0`)
  uv run pytest -q:              `832 passed, 3 skipped, 1 warning`
  uv run ruff check .:           `All checks passed!`
  uv run ruff format --check .:  `92 files already formatted`
  Frontend gates: N/A (no frontend/ file in the diff). CI (gates +
  frontend + e2e) is the merge gate on the final head.
