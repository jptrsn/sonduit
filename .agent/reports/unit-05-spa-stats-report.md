# Unit 05 (multi-user-ui-stats / spa-stats) — report

UNIT 05 (multi-user-ui-stats: spa-stats — intent D6's first half): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of
    `.ai-dlc/multi-user-ui-stats/unit-05-spa-stats.md`: `frontend/src/views/StatsView.tsx`
    (new) at hash route `#/stats`, entered from the drawer's SECTIONS family
    (the FR-1.1 three-pane surface — project_specification.md, intent-4 D3; the
    unit spec calls this "invariant 1's FR-1.1 surface", a citation fixed in
    review round 1, see ASSUMPTIONS), with the frozen testids
    `stats-window-selector`
    (options 7/30/90/365 → the `days` param), `stats-top-artists|albums|tracks`
    (rows: name + count + `LinearProgress` whose width is normalized to the LIST
    max — the longest bar exactly 100%), and `stats-history` (rows: title/artist +
    the relative-time formatter, NO Artwork cell — human decision 2026-12-02 on
    #49: `HistoryItemOut` carries no `artwork_url`, `StatsView` does not import
    `Artwork`, no backend file changes). `frontend/src/lib/api.ts` gains additive
    `getStatsSummary(days)`/`getStatsHistory(limit)` `apiFetch` calls (invariant-25
    pin extended). Window state is local `useState` — no fetch library (D9/28), no
    new CustomEvent (invariant 28's two `sonduit:*` events stay the only channels).
    `frontend/package.json`/`package-lock.json` unchanged (no new dependency).
    Scope: `StatsView.tsx` + test, drawer/router wiring, `api.ts` + test extension,
    `e2e/stats.spec.ts`, `formatRelative` util + test, and `scripts/start-e2e.mjs`
    gaining `SUBSONIC_USERNAME`/`SUBSONIC_PASSWORD`/`SUBSONIC_API_KEYS` (the frozen
    build step 3) so the PRODUCTION bootstrapper writes the sync credential row.
    Dependencies #45/#46/#47/#48 (U01–U04) verified CLOSED on `develop` (HEAD
    496c6a1) before building; base commit `496c6a1` includes the owner's
    "Amend unit-05/intent D6 to match the 2026-12-02 ratification" commit — the
    spec file itself carries the D6 amendment and the artwork decision, so the
    issue body and the unit spec MATCHED (no `needs-human` condition).
  Did you run it:        YES
  What you observed: `cd frontend && npm run test:unit` → **331 passed (331)**.
    The baseline on `develop` (496c6a1) was measured on a clean worktree (node_modules
    symlinked) → **305 passed**; the +26 are exactly `StatsView.test.tsx` (10), the
    `api.test.ts` stats block (10: 2 request-capture + 6 identity-header matrix +
    2 payload-shape) and the `format.test.ts` `formatRelative` block (6);
    `App.test.tsx` adds an assertion inside an existing test, not a new test. `npm run lint` → clean (0 errors/warnings).
    `npm run build` → clean (the pre-existing >500 kB chunk warning only).
    `npx tsc -b` → 0. `npm run test:e2e` → **40 passed** (the 38 baseline + the 2
    new `stats.spec.ts` shapes), and the stats spec re-run against a REUSED server
    → **2 passed** with the seed answering `applied:0 / duplicated:7` (the
    idempotency claim observed directly). Backend trio untouched:
    `uv run pytest -q` → **1723 passed** (the unit-04 baseline, nothing moved),
    `ruff check .` → all checks passed, `ruff format --check .` → 132 files already
    formatted. The unit's headline claims were each observed as a specific
    assertion or a mutation result — see OBSERVED.

OBSERVED — actions you took and results you saw (tests, harness probes)
  - Request shape (build step 1): `getStatsSummary(7)` under `/`,
    `getStatsSummary(30)` under `/api/sonduit/`, `getStatsSummary(365)` under
    `/a/b/c` produced exactly `/api/stats/summary?days=7`,
    `/api/sonduit/api/stats/summary?days=30`, `/a/b/c/api/stats/summary?days=365`;
    the history trio likewise with `?limit=`; every call GET (`method` absent or
    `'GET'`) (`getStatsSummary/getStatsHistory request capture`).
  - Invariant 25 (the pin EXTENDED, per the frozen contract): the existing
    `IDENTITY_HEADERS` matrix (x-remote-user-id / x-remote-user-name /
    x-sonduit-user-id) × {`/`, `/api/sonduit/`, `/a/b/c/`} × the two new call
    shapes → all six combinations assert `headers.has(identity) === false`, with a
    `toHaveLength(1)` harness sanity on the captured call so the negative is not a
    dead recorder (the same pattern as the U4/U5 playback calls).
  - Payload shape (the frozen U3 projection): a captured summary body round-trips
    field-for-field, and `Object.keys` are pinned to EXACTLY
    `window_days/plays/skips/top_artists/top_albums/top_tracks` plus the row key
    sets (`name/plays`, `album/artist/plays`, `track_id/title/artist/album/plays`);
    a captured history row's keys are pinned to EXACTLY the seven
    `HistoryItemOut` fields — the set assertion is what pins the NO-ARTWORK human
    decision (an `artwork_url` key appearing would fail it).
  - The three lists + history render (criterion 1): vitest renders all three
    top-lists and the history list against inline fixture JSON typed against the
    mirrored TS types, asserting names, the ordered count cells (`8/4/0`,
    `4/1/1`), the album artist-secondary (both fixture albums share it, so the
    ORDERED counts pin the row order), and history in response order with the
    relative-time cell. In e2e, the drawer journey (fresh document → drawer
    "Listening stats" link → `#/stats`) rendered the seeded truth: summary
    `30 days — 6 plays, 1 skip`, artists/tracks `4,1,1`, albums `4,1,1`.
  - Bar normalization (criterion 2, "the longest bar is exactly 100%"): for a
    determinate `LinearProgress` the width IS `value` — MUI renders it as
    `aria-valuenow` plus `translateX(value−100%)`
    (`node_modules/@mui/material/LinearProgress/LinearProgress.js`), so the unit
    pins `['100','50','0']` / `['100','100']` (the TIED-albums arm: per-list
    normalization gives both 100, a cross-list max would give both 70) /
    `['100','60']`, and the e2e pins `100/25/25` per list on the harness.
  - Window selector (criterion 3): the option list is exactly
    `['Last 7 days','Last 30 days','Last 90 days','Last 365 days']`; choosing 90
    then 7 issued exactly one summary+history pair per choice with `days=90` then
    `days=7` (no fetch storm on open/Escape). E2E pins the same request shape on
    the wire via `waitForResponse` on `days=90`/`days=7` and re-asserts the render.
  - Refetch clears (no stale window under a new label): a DEFERRED fetch stub parks
    each call; while the chosen window is in flight the previous window's rows AND
    summary are absent and `Loading…` is back; after release the new data renders.
    This is the assertion that kills the missing-clear-on-load mutant.
  - Empty window (criterion 4): summary + history all empty →
    `stats-empty` reads "No listening activity in this window." and NO list shell
    renders; history-present-but-lists-empty → the history renders instead of the
    copy (the "nothing to list" condition is all-FOUR-empty).
  - Error path: the first fetch answering 500 `db_error` renders the Alert with
    type + detail; Retry re-issued exactly the mount pair and the Alert cleared.
  - Relative-time formatter (build step 4): arms pinned against an injected
    `now` — minute (`1 minute ago`, `13 minutes ago`, floor at 119 s, `just now`
    at 59 s), hour (`1 hour ago`, `6 hours ago`, `23 hours ago` just under the
    day), day (unbounded: `1 day ago`, `30 days ago`, `400 days ago`), the
    backend's stored shape (`…T11:58:30.123456Z` floors to 1 minute; a microsecond
    under the day boundary stays 1 day), an explicit-offset stamp parses to the
    same instant (locale/TZ-independent output: integer arithmetic on `getTime()`
    differences, no Intl), a future stamp clamps to `just now`, and an
    unparseable stamp renders the em dash. No new dependency — a local util.
  - E2E seeding through the FROZEN paths only (build step 3), observed on a
    harness probe and in the spec: one POST
    `/api/playlists` (static, 4 items, stable provider_item_ids) lazily indexed
    the tracks (trigger (a)); `GET /api/tracks?q=` returned each single id;
    `POST /api/sync/scrobbles` (Basic, the bootstrapped credential the launcher's
    SUBSONIC_* env creates via `app/main.py::_bootstrap_subsonic_credentials`)
    answered `applied:7 / duplicated:0` fresh and `applied:0 / duplicated:7`
    re-posted — the `(user_id, event_id)` dedup observed as the cleanup, and the
    spec asserts `applied + duplicated == 7`, never `applied == 7` alone. An
    unauthenticated seed answers 401 `sync_unauthorized` (invariant 33's gate
    stays frozen). The page (headerless → `default`) saw all rows; ONE context
    sending `X-Remote-User-Id: e2e-foreign-user` got the empty state + zero rows
    while the headerless context still showed content (cross-user isolation
    observed with the minimal one-context probe the contract names).
  - Mutation-tested the view rather than trusting the green count: 12 mutants
    applied one at a time to `StatsView.tsx`, the vitest file re-run each time,
    the source restored and `cmp`-verified byte-identical afterwards. 11 were
    caught; the 12th is an EQUIVALENT mutant (see DEVIATIONS). The table gives the
    observed failing-test count:

      | mutant | caught |
      |---|---|
      | `max` a constant (global instead of per-list) | 1 |
      | bar `value` = raw plays (no normalization) | 1 |
      | selector ignores `days` (always fetches 30) | 2 |
      | empty-state ignores history | 1 |
      | summary line renders request `days`, not `window_days` | 1 |
      | skips render `plays` (copy/paste slip) | 1 |
      | options `[7,30,90]` (frozen 365 dropped) | 1 |
      | `HISTORY_LIMIT` 50 → 10 | 4 |
      | no clear on refetch (stale rows during load) | 1 |
      | Retry a no-op | 1 |
      | secondary renders `''` (data gap hidden) | 1 |
      | `history!.length === 0 \|\| false` | 0 — equivalent (below) |

    The `window_days`-vs-`days` expression is additionally pinned as SOURCE TEXT
    (`toContain('summary.window_days')`, `not.toMatch(/\$\{days\} days/)`),
    because every picker option is inside the backend's 1–365 clamp, so no fetch
    fixture can distinguish the two — a precedent-style frozen-clause pin, and the
    behaviour pin (`90 days` after choosing 90 with `window_days: 90`) rides
    alongside it.

