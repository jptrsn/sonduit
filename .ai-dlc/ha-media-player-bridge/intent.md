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
created: 2026-11-07
status: approved
quality_gates:
  - name: backend-tests
    command: "cd backend && uv run pytest -q"
  - name: backend-lint
    command: "cd backend && uv run ruff check ."
  - name: backend-format
    command: "cd backend && uv run ruff format --check ."
  - name: frontend-tests
    command: "cd frontend && npm run test:unit"
  - name: frontend-lint
    command: "cd frontend && npm run lint"
  - name: frontend-build
    command: "cd frontend && npm run build"
  - name: frontend-e2e
    command: "cd frontend && npm run test:e2e"
---

# HA Media-Player Bridge: play_playlist Command, Playback Events, Playlists as HA Media Sources

## Problem

Spec §6.5 (LOCKED) promises the HA add-on three integration surfaces:
`homeassistant_api: true` (shipped in intent 1), **expose playlists as HA
media sources + a `play_playlist` service**, and **emit playback events as HA
events for user automations**. Today the app has none of the latter two:
`HAEventListener` subscribes only `state_changed` and only *consumes*
`media_player.*` (invariant 21); nothing answers a command from the HA event
bus, nothing fires an event back out, and sonduit playlists are invisible to
the HA media browser.

The backlog's elaboration mandate: ground the command-delivery mechanism,
event firing, and media-source exposure in **primary sources** (facts 1–13
below — docs-mcp `home-assistant`, `home-assistant-apps`, `music-assistant`
are indexed for review grounding), and settle the three design forks (D1,
D3, D5) with the human.

**The hard collision (D5, human fork).** §6.5's "expose playlists as HA
media sources" cannot be delivered literally: HA media sources are
implementable **only by integrations** (fact 7) — an add-on/app cannot
register a `media_source` platform — and the obvious workaround (sync m3u
files into `/media`) is a verified dead end: the local media source's
browse filters every entry by `MEDIA_MIME_TYPES` (audio/video/image), and
m3u/m3u8 guess as `application/*`, so playlist files never surface or play
(fact 8). The closest honest thing — the intent-6 precedent (Subsonic
streaming, fact 11 there) — is to **mirror sonduit playlists into Music
Assistant's builtin playlists**, which already appear in the HA media
browser through the `music_assistant` integration's browse (fact 13). This
is the one design decision that bends the §6.5 wording and needs the
human's explicit approval; the two rejected alternatives are recorded with
their evidence, not dropped.

## Solution

- **Inbound command channel on the existing client (invariant 21):**
  `HAEventListener` gains a keyword-only `command_callback`/
  `command_event_type` pair — when supplied, the bootstrap subscribes a
  **second** `subscribe_events` for the custom `sonduit_command` type (HA
  requires one subscription per event type, fact 1) and routes matching
  event frames to it. No callback → byte-identical to intent 6 (regression
  criterion: `test_ha_listener.py` green unmodified). Either subscription
  failing ends the session (invariant 22 — unchanged semantics, now for two
  subscriptions).
- **`app/ha/bridge.py` (new):** the command router. Validates the payload,
  resolves the end user from the event's `context.user_id` through the
  existing `resolve_user_id` (invariant 7's `X-Remote-User-Id` UUID
  namespace; missing → `DEFAULT_USER_ID` — fact 2 is why identity must come
  from `context`, never be assumed from the session user), dispatches
  against a fixed action whitelist, and always answers with exactly one
  `fire_event` of `sonduit_command_result` (echoing `request_id`) over the
  listener's existing public `call()` (intent-6 U5's seam, reused verbatim).
- **`play_playlist` calls the frozen seam** — `app/playback/session.py`'s
  `start_playback(db, ma, user_id, selector, player_id)`, whose docstring
  names this intent as its consumer — never the HTTP routes. Zero writes
  (invariant 2: playback counters move only via the (c)-trigger the
  telemetry loop already owns); no per-item stream URL is composed or
  inspected anywhere (invariant 18 / B2).
- **Outbound playback events:** `TelemetryPipeline` gains an optional async
  `event_sink`, fired after each `play`/`skip` transition is applied (the
  same transitions that drive the counters, D4), which fires
  `sonduit_playback` via `listener.call()`. Fire-and-forget: a sink failure
  is logged and never touches counters or the worker (invariants 6/13
  pinned by test). Gated by option `SONDUIT_HA_PLAYBACK_EVENTS` (default
  `"true"`).
