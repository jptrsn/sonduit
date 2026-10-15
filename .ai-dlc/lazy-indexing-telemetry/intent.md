---
workflow: default
git:
  change_strategy: intent
  auto_merge: true
  auto_squash: false
announcements: []
passes: [dev]
active_pass: "dev"
iterates_on: ""
created: 2026-10-15
status: pending
quality_gates:
  - name: tests
    command: "cd backend && uv run pytest -q"
  - name: lint
    command: "cd backend && uv run ruff check ."
  - name: format-check
    command: "cd backend && uv run ruff format --check ."
---

# Lazy Indexing & Playback Telemetry: HA Event Listener, Session Tracker, Metrics Pipeline

## Problem

Intent 1 ships the lazy-indexing *primitives* — `get_or_insert_track`,
`update_playback_stats`, the WAL schema, the MA client — but nothing calls
them. No track is ever indexed, no `play_count`/`skip_count`/`last_played`/
`last_skipped` is ever written: US-05/US-06/US-09 and FR-2.2/FR-2.3 are
unimplemented. The "Event Listener" box in the spec architecture diagram
(spec §1) does not exist yet.

## Solution

Close the telemetry loop: passively watch Home Assistant playback and turn
observed plays into rows and metrics.

- `backend/app/ha/` — WebSocket client for the Home Assistant event bus:
  Supervisor WS proxy (or direct), token auth, `get_states` bootstrap,
  `state_changed` subscription, reconnect with backoff. Delivers
  `media_player.*` state changes to a callback; no DB access.
- `backend/app/telemetry/` — pure playback-session state machine that derives
  **play** and **skip** transitions from raw state changes (dedup, position
  rule), plus MA-URI item resolution.
- Telemetry pipeline — async queue + single worker: transitions →
  `get_or_insert_track` (lazy insertion, FR-2.2c/FR-2.3/US-06) +
  `update_playback_stats` (US-09). Wired into the `create_app` lifespan.
- `GET /api/telemetry` — enabled/connected/counters, the observable surface
  for the loop.

Quality gates: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`.

**New dependency: `websockets`** (asyncio WS client). The HA WebSocket API is
the only push channel an HA app has for passive event monitoring, and the
current stack has no WS client (httpx is HTTP-only; starlette ships none).
`websockets` is the standard asyncio-native client (also what HA core uses).
Everything else reuses intent 1's stack (invariant 11).

## Verified external facts (2026-10-15 — do not re-derive in builds)

1. **HA app event channel.** An HA app talks to the HA WebSocket API through
   the Supervisor proxy `ws://supervisor/core/websocket`, authenticating with
   the `SUPERVISOR_TOKEN` env var; `homeassistant_api: true` in
   `app/config.yaml` (already present from intent 1) is what grants it.
   Direct `ws(s)://<ha>:8123/api/websocket` also works for non-Supervisor
   deployments. Source: developers.home-assistant.io/docs/apps/communication
   ("Home Assistant Core" section).
2. **HA WS protocol.** Connect → server sends `{"type": "auth_required"}` →
   client sends `{"type": "auth", "access_token": "…"}` →
   `{"type": "auth_ok"}` (or `{"type": "auth_invalid"}`). Then
   `{"id": N, "type": "get_states"}` returns all current states, and
   `{"id": N, "type": "subscribe_events", "event_type": "state_changed"}`
   streams `{"type": "event", "event": {"event_type", "data":
   {entity_id, old_state, new_state}, "time_fired", "context":
   {user_id, …}}}` messages. Source:
   developers.home-assistant.io/docs/api/websocket.
3. **What MA's HA media player entities expose.** HA core's
   `components/music_assistant/media_player.py` sets, from MA's
   `Player.current_media`: `media_content_id = current_media.uri`,
   `media_content_type = "music"`, `media_title`, `media_artist`,
   `media_album_name`, `media_album_artist`, `media_duration` (seconds),
   artwork as the entity's media image (`entity_picture`), and state
   `playing`/`paused`/`idle`/`off` (from MA's `playback_state`; `off` when
   the player is powered off). Source: home-assistant/core
   `components/music_assistant/media_player.py`, dev branch, fetched
   2026-10-15. Dashboard display entities (party/now-playing screens) carry
   non-track `media_content_id`s (`party`, `now_playing/<player_id>`, …) and
   are excluded by fact 4's URI filter.
