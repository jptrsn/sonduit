---
status: completed
workflow: default
depends_on: [unit-04-playback-launch-ui]
discipline: frontend
---

# Unit 05: Now-Playing Bar (queue state + three whitelisted controls)

Intent D5's second half and its e2e observation device: after a launch
(U4), the user sees what is playing and can Play/Pause, Next, Previous —
and nothing else (the whitelist IS the control surface; volume/seek/queue
editing are the separate Remote Control app's product per spec §1 / D8.4).
The bar polls **sonduit only** (5 s, `POLL_INTERVAL_MS` module constant) —
no MA/HA WebSocket in the browser (intent-4 boundary); it is self-contained
and must NOT publish or subscribe to the `sonduit:*` events (invariant 28).

Frozen contracts (U2): `GET /api/players/{player_id}/queue` →
`{queue_id, state, current_index, current_item: {queue_item_id, uri,
title, artist, artwork_url} | null, next_item: {...} | null, elapsed_time}`;
`POST /api/players/{player_id}/cmd/{play_pause|next|previous}` → the same
snapshot shape; `player_not_found` 404. The e2e device is U1's MockMA state
machine (`kitchen-speaker`, items stamped from received URIs, `next`
mutates `current_index`).

## Scope

- `frontend/src/lib/api.ts` + `types.ts` — `getQueue(playerId)`,
  `playerCmd(playerId, action)`; invariant-25 matrix extended (again,
  these two shapes).
- `frontend/src/components/NowPlayingBar.tsx` (new) + `.test.tsx` —
  fixed bottom `Paper` rendered when a `playerId` exists in the session;
  `Artwork` (existing) for `current_item.artwork_url` (fallback per D8 of
  intent 4), title/artist (em-dash on NULL), Play/Pause icon toggled by
  `state`, Next/Previous `IconButton`s; controls POST then render from the
  RESPONSE (optimistic-free); while no queue (`IDLE`/`current_item: null`)
  the bar renders nothing (never lies); error → inline `Alert` + Retry
  (existing convention), controls disabled.
- `frontend/src/lib/useQueuePoll.ts` (new) + `.test.ts` —
  `export const POLL_INTERVAL_MS = 5000`; polls `getQueue(playerId)` while
  mounted AND `document.visibilityState === "visible"`; stops on hidden,
  resumes on visible; single in-flight request (no pile-up); fake-timer
  tests; no interval leak on unmount.
- `frontend/src/App.tsx` — last-started player id lives in a module
  singleton written by U4's successful launch (the ONE sanctioned coupling:
  `playbackSession.ts` `setPlayerId/getPlayerId` — NOT a third `sonduit:*`
  event, invariant 28); `NowPlayingBar` mounted in the shell.
- `frontend/e2e/now-playing.spec.ts` — the D1(a)/D5(c) journey on the real
  stack: launch on Kitchen → bar shows item 1 (fixture title) → Next →
  item 2 → Play/Pause toggles the icon (mock state) → reload → bar
  re-appears from polling (session singleton re-derives or is re-launched;
  pin the chosen, honest behaviour in the spec text).
- No new dependencies; no backend changes.

## Build steps

(One fresh sub-agent session per step; ALL SEVEN gates after each.)

- **Step 1 — api + poll hook** (`api.ts`, `types.ts`, `api.test.ts`,
  `useQueuePoll.ts` + test): client functions + invariant-25 matrix +
  fake-timer poll suite (interval, visibility, in-flight dedupe, cleanup).
- **Step 2 — bar + mount** (`NowPlayingBar.tsx` + test, `playbackSession.ts`,
  `App.tsx`, U4's `PlayerPickerDialog.tsx` gains the
  `setPlayerId(player_id)` call on success — a two-line seam): render
  states (idle/hidden, playing, paused, error+Retry), controls hit only
  the three whitelisted paths (vitest fetch spy on URL), snapshot-from-
  response.
- **Step 3 — e2e journey** (`e2e/now-playing.spec.ts`): play → item 1 →
  Next → item 2 → pause toggle, both Ingress shapes (bare + prefixed),
  `workers: 1` + stable seeds (invariant 28), against uvicorn + mock MA.

## Completion Criteria

- [ ] Polling (vitest, fake timers): exactly one `getQueue` per 5000 ms
      while visible; none while `hidden`; one immediate on mount and on
      visible→return; no overlapping in-flight calls; cleared on unmount;
      `POLL_INTERVAL_MS === 5000` imported, not re-typed.
- [ ] Bar renders `current_item` title/artist + `Artwork` (null →
      fallback); `IDLE`/null item → bar absent; `state: "paused"` → Play
      icon, `"playing"` → Pause icon (vitest).
- [ ] Controls: Play/Pause POSTs `/cmd/play_pause`, Next `/cmd/next`,
      Previous `/cmd/previous` — the three URLs only (vitest spy); the bar
      re-renders from the POST **response** snapshot; controls disabled on
      error with the inline `Alert` + Retry (vitest).
- [ ] e2e (real stack, both Ingress shapes, `workers: 1`): "Play on…"
      Kitchen on a 3-item seeded playlist → bar shows fixture track 1;
      click Next → fixture track 2 (MockMA state mutation observed through
      sonduit — the D1(a)/D7 claim); click Play/Pause → icon flips while
      mock `state` flips (assert via a subsequent snapshot request) (both
      shapes).
- [ ] `api.test.ts` invariant-25 matrix extended for `getQueue`/`playerCmd`
      (no identity/Authorization headers in any shape).
- [ ] The bar is not an event channel: no `sonduit:*` publish/subscribe in
      `NowPlayingBar.tsx`/`useQueuePoll.ts` (grep-pinned in the vitest
      file header comment + review note; invariant 28).
- [ ] Quality gates pass (all seven): `cd frontend && npm run test:unit`,
      `npm run lint`, `npm run build`, `npm run test:e2e` (+ backend trio).