- **Playlists as media sources (D5, opt-in):** `app/media_source/mirror.py`
  reconciles sonduit playlists into MA **builtin** playlists via the
  verified commands (fact 9) — the same flow MA itself uses in
  `player_queues/save_as_playlist` (fact 10). Mirror names carry a
  `sonduit · <name> · #<playlist_id>` marker (stable across renames,
  collision-free, greppable), sanitized to MA's `is_safe_name` rule (fact
  12). Triggered at startup, after playlist mutations (one hook line in
  `app/api/playlists.py`), and by the `sync_playlists` command action;
  coalesced to one in-flight sync. Gated by option
  `SONDUIT_MA_PLAYLIST_MIRROR` (default `"false"` — it is the intent's only
  MA-**write** surface). Playback of a mirrored playlist is MA's own
  first-class flow (fact 10: `MediaType.PLAYLIST` is a queue-supported
  input), so no sonduit code touches per-item URLs (invariant 18/B2 clean).
- **Zero new HTTP routes** (D6): the bridge is HA-event-bus only; the
  Ingress surface and its tests are untouched (invariants 10/14).
- **Zero new dependencies** (stdlib + httpx/FastAPI/Pydantic already
  present; AGENTS.md dependency rule satisfied).

## US/FR mapping

| Story / requirement | Unit(s) | How |
|---|---|---|
| §6.5 `play_playlist` service (LOCKED) | U1, U2 | `sonduit_command` inbound → frozen `start_playback` seam → `sonduit_command_result` |
| §6.5 playback events for automations (LOCKED) | U1, U3 | `sonduit_playback` fired from the telemetry play/skip transitions (fire-and-forget, counters pinned) |
| §6.5 playlists as HA media sources (LOCKED, mechanism bent per D5) | U4 | opt-in mirror into MA builtin playlists, surfaced by the `music_assistant` integration's browser (facts 7/8/13); human fork re-approved before U4 builds |
| US-09 / invariants 6/13 (metrics integrity) | U3 | sink failure never moves or drops counters (test) |
| US-05/06 + invariant 2 | U2 | `play_playlist` writes zero rows (byte-identity test over `tracks`/`playlists`/counters) |
| Invariant 7 (identity namespace) | U2 | `context.user_id` → `resolve_user_id` → per-user playlist ownership; missing → `default` |
| Invariant 18 / B2 | U2, U4 | no stream-URL composition anywhere; B2 tripwire stays green; MockMA `get_stream_url` untouched by these units |
| Invariants 21/22 (single HA client, command discipline) | U1 | one client, two subscriptions; any failed subscribe ends the session; reconnect re-subscribes both |
| Invariant 20 (options flow) | U3, U4, U5 | two new options via the existing `app/config.yaml` + `ha_options.py` bridge + conftest scrub |
| Invariants 10/14 (Ingress) | U5 | zero new routes — the existing ingress-guard tests stay green untouched (pin, not change) |
| US-10 (mobile clients) | — | unaffected: REST surface unchanged; the bridge serves HA automations, not the mobile clients |
| NFR-1 (lightweight) | U1–U4 | one WS connection reused; mirror is on-demand/coalesced, never a poll loop; playback events ride the existing transition flow |

## Verified external facts

Verified 2026-11-07 against primary sources (raw GitHub at pinned
versions + official docs pages; docs-mcp `home-assistant` /
`home-assistant-apps` / `music-assistant` indexed for review grounding —
same pattern as intent 5 facts 1–12). HA core = 2025.10.2; MA server =
2.10.6; music-assistant-models = 1.1.205; supervisor = main (branch);
HA apps docs + HA WS-API docs + media-source docs = current.

1. **HA WS API** (developers.home-assistant.io/docs/api/websocket):
   `fire_event` is `{id, type: "fire_event", event_type, event_data}` and
   its result frame carries `{"context": …}`; `subscribe_events` takes an
   optional `event_type`, and **listening to multiple event types requires
   multiple `subscribe_events` commands**; event frames are
   `{id, type: "event", event: {event_type, data, origin, time_fired,
   context}}`.