4. **MA 2.x media URI format.** `create_uri` produces
   `<provider_instance_id_or_domain>://<media_type>/<item_id>` (no
   `music-assistant://` scheme in 2.x; that was 1.x), and
   `MediaItem.provider` is the provider's `instance_id` (e.g. the Spotify
   parser sets `provider=provider.instance_id`). Because sonduit stores the
   same field from browse/search items in `tracks.provider`
   (`app/ma/normalize.py` reads `item.get("provider")`), **the URI's provider
   segment equals `tracks.provider` by construction** — an event resolves to
   a track row by exact `(provider, provider_item_id)` match, with no
   domain↔instance mapping. Source: music-assistant/models
   `helpers.create_uri`, `media_items.MediaItem`, and the Spotify provider
   parsers, fetched 2026-10-15.
5. **Position is observable.** The MA HA entity maintains `media_position`
   (seconds, from MA's position anchor) while playing, so a
   `state_changed` event's `old_state` carries the elapsed position at the
   moment of interruption — the signal the skip rule (D3) needs.

## Design decisions

**D1. Event source: HA WS `state_changed`, filtered to `media_player.*`
entities.** Passive monitoring per US-09; `state_changed` is the only
event type on the bus that carries player state, and the domain filter
happens client-side (the WS API filters by event type only). sonduit
*emits* no HA events here — emitting for user automations is intent 7
(spec §6.5).
WHY: HA apps have no push channel other than the WS API; polling HA state
would busy the loop the spec explicitly protects (NFR-2).

**D2. Identity resolution: parse `media_content_id` as an MA 2.x URI
(`<provider>://<media_type>/<item_id>`); only `media_type == "track"` is
indexable. Unparseable or non-track content is ignored (counter + debug
log). No title/artist fallback matching.**
WHY: FR-2.2 requires a provider-item identity for a row (`provider` and
`provider_item_id` are NOT NULL, invariant 4); fuzzy matching is
cross-provider-ambiguous and would index what the user merely listened to
on a non-MA source. A non-MA playback (cast, radio, TTS) is not a sonduit
catalog item and must not create a row.

**D3. Play/skip semantics (per HA media player entity, in-memory):**
- A **session** is a run of one `media_content_id` on one entity, broken
  only by the player reaching `idle`/`off` (or the entity going
  unavailable).
- **Play** is counted once per session: the first state change in which the
  entity is active (`playing` or `buffering`) with a resolvable track.
- **Skip** is counted for a session's track when the session ends by a
  content change to a *different, non-empty* `media_content_id` (any item —
  next track or a radio stream) **and** the interruption was early:
  `media_position / media_duration < 0.5` from the interrupting event's
  `old_state`; if `media_duration` is unknown, `media_position < 30`
  seconds. If no position data is present, no skip is counted.
- A stop (content cleared → `off`/`idle`) is **not** a skip in v1.
WHY: `state_changed` alone cannot distinguish a natural queue advance from
a user pressing next — both look like a content change while playing. The
position ratio is the only observable signal of "left before finishing".
Undercounting (missing data → no skip) is preferred over wrong skips,
which would later distort per-user affinity (intent 9).

**D4. Repeat-one and re-plays: one play per session.** HA exposes the item
URI, not the queue-item id, so a repeat-one reload is indistinguishable
from a state re-fire; both dedupe to the session's single play. A fresh
session (after an `idle`/`off` gap) for the same URI counts again.
WHY: documented limitation rather than a guessed queue-item heuristic;
re-listening after a stop is still counted (new session).

**D5. Lazy insertion from events (FR-2.2c, FR-2.3, US-06).** On the first
play of a resolvable track absent from `tracks`, insert via
`get_or_insert_track` with event metadata: `title` (from `media_title` —
required; a play with no title is dropped with a log line, since
`title` is NOT NULL), `artist`, `album`, `duration` (`media_duration`,
seconds), `artwork_url` (the entity's `entity_picture`, only when it is an
absolute `http(s)://` URL; otherwise NULL — the UI can resolve artwork via
the MA client later). MB ids stay NULL (events carry none). `date_added`
is stamped by the primitive, exactly once (invariant 3); repeats never
rewrite the row (invariant 3) — including when the same track was already
indexed by a playlist or rating (later intents).
WHY: FR-2.2(c) makes "initiation of a tracked playback event" a lazy-insert
trigger; the event is the only metadata source available at that moment.

**D6. Pipeline shape: one bounded `asyncio.Queue` (maxsize 1000) + one
worker task.** The listener callback enqueues raw state changes; the worker
feeds the session tracker and applies transitions to the DB. A queue-full
condition drops the *oldest* event (counter) — never backpressures the WS
reader (NFR-2). Every per-event failure is caught, counted, and logged; one
bad event never stops the worker or the listener.
WHY: single writer/reader connection (invariant 17) already serializes DB
work, so one worker is the minimal correct form; the queue decouples the
network loop from DB latency (NFR-2).

**D7. HA reachability is optional; the app always starts.** No token
resolvable → telemetry disabled (one warning log, `/api/telemetry` reports
`enabled: false`). HA unreachable or auth rejected at startup → background
reconnect with exponential backoff (1 s → 30 s cap; 60 s after
`auth_invalid`); the app serves regardless, mirroring the
"unreachable MA must never block app start" pattern (invariant 19,
backend-foundation unit-03 criterion 6).
WHY: dev hosts have no HA at all; Supervisor restarts are routine. Telemetry
is a sidecar enhancement, not a liveness dependency.

**D8. Configuration (env, same style as invariants 15/18/20):**
`HA_WS_URL` (explicit full WS URL, testing/exotic deployments) → else,
`SUPERVISOR_TOKEN` present → `ws://supervisor/core/websocket` → else
`HA_BASE_URL` (default `http://homeassistant:8123`) →
`ws(s)://<host>/api/websocket`. Token: `SUPERVISOR_TOKEN` (Supervisor-
injected standard), else `HA_ACCESS_TOKEN` (dev-host long-lived token).
WHY: the Supervisor proxy needs no knowledge of HA's address and is the
documented app path; the direct path keeps the dev loop working without a
Supervisor.

**D9. v1 scope guards.** No inbound scrobble endpoint or external
ingestion of any kind (invariant 13, FR-2.4 parked). No HA event emission
(intent 7). No per-user attribution: event `context.user_id` is ignored and
counters stay global on `tracks` (invariant 6; per-user history is intent
9).
WHY: each is a settled scope decision with its own intent; mixing them in
here would freeze unvalidated designs (invariant 13's WHY).

**D10. Observability: `GET /api/telemetry`** returns `{enabled, connected,
counters: {events_received, media_player_events, plays, skips,
unresolvable, dropped, errors}}` — Ingress-aware like every route
(invariant 10/14).
WHY: a sidecar whose only effect is background DB writes needs a cheap
surface to prove the loop is alive; the endpoint is also what the
end-to-end tests assert against.

### Known limitations (accepted, not defects)

- A process restart mid-track re-counts that play at bootstrap
  (`get_states` sees it playing). Window = restarts that land during a
  track; accepted for v1 (no persistent session state).
- Repeat-one counts once per session (D4).
- Grouped players: each member entity counts its own playback.
- A stop is never a skip (D3); a track killed by a crash/HA-restart
  mid-play counts as a play, never a skip.

## Domain model

### Entities

- **PlayerState**: one `media_player.*` entity's current state —
  `entity_id`, HA state (`playing`/`paused`/`buffering`/`idle`/`off`/
  `unavailable`), attributes (`media_content_id`, `media_content_type`,
  `media_title`, `media_artist`, `media_album_name`, `media_duration`,
  `media_position`, `entity_picture`).
- **PlaybackSession** (in-memory, per entity): the current
  `media_content_id`, whether its play was counted, whether its track was
  resolvable, and the identity of the resolvable track.
- **Transition** (derived): `play` (ref + metadata fields for lazy
  insertion) or `skip` (ref only).
- **Track (indexed)**: as in intent 1; this intent is what actually
  creates rows via the (c) trigger of invariant 2.

### Relationships

- An entity hosts a sequence of PlaybackSessions; each session yields at
  most one play and at most one skip.
- A Transition references exactly one `(provider, provider_item_id)`;
  the pipeline resolves it to a `tracks` row (creating it on first play).

### Data sources

- **Home Assistant event bus** (WS, fact 1/2): the only source of playback
  events in v1.
- **Music Assistant** (facts 3/4): not called at all by this intent — the
  MA client stays untouched (invariant 8 unaffected); its URI/item model is
  the resolution contract.
- **SQLite**: existing `tracks` table; no schema change in this intent.

### Data gaps

- `media_duration`/`media_position` may be absent on non-MA entities or
  transient states — handled by D3's undercount rule, but coverage on
  exotic players is untested against a live HA (manual verification only).
- Whether a future MA version changes the `current_media.uri` shape would
  silently disable resolution — the `unresolvable` counter at
  `/api/telemetry` is the tripwire; pin the shape in fixtures (fact 4).

## Success criteria

- [ ] The listener connects to a (mock) HA WS server, authenticates with the
      token, bootstraps via `get_states`, subscribes to `state_changed`, and
      delivers only `media_player.*` state changes (tests, mock WS server).
- [ ] Reconnect on disconnect: re-auth, re-subscribe, re-bootstrap; HA down
      at startup retries in the background with the app still serving; no
      token → telemetry disabled (tests).
- [ ] The session tracker derives play/skip from raw state streams per D3/D4
      exactly: dedup against attribute ticks, pause/resume no-ops, the
      position rule (including no-data → no skip), stop → no skip (tests).
- [ ] End-to-end (mock HA WS + `TestClient`): first play of an unindexed
      track creates a `tracks` row with a UTC `date_added` stamped exactly
      once, `play_count = 1`, `last_played` set; an early content change
      sets `skip_count = 1` on the old row and starts the new track's play;
      a late content change (≥ 50 %) produces no skip; unresolvable content
      creates no row (tests).
- [ ] Telemetry never breaks serving: with HA down, `/api/health` is 200
      and `/api/telemetry` reports `enabled: true, connected: false` (test).
- [ ] `GET /api/telemetry` reports enabled/connected/counters and honors
      `X-Ingress-Path` in both serving shapes (invariant 14) (test).
- [ ] All quality gates pass (tests, ruff check, ruff format).

## Context

- Spec: `project_specification.md` — §1 (architecture "Event Listener" box),
  US-05/US-06/US-09, FR-2.2/FR-2.3 (FR-2.4 PARKED, invariant 13), NFR-1/NFR-2,
  §5 step 2 (the "scrobble webhook endpoint" sentence is out of scope per
  invariant 13), §6.1 (global counters in v1; per-user later).
- Invariants: 2 (lazy insertion is the only write path), 3 (date_added once,
  UTC), 4 (one row per provider item), 6 (global counters in v1), 8 (MA
  calls only via `app/ma/` — not used here), 10/14 (Ingress), 13 (scrobble
  parked), 16 (UTC ISO-8601 via `now_utc()`), 17 (single connection),
  19 (external dep may be down at start).
- Foundation shipped by intent 1 that this builds on:
  `get_or_insert_track` / `update_playback_stats` / `TRACK_FIELDS`
  (`backend/app/db/repositories.py`), `Database` + `now_utc()`
  (`backend/app/db/database.py`), the `create_app` lifespan
  (`backend/app/main.py`), env-config style (`backend/app/ma/config.py`),
  the mocked-MA + `TestClient` test patterns (`backend/tests/`).
- Docs indexed in docs-mcp: `home-assistant` (WS API, apps),
  `music-assistant` (HA integration), `websockets` (client library, added
  2026-10-15 for this intent), plus the intent-1 set (fastapi, pydantic,
  aiosqlite, httpx, pytest, pytest-asyncio, docker, code-review-guide).
- Verification policy: tests-only — the mock HA WS server (an asyncio
  `websockets.serve` in the test suite speaking the minimal HA protocol) is
  the observation device; container checks stay manual (human) work.
