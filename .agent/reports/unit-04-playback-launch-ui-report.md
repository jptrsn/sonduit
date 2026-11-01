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