2. **core `websocket_api/commands.py` @2.10.2 (2025.10.2):**
   `handle_fire_event` is `@decorators.require_admin`; the fired event
   carries `connection.context(msg)` — i.e. `context.user_id` is the
   **authenticated session user** (the supervisor's user), never the
   end user → end-user identity must travel in `event_data`/`context`
   supplied by the *inbound* side. No rate-limit decorator on `fire_event`.
3. **core `auth/permissions/events.py` @2025.10.2:** `SUBSCRIBE_ALLOWLIST`
   contains only system event types → subscribing **or firing** a custom
   event type requires `connection.user.is_admin`.
4. **supervisor `api/proxy.py`:** apps authenticate with `SUPERVISOR_TOKEN`
   (requires `homeassistant_api: true`); the proxy forwards app WS traffic
   to the supervisor's **own privileged Core session**; the deny list is
   `DENIED_WS_TYPE_PREFIXES = ("supervisor/", "hassio/")` — ordinary HA
   commands pass; the module docstring names `call_service` and
   `subscribe_events` as the intended app uses (so `fire_event` passes the
   same gate).
5. **supervisor Core session is admin (inference, smoke-test in U5's
   NOT VERIFIED):** `homeassistant/module.py` runs `config/auth/list` on
   that session and core `components/config/auth.py` marks
   `websocket_list` `@require_admin` — the privileged session therefore
   satisfies facts 2/3 for proxied app connections.
6. **HA apps docs:** `config.yaml` supports `map:` entries
   (`{type: media, read_only, path}`), `stdin: bool`,
   `homeassistant_api: true` + `SUPERVISOR_TOKEN` +
   `ws://supervisor/core/websocket`; the `hassio.addon_stdin` action sends
   STDIN to an app (the D1-rejected alternative).
7. **HA media-source platform docs:** media sources are implementable only
   by integrations (`media_source.py` in the integration directory) — an
   add-on/app cannot register one.
8. **core `media_source/local_source.py` @2025.10.2:** browse builds items
   only for files whose guessed MIME is in `MEDIA_MIME_TYPES` (audio/video/
   image top-level); `.m3u`/`.m3u8` guess as `application/*` → playlist
   files never surface in (or play from) the local media source; the
   upload view is `@require_admin` + image/video/audio MIMEs only. → the
   "`/media` m3u" media-source option is **verified dead**.
9. **MA playlist commands @2.10.6** (registered in
   `controllers/music/media/base.py:194-231` with `api_base = "playlists"`,
   and `controllers/music/media/playlists.py:80-105`):
   `music/playlists/library_items` (args incl. `provider`, `search`,
   `limit` default **500**, `offset`, `order_by`), `music/playlists/get`,
   `music/playlists/get_playlist`, `music/playlists/create_playlist`,
   `music/playlists/add_playlist_tracks(db_playlist_id, uris)`,
   `music/playlists/remove_playlist_tracks`, `music/playlists/remove`,
   `music/playlists/update`, `music/playlists/playlist_tracks(item_id,
   provider_instance_id_or_domain, …)`. `create_playlist(name,
   media_types?, provider_instance_or_domain?)` **defaults to the builtin
   provider** (playlists.py:160-173) and enforces `is_safe_name`.
10. **MA plays builtin playlists first-class @2.10.6**
    (`controllers/player_queues/controller.py`): `MediaType.PLAYLIST` is a
    queue-supported input (line ~120); `get_playlist_tracks(playlist, …)`
    expands playlist → playable tracks (line ~1632); MA's own
    `player_queues/save_as_playlist` is exactly `create_playlist(name)` +
    `add_playlist_tracks(playlist.item_id, uris)` (lines 665-686) — the
    precedent for the mirror flow.
11. **MA `Playlist` model** (music-assistant-models 1.1.205,
    `media_items/media_item.py:384-396`): `provider`, `name`, `uri`,
    `owner`, `is_editable`, `is_dynamic` (+ `MediaItem` base `item_id`,
    `uri`). Track URIs are `{provider}://track/{provider_item_id}` —
    the form sonduit rows already carry (intent-5 fixtures).
12. **MA `is_safe_name` @2.10.6** (`music_assistant/helpers/security.py:
    33-35`): rejects `/`, `\`, `..` → the mirror sanitizes names (fact 9's
    create path raises `InvalidDataError` otherwise).
13. **HA `music_assistant` integration:** `media_player.py` delegates
    browse to `media_browser.async_browse_media` (line ~573) and playback
    to `mass.player_queues.play_media` (lines ~385-411, 502) — MA library
    playlists (incl. builtin ones) appear in the HA media browser under the
    Music Assistant source and play through MA, with **zero sonduit code**.

## Design decisions

- **D1 (human fork) — inbound transport = `subscribe_events` on the custom
  `sonduit_command` event via the existing `HAEventListener`.** Rejected:
  `hassio.addon_stdin` (fact 6) — a second inbound transport outside
  `app/ha/` (invariant 21's seam), a `stdin: true` `config.yaml` change,
  a container-lifecycle input no test harness can observe (tests cannot
  write to an add-on's STDIN), and two orderings to reason about instead
  of one. Rejected: a new HTTP route — §6.5 asks for a HA **service**
  (event-bus semantics); a route would also enlarge the Ingress surface
  (D6) and be unusable from automations without a token dance.
- **D2 — event names are the frozen contract, not options:** inbound
  `sonduit_command`; outbound `sonduit_command_result` (echoes
  `request_id` when supplied) and `sonduit_playback`. Constants live in
  `app/ha/events.py` (new, U1). Configuration would only create
  automation-YAML drift.
- **D3 (human fork) — command surface + result taxonomy.** v1 whitelist:
  `play_playlist` (U2) and `sync_playlists` (U4). `play_playlist` data:
  `{action: "play_playlist", playlist_id: int ≥ 1, player_id: non-empty
  str, request_id?: str ≤ 64}` — `player_id` is the **MA player id**
  (the frozen seam's parameter; HA entity-id mapping is out of v1 scope,
  same reasoning as intent-5 D8.4). Result data:
  `{request_id?, ok: bool, action, playlist_id?, player_id?, queue?:
  {queue_id, state, current_index}, items?: int, error_type?, error?}`.
  `error_type` taxonomy: `invalid_params`, `unknown_action`,
  `playlist_not_found`, `player_not_found`, `ma_unreachable`
  (`MAConnectionError`), `ma_error` (`MAAPIError`/`MAAuthenticationError`
  — MA refused the command), `disabled` (`sync_playlists` while the
  mirror option is off — the action is not offered), `internal`. (A bridge with no live listener
  never receives a command, so there is deliberately no `bridge_disabled`/
  `ha_unreachable` member; a result-event **delivery** failure is logged,
  not reported.) Identity:
  `event.context.user_id` → `resolve_user_id` (invariant 7; missing →
  `default`). Security note (documented, accepted): anyone who can fire an
  HA event (any automation author) can invoke whitelisted actions — the
  same trust domain as the HA user base; the whitelist bounds the blast
  radius to "start playlist playback on a known player".
- **D4 — playback events come from the telemetry transitions, not a second
  poller:** the pipeline's applied `play`/`skip` transitions (the
  counter-driving events) feed an optional async `event_sink` after the DB
  write, firing `sonduit_playback` with `{kind, entity_id, provider,
  provider_item_id, track_id?, title?, artist?, album?}` from the
  transition/row — **no fabricated user** (telemetry is user-less by
  design, invariant 6; the field is omitted, not guessed). Both feed and
  seed transitions fire (symmetry with the counters, documented — restarts
  may re-announce a still-playing item; automations should key on
  `time_fired`). Option `SONDUIT_HA_PLAYBACK_EVENTS` default `"true"`;
  off ⇒ no fire_event frames. Sink failure never propagates (invariants
  6/13).
- **D5 (human fork) — media-source mechanism = opt-in mirror into MA
  builtin playlists** (facts 7/8/13 make the literal reading impossible;
  intent-6's honest-substitute precedent). Sub-decisions: name marker
  `sonduit · <name> · #<playlist_id>` (stable across renames, collision-
  free across users; `is_safe_name`-sanitized, fact 12); membership =
  `get_items` (the same compiler the playback plan uses — smart playlists
  are **computed at sync time**, staleness documented); drift strategy =
  delete-and-recreate on any membership/name change (idempotent; sonduit
  is source-of-truth for the mirror — MA-side edits are reconciled away,
  documented); triggers = startup + playlist-mutation hook + the
  `sync_playlists` command action, coalesced to one in-flight sync; option
  `SONDUIT_MA_PLAYLIST_MIRROR` default `"false"` (it is the intent's only
  MA-**write** surface). Rejected with evidence: `media_source` platform
  (fact 7), `/media` m3u sync (fact 8).
