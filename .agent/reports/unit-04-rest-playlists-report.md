# Unit 04 (rest-playlists) — report

UNIT 04 (rest-playlists): COMPLETE

GO/NO-GO CHECK
  What it was: The unit's point is that the Subsonic playlist surface is a
    pure mapping over the frozen `app/db/playlists` public surface —
    getPlaylist's smart `entry` IS the frozen compiler output (byte-equal
    order with `GET /api/playlists/{id}/items`, zero rule-compiler
    duplication), the fact-6 payload (id/name/songCount/duration/created/
    changed + comment/owner/public/readonly) is produced from repo data
    only, owner scoping makes missing and foreign ids byte-identical (no
    existence leak), the mutations obey the frozen ordering contract
    (original-position removals descending, validate-first, smart refused
    up front, comment/public no-op), nothing calls Music Assistant, and
    `tracks` rows are never written except through trigger (a).
  Did you run it: YES
  What you observed: `uv run pytest -q` → 1008 passed / 3 skipped (20 new
    unit-04 tests; the 988/3 inherited from U3 untouched), plus personal
    TestClient probes per step (OBSERVED below). Nothing requires a
    container (no Dockerfile/config change; frontend untouched — frontend
    gates N/A). No schema change (v5 unchanged).

STEPS (two fresh sub-agent sessions per the unit's default workflow;
orchestrator ran the backend trio after each; commits 8e7e067 / 18701e5)
  - Step 1 reads (playlists_api.py 184 L, test_subsonic_playlists.py 9
    tests, router.py fourth merge) → `997 passed, 3 skipped`.
  - Step 2 mutations (playlists_api.py → 393 L, 11 more tests) →
    `1008 passed, 3 skipped`.
  Gates at every step and final: trio green, verbatim tails below.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA)
  - Live probe, step 1 (seeded static 3-member playlist, one NULL duration,
    one starred member): `getPlaylists` payload keys exactly {id,name,
    comment:"",owner:"alice",public:false,created,changed,songCount:3,
    duration:310,readonly:false} with `id` str-of-int and created/changed
    == repo stamps; `getPlaylist` entries in stored position order with
    `track` 0/1/2, exact U2 Child key sets + `starred` ONLY on the starred
    member, `duration` 310 with NULL member omitting `duration` → Σ
    COALESCE proven.
  - Live probe: `getPlaylist` of unknown id 999999 vs foreign 888888 →
    response bodies byte-equal `assert r1 == r2` True, code 70; same-harness
    ok-getPlaylist of own playlist in the same script (two-claim rule — the
    harness can see a success).
  - Live probe: `getPlaylists` with `username=` foreign → 50; own in wrong
    case ("ALICE") → own list (casefold); no credential → 40 on both read
    endpoints; malformed playlist id `tr-1` → 70; missing `id` → 10.
  - Test (criterion 2): smart playlist entries equal frozen `get_items` —
    id-order and `track` asserted equal to `GET /api/playlists/{id}/items`
    on the same data (same order as the SPA), `readonly: true`; the rules
    sort contradicts insertion order (teeth against position-order
    fallback).
  - Test (criterion 1 cross-endpoint): a playlist entry Child is byte-equal
    to the same track's `getAlbum` Child modulo the `track` key — entries
    built from full `tracks` rows via the album-view map, never from the
    `get_items` dicts (which carry no `mb_*` and would KeyError in `_child`
    — contract-check trap, avoided and pinned).
  - Live probe, step 2 (descending-removal teeth): static [A,B,C],
    `songIndexToRemove=1&songIndexToRemove=0&songIdToAdd=tr-4` → `ok`,
    entries exactly ["C","D"] at `track` [0,1] — an ascending/live-list
    implementation answers ["B","D"] (the test has teeth).
  - Live probe: out-of-range index (5 into 2 members) → 70, list unchanged;
    mid-mix [valid, 999] → 70 with the VALID index unremoved (`unchanged:
    True` byte-compare); unknown `songIdToAdd` → 70 with nothing added;
    negative/`abc`/non-ASCII index → 70 (test).
  - Live probe: smart playlist with name+songIdToAdd → 0 with
    `smart_playlist_readonly:` in the message, name intact, no mutation
    (test additionally pins byte-identical playlists row incl. updated_at,
    zero new membership rows, and the direct repo assertion that
    `remove_item` raises `PlaylistKindError` with that `error_type`).
  - Live probe: `updatePlaylist comment=x&public=true` only → `ok` with the
    playlists row byte-identical INCLUDING updated_at (no repo call at all);
    `rename` via `name` works, invalid name → 0 verbatim before mutations
    (combined `name`+`songIdToAdd` case: add absent afterwards).
  - Live probe: `createPlaylist name=New songId=tr-1&tr-2&tr-1` → songCount
    2 (dedup first-wins), `entry` present (1.14 create-returns-playlist);
    missing name → 10; name "   " → 0 verbatim repo message; unknown/
    malformed songId → 70 with playlist COUNT unchanged (nothing created);
    no songId → empty playlist (songCount 0, duration 0, entry []).
  - Live probe: trigger (a)/invariant 3 — re-add of an existing member
    leaves the FULL `tracks` dump byte-identical; `deletePlaylist` → empty
    success (no payload keys), `playlist_items` cascaded, playlists row
    gone, `tracks` dump byte-identical before/after (`before == after`
    True); missing vs foreign delete → byte-equal 70s; unauthenticated
    create/update/delete → 40 with nothing created.
  - Zero-MA: `mock.requests == []` asserted on all five endpoints (startup
    providers-clear precedent); `tracks` dumps byte-identical on read paths.
  - Orchestrator note: an early probe passed bare-int song ids (e.g. "4")
    and got 70 — re-probed with the canonical `tr-<id>` form (parse_song_id
    discipline, same as U2/U3 song ids) and everything passed; the 70 was
    correct behavior, not a defect.

