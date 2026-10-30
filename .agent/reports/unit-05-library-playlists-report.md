# Phase report — unit-05-library-playlists

UNIT 05 (library-playlists): COMPLETE (merged-pending: branch built, gates green, PR pending)

Run mode: attended pipeline continuation (user authorized the established
flow, 2026-10-30). Build steps delegated to fresh-context subagents
(pipeline per-build-step shape, serial per invariant 1); orchestrator owned
contracts, integration fixes, gate re-runs, and this report.

GO/NO-GO CHECK
  What it was: unit-05's 10 completion criteria (star widget, Library
    pagination/search, drawer CRUD, items view, D6 context-menu flows)
    observed via vitest + Playwright e2e against the real stack, both
    Ingress shapes.
  Did you run it: YES — all seven gates re-run by the orchestrator (GATES);
    criteria mapped in OBSERVED.
  What you observed: see OBSERVED.

OBSERVED — actions and results (per step; orchestrator re-ran every gate)
  S1 RatingStars (vitest): table-driven 0→0/10→0.5/20→1/40→2/70→3.5/100→5
    asserted on the REAL MUI v7 attributes (radio checked/value;
    readOnly renders role=img label) — mutation control (wrong divisor)
    failed 9/11 tests; 3.5 click → exactly one PUT `/api/tracks/7/rating`
    body `{"rating":70}`; 404 track_not_found → revert + Snackbar with the
    structured detail; 422 → generic line. (criterion 1)
  S2 LibraryView (vitest): initial render exactly one
    `/api/tracks?limit=200&offset=0`; onApproachBottom → `offset=200`;
    250-stub stops at 2 fetches; header "200 of 250"→"250 of 250";
    debounced q resets cursor (`offset=0&q=Track%201`, total refreshes).
    (criterion 3) e2e both shapes: POST 250 items → "200 of 250", scroll →
    "250 of 250", search filters every windowed row. (criterion 4)
  S2/e2e rating persistence: rate first row 3.5 → PUT `{"rating":70}` →
    reload → row still 3.5 (user_ratings read back through GET /api/tracks).
    (criterion 2 — the e2e half deferred by S2's brief, built in S3)
  S3 PlaylistsDrawer (vitest + e2e both shapes): blank name → Create
    disabled, ZERO POSTs; valid → one POST `{"name":…,"is_smart":false}` +
    refetch; rename PATCH + refetch; delete confirm → 204 + refetch;
    failed POST → Snackbar, no refetch; `sonduit:playlists-changed` →
    refetch; entries show name + track_count; smart New = disabled
    placeholder "Rule editor lands in unit-06". (criterion 5)
  S4 PlaylistView (vitest + e2e): 3 items render 1,2,3 dense; Remove
    middle → DELETE + refetch → survivors 1,2, DOM agrees after
    navigate-away-and-back (server re-densify OBSERVED); Move down → PATCH
    `{"track_id":…,"position":1}` → response list replaces rows with NO
    extra GET; edges disabled; 404 playlist_not_found Alert; failed PATCH →
    Snackbar, rows unchanged; smart = read-only (no item actions, readOnly
    stars, zero non-GET calls). (criterion 6)
  S5 TrackContextMenu (vitest + e2e both shapes): right-click Midnight City
    → both D6 actions; "New playlist with this track" = EXACTLY one
    POST /playlists (request-listener count 1), track_count 1 in drawer →
    open → Midnight City row (M83, album, 4:05, artwork-placeholder) →
    FRESH Library contains "Midnight City" — trigger-(a) lazy indexing
    observed through the single POST, Library list as the only observation.
    (criterion 7) Add-to: dialog lists ONLY static (smart playlist created
    via API — radio count 0); one POST items; reopen shows the track
    exactly once; repeat add → track_count unchanged (server idempotency).
    (criterion 8) Overflow/right-click open the SAME menu (criterion 9 —
    vitest parity on Browse+Library probes); browse folder/non-track rows
    open nothing. (criterion 10)

NOT VERIFIED
  - Real MA (e2e runs the standalone mock; browse-track identities are
    fixture snapshots — invariant 18).
  - Container checks: none in this unit (tests-only policy; nothing new
    deferred beyond the standing U3 Dockerfile-stage item).
  - Virtualized long-list rendering perf (NFR-2 at true scale) — 250-row
    e2e exercises the paging path, not perf.

DEVIATIONS
  - S2 retired the U3 "Library placeholder" assertions (authorized), and
    the same retirement rippled into `search.spec.ts` (clear-return now
    asserts the real Library: `library search` field + /\d+ of \d+/) — the
    break was reported by S3 and fixed by the orchestrator.
  - S3: smart playlist entries get Rename+Delete overflow (backend accepts
    both for both kinds); no rules-editing affordance. Failed mutations
    keep their dialog open.
  - S4: 404-detail Alert has no Retry (contract names Alert+type);
    seam dispatch on membership-changing mutations only (Remove yes, Move
    no) — pinned both ways in vitest. Move also REPLACES rows from the
    PATCH response instead of the spec's "refetch" (the backend returns
    the full re-densified membership — atomic, no race with a concurrent
    seam broadcast; pinned by the vitest no-extra-GET assertion AND the
    e2e navigate-away-and-back server-truth check; framed explicitly here
    per review round 1).
  - S5 (forced, honest): `LibraryView.test.tsx` placeholder-menu
    assertions updated + `view()` wrapped in MemoryRouter (TrackContextMenu
    useNavigate); `library.spec.ts` exact totals 250→253 — criterion-7's
    spec indexes 3 stable catalog rows earlier (alphabetical, shared DB):
    library.spec now pre-seeds those same identities itself so totals are
    exact both in isolation and in-suite. A failing test was a finding,
    adjusted WITH this note per the verification protocol.
  - S5 found+fixed a real bug mid-build: dialog submit no-oped because
    views nulled anchor/identity on menu-close before submit — fixed with a
    flow-identity snapshot, pinned by a new regression test.
  - S5: "navigation offer" implemented as the success Snackbar's "Open"
    action (not auto-navigation); add-to success Snackbar has no nav action.
  - e2e DB is shared across specs (workers: 1): all seeding uses stable
    track identities + per-run-stamped playlist names.
  - Orphaned U3 `SmartPlaylistsView.tsx`/`StaticPlaylistsView.tsx` deleted
    by the orchestrator (unreferenced after S3's route removal).

GATES (orchestrator's own final verbatim runs)
  cd backend && uv run pytest -q:             546 passed, 3 skipped, 1 warning (re-run at S1; backend untouched since)
  cd backend && uv run ruff check .:          All checks passed! (S1 re-run; backend untouched)
  cd backend && uv run ruff format --check .: 67 files already formatted
  cd frontend && npm run test:unit:           Test Files 15 passed; Tests 116 passed
  cd frontend && npm run lint:                eslint . — clean
  cd frontend && npm run build:               tsc -b && vite build ✓ (chunk-size advisory)
  cd frontend && npm run test:e2e:            28 passed (30.7s) [chromium, both shapes, workers:1]

UNKNOWN
  - none (the S3 search.spec substring break and S5 submit-no-op bug were
    both diagnosed, fixed, and pinned).

ASSUMPTIONS (consolidated, key ones)
  - MUI clear (onChange null) = rating 0 (the API's unrated value).
  - Smart playlist item rows: read-only item actions; the D6 context menu
    on smart rows is gated (review round 1) to "New playlist with this
    track" only — `allowAddTo={!isSmart}`, per the unit spec's "no 'Add
    to' beyond the context menu's new-playlist action" — pinned by a
    TrackContextMenu.test case.
  - drawer selection highlight reads window.location.hash (step-3
    convention; useParams works in the routed view regardless).
  - track_count rendered "N track(s)"; generic 422 Snackbar line.
  - "Same menu" = same component/items/handlers opened by either trigger.

BLOCKERS
  - None touched (B1/B2 unrelated; not re-reported).

## Steps
  S1 RatingStars (delegated): 0b25f97 — criterion 1.
  S2 LibraryView (delegated): 1e6d4f9 — criteria 3–4 (+ App.test/app-shell
    placeholder retirement).
  S3 PlaylistsDrawer (delegated, incl. S3+orchestrator integration fixes):
    3361d73 — criterion 5 + criterion 2 e2e.
  S4 PlaylistView (delegated): 2fef133 — criterion 6.
  S5 TrackContextMenu (delegated): 71ef98e — criteria 7–10.
  Review round 1 (fresh-context reviewer, CHANGES_REQUESTED: 1 Important —
  reuse-server seed drift in library.spec/playlists.spec; 4 Minor — clear-
  to-0 unpinned, smart-row Add-to gate, move-refetch disclosure, offset
  dedupe): all five fixed in the accompanying fix(frontend) commit —
  derived totals + stable seeds (invariant 28), RatingStars {"rating":0}
  case, allowAddTo={!isSmart} per spec, this report's DEVIATIONS/
  ASSUMPTIONS lines, append dedupe by id + pin. e2e verified on a FRESH
  launcher AND a REUSED server (the exact failure mode the reviewer
  named).