- **D6 — zero new HTTP routes, zero Ingress change.** The bridge lives on
  the HA event bus; the existing ingress-guard test surface stays green
  untouched (pin, not change).
- **D7 — MockMA is extend-only; existing command behaviour is the
  regression criterion; the B2 tripwire stays green** (no unit of this
  intent composes, caches, or asserts on per-item stream URLs;
  `get_stream_url` is not called by any bridge code path).

## Domain model

- `backend/app/ha/events.py` (new, U1): `COMMAND_EVENT = "sonduit_command"`,
  `COMMAND_RESULT_EVENT = "sonduit_command_result"`,
  `PLAYBACK_EVENT = "sonduit_playback"` + result-event builder.
- `backend/app/ha/listener.py` (extend, U1): keyword-only
  `command_callback`/`command_event_type` on the constructor; per-event-type
  subscription tracking; `_dispatch` routes custom-event frames (outside the
  `media_player.` prefix filter) to the command callback; `_bootstrap`
  subscribes the second type when configured; invariant 22 semantics
  unchanged (either subscribe failing ends the session).
- `backend/app/ha/bridge.py` (new, U2): `HaBridge` — `async def
  handle_command(event: dict) -> None`: validate → resolve user → dispatch →
  fire exactly one result; action registry extended by U4 with
  `sync_playlists`.
