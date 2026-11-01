---
status: completed
workflow: default
depends_on: [unit-01-ma-queue-seam]
discipline: backend
---

# Unit 02: Playback Plan + Play API (`app/playback/`, `app/api/playback.py`)

Intent D1/D2/D3/D6 are normative. Builds the internal seam
(`app/playback/`, whose `start_playback` intent 7 must reuse) and the five
U2 routes over it. The response shapes, field names (spec §6.3 kept
literally), fixed `option: "replace"`, the three-command whitelist, and the
`player_not_found` pre-check are the frozen contract D6 accepted in
elaboration — the sub-agent briefs quote them verbatim.

Error model: reuse `PlaylistNotFound` (existing handler answers 404
`playlist_not_found`); new `PlayerNotFound(LookupError)` → structured 404
`player_not_found`; MA failures ride the existing `register_ma_error_handlers`
(502/503). Handlers registered for **specific classes only** (invariant 23,
the providers.py pattern). Ingress duality is by construction (same `/api`
mount, invariants 10/14) and pinned by tests.

## Scope

- `backend/app/playback/__init__.py`, `plan.py`, `session.py`:
  - `plan.build_plan(db, user_id, selector) -> Plan` — selector is exactly
    one of `playlist_id` | `track_id` | `(provider, item_id)`; reads only
    (`get_playlist`+`get_items` for playlists — smart membership flows
    through the frozen compiler, zero duplication; `get_track` for the
    pinned row); composes `uri = f"{provider}://track/{provider_item_id}"`;
    builds `next_hint` chains (`{provider, provider_item_id, uri}`, `null`
    last); `stream_url` always `null`; **no MA call** on these paths. The
    un-indexed selector calls `ma.get_item_by_uri` **once** and projects
    `{title, artist, album, duration, artwork_url}` (`track: null`).
  - `session.start_playback(db, ma, user_id, selector, player_id)` —
    pre-check `player_id` via `list_players`; one `queue_play_media`
    (`option="replace"` fixed); read back via `get_active_queue` +
    `queue_items` (≤ 500); return enriched plan (items gain
    `queue_item_id`; `next_hint` gains `queue_item_id`) + `queue` snapshot.
    Plus `session.queue_snapshot(ma, player_id)` (pre-checked) and
    `session.player_cmd(ma, player_id, action)` wrappers.
- `backend/app/api/playback.py` — `router` + pydantic request/response
  models (selector XOR via model_validator → standard 422) +
  `register_playback_error_handlers`:
  - `GET /playback-plan` (selector query params) →
    `{selector, playlist: {id, name, is_smart} | null, generated_at,
    items: [PlanItem]}`; `PlanItem` = §6.3 names `{track, provider,
    provider_item_id, stream_url, duration, artwork_url, next_hint}` +
    `title, artist, album, uri`, + `queue_item_id: null` (plan-only).
  - `POST /playback-plan/play`, body `{player_id, <selector forms>}` →
    plan-items-enriched + `queue: {queue_id, state, current_index}`.
  - `GET /players` → `[{player_id, name, available, powered}]`.
  - `GET /players/{player_id}/queue` → the `QueueSnapshot`-shaped subset
    (D6). `POST /players/{player_id}/cmd/{action}` — `action` is
    `Literal["play_pause", "next", "previous"]`; 200 with the same queue
    snapshot. No other command is reachable.
  - No changes to `app/db/`, `app/ma/`, `app/playlists/`, `frontend/`,
    `pyproject.toml`. No schema change (v3 is U3). No new dependencies.
- `backend/app/main.py` — include `playback_router` under `/api`; call
  `register_playback_error_handlers` (existing registration pattern).
- Tests: `backend/tests/test_playback_plan.py` (builder, DB-level via
  `client.app.state.db`) + `backend/tests/test_playback_api.py` (routes,
  payloads, errors, duality).

## Build steps

(One fresh sub-agent session per step; gates after each.)

