# Phase report — unit-05-now-playing-bar

UNIT 05 (now-playing-bar): COMPLETE

## GO/NO-GO CHECK

- What it was: D5's observation device on the REAL stack — after a
  launch, the bar must SHOW what the mock is playing and the three
  whitelisted controls must move the MOCK's state, observed through
  sonduit (not bar text), with polling on sonduit only.
- Did you run it: YES — `frontend/e2e/now-playing.spec.ts` (2 journeys ×
  both Ingress shapes), uvicorn + mock MA, `workers: 1`.
- What you observed: launch on Kitchen → bar appears with mock-stamped
  "Midnight City"/"M83" (never the seeded titles for items 2/3 — proof
  the stamp is the mock's) + the mount poll GET observed on the wire →
  Next (synced on a poll tick first) → bar "Get Lucky"/"Daft Punk" AND
  queue GET shows `current_index 1`, `current_item qi-2` on
  `spotify--s://track/T1` (the D1(a)/D7 claim) → Play/Pause → icon flips
  `Pause→Play` AND mock `state "paused"` → RELOAD → bar ABSENT while the
  mock still plays (the chosen honest pin: module singleton, no
  persistence; the bar's earlier visibility is the harness-can-see
  control) → relaunch → bar back on track 1 (`playing`, index 0 —
  replace semantics).

## Completion-criteria mapping

1. Polling (fake timers): one per 5000 ms while visible (4999/+1
   boundary), none hidden, immediate on mount and hidden→visible return,
   no overlapping in-flight, unmount clears, `POLL_INTERVAL_MS === 5000`
   imported — `useQueuePoll.test.ts` (9 tests).
2. Bar renders title/artist + Artwork (null → its own fallback), IDLE/
   null item → absent, playing→Pause / paused→Play — `NowPlayingBar.test.tsx`.
3. Controls POST only the three `/cmd/*` URLs (spy: URL set ⊆ whitelist,
   each hit), render from the POST RESPONSE (different-title response
   demonstrably replaces), error → inline Alert + Retry, controls
   disabled — same file.
4. e2e both shapes — `now-playing.spec.ts` (OBSERVED above).
5. invariant-25 matrix extended for `getQueue`/`playerCmd` × three
   pathnames (encoded playerId captured) — `api.test.ts`.
6. No `sonduit:*` in bar/hook — REAL assertion: `?raw` source read in
   the vitest file (no `sonduit:`/`dispatchEvent`/`window` listener/
   `CustomEvent` in code); `playbackSession` uses module callbacks only
   (invariant 28 — the spec-sanctioned ONE coupling).
7. Seven gates — below.

## NOT VERIFIED

- Container checks: none applicable (harness uvicorn) — manual (human),
  tests-only policy.
- Real MA transport semantics (mock is the sanctioned device; U1
  verified its shapes against MA source; `next`-at-end clamping is
  mock-defined).

## DEVIATIONS

- `next_item` mirrors the BACKEND's 3-field `QueueNextItem` (finding
  recorded in Step 1: the unit file's frozen paragraph reads looser;
  backend truth + its pinning test win; spec not edited).
- Session singleton is a module store with internal subscriber callbacks
  (NOT a window CustomEvent channel) — the ONE coupling the unit spec
  sanctions; no persistence (the reload pin).
- Last-good poll snapshot kept while an error is active (error =
  staleness marker); with an error and no snapshot the bar shows Alert +
  Retry + disabled controls (the disabled controls must exist to be
  disabled; no playback claim is made — never-lies preserved).
- Main content gets bottom padding while a session exists (fixed bar
  cannot hide rows); preventive, no pre-existing e2e changed.

## GATES (orchestrator's own final verbatim runs, after round-1 fixes)

```
frontend: npm run test:unit   305 passed (305) [22 files]
          npm run lint        exit 0 (clean)
          npm run build       ✓ built in 1.84s (chunk advisory pre-existing)
          npm run test:e2e    38 passed (1.4m) — 36 baseline + 2 new
backend:  uv run pytest -q    660 passed, 3 skipped, 1 warning in 38.21s
          uv run ruff check . All checks passed!
          ruff format --check 78 files already formatted
```

## UNKNOWN

- none

---

## Step 1 — api + poll hook

Build Step 1 of 3: api client (`getQueue`/`playerCmd`) + invariant-25
matrix extension + `useQueuePoll` fake-timer suite. No App/Bar (Step 2).

### Files