- `backend/app/telemetry/pipeline.py` (extend, U3): optional
  `event_sink` param; called post-`_apply_play`/`_apply_skip`; failures
  logged.
- `backend/app/media_source/mirror.py` (new, U4): `MirrorCoordinator`
  (coalescing, `request_sync()`), name marker + sanitizer, reconcile over
  `ma.playlist_*` client methods.
- `backend/app/ma/client.py` (extend-only, U4): `playlist_library_items`,
  `playlist_create`, `playlist_add_tracks`, `playlist_remove` (names/args
  per fact 9, verbatim command strings).
- `backend/app/api/playlists.py` (one hook line, U4): fire-and-forget
  `request_sync()` after each mutating route's success.
- `backend/app/main.py` (wire, U2/U3/U4): construct bridge + sink, pass
  `command_callback` to the listener, start/stop the coordinator.
- `app/config.yaml` + schema (U5): `SONDUIT_HA_PLAYBACK_EVENTS`
  (default `"true"`), `SONDUIT_MA_PLAYLIST_MIRROR` (default `"false"`).
- `backend/tests/ha_ws_mock.py` (extend-only, U1): per-event-type
  subscription tracking, `fire_event` command recording + result,
  `send_command_event(...)` with configurable `context.user_id`.
- `backend/tests/ma_fixtures.py` (extend-only, U4): playlist-command
  handlers over an in-memory store (incl. `is_safe_name` rejection,
  fact 12).
- `backend/tests/conftest.py` (extend, U3/U4): env-scrub fixtures for the
  two new option vars (same leak-class pattern as `_ha_env_scrubbed`).

## Success criteria

- A `sonduit_command` `{action: "play_playlist", playlist_id, player_id}`
  injected into `MockHAServer` reaches the **frozen** `start_playback`
  seam — MockMA observes `player_queues/play_media` with `option:
  "replace"` and `shuffle: false` (inherited intent-5 assertions), and
  MockHA records exactly one `fire_event` of `sonduit_command_result`
  with `ok: true`, the echoed `request_id`, `queue.queue_id/state/
  current_index`, and `items`.
- Every failure branch answers exactly one result event with its taxonomy
  member (unknown action, bad params, missing playlist (PlaylistNotFound)
  /player (PlayerNotFound), MA transport down (MAConnectionError), MA
  refused (MAAPIError)) and writes zero rows: `tracks`, `playlist_items`, `play_counts`, `skips`
  byte-identical before/after (invariant 2).
- Per-user ownership holds: a command whose event `context.user_id` is
  user B cannot play user A's playlist (404-equivalent
  `playlist_not_found`), and the same playlist_id owned by the default
  user plays under the `default` fallback when `context.user_id` is
  absent (invariant 7).
- Playback events: injecting a `state_changed` play transition delivers a
  `sonduit_playback` fire_event whose data carries kind/entity_id/
  provider/provider_item_id and enriched title/artist/album; skipping
  yields `kind: "skip"`; with `SONDUIT_HA_PLAYBACK_EVENTS="false"` zero
  frames fire; with the fire path forced to raise, `plays`/`skips`
  counters and the `tracks` rows are **identical** to the passing run
  (invariants 6/13).