NOT VERIFIED — implemented but not exercised, and why
  - Container verification (`docker build`, `docker compose up`) and the live
    HA/MA smoke — manual (human) work in this repo (tests-only device policy,
    2026-10-12). No criterion of this unit is a container check, so the unit is
    not BLOCKED on this.
  - The prefixed Ingress shape BEHIND a real ingress container: the e2e pins the
    header contract (`X-Ingress-Path: /api/sonduit` + the `/api/sonduit/`
    basename) against the harness's uvicorn, not against a deployed HA add-on.
    Invariant 10's server-side duality is U3's tests' job; nothing here runs
    under the add-on's proxy.
  - Pixel-level bar rendering: the normalization pins are `aria-valuenow`
    values, justified by reading `@mui/material/LinearProgress/LinearProgress.js`
    (determinate width IS `value` — `aria-valuenow` + `translateX(value−100%)`);
    no screenshot/pixel-diff against a real browser paint was compared.
  - Relative-time AGING in a long-lived tab: `formatRelative`'s arms are pinned
    against an injected `now` (format.test.ts) and the view renders against
    `Date.now()` at render time, but no test observed a row crossing the
    minute/hour boundary while mounted. The harness rows were minutes old at
    assertion; the live check saw `1 minute ago`.
  - A live Music Assistant: `/api/stats` is MA-silent by construction (U3 pins
    that server-side, invariant 37), and the mock MA is not on the stats path —
    so no frontend-side stats behaviour was exercised against real MA, and none
    is claimed.