NOT VERIFIED — implemented but not exercised, and why
  - Real Subsonic client apps (Substreamic/UV Pro etc.) against these
    endpoints — out of scope for a tests-only device; behavior pinned to
    the frozen contract + 1.14/1.16 references instead.
  - Concurrent mutation interleaving (two sessions mutating one playlist) —
    the repo serializes in its transactions; no criterion demands it.
  - Docker/compose: untouched by this unit; N/A.

DEVIATIONS — anything not done as the unit specified
  - `songId`/`songIdToAdd` are `tr-<id>` shape (parse_song_id; malformed →
    70). The spec calls them "song ids" without pinning the wire form;
    U2/U3 established the `tr-` id space and clients receive those ids from
    getAlbum/getPlaylist, so this is the round-trip-correct reading.
  - `updatePlaylist`/`deletePlaylist` answer 10 for a MISSING `playlistId`
    (require) — the spec pins only malformed → 70; matches getPlaylist's
    id-require idiom.
  - `updatePlaylist` on a smart playlist is refused 0 UNCONDITIONALLY (even
    `comment`-only), per the frozen "Smart → error 0 UP FRONT" wording.
  - Cross-phase atomicity: a valid removal followed by an invalid
    `songIdToAdd` leaves the removal applied (per-phase validate-first,
    spec's frozen "removals first, then additions" ordering; not an
    all-or-nothing transaction — the spec does not demand one).
  - `getPlaylists` static coverArt needs the first member's row, which the
    pinned SUM scalar doesn't return: one additional LIMIT-1 member read
    per static playlist (smart needs none — the compiler read serves both).
    The ban is on N+1 `get_items`; `list_playlists` itself already runs
    one count query per playlist.
  - Blank `username=` on getPlaylists → 50 (mirrors getUser's unknown-user
    idiom); unpinned by spec.
  - `PlaylistNotFound` never imported in the read paths: `get_playlist`
    returns None for missing AND foreign, mapped directly to the
    byte-equal 70.
  - Test file restates `CHILD_RICH_KEYS` locally (per-file idiom precedent
    from test_subsonic_annotation).