- Transport (U1): a fresh connect emits `get_states` + **two**
  `subscribe_events` frames (`state_changed` + `sonduit_command`); an
  unfiltered custom event never reaches the state callback and vice versa;
  a callback exception is logged, loop survives; either subscribe
  failing → reconnect + full re-subscribe (invariant 22); with no
  `command_callback`, traffic is byte-identical to intent 6 (existing
  tests untouched).
- Mirror (U4, option on): after `request_sync()` MockMA's store shows
  exactly `sonduit · <sanitized-name> · #<id>` per sonduit playlist with
  the right track URIs (`{provider}://track/{provider_item_id}`, fact 11);
  a second sync issues **zero** write commands (idempotence); rename +
  membership change ⇒ delete+recreate converges; smart playlists mirror
  computed membership; option off ⇒ MockMA's playlist command log is
  empty; `is_safe_name`-hostile names (slashes, `..`) are sanitized, never
  rejected-with-crash.
- Regression + gates: full backend suite green with the extended fixtures;
  `test_ha_listener.py`, `test_ha_config.py`, ingress-guard tests green
  unmodified; the seven quality gates pass (frontend gates are untouched-
  code regressions — no unit changes `frontend/`); B2 tripwire green.

## Context

- Invariants binding here: 2 (command writes nothing), 6/13 (sink cannot
  move counters), 7 (user namespace + default fallback —
  `app/db/users.py::resolve_user_id`, reused, not re-implemented), 8 (no
  duplicate MA calls on the command path — `start_playback` already owns
  its MA call budget), 9 (no audio bytes — none introduced), 15 (data dir
  untouched), 18/B2 (no stream-URL surface; tripwire stays), 20 (options
  via `app/config.yaml` + `ha_options.py` + conftest scrub), 21/22 (one
  client, command discipline), 23 (tests observe behaviour).
- The frozen seam is `backend/app/playback/session.py::start_playback`
  (docstring: "The internal seam intent 7 must reuse"); its exception
  surface (`PlayerNotFound` at session.py:37 + the plan-builder errors)
  is the bridge's mapping input — U2 maps what the seam actually raises.
- Reused seams: `HAEventListener.call()` (public, intent-6 U5),
  `TelemetryPipeline.ingest` (wiring shape at main.py:140-187),
  `MockHAServer.send_event`/`subscribed_count` (extend-only), `MockMA`
  (extend-only), the `resolve_user_id` helper.
- Manual (human) smoke for the supervisor-admin inference (fact 5),
  NOT VERIFIED in tests: with the real add-on installed, fire a
  `sonduit_command` from HA dev-tools (or an automation) and confirm the
  result event appears (`developer-tools → events → listen to events`)
  and the target MA player starts the playlist. Container/device checks
  are manual per the tests-only device policy (AGENTS.md).
- `.agent/blockers.md`: B1 resolved (operator duty), B2 open/upstream —
  this intent neither re-reports nor depends on either.

## Pipeline re-instantiation notes

- Branch from `main`: `ai-dlc/ha-media-player-bridge/unit-NN-<slug>` (NN =
  the unit number, `<slug>` the spec's file name suffix).
- Units are **strictly serial**: U1 → U2 → U3 → U4 → U5 (each
  `depends_on` the previous; later units edit earlier units' files with
  the spec-named scope, per the intent-6 U5 public-`call()` precedent).
- Gates: the seven above; no unit touches `frontend/`, so the four
  frontend gates run as untouched-code regressions only.
- Ledger: `.agent/reports/overnight-ledger-ha-media-player-bridge.md`
  (gitignored).
- One fresh sub-agent session per build step (standing rule); frozen
  contracts quoted verbatim into sub-agent briefs; sub-agents never run
  git.
- Review via the agentic-code-review skill with docs-mcp grounding
  (`home-assistant`, `home-assistant-apps`, `music-assistant` — already
  indexed); cap 3 review rounds per PR.
- U4 builds only after the human re-approves D5 — **ANSWERED
  2026-11-07: D1 (subscribe_events via the listener), D3 (command
  surface + taxonomy as specced) and D5 (MA-builtin mirror) all
  approved**; `status` flipped to `approved` the same day. Do not
  re-litigate the rejected alternatives without new evidence.
