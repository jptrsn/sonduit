---
status: completed
workflow: default
depends_on: [unit-03-provider-priority]
discipline: frontend
---

# Unit 04: Playback Launch UI ("Play on…" + player picker)

Intent D5 is normative (launch half; the bar is U5). This is intent 4's
D11 promise kept: the plan seam gets its UI. Conventions that are load-
bearing and must not drift: the SPA never sets identity headers
(invariant 25 — extend the `api.test.ts` capture-matrix); `TrackContextMenu`
keeps **both** existing actions on every row kind including smart-playlist
rows (invariant 29 — "Play on…" is *added*, never gated by a kind prop);
the two `sonduit:*` events remain the only cross-component channel
(invariant 28 — the picker is a leaf dialog, not a new event publisher);
D9's dependency budget stays **closed** (plain MUI, zero new packages).

Frozen contracts (U2 shipped them; quote in briefs):
`GET /api/players` → `[{player_id, name, available, powered}]`;
`POST /api/playback-plan/play` body `{player_id, playlist_id?} |
{player_id, track_id?} | {player_id, provider?, item_id?}` →
`{items: [...], queue: {queue_id, state, current_index}}`;
structured errors `player_not_found` / `playlist_not_found`.

## Scope

- `frontend/src/lib/types.ts` — `PlayerInfo`, `PlaybackQueueSnapshot`,
  `PlayResponseBody` (mirror U2/U1 shapes; `stream_url: string | null`).
- `frontend/src/lib/api.ts` — `listPlayers()`,
  `playOn(selector, playerId)` via the existing `apiFetch` (no identity
  headers — the invariant-25 pin matrix in `api.test.ts` gains these two
  call shapes).
- `frontend/src/components/PlayerPickerDialog.tsx` (new) +
  `.test.tsx` — MUI `Dialog`: fetches `GET /api/players` on open; rows
  `ListItemButton`, `available: false` rendered **disabled** with a
  "unavailable" caption; Cancel + per-row "Play"; on select →
  `playOn(selector, player_id)` → Snackbar success (existing convention);
  404/502/503 → Snackbar error with `detail`; in-flight disable (exactly
  one POST per select).
- `frontend/src/components/TrackContextMenu.tsx` + `.test.tsx` — third
  menu item **"Play on…"** opening the dialog with that row's selector
  (Library/playlist rows → `track_id`; Browse/Search track rows →
  `provider`+`item_id`); applies to every row kind (U6's smart-row rule
  unchanged — both old actions still present).
- `frontend/src/views/PlaylistView.tsx` + `.test.tsx` — header "Play on…"
  (static + smart) → dialog with `{playlist_id}`.
- `frontend/e2e/playback-launch.spec.ts` — journeys on the real stack
  (uvicorn + mock MA with U1's queue commands; `workers: 1`, STABLE seed
  identities + stamped playlist names per invariant 28): context-menu and
  playlist-header launch both reach a 200 + success Snackbar; picker shows
  Kitchen enabled / Bedroom disabled (fixture players).
- No new dependencies; no backend changes.

## Build steps

(One fresh sub-agent session per step; ALL SEVEN gates after each —
frontend exists from intent 4.)

- **Step 1 — api client + types** (`types.ts`, `api.ts`, `api.test.ts`):
  the two client functions + the invariant-25 matrix extension + payload
  shape tests (captured `fetch` init).
- **Step 2 — dialog + menu/header wiring** (`PlayerPickerDialog.tsx` +
  test, `TrackContextMenu.tsx` + test, `PlaylistView.tsx` + test): picker
  states (loading/empty/MA-down Alert per existing convention), disabled
  unavailable player, exactly-one-POST (vitest fetch spy), third action on
  every row kind incl. smart rows (vitest).
- **Step 3 — e2e journeys** (`e2e/playback-launch.spec.ts`): both entry
  points, both Ingress shapes (bare + prefixed per the harness's matrix),
  fixture-player enabled/disabled assertions.

## Completion Criteria

- [ ] `TrackContextMenu` renders exactly three actions — the two D6
      originals plus "Play on…" — on Library, Browse-track, Search-track,
      static-item AND smart-item rows (vitest; invariant 29's both-actions
      case re-run green with the third added).
- [ ] Picker: `GET /api/players` fetched once per open; `bedroom-speaker`
      (`available: false`) is disabled and unpressable; selecting
      `kitchen-speaker` fires exactly ONE
      `POST /api/playback-plan/play` with the right selector body (vitest
      spy; e2e observed on the real stack).
- [ ] Playlist header "Play on…" exists on static AND smart views, body
      carries `{playlist_id, player_id}` (vitest + e2e).
- [ ] Error surfacing follows the Snackbar/Alert convention: `player_not_found`
      and 502 `ma_error` show `detail`; dialog stays open for retry (vitest).
- [ ] `api.test.ts`: `listPlayers`/`playOn` never set an identity or
      Authorization header across bare/prefixed/deep pathnames and
      GET/POST (invariant 25 pin extended).
- [ ] e2e (both Ingress shapes): seeded stable-identity playlist → "Play
      on…" → Kitchen → success Snackbar; picker lists Bedroom disabled —
      observed against uvicorn + mock MA, `workers: 1` (invariants 26/28
      conventions hold: harness builds `frontend/dist`; spec asserts the
      placeholder absent).
- [ ] Quality gates pass (all seven): `cd frontend && npm run test:unit`,
      `npm run lint`, `npm run build`, `npm run test:e2e` (+ backend trio).
