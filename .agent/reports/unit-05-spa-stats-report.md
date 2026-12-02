# Unit 05 (multi-user-ui-stats / spa-stats) — report

UNIT 05 (multi-user-ui-stats: spa-stats — intent D6's first half): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of
    `.ai-dlc/multi-user-ui-stats/unit-05-spa-stats.md`: `frontend/src/views/StatsView.tsx`
    (new) at hash route `#/stats`, entered from the drawer's SECTIONS family
    (invariant 1's FR-1.1 surface), with the frozen testids `stats-window-selector`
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

GATES
  - vitest (new + extended files): `StatsView.test.tsx` 10 passed;
    `api.test.ts` +8 (the stats block); `format.test.ts` 8 passed (6 new); full
    `npm run test:unit` → 331 passed. `npm run lint` clean. `npm run build` clean.
    `npx tsc -b` → 0 (noUnusedLocals included).
  - e2e: `npm run test:e2e` → 40 passed on the harness, both Ingress shapes
    (bare `/`, prefixed `/api/sonduit/` + `X-Ingress-Path`), chromium, one worker.
    Reuse proof: re-running `stats.spec.ts` against the already-running server →
    2 passed (stable identities + the (user_id, event_id) dedup make the re-seed
    a zero-write duplicated; the shared DB never grows — the 4 track rows and the
    7 history rows are created exactly once across runs; a new playlist row per
    run is Seed Lib 250's pre-existing convention).
  - `frontend/package.json` + `package-lock.json` diff-empty (the frozen pin):
    `git diff --stat -- package.json package-lock.json` → empty; `formatRelative`
    is a local util (no date library), both fetches are plain `apiFetch` (no fetch
    library), no new CustomEvent (invariant 28).
  - Backend trio as untouched-code regression: pytest 1723 passed (baseline
    unchanged), ruff check clean, ruff format --check clean. `git status` shows
    zero changes under `backend/` — the human decision "no backend file changes"
    is observable in the diff.
  - `App.test.tsx` extended (not rewritten): the sections test now ALSO asserts
    the `Listening stats` drawer link exists.
  - Both files verified NUL-clean byte-wise (an earlier scratch edit injected one
    NUL byte into `StatsView.tsx`; found via `grep -c $'\x00'` after tsc's odd
    overload error, repaired byte-exact, re-verified — the final files are pure
    UTF-8 and `git diff` is clean).

DEVIATIONS / NOTES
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
  - The vitest e2e seed deliberately does not delete anything: dedup IS the
    cleanup (frozen). `default`'s history is exactly these 7 rows on every run
    because no other e2e spec writes playback_history (grep-verified) — the exact
    counts (6 plays/1 skip) are therefore run-order-safe; if a future spec ever
    scrobbles as `default`, the stats spec's counts must move to relative
    assertions (the spec header comment says so).
  - No VirtualTable on the top-lists (invariants 27/28): the lists are bounded
    LIMITs (summary's own LIMIT server-side, history pinned at 50 by this view),
    plain MUI List — virtualization is the whole-table surfaces' tool.
