# Phase report — unit-05-now-playing-bar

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