- **Step 1 — plan builder + `GET /playback-plan` (playlist selector)**
  (`app/playback/__init__.py`, `plan.py`, `api/playback.py` route 1 +
  response models, `main.py` wiring, `test_playback_plan.py`,
  `test_playback_api.py`): static positions, smart compiler order+limit,
  owner scoping, XOR 422s, zero-MA-call assertion (MockMA command log
  empty).
- **Step 2 — single-track selectors + un-indexed enrichment** (`plan.py`,
  `test_playback_plan.py`): `track_id` pin; `(provider, item_id)` with
  exactly one `music/item_by_uri` call (assert count), `track: null`,
  MA-side not-found → 404-shaped structured error consistent with D6
  (record the chosen type: `candidate_not_found`), empty-name items.
- **Step 3 — `POST /playback-plan/play` + readback** (`session.py`,
  `api/playback.py` route 2, tests): single `play_media` payload contract
  (ordered URIs, `option: "replace"`), enriched `queue_item_id`s +
  `next_hint.queue_item_id`, `queue` snapshot, > 500 cap behaviour,
  `player_not_found` pre-check.
- **Step 4 — players/queue/cmd routes + whitelist + handlers + duality**
  (`api/playback.py` routes 3–5 + `register_playback_error_handlers`,
  `main.py`, tests): field-subset projections, `Literal` whitelist (`seek`
  → 422), snapshot shapes for never-played players, structured 404s, MA
  502/503 pass-through, and the duality matrix (bare +
  `X-Ingress-Path: /api/sonduit`) for all five routes.

## Completion Criteria

- [ ] `GET /api/playback-plan?playlist_id=N` (static, 3 items) returns
      items in stored-position order with the §6.3 field names,
      `stream_url: null`, correct `next_hint` chain (last `null`),
      `playlist: {id, name, is_smart}`; the MA mock received **zero**
      commands (tests — invariant 2/18/NFR-1).
- [ ] Smart playlist: plan order = the frozen compiler's sort+limit (same
      fixture data `test_playlist_items_api.py` pins — no rule logic
      duplicated).
- [ ] Selector contract: no selector / two selectors → 422; foreign-owned
      or missing playlist → 404 `playlist_not_found` (existing shape);
      `track_id` missing → 404 `track_not_found` (existing exception).
- [ ] `track_id` selector pins exactly that row (provider preserved);
      `(provider, item_id)` selector returns `track: null` + enriched
      title/artwork from **one** `music/item_by_uri` call (call-count
      asserted); MA 404 → structured `candidate_not_found` 404 (tests).
- [ ] No plan GET writes `tracks`: seeded rows byte-identical before/after
      (pinned + playlist paths) and the un-indexed selector leaves zero new
      rows (invariant 2 asserted at the DB) (tests).
- [ ] `POST /api/playback-plan/play`: MockMA received exactly one
      `player_queues/play_media` with the ordered `{provider}://track/{id}`
      URIs and `option: "replace"`; response items carry sequential
      `queue_item_id`s, `next_hint.queue_item_id`, and `queue.state ==
      "playing"` (tests).
- [ ] Unknown `player_id` on play/queue/cmd → 404 `{"error": {"type":
      "player_not_found", …}}`; MA answering 500 on the queue command →
      502 `ma_error` via the existing handlers (tests).
- [ ] `GET /api/players` returns exactly the four documented fields for the
      two fixture players (no raw-model leakage); `GET
      /api/players/kitchen-speaker/queue` before any play → `IDLE`/null
      current_item shape; after play → item 1 (tests).
- [ ] `POST /api/players/{id}/cmd/seek` → 422 (whitelist), `…/cmd/next` →
      200 + snapshot with advanced `current_index` (observed state
      mutation, D7 device) (tests).
- [ ] All five routes answer identically bare and under `X-Ingress-Path:
      /api/sonduit` (invariant 14) (tests).
- [ ] Quality gates pass: `cd backend && uv run pytest -q`, `uv run ruff
      check .`, `uv run ruff format --check .`.
