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
