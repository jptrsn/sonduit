# Phase report — unit-04-playback-launch-ui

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
