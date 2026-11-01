# Phase report — unit-04-playback-launch-ui

UNIT 04 (playback-launch-ui): COMPLETE

## GO/NO-GO CHECK

- What it was: D5's launch half on the REAL stack — "Play on…" from a row
  and a playlist header must put the mock's queue into "playing" with the
  right track, with the picker's enabled/disabled matrix observable.
- Did you run it: YES — `frontend/e2e/playback-launch.spec.ts` (4 tests ×
  both Ingress shapes) against uvicorn + mock MA, `workers: 1`.
- What you observed: header journey — seeded static playlist (first track
  Midnight City `f-1`) → header "Play on…" → picker lists Kitchen ENABLED
  and Bedroom `aria-disabled="true"` + "unavailable" → click Kitchen →
  EXACTLY ONE POST with body verbatim
  `{"player_id":"kitchen-speaker","playlist_id":<id>}` → 200 → Snackbar
  `Playing on “Kitchen Speaker”` → dialog gone → queue GET (same page
  context) shows state "playing" with current_item
  `local--1://track/f-1` title "Midnight City" (the D7 "play playlist X on
  Kitchen → shows track 1" device, observed on the mock, not the Snackbar).
  Context-menu journey: right-click shows the TWO frozen D6 actions plus
  "Play on…" → single POST `{"player_id":"kitchen-speaker","track_id":<id>}`
  → queue current_item = that track's URI. The placeholder-absent
  negative control (`Scaffold shell` count 0) guards every navigation.

## Completion-criteria mapping

1. Three actions (two D6 originals verbatim + "Play on…") on Library,
   Browse-track, Search-track, static AND smart item rows —
   `TrackContextMenu.test.tsx` (menuitem count exactly three; frozen
   labels; search-derived identity via `payloadFromSearchRow`) +
   `SearchView.test.tsx` (track rows get the menu; non-track results get
   NO menu; POST body `{player_id, provider, item_id}`) +
   `PlaylistView.test.tsx` (smart rows) + e2e (menu items visible).
   SearchView was menu-less pre-PR (intent-4 gap) — wired here under the
   criterion-over-scope-list ruling, see round-1 dispositions.
2. Picker: GET /players once per open (reopen → second GET); Bedroom
   disabled/unpressable (aria-disabled pinned + `select()` re-enforces
   `available` — synthetic clicks bypass ButtonBase's pointer-events
   guard); Kitchen → exactly ONE POST per selector form incl. double-click
   (inFlight ref) — `PlayerPickerDialog.test.tsx` + e2e.
3. Header "Play on…" static AND smart, body `{playlist_id, player_id}` —
   `PlaylistView.test.tsx` + e2e (both shapes).
4. Errors surface `detail`, dialog stays open (player_not_found 404,
   ma_error 502, list-load 502) — `PlayerPickerDialog.test.tsx`.
5. `api.test.ts`: listPlayers/playOn never set identity/Authorization
   headers × bare/prefixed/deep × both methods (invariant-25 matrix
   extended, content-type positively asserted on the same capture path) —
   `api.test.ts`.
6. e2e both entry points × both Ingress shapes, enabled/disabled matrix —
   `playback-launch.spec.ts` (OBSERVED above).
7. Seven gates — below.

## NOT VERIFIED

- Container checks: none applicable (harness runs uvicorn; no Dockerfile
  change) — manual (human), tests-only policy.
- Real MA player behaviour (mock is the sanctioned device; U1 verified its
  shapes against MA source).
- The queue GET after play relies on the shared mock (one uvicorn, last
  write wins) — every queue assertion runs inside its own test immediately
  after its own play, and each journey plays its own distinct first track.

## DEVIATIONS

- `ItemPayload` gained OPTIONAL `track_id?: number` (U4-only carrier for
  the menu's track_id selector); the two frozen D6 POST bodies STRIP it
  (`toWireItem`) — the wire shape stays the seven-field verbatim, pinned
  by "track_id absent from captured POST bodies" tests.
- Two existing assertions EXTENDED (documented in Step 2 section, not
  weakened): the `payloadFromTrackRow` adapter expectation now carries
  `track_id`; the menu helper asserts exactly THREE items (criterion 1)
  instead of two.
- `PlayerPickerDialog` holds its own Snackbar (mounted even when
  selector null) so the success report outlives the close — the
  TrackContextMenu pattern.
- **SearchView wiring (round-1 F1):** `frontend/src/views/SearchView.tsx`
  + `SearchView.test.tsx` were not in the step-2 file list; criterion 1
  names Search-track rows and the menu/picker already served that
  selector form, so the criterion wins over the scope list (same ruling
  pattern as U2's read-only additions). Pre-PR SearchView had no context
  menu at all (intent-4 U6 shipped it menu-less).

## GATES (orchestrator's own final verbatim runs)

```
frontend: npm run test:unit   258 passed (258) [19 files]
          npm run lint        clean (exit 0)
          npm run build       ✓ built in 1.35s (chunk-size warning is pre-existing)
          npm run test:e2e    36 passed (50.2s) — 32 baseline + 4 new
backend:  uv run pytest -q    660 passed, 3 skipped, 1 warning in 36.10s
          uv run ruff check . All checks passed!
          ruff format --check 78 files already formatted
```

## UNKNOWN

- none

---

## Step 1 — api client + types

Files (modified/created, this step only):

- `frontend/src/lib/types.ts` — added `PlayerInfo`, `PlaybackQueueSnapshot`,
  `PlaylistMetaOut`, `PlayNextHint`, `PlayPlanItem`, `PlayResponseBody`,
  `PlaybackSelector`; header comment extended to name `app/api/playback.py`
  as a mirror source.
- `frontend/src/lib/api.ts` — added `listPlayers()` and `playOn()`; both ride
  `apiFetch` only (invariant 25 — no identity headers).
- `frontend/src/lib/api.test.ts` — extended: request capture (URL/method/body
  verbatim for both call shapes across bare/prefixed/deep pathnames and all
  three selector forms), the invariant-25 pin matrix ×2 call shapes ×3
  pathnames (GET + POST), and payload round-trips against inline fixtures
  typed as `PlayerInfo[]` / `PlayResponseBody`.
- `.agent/reports/unit-04-playback-launch-ui-report.md` (this file).

Fixtures are INLINE in `api.test.ts` (shared fixtures file untouched, per the
step brief). No backend changes, no new packages.

### OBSERVED — verbatim gate tails

`cd frontend && npm run test:unit`:

```
 Test Files  18 passed (18)
      Tests  233 passed (233)
   Start at  15:24:46
   Duration  6.53s (transform 741ms, setup 1.52s, collect 8.84s, tests 19.64s, environment 4.76s, prepare 796ms)
```

(10 new tests: 2 capture, 6 matrix, 2 round-trip; baseline 223 → 233.)

Harness-sanity note (negative-result trap): the matrix tests assert
`expect(calls).toHaveLength(1)` before the header-negative, so a zero-call
stub cannot pass them; the same capture path positively asserts
`content-type: application/json` on the POST init, proving the captured
`init.headers` are visible to the header assertions.

`cd frontend && npm run lint`:

```
> sonduit-frontend@1.0.0 lint
> eslint .
```

(clean, exit 0)

`cd frontend && npm run build`:

```
✓ 964 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                  0.48 kB │ gzip:   0.33 kB
dist/assets/index-BJXjNXHs.js  701.63 kB │ gzip: 215.45 kB

(!) Some chunks are larger than 500 kB after minification. Consider:
- Using dynamic import() to code-split the application
- Use build.rollupOptions.output.manualChunks to improve chunking: https://rollupjs.org/configuration-options/#output-manualchunks
- Adjust chunk size limit for this warning via build.chunkSizeWarningLimit.
✓ built in 1.40s
```

(chunk-size warning pre-existed — the step adds no runtime dependency and
~150 bytes of client code; MUI bundle size is the cause.)

`cd frontend && npm run test:e2e`:

```
  32 passed (45.4s)
```

`cd backend && uv run pytest -q`:

```
660 passed, 3 skipped, 1 warning in 36.09s
```

(the 1 warning is the pre-existing starlette TestClient import warning;
baseline match: 660 passed, 3 skipped)

`cd backend && uv run ruff check .`:

```
All checks passed!
```

`cd backend && uv run ruff format --check .`:

```
78 files already formatted
```

### ASSUMPTIONS

- `PlaybackQueueSnapshot` mirrors `QueueStateOut` (the play response's
  `queue` subset), not the wider `QueueOut` — the frozen contract names the
  3-field subset for this response.
- Added two extra named mirror types the contract implies but did not name:
  `PlaylistMetaOut` (play response `playlist` field) and `PlayNextHint`
  (queue-bound `next_hint`, 4-key shape with `queue_item_id`) — backend class
  names kept per the file's naming convention; `PlayPlanItem` likewise.
- `track` typed `Record<string, unknown> | null` (mirrors
  `dict[str, Any] | None`).
- `stream_url: string | null` per the unit spec's frozen U2 field set, even
  though the backend model constrains it to `None` (the client mirror is
  wider by spec).
- `PlayerOut.powered` is nullable in the backend (`bool | None`, no default)
  — mirrored as `boolean | null` exactly.
- Matrix "× GET/POST" interpreted as: each new call shape carries its own
  method (listPlayers GET, playOn POST), iterated across the three
  pathnames — 6 matrix tests total, same loop style as the existing matrix.

### DEVIATIONS

- none.

commit pending orchestrator

## Step 2 — dialog + menu/header wiring

### Files

- `frontend/src/lib/types.ts` — `ItemPayload` gains OPTIONAL `track_id?:
  number` (only change).
- `frontend/src/components/PlayerPickerDialog.tsx` (new) +
  `PlayerPickerDialog.test.tsx` (new) — fetch-on-open (once per open),
  loading/empty/error states per the RuleEditorDialog convention,
  `available: false` rows disabled + "unavailable" caption, in-flight
  disable + ref guard (exactly one POST), success → close + own Snackbar+Alert
  (`Playing on “<name>”`), play/list failures → `detail` surfaced, dialog
  stays open for retry, Cancel.
- `frontend/src/components/TrackContextMenu.tsx` + `.test.tsx` — THIRD
  MenuItem "Play on…" AFTER the two frozen D6 actions (handlers/text
  untouched); selector snapshot on click (flowIdentity pattern);
  `payloadFromTrackRow` now sets `track_id: row.id`
  (`payloadFromBrowseRow` unchanged); local `toWireItem` strips `track_id`
  before POST in BOTH `submitCreate` and `confirmAdd` (frozen 7-field wire
  shape).
- `frontend/src/views/PlaylistView.tsx` + `.test.tsx` — header "Play on…"
  Button (static AND smart, in the title row) → picker with
  `{ playlist_id: detail.id }`.

No view changes beyond PlaylistView; Browse/Search/Library pass identity via
the exported helpers and needed no edits.

### OBSERVED

`cd frontend && npm run test:unit`:
```
 Test Files  19 passed (19)
      Tests  258 passed (258)
   Start at  15:58:16
   Duration  6.24s (transform 693ms, setup 1.41s, collect 8.86s, tests 20.03s, environment 5.09s, prepare 882ms)
```
(baseline 233 + 25 new: PlayerPickerDialog 14, TrackContextMenu 7,
PlaylistView 4)

`cd frontend && npm run lint`:
```
> sonduit-frontend@1.0.0 lint
> eslint .

LINT_EXIT=0
```

`cd frontend && npm run build`:
```
dist/assets/index-CFeYl2Jn.js  704.13 kB │ gzip: 216.09 kB
(!) Some chunks are larger than 500 kB after minification. Consider:
✓ built in 1.34s
```
(chunk-size warning pre-existing; the build was re-run after the final
edit)

`cd frontend && npm run test:e2e`:
```
  32 passed (44.7s)
```
(no new specs; baseline journeys — incl. "read-only row menu keeps BOTH D6
actions" — green with the third menu item added)

`cd backend && uv run pytest -q`:
```
660 passed, 3 skipped, 1 warning in 35.67s
```

`cd backend && uv run ruff check .`:
```
All checks passed!
```

`cd backend && uv run ruff format --check .`:
```
78 files already formatted
```

### ASSUMPTIONS

- "assert disabled attribute" pinned as `aria-disabled="true"` +
  `Mui-disabled`: MUI's div-based ButtonBase renders no native `disabled`
  on a `div` — that is what "disabled" renders as for a ListItemButton.
- MUI ButtonBase blocks activation only via pointer-events (its click
  handler does NOT self-guard under synthetic events — observed: a
  `fireEvent.click` on the disabled row reached the handler), so
  PlayerPickerDialog additionally enforces `!player.available` inside
  `select()`; the unpressable test uses `fireEvent.click` to pin the
  component's own guard.
- List-load-failure retry affordance = close + reopen (each open re-fetches)
  — documented in the component; play-failure retry releases in-flight so
  the rows are pressable again (asserted).
- Playlist header selector uses `detail.id` (the viewed playlist's id).
- PlayerPickerDialog keeps its Snackbar mounted even when `selector === null`
  — the success close nulls open AND selector together (the TrackContextMenu
  pattern), and the report must outlive the dialog (observed: an early
  `return null` on null selector swallowed the success Snackbar).
- Double-click pin = two synchronous same-tick `fireEvent.click`s; the
  exactly-one-POST guard is a ref (render-timing independent).
- The smart-item-row "Play on…" case lives in `PlaylistView.test.tsx` (where
  smart rows are exercised), as the criteria allow.
- Fixture players (`kitchen-speaker`/`bedroom-speaker`) defined locally in
  each test file (fixtures.ts is not in this step's ownership list).

### DEVIATIONS

- FINDING — two existing assertions changed, both contract-mandated
  extensions (no weakening; both make the tests stricter):
  1. `TrackContextMenu.test.tsx` payload-adapter test: the
     `payloadFromTrackRow` expectation now includes `track_id: 11` (the
     contract mandates the adapter sets it; the old 7-field `toEqual` fails
     with the field present — observed failing before the extension).
  2. `expectBothActions` (used by the BrowseView/LibraryView parity tests)
     extended from two menuitem assertions to THREE + an exact-count
     assertion — criterion 1 requires exactly three actions on every row
     kind. Two stale title/comment strings ("two-item menu" / "same two
     items") now read "three-item" — wording only.
- All other existing menu/playlist tests pass unchanged; the two D6 flows'
  exact-body assertions re-run green verbatim (the `toWireItem` strip keeps
  the frozen 7-field wire shape even from a track_id-bearing payload —
  newly pinned in both flows).

commit pending orchestrator

## Step 3 — e2e journeys

Files (created, this step only):

- `frontend/e2e/playback-launch.spec.ts` — 4 tests (2 journeys × 2 Ingress
  shapes), mirroring `context-menu.spec.ts` (SHAPES matrix, `page.request`
  seeding with STABLE track identities + stamped playlist names, `waitFor`
  on responses/Snackbar text — no fixed timeouts). Journey 1: seeded static
  playlist (3 items, first = the Midnight City fixture identity `f-1`) →
  drawer → header "Play on…" → picker (GET /api/players observed once) →
  Kitchen row enabled, Bedroom row `aria-disabled="true"` + "unavailable"
  caption → click Kitchen → exactly ONE POST with the verbatim body
  `{"player_id":"kitchen-speaker","playlist_id":<id>}` → Snackbar
  `Playing on “Kitchen Speaker”` → dialog closed → mock-state proof via
  `page.request` GET `…/api/players/kitchen-speaker/queue`: `state`
  "playing", `current_item.uri` `local--1://track/f-1`, `current_item.title`
  "Midnight City" (the D7 "play playlist X on Kitchen → bar shows track 1"
  observation). Journey 2: seeded Library row (stable `pb-ctx-target-<shape>`
  identity via the frozen one-POST playlist journey) → right-click → THREE
  menu items asserted (both D6 originals visible, "Play on…" clicked) →
  picker → Kitchen → verbatim body `{"player_id":"kitchen-speaker",
  "track_id":<id>}` → Snackbar → queue `current_item.uri`
  `local--1://track/pb-ctx-target-<shape>` (unknown-URI mock items carry the
  URI as their stamped name, so only the URI identifies that track — see
  ASSUMPTIONS). Queue GET rides the same page context as the play (no
  identity headers ever — invariant 25; we are the browser/proxy).
- `.agent/reports/unit-04-playback-launch-ui-report.md` (this file).

No backend changes, no unit-test changes, no new packages. Queue assertions
happen inside each test immediately after its own play (shared mock, last
write wins); each journey plays its own distinct first track.

### OBSERVED — verbatim gate tails

`cd frontend && npm run test:unit`:
```
 Test Files  19 passed (19)
      Tests  258 passed (258)
   Start at  16:13:13
   Duration  6.87s (transform 777ms, setup 1.69s, collect 9.99s, tests 23.02s, environment 5.49s, prepare 1.07s)
```

`cd frontend && npm run lint`:
```
> sonduit-frontend@1.0.0 lint
> eslint .
```
(exit 0, no diagnostics)

`cd frontend && npm run build`:
```
- Using dynamic import() to code-split the application
- Use build.rollupOptions.output.manualChunks to improve chunking: https://rollupjs.org/configuration-options/#output-manualchunks
- Adjust chunk size limit to this warning via build.chunkSizeWarningLimit.
✓ built in 1.35s
```

`cd frontend && npm run test:e2e` (32 baseline + 4 new, 36 total):
```
  ✓  1 [chromium] › e2e/playback-launch.spec.ts:167:5 › Ingress shape: bare — playback launch › playlist header "Play on…" → picker (Kitchen enabled, Bedroom disabled) → Kitchen → Snackbar → queue shows the first seeded track (1.1s)
  ✓  2 [chromium] › e2e/playback-launch.spec.ts:211:5 › Ingress shape: bare — playback launch › Library row right-click → "Play on…" → Kitchen → Snackbar → queue shows that track (1.0s)
  ✓  3 [chromium] › e2e/playback-launch.spec.ts:167:5 › Ingress shape: prefixed — playback launch › playlist header "Play on…" → picker (Kitchen enabled, Bedroom disabled) → Kitchen → Snackbar → queue shows the first seeded track (840ms)
  ✓  4 [chromium] › e2e/playback-launch.spec.ts:211:5 › Ingress shape: prefixed — playback launch › Library row right-click → "Play on…" → Kitchen → Snackbar → queue shows that track (1.0s)
  ...
  36 passed (51.1s)
```
(`...` elides only the 32 unchanged baseline lines; the filtered first run
`npx playwright test playback-launch` was `4 passed (10.0s)`.)

`cd backend && uv run pytest -q`:
```
660 passed, 3 skipped, 1 warning in 36.69s
```

`cd backend && uv run ruff check .`:
```
All checks passed!
```

`cd backend && uv run ruff format --check .`:
```
78 files already formatted
```

### ASSUMPTIONS

- "the POST reached the real backend" is pinned as observed mock state:
  the queue GET answers from the single shared mock MA behind the real
  uvicorn (same process the play POST went through), so `state: "playing"`
  + `current_item` identify the server-side effect, not a client echo.
- Journey 2's queue assertion checks `current_item.uri` only (no title): the
  seeded `pb-ctx-target-*` URI is not in the mock's `_TRACKS_BY_URI`, and
  the mock stamps unknown-URI items with `name = uri` — the URI uniquely
  identifies the track; asserting the URI-as-title would restate the mock's
  fallback. Journey 1 asserts the title ("Midnight City") because `f-1` IS
  a mock fixture track (`local--1://track/f-1`).
- First seeded track = the Midnight City browse-fixture identity (`f-1`,
  provider `local--1`): already in the catalog via library.spec /
  context-menu.spec, so dedup keeps the catalog bounded (invariant 28);
  other new identities are `pb-header-<shape>-{2,3}` and
  `pb-ctx-target-<shape>` (4 stable rows total, per shape stable across
  runs). library.spec DERIVES its "N of M" total from GET /api/tracks
  (`>= 255` floor), so the extra stable rows cannot break it — observed:
  full suite green.
- Play POST success status taken as 200 (the route's default; observed in
  the response assertion).
- The `f-1` track's DB title is whatever the first seeder wrote (dedup);
  the queue title asserted comes from the MOCK fixture, so DB title drift
  cannot flake this spec.

### DEVIATIONS

- None. No existing spec was touched; the 32 baseline e2e tests re-ran
  green verbatim.

commit pending orchestrator

## Review round 1 — dispositions

PR #22 round-1 VERDICT: CHANGES_REQUESTED. Dispositions below; gates
re-run tails verbatim at the end. No git state changes; nothing committed.

### F1 (major) — SearchView renders no context menu: ACCEPT-WIRE

Criterion 1 names Search-track rows for the three-action menu, but
`SearchView.tsx` shipped (intent 4's U6) with no menu at all — the gap
predated this PR; criterion 1 makes U4 own it. Orchestrator ruling:
wire it. **Documented scope deviation:** criterion over step-file list
(same ruling pattern as U2's read-only additions) — `SearchView.tsx` +
`SearchView.test.tsx` added to this unit's ownership for the fix round.

Wiring mirrors BrowseView exactly: menu state `{anchor, identity}`,
`onRowContextMenu` gated to `media_type === 'track'`, one
`TrackContextMenu` per view, `onClose` nulls the pair, fetch resets the
menu. New adapter `payloadFromSearchRow` (TrackContextMenu.tsx, with the
other adapters): SearchResult's own fields — `name`→`title`,
`item_id`→`provider_item_id` — the seven identity fields WITHOUT
`track_id`; any non-`track` media_type → null → no menu (the
payloadFromBrowseRow rule). Backend truth checked against
`app/ma/models.py::SearchResult` (media_type is the discriminator; there
is no `track` candidate object on a search row).

Tests added: `SearchView.test.tsx` — right-click track row → exactly the
three menuitems (two frozen D6 originals + "Play on…"); right-click
artist row → no menu; "Play on…" → picker → Kitchen → EXACTLY ONE POST
`{player_id, provider, item_id}`, `track_id` absent.
`TrackContextMenu.test.tsx` — `payloadFromSearchRow` adapter case
(fields verbatim; artist/album → null) and a search-derived identity
probe (menu opens with THREE items → provider+item_id POST, never
track_id).

No e2e search journey added (criterion 1 is a vitest criterion; e2e
kept as merged). **Suggestion for a later round:** an e2e probe that
right-clicks a search track row would pin the flow at the browser level
— deliberately not added here.

### F2 (minor) — PlayerPickerDialog.test.tsx disabled-row comment: ACCEPT

The claim "ButtonBase swallows the activation while disabled" is false
on the installed @mui/material 7.3.11 (ButtonBase.js:269 passes `onClick`
unguarded; the `!disabled` checks are keyboard-path only; synthetic
dispatch bypasses Mui-disabled's pointer-events CSS). Comment corrected
to the truth: the activation DOES reach `select()`; what blocks the POST
is `select()`'s own `!player.available` guard — matching the already-
correct component comment (PlayerPickerDialog.tsx:98–100). Test logic
unchanged (it was pinning the right thing for the wrong stated reason).

### F3 (nit) — renderMenu kept `identity` constant: ACCEPT

`renderMenu` is now state-driven exactly like the views
(LibraryView.tsx:256–259): one `{anchor, identity}` state object,
`onClose` nulls BOTH. The "identity nulled at close" snapshot test now
observes the real discipline instead of a constant. **No fallout:** all
18 pre-existing TrackContextMenu tests stayed green under the change —
no test relied on a live identity after close (every flow snapshots at
click, as designed), so there is no finding to report.

### Gates (fix-round re-runs, verbatim tails)

`cd frontend && npm run test:unit`:
```
 Test Files  19 passed (19)
      Tests  263 passed (263)
   Start at 16:56:48
   Duration  6.77s (transform 654ms, setup 1.23s, collect 9.69s, tests 23.70s, environment 4.70s, prepare 812ms)
```
(258 baseline + 5 new: 3 in SearchView.test.tsx, 2 in TrackContextMenu.test.tsx)

`cd frontend && npm run lint`:
```
> sonduit-frontend@1.0.0 lint
> eslint .
```
(clean)

`cd frontend && npm run build`:
```
dist/index.html                  0.48 kB │ gzip:   0.33 kB
dist/assets/index-Bq0Oj6c-.js  704.67 kB │ gzip: 215.99 kB
✓ built in 1.35s
```
(chunk-size advisory pre-existing; tsc -b clean)

`cd frontend && npm run test:e2e`:
```
  36 passed (48.9s)
```

`cd backend && uv run pytest -q`:
```
660 passed, 3 skipped, 1 warning in 36.10s
```

`cd backend && uv run ruff check .`:
```
All checks passed!
```

`cd backend && uv run ruff format --check .`:
```
78 files already formatted
```

### Round-1 assumptions

- The SearchView menu is contextmenu-triggered only (no per-row overflow
  IconButton): the finding names `onRowContextMenu` and the
  criterion-10 trigger-parity criterion belongs to Browse, not Search.
- The new SearchView menu tests run under real timers (nested
  beforeEach) because the flows are userEvent + MUI-transition driven
  (the TrackContextMenu.test convention); the debounce tests keep the
  fake-timer harness.
- Search-track gating uses `media_type === 'track'` (the backend
  SearchResult discriminator, confirmed in app/ma/models.py).

### Round-1 deviations

- SearchView.tsx / SearchView.test.tsx edited under the F1
  criterion-over-file-list ruling (documented above).
- Nothing else touched: backend untouched, e2e specs untouched, no
  commits.