GATES
  uv run pytest -q: `1008 passed, 3 skipped, 1 warning in 41.52s`
  uv run ruff check .: `All checks passed!`
  uv run ruff format --check .: `97 files already formatted`

UNKNOWN — behaviour you could not explain
  - none

## Review round 1
Reviewer (fresh sub-agent, scratch worktree at PR head, read-only): verdict
**approve-with-nits** — no blockers, no majors; contract conformance verified
line-by-line; invariants 23/25/2/3/5 held; zero-MA asserted; tests judged
"adversarial, not restatements". Gates: pytest pass (1011 = 1008+3-skip-slot
parity in the scratch tree without frontend/dist), ruff check/format pass.
- FINDING F1 (nit·fact, delete_playlist docstring "two DELETEs"): fixed (0e2ed25) — one owner-scoped DELETE + FK ON DELETE CASCADE (playlists.py:264-271, schema.py:102).
- FINDING F2 (nit·judgment, _resolve_removals causal overstatement): fixed (0e2ed25) — descending re-labelled belt-and-braces; resolve-against-pre-removal-list named load-bearing.
- FINDING F3 (minor·judgment, SONG_PAYLOAD_KEYS hand-duplicates ADD_ITEM_KEYS): fixed (0e2ed25) — `set(SONG_PAYLOAD_KEYS) == set(playlist_repo.ADD_ITEM_KEYS)` pinned; passed first.
- FINDING F4 (minor·judgment, four documented behaviors unpinned + duplicate-index dedup): fixed (0e2ed25) — 5 tests added (missing playlistId→10 update+delete with ok-controls, malformed tr-1→70, blank username→50, dup songIndexToRemove removes ONCE); all passed first; dup-index live-probed byte-equal [A,C]@0,1.
- FINDING F5 (minor·judgment, no-N+1-get_items unobserved): fixed (0e2ed25) — raising get_items decoy via monkeypatch over static+smart seed, payload asserted byte-equal to pre-patch getPlaylist; teeth proven by temporary mutation (decoy fired), mutation reverted (grep-confirmed).
- Orchestrator verification: code diff docstring-only (git diff reviewed); trio re-run after `uv sync --frozen` (venv re-point guard): `1015 passed, 3 skipped` / `All checks passed!` / `97 files already formatted`; live probes: dup-index [A,C]@0,1 ok, blank username 50 (absent ok), update missing playlistId 10, update tr-1 70.