- `frontend/src/lib/types.ts` — added `QueueCurrentItem` (5-field mirror of
  app/api/playback.py QueueCurrentItem), `QueueNextItem` (3-field mirror of
  QueueNextItem), `QueueSnapshotMirror` (6-key mirror of QueueOut),
  `PlayerCommand` union (`'play_pause' | 'next' | 'previous'`).
- `frontend/src/lib/api.ts` — `getQueue(playerId)` (GET
  `/players/{encoded}/queue`), `playerCmd(playerId, action)` (POST
  `/players/{encoded}/cmd/{action}`, NO body); both ride `apiFetch`.
- `frontend/src/lib/api.test.ts` — U5 fixtures (`QUEUE_PLAYING_FIXTURE`,
  `QUEUE_IDLE_FIXTURE`, typed against the mirror), request capture (3
  pathnames × getQueue; all three cmd actions verbatim, bodiless, under
  the prefix), invariant-25 matrix (3 pathnames × 2 new shapes = 6),
  payload round-trips incl. exact key sets (next_item = 3 keys pinned).
- `frontend/src/lib/useQueuePoll.ts` — new. `POLL_INTERVAL_MS = 5000`
  exported; `useQueuePoll(playerId: string | null)` → `{ snapshot, error,
  retry }`; header comment carries the invariant-28 (no `sonduit:*`) pin.
- `frontend/src/lib/useQueuePoll.test.ts` — new. 9 fake-timer tests.

### OBSERVED (seven gates, tails verbatim)

1. `cd frontend && npm run test:unit` (263 baseline + 19 new = 282):

```
 Test Files  20 passed (20)
      Tests  282 passed (282)
   Start at 17:41:28
   Duration  6.26s (transform 736ms, setup 1.26s, collect 8.43s, tests 22.14s, environment 4.88s, prepare 873ms)
```

2. `cd frontend && npm run lint`:

```
> sonduit-frontend@1.0.0 lint

> eslint .
```

3. `cd frontend && npm run build`:

```
dist/index.html                  0.48 kB │ gzip:   0.33 kB
dist/assets/index-Bq0Oj6c-.js  704.67 kB │ gzip: 215.99 kB

(!) Some chunks are larger than 500 kB after minification. Consider:
- Using dynamic import() to code-split the application
- Use build.rollupOptions.output.manualChunks to improve chunking: https://rollupjs.org/configuration-options/#output-manualchunks
- Adjust chunk size limit for this warning via build.chunkSizeWarningLimit.
✓ built in 1.26s
```

(chunk-size warning pre-existing; identical on the baseline.)

4. `cd frontend && npm run test:e2e`:

```
  ✓  36 [chromium] › e2e/smart.spec.ts:381:5 › Ingress shape: prefixed — smart playlists › the field Select equals the live rule-fields catalog (11 fields, last_skipped in, mb_track_id out; limit min/max = live bounds) (433ms)

  36 passed (48.6s)
```

5. `cd backend && uv run pytest -q`:

```
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
660 passed, 3 skipped, 1 warning in 35.80s
```

6. `cd backend && uv run ruff check .`:

```
All checks passed!
```

7. `cd backend && uv run ruff format --check .`:

```
78 files already formatted
```

### ASSUMPTIONS

- **next_item is the 3-field subset, not the spec paragraph's shape.** The
  unit file's frozen-contracts paragraph writes `next_item: {...}` right
  after the 5-field `current_item`, implying the same shape; the BACKEND
  truth (app/api/playback.py `QueueNextItem` — `queue_item_id`, `uri`,
  `title` only) plus backend/tests/test_playback_api.py:489
  (`set(after["next_item"]) == {"queue_item_id", "uri", "title"}`) pin 3
  wire fields. Mirrored the backend field-for-field (the step's own
  controlling instruction). FINDING: the spec paragraph has drifted — not
  edited (spec changes are not code changes); flagged for the orchestrator.
- `playerCmd` sends NO body: the U2 route
  (`post_player_cmd(request, player_id, action: PlayerCmd)`) takes only
  path parameters, so none is sent and no content-type header is set
  (pinned by the capture test).
