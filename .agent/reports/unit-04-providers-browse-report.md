# Phase report — unit-04-providers-browse

UNIT 04 (providers-browse): COMPLETE (working tree, uncommitted — review/PR pending human go-ahead)

Run mode: attended resumption (not the unattended pipeline). Per user instruction
(2026-10-30), build steps were **delegated to fresh-context subagents** (the
pipeline's per-build-step scope, ≤ ~5 files each) with the orchestrator owning
contracts, App/router wiring, gate re-runs, and this report. No commits made
(AGENTS.md — not asked).

GO/NO-GO CHECK
  What it was: unit-04's 13 completion criteria (providers tree, browse,
    search, virtualized table, artwork, scope, MA-down states) observed via
    vitest (jsdom + testing-library, stubbed fetch per D9) and Playwright e2e
    against the real stack (uvicorn + standalone mock MA, both Ingress shapes).
  Did you run it: YES — all seven quality gates re-run by the orchestrator
    (verbatim in GATES); every criterion mapped in OBSERVED.
  What you observed: see OBSERVED.

OBSERVED — actions taken and results seen (orchestrator re-ran every gate;
step-level detail from the delegated build agents, findings spot-checked in code)
  - Step 1 (VirtualTable/Artwork, vitest):
    - rendered 1000 rows in a 480 px viewport → `getAllByRole('row')` = 22
      (≪ 1000); scrolled → 33 rows (window grows); top spacer 49336 px +
      30×56 + bottom 4984 px = 56000 = rows.length×56 (criteria 1).
    - scrolled to bottom → `onApproachBottom` fired once; further scroll with
      unchanged rows.length → still 1; appended 100 rows + scrolled → 2
      (criterion 2 — the contract unit-05 pagination builds on).
    - Artwork: src → `img` with exactly the imageproxy src; null/'' →
      placeholder, no `img`; error event → placeholder, silent (criterion 3).
    - empty rows → "No rows to display"; click/contextmenu deliver
      (row, index); contextmenu preventDefault.
  - Step 2 (ProvidersTree, vitest):
    - all 3 providers listed; inactive Tidal dimmed with NO expand control;
      out-of-scope dimmed with switch unchecked (criteria 5).
    - expanding a provider → exactly one fetch, URL
      `/api/providers/local--1/browse` with no `path=` substring; folder
      expansion fetches `path=local--1%3A%2F%2FMusic`; collapse+re-expand → 0
      new fetches; Refresh → cache cleared, next expansion refetches
      (criterion 6).
    - stubbed 350-child level → 300 nodes + "showing 300 of 350 — use the
      table for the full level" (criterion 7).
    - switch → PUT `/api/providers/spotify--s/config` body `{"enabled":false}`
      (and true back); failed PUT reverts; refresh → POST
      `/providers/refresh` + list refetch (criterion 8).
    - 503 `ma_unavailable` stub → Alert + Retry re-issues the failed fetch
      (list and level paths) (criterion "MA-down").
  - Step 3 (BrowseView, vitest): provider top shows Music + "No Metadata";
    Music click → `?path=local--1%3A%2F%2FMusic` + "Midnight City — M83 —
    Hurry Up, We're Dreaming" + duration 4:05 + artwork img src exact;
    `..` → parent computed from current path; top-level `..` no-op; 404
    `provider_disabled` → Alert; 503 → Alert + Retry; track-row placeholder
    menu (criteria 9–10 vitest half, "Browse row shape" data half).
  - Step 4 (SearchView, vitest): <2 chars → zero fetches; 'Da' → exactly one
    fetch `/api/search?q=Da` after 300 ms; coalesced 'Da→Daf→Daft' → one
    fetch `?q=Daft`; results render rows/6:09/placeholder artwork; clear → no
    new fetch; 503 → Alert + Retry (criterion 11).
  - App wiring (orchestrator, vitest): drawer renders the three section links
    + the Providers tree region (D3); no identity headers on the tree's
    fetch (invariant 25 re-pinned); breadcrumb "Local Files / Music" in the
    AppBar, Local Files segment → back to top level; search field switches the
    central pane to results and clears back to the previous view without
    refetching.
  - Step 5 (e2e, orchestrator ran the gate twice + final run): 14 tests,
    BOTH Ingress shapes each run:
    - tree expand → lazy level renders (`..`/Music/No Metadata); provider
      label click → central table shows Music + No Metadata (criterion 9/10).
    - Music row → Midnight City; breadcrumb segments navigate; `..` row
      navigates to parent (criteria 9–10 live).
    - Midnight City row shows title, M83, album, "4:05", type track; one
      request fired to the unservable imageproxy URL → row shows
      `artwork-placeholder`, zero visible `artwork-img` (criterion "Browse row
      shape" + D8 fallback OBSERVED live).
    - scope: `scope Spotify` off → unchecked + `expand Spotify` gone; reload
      → still unchecked (persisted); direct `#/providers/spotify--s?path=…`
      → Alert naming `provider_disabled` (backend 404 path exercised);
      restored for the shared DB (criterion 7 e2e half).
    - search: "Daft" → Daft Punk / Random Access Memories / Get Lucky
      (6:09, spotify--s); "D" → hint, no results; clear → Library returns
      (criterion 12 live).
  - Orchestrator gate re-runs (this session): backend 546 passed / 3 skipped;
    ruff check clean; ruff format clean; frontend 63 unit tests; eslint clean;
    tsc + vite build clean; Playwright 14 passed.

NOT VERIFIED — implemented but not exercised, and why
  - Real Music Assistant browse/search/imageproxy behaviour — the e2e runs the
    standalone mock MA (fixture snapshot of MA 2.10.x, invariant 18). AGENTS.md
    fixtures-drift trap acknowledged: the browse shapes were frozen in
    intents 1/3, not re-verified against live MA in this unit.
  - Artwork rendering against a browser-reachable MA_BASE_URL (D8's known
    deployment limitation) — only the fallback path is observable here (the
    mock does not serve images), which is exactly what the criterion asks.
  - > 300-child level in the e2e (large-level stubs live only in vitest, as
    the criterion specifies).
  - `onApproachBottom` through a real parent appending pages — unit-05 wires
    that consumer; the table-side contract is pinned in vitest.
  - No container criterion in this unit; tests-only device policy — nothing
    new deferred to a human beyond the standing U3 Dockerfile-stage item.

DEVIATIONS — anything not done as the unit specified
  - Drawer reshaped per D3 (the spec's own instruction): the "Providers" nav
    LINK is replaced by the tree section; `src/views/ProvidersView.tsx`
    (U3's central provider list) deleted. `app-shell.spec.ts` and
    `App.test.tsx` updated accordingly (U3's providers-list assertions
    re-homed into the tree tests; placeholder-harness guard retained).
  - Tree top level: expanding a provider fetches `browse` WITHOUT a `path`
    query (criterion 5, as written); the backend fills the default
    (`app/ma/client.py` path = `{provider}://`, pinned by intent-1 tests), so
    the tree's top level and the central table's provider level are the SAME
    data — D3's "tree and table show the same browse data" holds.
  - `..` up-navigation is COMPUTED, never read from the row: the fixture's
    top-level `..` carries a fake `path: "root"`. Single shared
    implementation `parentBrowsePath` (`src/lib/browse.ts`) used by BOTH
    BrowseView and the tree (invariant 27; review round 1 F1/F2 — before
    that round the tree trusted the row and BrowseView kept the separator).
    At the provider top, `..` is a no-op. (Pinned by tests + this invariant.)
  - Tree media leaves render dimmed, non-expandable, non-clickable. HONEST
    divergence from the unit spec (review round 1, F5): spec line 59 says
    "Selecting a provider node **or any folder/track** … sets the central
    view to the browse view for that node's children". A track has no
    children level, so "the browse view for that node's children" is
    undefined for tracks; D3's same sentence keeps row features in the
    table (tree = navigation, table = row features). Behaviour kept (media
    leaves non-clickable) on that D3 rationale — not on the earlier
    misquote of the spec, which this line replaces.
  - Scope-PUT failure reverts local state with no Alert (the spec names the
    revert only). Non-MA list/level errors render the same Alert+Retry
    ("never blank", D3's spirit).
  - App-bar search is an OVERLAY: the central pane renders SearchView while
    the field is non-empty; the route underneath never changes, so clearing
    literally "returns to the previous view". SearchView owns the 300 ms
    debounce + <2-char gate; App owns the TextField (+ clear button).
  - Added `src/lib/format.ts` (formatDuration) + `src/test/virtual.tsx`
    (shared jsdom virtualizer helpers) — tiny shared helpers not named in the
    spec's file list.
  - `playwright.config.ts`: `workers: 1` — the harness shares one uvicorn +
    SQLite; unit-04's scope-toggle spec would race the search spec otherwise
    (restoration steps added too, as defence in depth).
  - MUI v7 quirks: Switch aria-label routed through `slotProps.input`;
    `@mui/icons-material` v7 export names drop the `Icon` suffix (MoreVert,
    ImageOutlined). Scroll element is the `TableContainer` itself (data-testid
    `virtual-scroll`) to avoid a nested scroller.
  - Host-only, outside the repo: the pinned playwright chromium revision was
    absent and `npx playwright install chromium` stalled post-download; the
    identical CDN artifact was placed in the ms-playwright cache manually.

GATES (orchestrator's own final verbatim runs, this tree)
  cd backend && uv run pytest -q:            546 passed, 3 skipped, 1 warning in 34.65s
  cd backend && uv run ruff check .:         All checks passed!
  cd backend && uv run ruff format --check .: 67 files already formatted
  cd frontend && npm run test:unit:          Test Files 9 passed (9); Tests 63 passed (63)
  cd frontend && npm run lint:               eslint . — clean
  cd frontend && npm run build:              tsc -b && vite build — ✓ built (chunk-size advisory only)
  cd frontend && npm run test:e2e:           14 passed (12.3s)  [chromium, both Ingress shapes]

UNKNOWN — behaviour you could not explain
  - `npx playwright install chromium` hanging on this host after download
    (network/CLI interaction) — worked around, not diagnosed.

ASSUMPTIONS
  - MA browse paths are `/`-separated (breadcrumb + parent derivation), per
    the fixture key style; an exotic provider path with '/' inside a segment
    would mis-split the breadcrumb (not observable with the mock).
  - The e2e scope-toggle spec runs before search.spec (workers: 1, plus a
    defensive re-enable at search-spec start).
  - VirtualTable `onApproachBottom` may fire again after rows.length changes;
    parent dedupe (unit-05) keys on its own fetch state.

BLOCKERS
  - None touched (B1/B2 unrelated to this unit; not re-reported).

## Step sections (per-build-step handoffs)
  Step 1 — VirtualTable + Artwork (delegated): criteria 1–4. Files:
    components/VirtualTable.tsx, components/Artwork.tsx, lib/format.ts,
    their tests, test/virtual.tsx.
  Step 2 — ProvidersTree (delegated): criteria 5–8. Files:
    components/ProvidersTree.tsx + test.
  Step 3 — BrowseView (delegated): criteria 9–10 (vitest half) + format
    pins. Files: views/BrowseView.tsx + test, lib/format.test.ts.
  Step 4 — SearchView (delegated): criterion 11 (vitest half). Files:
    views/SearchView.tsx + test.
  Wiring — (orchestrator): App.tsx (drawer tree, AppBar breadcrumb + search
    field + SearchView overlay), router.tsx (providers/:providerId, Providers
    view removed, catch-all redirect), App.test.tsx, app-shell.spec.ts,
    playwright workers: 1.
  Step 5 — e2e (delegated): criteria 9–10 + row-shape + scope e2e +
    criterion 12. Files: e2e/browse.spec.ts, e2e/search.spec.ts.

## Review round 1

PR #16 review (comment 6525069371). All fixes in the round-1 commit named in
`.agent/reports/overnight-ledger-ingress-ui.md` (single commit; SHAs live in
the ledger).

- FINDING F1 (major, `..` row trusted as an ordinary folder in the tree):
  fixed (this commit; SHA in ledger). ProvidersTree `renderRow`
  special-cases `name === '..'`: NO expand control; label click navigates
  to `parentBrowsePath(containerProviderId, containerPath)` — the computed
  parent of the level `renderLevel` was called with, null → no-op at the
  provider top. `browse.spec.ts` updated: `expand ..` count 1 → 0, and the
  nested `..` LABEL click is now exercised (navigates the central table to
  the computed parent).
- FINDING F2 (major, `parentPath` kept the separator): fixed (this commit;
  SHA in ledger). New shared helper `frontend/src/lib/browse.ts`
  `parentBrowsePath(providerId, path)` — null (no-op) at null/''/
  `${providerId}://`; strip trailing slashes (never the `://` pair), strip
  the last `/` segment, never fall below `${providerId}://`, never return a
  trailing separator beyond `://`. BrowseView's local `parentPath` deleted;
  BrowseView and ProvidersTree both call the helper (invariant 27 wording
  updated to name it as the single implementation).
- FINDING F3 (minor, stale Alert after successful level Retry): fixed
  (this commit; SHA in ledger). `loadLevel` clears `failure` on success
  when the failure's retry target is that same level (a failure for a
  different target stays visible); level-Retry vitest extended to RECOVER
  (stub flipped to 200 → Alert gone, rows render), mirroring the
  provider-list test.
- FINDING F4 (minor, search overlay unmounted the routed view): fixed
  (this commit; SHA in ledger). `App.tsx` keeps the `<Outlet/>` mounted in
  a `Box` with `display: searchActive ? 'none' : 'block'` and renders
  `<SearchView/>` alongside when active. Test adjustment made deliberately
  with the behaviour change (said here per the protocol): the existing
  App.test assertion `queryByText(/Library placeholder/)`
  `.not.toBeInTheDocument()` became `.not.toBeVisible()` — the routed view
  is now hidden, not unmounted.
- FINDING F5 (minor, DEVIATIONS misquoted spec line 59): fixed (this
  commit; SHA in ledger). The media-leaves deviation line now quotes spec
  line 59 verbatim and justifies the behaviour against D3 (tree =
  navigation, table = row features; a track has no children level),
  recording the divergence from the spec's literal wording honestly.
  Behaviour unchanged (media leaves stay non-clickable).
- NITS (not fixed, acknowledged): (1) `GET /providers` fetched 3× per load
  (two drawer copies + breadcrumb); (2) `VirtualTable.onApproachBottom`
  re-arms on `rows.length` only — could stall if unit-05 REPLACES rows with
  the same length. Both deferred to unit-05 (the U5 implementer should
  dedupe the providers fetch and decide the replace-vs-append contract
  before wiring pagination). No behaviour change in this round.

- GATES re-run tails (this tree, after all changes):
  - `cd backend && uv run pytest -q`: 546 passed, 3 skipped, 1 warning in 34.92s
  - `cd backend && uv run ruff check .`: All checks passed!
  - `cd backend && uv run ruff format --check .`: 67 files already formatted
  - `cd frontend && npm run test:unit`: Test Files 10 passed (10); Tests 70 passed (70)
  - `cd frontend && npm run lint`: eslint . — clean (no output)
  - `cd frontend && npm run build`: tsc -b && vite build — ✓ built in 1.29s (chunk-size advisory only)
  - `cd frontend && npm run test:e2e`: 14 passed (14.0s) [chromium, both Ingress shapes]

- OBSERVED additions (behaviour changes observed by the new/extended tests;
  each new test is a real guard — the old code fails it):
  - `lib/browse.test.ts` (new): `parentBrowsePath('local--1', 'local--1://Music')`
    → `'local--1://'`; `('spotify--s', 'spotify--s://artists/A1')` →
    `'spotify--s://artists'` (slashless — the old helper produced
    `'spotify--s://artists/'`); `('spotify--s', 'spotify--s://artists/')` →
    `'spotify--s://'`; `'local--1://'`/`''`/`null` → `null`; stray
    multi-slash and a bare `'root'` clamp to `'local--1://'` (never below
    the boundary).
  - `BrowseView.test.tsx` (new test): from `?path=local--1://Music/Album`,
    clicking `..` navigated to `?path=local--1%3A%2F%2FMusic` and fetched
    exactly `/browse?path=local--1%3A%2F%2FMusic` — no trailing separator.
    The responder 404s every unregistered path, so the old trailing-slash
    parent lands on the error Alert and the test fails (harness
    negative control).
  - `ProvidersTree.test.tsx` (new test, invariant 27): stub levels carry
    `..` rows with fake `path`/`provider` ("root"/"library" top,
    "wrong://nope"/"filesystem" deep); observed `expand ..` button absent
    (count 0), top-level `..` label click left the location at `/library`
    (no-op), and the nested `..` click navigated to
    `/providers/local--1?path=local--1%3A%2F%2F` — the computed parent, NOT
    the row's `wrong://nope` (the old code navigated to the row's values).
  - `ProvidersTree.test.tsx` (extended MA-down test): level Retry after
    flipping the stub to 200 → Alert gone (`queryByRole('alert')` null),
    Music + No Metadata rows rendered, exactly two `/browse` calls.
  - `App.test.tsx` (new test, F4): from `#/providers/local--1?path=…Music`,
    typed "Daft" (results rendered over the still-mounted hidden table),
    cleared → Midnight City visible again and the count of
    `/providers/local--1/browse` fetches UNCHANGED (1 before, during, and
    after; the old unmount/remount made it 2).
  - `e2e/browse.spec.ts` (both Ingress shapes, 14/14 green): `expand ..`
    count 0 in the lazy tree level; expanding Music then clicking its `..`
    label navigated the URL to `…/providers/local--1?path=local--1%3A%2F%2F`
    (computed parent) and the central table re-rendered Music + No Metadata.
  - NOT VERIFIED additions: none — no container criterion touched; the
    e2e ran against the harness's own build + mock MA as before.