DEVIATIONS — anything not done as the unit specified
  - The one SURVIVING mutant is equivalent: `history!.length === 0 || false`
    (dropping the non-null `!` and adding a tautology) cannot change behaviour —
    `loaded` gates the branch, so `history` is non-null there. The behaviour-
    changing version (dropping the history term) failed 1 test (row 4 of the
    table). Same class as unit-04's equivalent `id > 0` filter.
  - `SelectDisplayProps` is typed `HTMLAttributes<HTMLDivElement>` by MUI with no
    index signature for `data-*`, so the selector's frozen testid object carries
    ONE assertion (`as HTMLAttributes<HTMLDivElement>`) to land
    `data-testid="stats-window-selector"` on the combobox node — the testid is
    exactly what the frozen contract names, and the assertion is commented.
  - The transient `Loading…` node is deliberately NOT asserted at mount in the
    synchronous-stub tests (with the repo's stubFetch both fetches can paint and
    clear within one act() flush — the first draft flaked on it, and LibraryView's
    own suite pins it only under fake timers). It IS pinned deterministically in
    the deferred-stub test, where it must stay up for the whole in-flight window.
  - Harness env addition (launcher, not backend): `SUBSONIC_USERNAME` /
    `SUBSONIC_PASSWORD` / `SUBSONIC_API_KEYS` in `scripts/start-e2e.mjs`'s sonduit
    block are harness-local fixture values (the launcher's own convention), and
    `app/main.py`'s production bootstrapper is the only writer — no backend code
    changed, and no dev/e2e-only seeding route was invented (invariant 36's three
    writers intact). The credential row is upserted by username, so reuse-server
    restarts re-write the same row.
  - The e2e seed deliberately does not delete anything: dedup IS the
    cleanup (frozen). `default`'s history is exactly these 7 rows on every run
    because no other e2e spec writes playback_history (grep-verified) — the exact
    counts (6 plays/1 skip) are therefore run-order-safe; if a future spec ever
    scrobbles as `default`, the stats spec's counts must move to relative
    assertions (the spec header comment says so).
  - No VirtualTable on the top-lists (invariants 27/28): the lists are bounded
    LIMITs (summary's own LIMIT server-side, history pinned at 50 by this view),
    plain MUI List — virtualization is the whole-table surfaces' tool.

GATES
  npm run test:unit:
    Test Files  23 passed (23)
          Tests  332 passed (332)
    (baseline on develop/496c6a1 measured on a clean worktree: 305 passed; the
    +27 reconcile exactly — api.test.ts 35→45, format.test.ts 2→8,
    StatsView.test.tsx 0→11 after review round 1's track-gap test. The
    round-0 count was 331; the +1 is that new test.)
  npm run lint:
    (no output; exit 0)
  npm run build:
    ✓ built in 1.44s   (+ the pre-existing >500 kB chunk advisory, present on
    develop too — no new warning)
  npx tsc -b:
    (no output; exit 0 — noUnusedLocals included)
  npm run test:e2e:
    40 passed (1.3m)      (exit 0; both Ingress shapes, chromium, one worker;
    includes e2e/stats.spec.ts × 2)
    reuse proof (stats spec alone against the already-running server):
    2 passed — the seed answered applied:0/duplicated:7
  uv run pytest -q (backend, untouched-code regression):
    1723 passed, 1 warning in 206.23s (0:03:26)   (exit 0)
    (the single warning is the pre-existing StarletteDeprecationWarning from
    fastapi.testclient, not from a new file; baseline on develop unchanged)
    first run of this round reported `1720 passed, 3 skipped` — the three skips
    are tests/test_spa_serving.py's OWN `if (REPO_ROOT/"frontend"/"dist").
    exists(): pytest.skip("…needs the un-built state")` guards, tripped because
    my npm run build had created dist; `rm -rf frontend/dist` → the 1723 above.
    The e2e launcher rebuilds dist itself (scripts/start-e2e.mjs builds first,
    always), so the ordering is: unit gates → pytest (no dist) → e2e (rebuilds).
  uv run ruff check .:
    All checks passed!
  uv run ruff format --check .:
    132 files already formatted
  (frozen pins) `git diff --stat -- package.json package-lock.json` → empty;
  `git status` shows zero changes under `backend/` — the human decision "no
  backend file changes" is observable in the diff; `App.test.tsx` was extended
  (not rewritten): the sections test now ALSO asserts the `Listening stats`
  drawer link exists; both new files verified NUL-clean byte-wise (an earlier
  scratch edit injected one NUL byte into StatsView.tsx; found via
  `grep -c $'\x00'` after tsc's odd overload error, repaired byte-exact,
  re-verified — the final files are pure UTF-8).

UNKNOWN — behaviour you could not explain
  - none. One thing was a mystery until measured rather than assumed, and is
    recorded above as a measurement: the backend trio's first run of this round
    showing `3 skipped` where every earlier run showed `1723 passed` — the
    three tests are test_spa_serving.py's un-built-state guards, and the dist
    my own build had created is what skipped them.

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - The unit spec's drawer citation "invariant 1's FR-1.1 surface"
    (unit-05-spa-stats.md:17) is wrong on its face — `.agent/invariants.md:11`
    is `| 1 | SQLite always opens in WAL mode |`. Resolved minimally as the
    FR-1.1 three-pane drawer (project_specification.md:71, settled by intent-4
    D3, `.ai-dlc/ingress-ui/intent.md:195`): join `SECTIONS` beside Library. The
    spec file is owner-owned and frozen — untouched; the code comment now cites
    FR-1.1/D3 directly (review round 1).
  - `HISTORY_LIMIT = 50`: the spec freezes the `getStatsHistory(limit)` call but
    not the number; 50 is inside the backend's 1–200 clamp and small enough for
    a plain list. Pinned by test (the 50→10 mutant failed 4 tests).
  - Empty-state copy wording: the spec says "empty-state copy on an empty
    window" without wording; "No listening activity in this window. Plays and
    skips show up here as you listen." is the minimal sentence that says which
    window and where rows come from.
  - "the view refetches on open + window change" was read as ONE pair of calls
    per load — `getStatsSummary(days)` + `getStatsHistory(HISTORY_LIMIT)` —
    with the history NOT window-filtered: the backend's history route takes no
    `days`, and a window-filtered "Recent history" would silently change what
    the section means. The selector's refetch pins cover exactly this pair.
  - Cross-user isolation in e2e is observed with ONE extra context sending
    `X-Remote-User-Id: e2e-foreign-user` (the minimal probe the contract names)
    while the headerless context still shows content — not a second full
    drawer journey.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - none. B1 (ingress source-IP allowlist) is resolved (mechanism shipped
    2026-11-04, human decision); B2 (MA 2.10.x stream URLs) is open upstream and
    unrelated to this surface; B3 (Subsonic top-level `url`) is closed
    (2026-11-25). Nothing in this unit touches any of them, and nothing is
    escalated.

## Review round 1

Head reviewed: `e577874` (review `PRR_kwDOVEVaus8AAAABbvqYlg`, openhandsbot,
2026-12-02T18:53:34Z). All four findings verified against repo sources before
acting.

- FINDING 1 (major · fact — report omits the mandatory NOT VERIFIED / UNKNOWN /
  ASSUMPTIONS / BLOCKERS sections; `.agents/skills/sonduit-phase-report/SKILL.md`
  and `.agent/verification-protocol.md` make every field mandatory):
  fixed (this report's own commit — the sections above; a file cannot contain
  its own SHA). Added the four sections in template order (NOT VERIFIED before
  DEVIATIONS, UNKNOWN/ASSUMPTIONS/BLOCKERS after GATES, as the template orders
  them), retitled `DEVIATIONS / NOTES` to the template's `DEVIATIONS` (content
  preserved), and converted GATES to the unit-04 precedent shape — each gate
  command with its verbatim tail, including the note that the single pytest
  warning is the pre-existing Starlette deprecation. One honest re-measurement
  came out of the re-run and is recorded where it belongs: the round-0 unit
  count in this report (331) predates this round's new test; the tail now reads
  332 with the delta reconciled.
- FINDING 2 (minor · fact — `frontend/src/App.tsx:46` cites "invariant 1" for
  the drawer, but invariant 1 is SQLite WAL mode; FR-1.1 is
  `project_specification.md:71` / intent-4 D3): fixed (commit `7aa78fe`). The
  string was quoted verbatim from the unit spec (unit-05-spa-stats.md:17), whose
  own citation carries the same error — the comment now cites FR-1.1
  (project_specification.md) + intent-4 D3 directly; the frozen spec file is
  owner-owned and untouched.
- FINDING 3 (nit · judgment — `frontend/e2e/stats.spec.ts:6` hard-wrap breaks
  "ratification"): fixed (commit `7aa78fe`) — rewrapped.
- FINDING 4 (nit · judgment — top-track secondary collapses to `''` where the
  history row shows the em dash; the join logic was duplicated): fixed (commit
  `7aa78fe`) — `secondaryLabel(artist, album)` extracted from `historySecondary`
  and reused by the track rows, so one gap renders one way. The album row keeps
  `secondary: row.artist` (null → no caption at all is that row's contract
  meaning — a missing album name is not a missing artist; a dash there would
  assert a string the server never sent). Deliberately NOT a blind three-way
  merge.
- GATES re-run tails (head `7aa78fe`): all above in GATES are this round's
  runs — vitest 332 passed (19:34:48), lint exit 0 no output, tsc -b exit 0,
  build ✓ 1.44s, e2e 40 passed (1.3m) + stats-only reuse 2 passed, pytest
  1723 passed/1 warning in 206.23s (with the dist-skip explanation), ruff check
  + format --check clean.
- OBSERVED additions (behaviour changed — the shared helper):
  - Rendered a top-tracks fixture row with `artist: null, album: null` → the
    row now carries the em dash like the history row's null pair
    (`stats-top-tracks-row` toHaveTextContent `—`). Mutation-check: reverting
    only the track row to the old inline join (`.join(' ')`) fails exactly that
    new test and nothing else — the pin is load-bearing, not decorative.
  - Re-ran the frozen-clause text pin after the edit
    (`summary.window_days` present, `${days} days` absent) → still green inside
    the 332.