- Last-good snapshot semantics (hook's own call, per the step brief):
  `snapshot` is the last SUCCESSFUL poll and is KEPT while `error` is
  active — it was a true observation of the recent past; `error` is the
  staleness marker the bar renders (Alert + Retry, controls disabled).
  A success clears `error`. Documented in the hook header; pinned by the
  error-semantics test.
- In-flight guard is per-player: ticks landing mid-flight for the SAME
  player skip (no pile-up), but a `playerId` CHANGE is an intentional
  fetch that is not blocked by the superseded player's in-flight request —
  its late response is discarded (activeId guard), so the bar never paints
  the wrong player (pinned by the stale-discard test).
- `playerId === null` clears `snapshot`/`error` (nothing to show) and
  issues nothing.
- `error` is typed `Error | null`; `getQueue` failures surface as
  `ApiError` (extends Error) — pinned via the ma502 fixture.
- jsdom visibility control: `Object.defineProperty(document,
  'visibilityState', { configurable: true, get })` + `visibilitychange`
  dispatch inside `act`; the own property is deleted in `afterEach` to
  restore jsdom's getter.
- `POLL_INTERVAL_MS` is pinned two ways: the equality test, and the rate
  test advancing by the IMPORTED constant with a −1/+1 boundary (any other
  interval in the hook fails the boundary).

### DEVIATIONS

- None from the file-ownership list; nothing else touched (verified via
  `git status`). No git state changes; **commit pending orchestrator**.

---

## Step 2 — bar + mount

Build Step 2 of 3: `playbackSession.ts` singleton + `NowPlayingBar.tsx`
(three whitelisted controls, snapshot-from-response) + App shell mount +
the two-line `PlayerPickerDialog` success seam. No e2e spec (Step 3);
Step 1's lib files untouched.

### Files

- `frontend/src/lib/playbackSession.ts` — new. Module singleton
  (`setPlayerId`/`getPlayerId`/`subscribePlayerId` + exported, documented
  test-only `__resetForTests`). Module-internal listener callbacks only —
  no window events (invariant 28; the spec sanctions this as the ONE
  picker→bar coupling). No persistence: a reload starts session-less.
- `frontend/src/lib/playbackSession.test.ts` — new, 5 tests: set/get,
  subscriber notified, unsubscribe stops (idempotent), multi-subscriber
  isolation, `__resetForTests` clears id AND subscribers.
- `frontend/src/components/NowPlayingBar.tsx` — new. Fixed-bottom `Paper`
  (position fixed, bottom 0, full width, zIndex 1200, data-testid
  `now-playing-bar`); props `{ playerId }`; consumes `useQueuePoll` as-is.
  Renders NOTHING when playerId null or no queue (snapshot null,
  `state 'IDLE'`, or `current_item` null — the bar never lies); with
  snapshot+item: `Artwork src={current_item.artwork_url}` (verbatim —
  Artwork owns the D8 fallback) + title/artist (NULL → em-dash, mirroring
  `LibraryView`'s `EM_DASH`) + Play/Pause icon by `state`
  ('playing' → Pause, else Play) + Next/Previous IconButtons (aria-labels
  'Play/Pause' 'Next' 'Previous'). Controls → `playerCmd(playerId,
  action)` → the bar renders from the POST RESPONSE (optimistic-free;
  polling continues); ref+state in-flight disable until settled; any
  error (poll or cmd) → inline `Alert` + Retry (the LibraryView
  convention), controls disabled. Header carries the invariant-28 pin.
- `frontend/src/components/NowPlayingBar.test.tsx` — new, 14 tests:
  render states (playing row w/ exact artwork src + Pause icon; NULL
  artist → '—'; paused → Play icon; IDLE/null-item → bar absent though
  getQueue polled; playerId null → no bar, zero calls); whitelist spy
  (one POST per click, actions EXACTLY {next, previous, play_pause}, no
  URL outside queue/cmd touched); response-snapshot (cmd response carries
  a DIFFERENT title → renders it, poll title gone); in-flight double-click
  → one POST; cmd 404 player_not_found → Alert detail + controls disabled
  + Retry refetches/re-enables; poll 502 → Alert + Retry → row renders.
  Criterion 6 grep-pin as a REAL assertion (vite `?raw` imports of
  NowPlayingBar.tsx + useQueuePoll.ts: no `sonduit:` / dispatchEvent /
  window listener / CustomEvent outside comments) + header note. Seam
  test: PlayerPickerDialog successful playOn → `getPlayerId()` holds the
  id (imports `__resetForTests`; existing picker tests needed no reset —
  they assert nothing about the session).
- `frontend/src/App.tsx` — session read (`getPlayerId` init +
  `subscribePlayerId` in useEffect → useState) and
  `<NowPlayingBar playerId={sessionId} />` mounted in the shell after the
  scrolling main (the fixed Paper positions itself). One deliberate layout
  addition: main gets `pb: sessionId !== null ? 12 : 3` so the fixed bar
  cannot cover bottom rows (overlay-clicks prevention the step brief
  pre-authorised; no pre-existing e2e assertion needed extension — see
  NOT VERIFIED/FINDING notes). Layout otherwise intact.
- `frontend/src/components/PlayerPickerDialog.tsx` — the two-line seam
  ONLY: `setPlayerId(player.player_id)` on the playOn success path (after
  the await, before setSnackbar/onClose) + its import. Nothing else.
- `.agent/reports/unit-05-now-playing-bar-report.md` — this section.

### OBSERVED (seven gates, tails verbatim)

1. `cd frontend && npm run test:unit` (282 baseline + 19 new = 301):

```
 Test Files  22 passed (22)
      Tests  301 passed (301)
   Start at  18:04:19
   Duration  6.79s (transform 687ms, setup 1.41s, collect 9.76s, tests 24.01s, environment 5.20s, prepare 918ms)
```

2. `cd frontend && npm run lint`:

```
> sonduit-frontend@1.0.0 lint
> eslint .
```

3. `cd frontend && npm run build`:

```
dist/assets/index-E_Ll6Bfw.js  707.96 kB │ gzip: 217.04 kB

(!) Some chunks are larger than 500 kB after minification. Consider:
- Using dynamic import() to code-split the application
- Use build.rollupOptions.output.manualChunks to improve chunking: https://rollupjs.org/configuration-options/#output-manualchunks
- Adjust chunk size limit for this warning via build.chunkSizeWarningLimit.
✓ built in 1.31s
```

(chunk-size warning pre-existing; the +3 kB over Step 1's 704.67 kB is
this step's bar/session code.)

4. `cd frontend && npm run test:e2e` (36 — existing journeys green WITH
   the bar mounted; playback-launch's post-launch steps observed no
   overlay interference):

```
  36 passed (49.6s)
```

5. `cd backend && uv run pytest -q`:

```
660 passed, 3 skipped, 1 warning in 35.91s
```

6. `cd backend && uv run ruff check .`:

```
All checks passed!
```

7. `cd backend && uv run ruff format --check .`:

```
78 files already formatted
```

### ASSUMPTIONS

- **Orchestrator rulings recorded (per the step brief):** (a) the session
  singleton is module-internal callbacks, NOT a `sonduit:*` event — the
  spec's ONE sanctioned coupling (invariant 28); (b) controls are
  optimistic-FREE: the bar renders from the POST response and polling
  continues — a post-command poll can overwrite the response snapshot
  with equally-current server truth (self-correcting, no lie); (c) the
  bar renders NOTHING (not an empty Paper) on null player / IDLE /
  null-item — criterion 2 "never lies"; (d) `useQueuePoll`'s last-good
  semantics consumed AS-IS: the kept snapshot stays visible while a
  command/poll error shows Alert + Retry with controls disabled; (e)
  error-path Alert shows `ApiError.detail` (or type/message fallback, the
  PlayerPickerDialog `failureMessage` convention).
- Error + last-good item renders BOTH (item row with disabled controls +
  Alert + Retry) so "controls disabled" is observably assertable;
  error + no snapshot renders Alert + Retry only.
- Polling continues during the error state (the hook is untouched);
  Retry = clear the bar-local command error + `retry()` (one immediate
  fetch) — success clears everything.
- The pre-cmd in-flight poll's late response can transiently overwrite a
  just-rendered cmd response (both are server truth, ≤1 tick stale, next
  poll corrects). Accepted as poll-vs-response benign ordering.
- `setPlayerId` notifies on every call (even the same id) — "stores +
  notifies" per contract; no dedupe.
- Bar zIndex 1200 (above AppBar 1100, below Snackbar 1400) — "high-ish,
  keep simple".
- Icon identity pinned via `titleAccess` (`svg title` textContent =
  'Pause'/'Play') — MUI icons expose no otherwise-distinguishable hook;
  IconButton disabled asserted via the native `disabled` attribute
  (`toBeDisabled`) — unlike the picker's div-based ListItemButton
  (aria-disabled), IconButton renders a real `<button disabled>`.
- Grep-pin implementation: vite `?raw` source imports (no new package, no
  `node:fs` — the frontend tsconfig has only `vite/client` types);
  `//`-comment lines stripped, then asserts absence of `sonduit:`,
  `dispatchEvent`, `window.addEventListener`, `new CustomEvent` —
  comments may mention the events (Step 1's useQueuePoll header does);
  code may not.
- App bottom padding `pb: 12` only while a session id exists — the bar
  itself can't pad the flow (position:fixed); pre-authorised by the step
  brief as the overlay prevention over a bar-side pointer-events hack.

### NOT VERIFIED

- Manual container checks remain human work (docker build / compose) —
  unchanged policy. The Step-3 e2e journey (`e2e/now-playing.spec.ts`) is
  the remaining observable device — not this step's scope.

### DEVIATIONS

- None from the file-ownership list (`git status`: exactly the five
  source files + this report; Step 1's lib files untouched — verified).
  No existing test was weakened: the picker suite is byte-identical and
  green; no e2e assertion needed extension (the bar overlay did not break
  any pre-existing journey — the padding was preventive, per the brief).
  No git state changes; **commit pending orchestrator**.

---

## Step 3 — e2e journey

Build Step 3 of 3: `e2e/now-playing.spec.ts` — the criterion-4 journey on
the real stack (uvicorn + standalone mock MA via `tests/mock_ma_server.py`,
which forwards the SAME `MockMA.handler` the pytest suite drives), both
Ingress shapes (bare + prefixed SHAPES matrix), `workers: 1`, stable track
seeds (invariant 28). No unit-test or component changes; Steps 1–2 files
untouched.

### Files

- `frontend/e2e/now-playing.spec.ts` — new, 2 tests (one per shape), full
  journey each: seed 3-item static playlist (stamped name, STABLE fixture
  identities `local--1/f-1`, `spotify--s/T1`, `local--1/f-2`) → drawer →
  header "Play on…" → picker matrix (Kitchen enabled / Bedroom
  aria-disabled + "unavailable") → Kitchen → exactly ONE frozen play POST →
  Snackbar → bar (`data-testid="now-playing-bar"`) shows the mock-stamped
  "Midnight City"/"M83" + `svg title`s `['Previous','Pause','Next']` + the
  mount-poll queue GET observed on the wire (`waitForResponse`) → Next (sync
  on a poll tick, `/cmd/next` POST observed, bar shows "Get Lucky"/"Daft
  Punk") → same-context queue GET proves the MOCK moved: `current_index 1`,
  `current_item {qi-2, spotify--s://track/T1, "Get Lucky", "Daft Punk"}`
  (state still "playing") → Play/Pause (sync, `/cmd/play_pause` POST
  observed, icon flips to `['Previous','Play','Next']`) → queue GET shows
  mock `state "paused"`, `current_index 1` → RELOAD → bar ABSENT
  (`toHaveCount(0)`) while the mock still holds the paused track-2 queue →
  relaunch via "Play on…" → bar returns on "Midnight City" with Pause icon →
  queue GET: `state "playing"`, `current_index 0` (play_media replace).
- `.agent/reports/unit-05-now-playing-bar-report.md` — this section.

### OBSERVED (seven gates, tails verbatim)

1. `cd frontend && npm run test:unit` (301 baseline, unchanged — no unit
   files touched):

```
 Test Files  22 passed (22)
      Tests  301 passed (301)
   Start at  18:29:40
   Duration  8.91s (transform 953ms, setup 1.98s, collect 12.71s, tests 35.61s, environment 7.02s, prepare 1.15s)
```

2. `cd frontend && npm run lint`:

```
> sonduit-frontend@1.0.0 lint
> eslint .
```

3. `cd frontend && npm run build`:

```
dist/index.html                  0.48 kB │ gzip:   0.33 kB
dist/assets/index-E_Ll6Bfw.js  707.96 kB │ gzip: 217.04 kB

(!) Some chunks are larger than 500 kB after minification. Consider:
- Using dynamic import() to code-split the application
- Use build.rollupOptions.output.manualChunks to improve chunking: https://rollupjs.org/configuration-options/#output-manualchunks
- Adjust chunk size limit for this warning via build.chunkSizeWarningLimit.
✓ built in 1.56s
```

(chunk-size warning pre-existing; bundle hash byte-identical to Step 2's —
spec files are not part of the build.)

4. `cd frontend && npm run test:e2e` (36 baseline + 2 new = 38; filtered
   first run this increment: `2 passed (28.5s)`, both shapes):

```
  ✓  37 [chromium] › e2e/smart.spec.ts:187:5 › Ingress shape: prefixed — smart playlists › create via the dialog (ONE POST, D1 body) → track_count 1 → items = Smart A → rate C 80 → A,C sorted desc → rate A 10 → only C → Edit rules preloaded → PATCH value 20 → C,B → read-only row menu keeps BOTH D6 actions (5.6s)
  ✓  38 [chromium] › e2e/smart.spec.ts:381:5 › Ingress shape: prefixed — smart playlists › the field Select equals the live rule-fields catalog (11 fields, last_skipped in, mb_track_id out; limit min/max = live bounds) (522ms)

  38 passed (1.3m)
```

   The two new tests (verbatim names, identical per shape):

```
  ✓  1 [chromium] › e2e/now-playing.spec.ts:173:5 › Ingress shape: bare — now playing › launch → bar shows fixture track 1 (queue poll on the wire) → Next → mock state moves (queue GET) → Play/Pause flips mock state → reload → bar ABSENT → relaunch → bar returns on track 1 (11.3s)
  ✓  2 [chromium] › e2e/now-playing.spec.ts:173:5 › Ingress shape: prefixed — now playing › launch → bar shows fixture track 1 (queue poll on the wire) → Next → mock state moves (queue GET) → Play/Pause flips mock state → reload → bar ABSENT → relaunch → bar returns on track 1 (11.1s)
```

5. `cd backend && uv run pytest -q`:

```
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
660 passed, 3 skipped, 1 warning in 36.55s
```

6. `cd backend && uv run ruff check .`:

```
All checks passed!
```

7. `cd backend && uv run ruff format --check .`:

```
78 files already formatted
```

### ASSUMPTIONS

- **Reload pin (spec-text-mandated honest choice, as ruled in Step 2):**
  after a full document reload the bar is **ABSENT** — `playbackSession.ts`
  is a module singleton with NO persistence, so the session dies with the
  page even though the mock queue still holds the paused track-2 queue
  (relaunching via "Play on…" brings the bar back; its appearance IS the
  re-derivation through the picker's success seam). The spec text states
  this chosen behaviour explicitly (header + the RELOAD PIN block comment +
  the test name). The two-claim rule is covered inside the same test: the
  same testid was asserted visible moments earlier.
- **All THREE seeded items are mock-resolvable with real fixture titles**
  — `ma_fixtures._TRACKS_BY_URI` holds THREE tracks (`LOCAL_TRACK` f-1,
  `SPOTIFY_TRACK` T1, the browse-listing f-2 "No Metadata"), and the e2e
  mock server forwards the same `MockMA.handler`. So the step brief's
  fallback (stamped-URI items asserted by URI for 2/3) was NOT needed: all
  three queue stamps carry fixture titles and every bar/state assertion uses
  titles ("Midnight City"/"M83", "Get Lucky"/"Daft Punk"). f-2 is seeded
  (3-item criterion) but never becomes `current_item` (single Next from
  index 0 lands on index 1), so its title is not asserted anywhere.
- **Mock behaviour records (per the brief's ask):** `play_pause` from
  state `"playing"` → `"paused"` (handler toggles
  `paused if playing else playing`; verified: queue GET returned
  `"paused"` after the bar's pause click from a playing queue). `next`
  clamps `current_index = min(idx+1, len-1)` (observed 0→1).
  `play_media` (replace, the only option sonduit sends) resets to
  `state "playing"`, `current_index 0` (observed on relaunch from
  paused/1).
- **Determinism — the poll-sync discipline (no arbitrary timeouts):** each
  control click is preceded by `syncWithPoll` (await ONE poll-GET
  `waitForResponse`; ticks fire every `POLL_INTERVAL_MS = 5000`, so the wait
  is ≤1 tick). This closes the Step-2 report's accepted benign-ordering
  window: the command POST starts ~ms after a poll RESOLVED, so no poll is
  in flight to transiently overwrite the command-response snapshot. `page.
  request` readbacks never interleave with a pending page-level matcher
  (every readback runs after its awaits), so syncs match browser polls only.
  Total added runtime ≈ 22 s for the two tests (dominated by two ≤5 s syncs
  each).
- The polling-on-the-wire claim is `playOnKitchen`'s queue-GET
  `waitForResponse` registered BEFORE the Kitchen click — resolved by the
  bar's immediate mount poll (the first queue GET after the play success).
- Icon flip asserted via the svg `<title>` texts (the NowPlayingBar
  titleAccess, pinned the same way in the vitest file):
  `['Previous','Pause','Next']` ⇄ `['Previous','Play','Next']` — Artwork
  contributes no svg (Box placeholder / img), so the selector is the three
  controls only.
- Seeded titles for items 2/3 ("NP Item Two/Three") are deliberately
  distinct from the fixture titles, so a bar match on "Get Lucky" can only
  come from the mock stamp, never from the seeded catalog row.
- The prefixed shape rides `X-Ingress-Path` via `test.use` (the
  playback-launch matrix verbatim); queue/play readbacks use
  `${shape.path}api/...` through `page.request` (same-context, identity
  headers never set — invariant 25).
- Helpers (`openFromDrawer`, `playOnKitchen`, `gotoApp`, matchers) are
  duplicated into this spec file rather than shared (file-ownership:
  additions only inside MY spec file — the "minimal e2e-helper addition
  inside YOUR spec file is fine" allowance).

### NOT VERIFIED

- Manual container checks (docker build / compose) remain human work —
  unchanged policy. Nothing in this step's criteria is container-only: the
  criterion-4 journey was OBSERVED on the real stack (uvicorn + standalone
  mock MA process).

### DEVIATIONS

- None from the file-ownership list (`git status`: exactly
  `frontend/e2e/now-playing.spec.ts` + this report; no unit-test or
  component file touched). No pre-existing e2e spec needed any change: the
  full suite is 38/38 with the bar mounted (no bottom-row overlay
  interference found — no FINDING to raise). No git state changes; **commit
  pending orchestrator**.

---

## Review round 1 — dispositions

PR #23 round-1 findings applied on
`ai-dlc/playback-plan-api/unit-05-now-playing-bar`. Round-1 VERDICT was
APPROVE (no blockers/majors) — these are the accepted hardening items.
Files touched: exactly the five named by the dispositions + this report
(`git status` verified).

| Finding | Disposition | What landed |
|---|---|---|
| F1 | ACCEPT | `NowPlayingBar.tsx` `queueVisible` compares case-insensitively (`state.toLowerCase() !== 'idle'`) — the `'IDLE'` check was dead code (the wire is lowercase: `backend/app/playback/session.py` never-played shape, pinned by `backend/tests/test_playback_api.py` and the MA mock `ma_fixtures.py`). Vitest `IDLE` fixture now carries the REAL wire value `state: 'idle'`. NEW hiding case: `{ ...PLAYING, state: 'idle' }` — current_item non-null, so the GUARD is the only thing that can hide; two-claim discipline in-test (the identical snapshot minus the flip renders the bar). FALSIFIED: with the case-sensitive guard restored this test FAILS (observed below). |
| F2 | ACCEPT | `useQueuePoll.ts`: `prevPlayerId` ref; on any playerId CHANGE (including → null) `snapshot`+`error` clear immediately (null path subsumed). NEW component pin in `NowPlayingBar.test.tsx`: poll A → rerender playerId B → bar ABSENT while B's queue GET is still DEFERRED (on the wire, unresolved) → resolve B → bar renders B. FALSIFIED: with the old keep-on-change hook this test FAILS (observed below). `useQueuePoll.test.ts` untouched — its player-change tests (superseded-response-discard included) stay green under the hook change. |
| F3 | ACCEPT | `PlayerPickerDialog.test.tsx`: negative seam pin — `playOn` rejects (structured 404 `player_not_found`) → row click → `getPlayerId()` STILL null. `__resetForTests` in the new describe's `beforeEach` (same discipline as the success-seam test, which remains the harness-sees-the-write control; vitest isolates modules per file). |
| F4 | ACCEPT | `NowPlayingBar.test.tsx`: no-error playing state → `within(bar).getAllByRole('button')` has EXACTLY length 3 (the whitelist IS the surface — an unclicked 4th control cannot hide; complements the URL spy, which only bounds what gets clicked). |
| F5 | ACCEPT | `e2e/now-playing.spec.ts`: after `page.reload()` + the bar-absent control, BEFORE relaunch, one `readQueue` proves the mock is STILL mid-playback while the bar is absent (`state 'paused'`, `current_index 1` — the post-pause state). Completes the reload pin's two-claim discipline: absence can now only mean the session died with the page, never that the queue stopped. |
| F6 | ACCEPT-AS-IS | Main-content bottom padding keyed on session existence (Step 2's pre-authorised overlay prevention) — disclosed in DEVIATIONS above; no change. |

### OBSERVED (seven gates re-run, tails verbatim)

1. `cd frontend && npm run test:unit` (301 baseline + 4 new = 305):

```
 Test Files  22 passed (22)
      Tests  305 passed (305)
   Start at  19:12:16
   Duration  6.52s (transform 726ms, setup 1.31s, collect 9.79s, tests 23.20s, environment 4.89s, prepare 880ms)
```

2. `cd frontend && npm run lint`:

```
> sonduit-frontend@1.0.0 lint
> eslint .
```

3. `cd frontend && npm run build`:

```
dist/index.html                  0.48 kB │ gzip:   0.33 kB
dist/assets/index-DZIVkZMO.js  708.03 kB │ gzip: 217.08 kB

(!) Some chunks are larger than 500 kB after minification. Consider:
- Using dynamic import() to code-split the application
- Use build.rollupOptions.output.manualChunks to improve chunking: https://rollupjs.org/configuration-options/#output-manualchunks
- Adjust chunk size limit for this warning via build.chunkSizeWarningLimit.
✓ built in 1.43s
```

(chunk-size warning pre-existing; the +0.07 kB over Step 2's 707.96 kB is
this round's guard/hook changes.)

4. `cd frontend && npm run test:e2e` (38 = unchanged baseline count, both
   now-playing journeys re-observed WITH the new post-reload readback —
   filtered run below):

```
  38 passed (1.3m)
```

```
  ✓  1 [chromium] › e2e/now-playing.spec.ts:174:5 › Ingress shape: bare — now playing › launch → bar shows fixture track 1 (queue poll on the wire) → Next → mock state moves (queue GET) → Play/Pause flips mock state → reload → bar ABSENT → relaunch → bar returns on track 1 (11.1s)
  ✓  2 [chromium] › e2e/now-playing.spec.ts:174:5 › Ingress shape: prefixed — now playing › launch → bar shows fixture track 1 (queue poll on the wire) → Next → mock state moves (queue GET) → Play/Pause flips mock state → reload → bar ABSENT → relaunch → bar returns on track 1 (16.0s)

  2 passed (31.7s)
```

5. `cd backend && uv run pytest -q`:

```
660 passed, 3 skipped, 1 warning in 36.12s
```

6. `cd backend && uv run ruff check .`:

```
All checks passed!
```

7. `cd backend && uv run ruff format --check .`:

```
78 files already formatted
```

Falsifiability of the two behavioural pins (sources TEMPORARILY reverted
via file-copy backup — no git state touched — then restored and re-green):

```
 ❯ src/components/NowPlayingBar.test.tsx (17 tests | 2 failed) 288ms
   × NowPlayingBar — render states (criterion 2) > wire "idle" with a NON-NULL current_item → NO bar — the guard IS the hider 9ms
   × NowPlayingBar — playerId A→B drops A immediately (review F2) > switch A→B while A holds a last-good snapshot → bar ABSENT immediately (B still in flight) → then B renders 8ms
```

### ASSUMPTIONS

- **F2's pin lives at the component level.** The disposition names the
  hook sequence (poll A → rerender B → snapshot null before B resolves →
  B's snapshot); `useQueuePoll.test.ts` is NOT in the round-1 file-
  ownership list, so the pin was implemented in `NowPlayingBar.test.tsx`
  (bar-absence is the observable of snapshot-null; B's GET is held
  deferred throughout the absence assertion, so "before B's response" is
  proven). `useQueuePoll.test.ts` left byte-identical; its superseded-
  response-discard and player-lifecycle tests stay green with the hook
  change (305/305).
- The A→B test uses a locally-defined `PLAYING_B` (title 'Bedrock Anthem',
  queue_id 'q-2') and a per-test deferred fetch stub — distinct titles so
  A-vs-B rendering is unambiguous.
- F3's negative claim borrows its harness-sees-the-write control from the
  success-seam test in `NowPlayingBar.test.tsx` (identical click, observed
  write); per-file vitest isolation + `__resetForTests` in `beforeEach`
  guard the absence claim against leaks.
- The falsifiability reverts were plain file copies (`/tmp/*.bak`), not
  git operations; sources restored and re-verified by diff + full suite.

### DEVIATIONS

- **Spec-vs-wire casing drift (F1) RECORDED:** the unit spec text says
  "IDLE", the wire (and mock) use "idle" — backend wins; the guard
  compares case-insensitively. (Spec not edited — spec changes are not
  code changes.)
- e2e comment honesty (owned file, comment-only): the RELOAD PIN block and
  the file header said the mock is "still playing" at reload; the queue is
  actually paused track 2 there (the Play/Pause click above leaves it so) —
  reworded to "mid-playback (paused, index 1)" to match the new readback.
- `git status`: exactly the five owned files + this report. No existing
  assertion weakened; every pre-existing test green (no FINDING). No npm
  installs, no new packages. No git state changes; **commit pending
  orchestrator**.

reviewer round-1 VERDICT: APPROVE (no blockers/majors). B1/B2 not
re-reported (deliberately-open defects). GATES: re-run, tails verbatim
above — all seven green.
