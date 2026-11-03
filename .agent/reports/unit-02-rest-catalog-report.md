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
  What you observed: `uv run pytest -q` → 814 passed / 3 skipped (68 new
    unit-02 tests green; the 745/3 inherited from U1 untouched); plus a
    personal TestClient smoke per step (OBSERVED below). Nothing in this
    unit requires a container (no Dockerfile/config change; frontend
    untouched — frontend gates N/A per the unit's quality gates).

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