## Review round 2
Reviewer (fresh sub-agent, worktree at 0e2ed25): verdict **approve-with-nits**;
round-1 fixes F1-F5 all verified (independently mutation-probed, including
reproducing the F5 decoy's teeth). Fresh adversarial pass clean on:
empty-string artwork_url (key-present coverArt consistent with U2 `_cover_of`/
`_child`/album has_artwork precedent), smart playlist with ZERO compiler
matches (duration 0, no coverArt, entry []), `+1`/leading-zero id forms,
rename-to-duplicate-name (repo has no unique constraint — same as SPA),
ORDER BY name ties, name>200 → 0.
- FINDING F6 (minor·judgment→fact-verified, duration type divergence): **fixed** (c9f81b1) — real bug: static-list path cast `int(...)`, detail path raw `sum` → member REAL durations (MA media_duration floats ride trigger-(a)) gave getPlaylists 15 vs getPlaylist 15.5 (orchestrator re-reproduced live), off the int-typed OS playlist table. Single cast at the `_playlist` choke point; list-side cast removed; annotation honesty `int | float`. New test red-first (`assert 15 == 15.5` before fix); post-fix probe: list 15 int == detail 15 int.
- FINDING F7 (nit·judgment, toothless non-ASCII-digit pins): **fixed** (c9f81b1) — `int("١٢") == 12` and no id ≥ 12 seeded meant an `isdigit()`-only impl passed all three; index pin now seeds 13 members (position 12 EXISTS; ASCII "12" removes it, "١٢" answers 70), the two id pins assert `_parse_playlist_id("١٢")` directly with `"12" == 12` control. Mutation-proven both ways (isdigit-only fails the new/extended pins; guards restored, grep-confirmed at :131/:286).
- FINDING F8 (nit·fact, report/PR-body staleness): **fixed** (this commit + `gh pr edit` body refresh) — round-1 section was uncommitted at review time; committed with counts (29 tests in test_subsonic_playlists.py, gates 1017/3).
- ADJACENT (raised, not fixed — out of U4 scope): the same REAL-duration class exists at the ENTRY level — `catalog_api._child` (U2's shared builder, merged and 3-round-reviewed) renders `Child.duration` raw, so a REAL member duration surfaces as a float Child field on getAlbum/getPlaylist entries. Fixing it touches U2's pinned tests and five endpoints; flagged for the human/backlog, deliberately untouched here.
- Orchestrator verification: code diff = one cast + two honest annotations + removed list cast (reviewed line-by-line); gates after `uv sync --frozen`: `1017 passed, 3 skipped` / `All checks passed!` / `97 files already formatted`; live probe post-fix `equal+int: True`.

## Review round 3
Reviewer (fresh sub-agent, worktree at c9f81b1): verdict **request-changes** —
one blocker the first two rounds missed, plus two docstring nits. Re-mutation-
verified R1/R2 fixes (F6 cast: every duration-bearing path flows through the
choke point, no bypass, no int(None) reachability; F7 teeth real). Fuzz pass:
empty values → 70, 2MB username → 50, smart-with-NULL-rules unreachable
(create_playlist refuses at the repo), auth-first ordering holds even with
crashing params. (Reviewer's F8 "report lacks round 2" was already fixed —
their checkout predated the round-2 docs commit; no action.)
- FINDING F9 (blocker·fact, oversized digit params → HTTP 500): **fixed** (cb6b873). Real: `getPlaylist id="1"*100` → OverflowError at the SQLite bind; `id="1"*5000` → ValueError from `int()`'s 4300-digit cap; same class through playlistId/songIndexToRemove/songId/songIdToAdd — orchestrator reproduced all live (an initial probe's 200s were a probe artifact: `require()` answered before the oversized param). Fix: `_MAX_SQLITE_INT = 2**63-1` bound + `int()` ValueError wrap in `_parse_playlist_id`, `int()` wrap in `_resolve_removals`, `parse_song_id` ValueError + `get_track_by_id` OverflowError wraps in `_song_payload_items` (shared unbounded parser stays unbounded — fixing ids.py re-opens U2 pins). Bounds sit BEFORE any bind. 7 red-first tests (all crashed pre-fix), boundary pin `2**63-1` accepted vs `2**63` → 70 direct on the guard, mutation-proven both wraps, restored grep-confirmed. Live post-fix: every former 500 → 200 envelope code 70; ok-control ok.
- FINDING F10 (nit·judgment, "cross-provider included" wording): **fixed** (cb6b873) — each provider's own (provider, provider_item_id) row re-uses in place; different providers never share a row (invariant 4, Twins pin).
- FINDING F11 (nit·judgment, out-of-range misattributed to the repo mapping): **fixed** (cb6b873) — direct pre-check MIRRORING the PlaylistItemNotFound code; the mapping exists only for the race path.
- ADJACENT (raised for the human, deliberately NOT fixed — shared with merged U2/U3 code): the same oversized-digit class exists on the merged catalog/annotation endpoints via `parse_song_id` (e.g. `setRating id="tr-"+"9"*400` → 500 on main, reviewer control) and `_child` renders float durations raw. Both live outside U4's blast radius; recorded for a follow-up hotfix decision.
- Orchestrator verification: fix diff reviewed line-by-line (parse-site bounds only, ids.py/repositories untouched); trio after `uv sync --frozen`: `1024 passed, 3 skipped` / `All checks passed!` / `97 files already formatted`; live re-probe: 9/9 oversized params → 70 envelopes, ceiling pin both sides 70, ok getPlaylist ok.

FINAL STATE: 3 review rounds (cap) complete; R1/R2 approve-with-nits, R3
blocker fixed and orchestrator-verified. Gates at PR head: pytest 1024
passed / 3 skipped, ruff check clean, format clean.
