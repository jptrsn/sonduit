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
created: 2026-10-31
status: pending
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

# Playback Plan API: Provider-Agnostic Plan + MA Queue Delegation (Quality/Source Preferences)

## Problem

Spec §6.3 (LOCKED) promises the seam everything else builds playback on: a
single endpoint returning an ordered array of
`{track, provider, provider_item_id, stream_url, duration, artwork_url,
next_hint}`, stream URLs "short-lived, resolved through Music Assistant —
sonduit never re-streams or buffers audio". The mobile clients and the
Subsonic layer (intent 6) are both named as consumers of this seam.

**The premise collided with MA 2.10.x reality (blocker B2, invariant 18),
and the collision is sharper than B2 recorded.** Verified against the MA
2.10.6 source and the music-assistant docs (2026-10-31, "Verified external
facts" below): a full-track stream URL is a queue-session URL that MA
**never exposes to any API client** — it exists only inside the `PlayerMedia`
MA pushes to player providers in-process. No command, no model field
(`StreamDetails.queue_session_id`/`path` are `serialize="omit"`), and no
event carries it. The only item-keyed playable URL obtainable from the
command API is the 60-second preview token URL (`/preview`). A queue exists
only per registered MA player.

Consequence: "the plan returns per-item full-track `stream_url`s" is not
achievable through MA's API by preference or by cleverness — only by
*delegating playback to MA's queue on a real player*, which is exactly what
B2's disposition ("resolved through Music Assistant per request — via a
queue, per request") and invariant 9 point to. The §6.3 response shape
survives, with `stream_url` carrying what MA genuinely gives.

## Solution

- **`app/ma/` extension** (invariant 8's single MA seam): typed client
  methods over the verified commands — `list_players` (`players/all`),
  `get_item_by_uri` (`music/item_by_uri`), `queue_play_media`
  (`player_queues/play_media`), `get_active_queue`
  (`player_queues/get_active_queue`), `queue_items` (`player_queues/items`),
  `player_cmd` (`players/cmd/{play_pause,next,previous}`).
- **`app/playback/`** — the internal seam intent 7 will also drive:
  `plan.py` builds the ordered `PlanItem` array (playlist / single indexed
  track / un-indexed `(provider, item_id)` candidate — zero MA calls except
  the documented one-call enrichment); `session.py` starts playback (one
  `player_queues/play_media` with the URI list, `REPLACE` fixed) and reads
  the queue back.
- **`app/api/playback.py`** — six routes: `GET /api/playback-plan`,
  `POST /api/playback-plan/play`, `GET /api/players`,
  `GET /api/players/{player_id}/queue`,
  `POST /api/players/{player_id}/cmd/{action}` (whitelisted to exactly
  `play_pause|next|previous`), and `GET/PUT /api/me/provider-priority`.
- **Schema v3**: `user_provider_priority (user_id, provider_id, priority,
  updated_at)` — per-user source preference with exactly one consumer (the
  un-indexed single-track re-rank, D4).
- **SPA (intent 4's D11 promise: "its UI comes with it")** — "Play on…"
  (track context menu + playlist header) with a player-picker dialog, and a
  minimal now-playing bar (artwork/title + Play-Pause/Next/Previous) for the
  last-started player, fed by polling sonduit only.
- **Test device**: `MockMA` grows the minimal behavioural queue state machine
  (D7) so "play playlist X on Kitchen → bar shows track 1 → Next → track 2"
  is *observed* at pytest and Playwright level. No live services.

## US/FR mapping

| Story / requirement | Unit(s) | How |
|---|---|---|
| §6.3 playback-plan seam (LOCKED) | U2 | `GET /api/playback-plan` with the §6.3 field names; `stream_url` per D1(a); queue delegation per request |
| §7 intent-5 line "stream URL resolution" | U1, U2 | resolution through the MA queue (full quality, MA-side) + the existing per-item preview route (60 s) — never bytes through sonduit (invariant 9) |
| §7 intent-5 line "quality/source preferences" | U3 | per-user provider priority with a single tested consumer; **quality is MA-owned by design** (D8.3 non-goal, evidence in facts 8–9) |
| US-10 (mobile clients via dedicated APIs) | U2 | the seam the mobile/Subsonic clients consume (§6.3); nothing client-specific is built here |
| US-01 (provider scope, invariant 19) | U2, U3 | re-rank and priority validation only ever consider in-scope providers |
| US-05/06 + invariant 2 (lazy insertion) | U2 | plan reads never write `tracks`; un-indexed play indexes only via the existing telemetry (c)-trigger — asserted as a criterion |
| FR-3.1 (Subsonic builds on the seam) | — | intent 6; the constraint from fact 5 is recorded there-to-inherit |
| NFR-1 (lightweight) | U2 | plan-only reads are pure SQLite (zero MA calls) |
| NFR-2 (responsiveness) | U5 | 5 s polling of one snapshot endpoint while the bar is visible; no WS client in the SPA |

## Verified external facts

Verified 2026-10-31 against the **MA 2.10.6 source** (tag `2.10.6`, repos
`music-assistant/server` + `music-assistant/models`) and docs-mcp
`music-assistant`. This section is the anti-fixture-drift anchor for the
whole intent (AGENTS.md: "Mocked MA responses are fixture data, not the real
API shape").

1. **Command transport** — `POST {MA_BASE_URL}/api`, JSON
   `{message_id, command, args}`, `Authorization: Bearer <token>`; typed
   errors per invariant 18. (Unchanged; `app/ma/client.py`.)
2. **Queue/player command surface** (source: `controllers/player_queues/controller.py`,
   `controllers/players/controller.py`): `player_queues/all|get|items|get_active_queue|
   play_media|play|pause|play_pause|next|previous|seek|play_index|transfer|…`;
   `players/all|get|cmd/play_pause|cmd/next|cmd/previous|cmd/volume_set|…`.
3. **`player_queues/play_media(queue_id, media, option, radio_mode,
   start_item, sort_by, start_from_beginning, shuffle)`** — `media` accepts
   a **list** of `MediaItemType | ItemMapping | str` (URIs): one call
   replaces-and-plays a whole playlist. `QueueOption` values: `play`,
   `replace`, `next`, `replace_next`, `add` (models `enums.py`).
   *Disposition (human, 2026-11-04 — resolves intent-5 U2 review F3):*
   sonduit sends `shuffle: False` on every launch. Omitting it let MA
   follow the queue's own persisted shuffle state (controller.py:513-517
   @ 2.10.6), so a queue left shuffled elsewhere played a positional plan
   out of order and mislabeled the index-position enrichment. v1 still
   ships no shuffle control (D8.4) — the client hardcodes False, no
   param is exposed.
4. **Full-track stream URLs are queue-session URLs**:
   `{stream_base}/{single|flow}/{session_id}/{queue_id}/{queue_item_id}/{player_id}.{fmt}`
   and the `single` handler 404s unless `session_id ==` the queue's **live**
   session (`controllers/streams/controller.py:524–539, 677–680`). Confirms
   B2's shape.
5. **The session URL is never API-visible (decisive).** The client-facing
   `PlayerQueue` model has no session field; `StreamDetails.path` and
   `StreamDetails.queue_session_id` are `serialize="omit"`
   (models `streamdetails.py`); `EventType` has no stream-start event
   (`queue_updated`, `queue_items_updated`, `media_item_played`, …). The URL
   is constructed by `resolve_stream_url` and delivered only to **player
   providers** in-process. There is no per-item full-track stream-URL command
   (invariant 18 stands).
6. **Queues exist per registered player** — `on_player_register` creates the
   `PlayerQueue`; `queue_id == player_id` unless grouped (docs `/api`,
   source `controllers/player_queues/controller.py`). No headless queue.
7. **`/preview` is the only item-keyed playable URL** the webserver serves
   (`controllers/webserver/controller.py` route list; 60 s token URL,
   invariant 18). No `/stream` file route exists in 2.10.6.
8. **MA owns cross-source stream selection**: at queue-resolve it picks the
   linked copy of highest sample rate → bit depth → codec, local winning
   ties (docs `faq/tech-info` "Stream Selection"). Sonduit cannot invoke
   this per item without the queue flow — which is why source preference is
   about *which row the plan pins*, not runtime quality decisions.
9. **Quality configuration lives in MA** (per-provider source quality,
   per-player output codec FLAC/MP3, normalization; docs `audiopipeline`,
   `settings/core`, provider pages). No sonduit-side quality knob exists to
   drive, hence D8.3.
10. **Sendspin player provider exists in 2.10.6**
    (`providers/sendspin/`) — the sanctioned route for a *client app* to
    play MA audio on its own device (register as a player). Context for the
    separate mobile projects; **no sonduit code** (D8.2).
11. **`player_queues/items` limit**: default 500; docs caution against
    > 500. Plan readback caps at 500.
12. **Command scopes**: queue commands require `QUEUES_READ/QUEUES_CONTROL`,
    player commands `PLAYERS_READ/PLAYERS_CONTROL`. Assumption (D8.8): the
    configured MA long-lived access token carries them (profile-issued
    LLATs from an admin do); failure mode is the existing `ma_error` 502.

## Design decisions

Locked in the attended elaboration session of 2026-10-31 (each option chosen
by the human; the rejected options and the reasoning are the record).

**D1. The seam = plan + delegated MA-queue playback. `stream_url` carries
what MA genuinely gives.** `GET /api/playback-plan?playlist_id=…` returns
the ordered §6.3 array with **no MA call**; full-quality playback starts via
`POST /api/playback-plan/play {player_id, <selector>}` → one
`player_queues/play_media` with the URI list → queue readback. `stream_url`
in plan items is `null`; clients resolve the 60 s preview per item, lazily,
through the existing stream-url route (the only per-item URL MA gives —
fact 5/7). Rejected: *plan-only* (intent 5 shipping no playback while
intent 7 swells; the seam would not be observable in this repo) and
*hidden-queue URL minting* (physically impossible per fact 5 — recorded so
no future session re-litigates it).
WHY: spec §6.3 + invariant 9 stay literally true (resolution through MA per
request, never bytes through sonduit); the whole quality/normalization/
gapless stack stays MA's; intents 6/7 inherit one internal function.

**D2. Plan selectors: `playlist_id` xor `track_id` xor
`provider`+`item_id`.** The playlist selector is the §6.3 headline path
(static via stored positions, smart via the frozen rule compiler). The
single-track forms serve row-level "Play now" affordances: `track_id` pins
an indexed row; `provider`+`item_id` plays an **un-indexed** browse/search
candidate (URI composed; metadata enriched via one `music/item_by_uri`
call). Plan reads never write `tracks` — a tracked play indexes via the
existing telemetry (c)-trigger, never inline. Selector XOR enforced by the
request model (standard 422). Rejected: ad-hoc item-list plans (no v1
consumer; invites playlist-without-playlists).
WHY: browse/search rows are exactly what users hit "play" on before
anything is lazy-indexed (invariant 2); pinning rows honours invariant 4's
provenance.

**D3. `next_hint` = next entry's `{provider, provider_item_id, uri}`**
(pure ordering, zero MA calls, `null` on the last entry; plus
`queue_item_id` when the response is queue-bound from D1's play readback).
Rejected: always-null (dead field) and prefetched preview URLs (N MA calls
per plan for 60 s tokens that expire before use — the exact staleness B2
warns about).
WHY: the hint schedules prefetch ("know what's coming, resolve late");
embedding expiring URLs in a cached response contradicts the invariant-18
history.

**D4. Source preference: `user_provider_priority` (schema v3) with exactly
one consumer.** `GET/PUT /api/me/provider-priority` (PUT = full replace;
provider ids validated against `provider_config`, unknown → 422). The one
consumer: the **un-indexed single-track** plan (D2) — after enrichment the
builder looks for in-scope sibling rows by invariant 4's dedup key
(`mb_track_id` exact, else normalized title/artist/album + duration bucket);
with a non-empty priority list the plan re-ranks to the highest-priority
in-scope sibling (ties: `provider_id` asc, lower number = preferred); empty
list or no siblings → the candidate as given. **`track_id` pins are never
re-ranked** (an explicit DB row choice is the user's); playlist rows are
never re-ranked (positions are the membership). Rejected: parking the whole
§7 scope line (deviation the human declined) and a full prefs object
(invariant-20's dead-config failure mode). **Quality is a documented
non-goal**: MA owns quality (facts 8–9); no sonduit field exists to enforce
it (D8.3).
Elaboration note (raised for the record): the re-rank consumer was
pinned to the un-indexed form specifically so no explicit user pin is ever
silently overridden — D4b's wording said "single-track plan", and this is
its precise, surprise-free reading.
WHY: one deterministic, testable rule keeps the table from being dead
configuration; in-scope-only respects invariant 19.

**D5. SPA: play-launch + minimal now-playing bar** (intent 4 D11's
"its UI comes with it"). Row context menu gains a third action "Play on…"
(all row kinds keep the two U6 context-menu actions — invariant 29's
no-kind-gating rule applies unchanged); the playlist header gains "Play on…"
→ `PlayerPickerDialog` (from `GET /api/players`; unavailable players
rendered disabled) → `POST …/play`. A fixed bottom `NowPlayingBar` shows
the **last-started player** this session: artwork + title/artist from
`GET /api/players/{id}/queue`, and exactly the three whitelisted controls
(Play/Pause, Next, Previous). State via **5 s polling** of the queue
snapshot while the bar is visible (interval a module constant, fake-timers
tested); the SPA talks only to sonduit (intent-4 boundary — no MA/HA WS in
the browser). Rejected: no-UI (breaks the merged D11 promise; leaves the
seam unobserved) and remote-control-lite (volume/seek/queue editing is the
independent Remote Control app's product surface — spec §1).
WHY: "start audio and not be blind about it" is the minimum that makes the
seam real end-to-end, and the queue readback doubles as the e2e observation
device. Zero new dependencies (D9's budget stays closed).

**D6. The frozen API contract.** (Human-accepted in session.)
- `GET /api/playback-plan` → `{selector, playlist: {id, name, is_smart} |
  null, generated_at, items: [PlanItem]}`. `PlanItem` keeps §6.3's names —
  `{track, provider, provider_item_id, stream_url, duration, artwork_url,
  next_hint}` — plus `title/artist/album/uri`; `track` = the row object or
  `null` (un-indexed). `stream_url` is `null` (D1/D3). Un-indexed items are
  enriched with **one** `music/item_by_uri` call (accepted in session: a
  plan that can't name its first item is hostile to intent-6 consumers).
  `playlist_id` is owner-scoped exactly like the D7 surface — the existing
  `PlaylistNotFound` → 404 `playlist_not_found` handler answers.
- `POST /api/playback-plan/play` → body `{player_id, <same selector
  forms>}` (XOR enforced, 422). One `play_media` call, `option: "replace"`
  **fixed** (no option param — no UI consumes it). Returns the same
  `PlanItem` array enriched from `player_queues/get` +
  `player_queues/items` (≤ 500, fact 11): each item gains `queue_item_id`;
  `next_hint` gains `queue_item_id`; response carries
  `queue: {queue_id, state, current_index}`.
- `GET /api/players` → fixed subset `[{player_id, name, available,
  powered}]` (never raw model passthrough).
- `GET /api/players/{player_id}/queue` → `{queue_id, state, current_index,
  current_item: {queue_item_id, uri, title, artist, artwork_url} | null,
  next_item: {queue_item_id, uri, title} | null, elapsed_time}`.
- `POST /api/players/{player_id}/cmd/{action}` → `action` is a `Literal`
  of **exactly `play_pause|next|previous`** (anything else → standard 422);
  200 with the queue snapshot shape above. The whitelist *is* the contract,
  asserted by test — a passthrough-command route is forbidden.
- `GET /api/me/provider-priority` → `{items: [{provider_id, priority,
  updated_at}]}` ordered by (priority, provider_id); `PUT` full replace →
  same body (single `BEGIN IMMEDIATE` transaction; unknown provider →
  422 `unknown_provider` via structured error; duplicate `provider_id` →
  422; priority `StrictInt >= 0`, lower = preferred).
- Player validation: `play`, `queue`, and `cmd` routes pre-check
  `player_id` against `players/all` → structured 404 `player_not_found`
  (pre-check accepted in session: play is not a hot path; plan-only stays
  MA-free).
- All routes under the existing `/api` family → Ingress duality (invariants
  10/14) per the existing pattern; structured `{"error": {"type",
  "detail"}}`; handlers for **specific** exception classes only (invariant
  23); MA errors keep answering 502/503 via the existing
  `register_ma_error_handlers`.

**D7. MockMA becomes a minimal behavioural state machine.** Two fixture
players (`kitchen-speaker` available, `bedroom-speaker` unavailable — pins
the disabled-picker case); `play_media` on an unknown queue → HTTP 400 (like
MA); on success stamps the queue (generated `queue_item_id`s, fixed
`session_id`, `state: playing`, items derived from the **received** URIs,
titles joined from the existing track fixtures when known);
`cmd/play_pause|next|previous` mutate `state`/`current_index`;
`get_active_queue`/`items` read that state. No timers, no randomness.
Rejected: static canned fixtures (the D1(a)/D5 criteria — bar reflects the
started playlist, Next advances — would go unobserved) and full-fidelity
emulation (we'd be writing MA's own test suite).
WHY: pins both contracts that matter — what sonduit *sends* MA (recorded
payload assertions) and what the client *sees back* (state assertions) —
while staying fixture-data in spirit; shapes mirror the 2.10.6-verified
models, cited in the mock's docstring.

**D8. Scope guards / non-goals (accepted in session).** (1) Subsonic
byte-streaming is intent 6's problem — no `stream`-style byte route here;
the fact-5 constraint is recorded here so intent 6 inherits facts, not
folklore. (2) No Sendspin / player-protocol code in sonduit (D8.2 of the
facts). (3) No quality knobs, no dead config — "quality = MA's, by design"
documented with facts 8–9. (4) Queue editing / seek / volume / shuffle /
repeat out of the SPA — the three-command whitelist is the entire control
surface. (5) No plan persistence, no new env vars / HA app options.
(6) **No new dependencies** backend or frontend (AGENTS.md ask rule —
nothing to ask while this holds). (7) Invariant-2 discipline as a criterion:
plan reads never write `tracks`; un-indexed play indexes via the telemetry
loop only. (8) MA token scope is an assumption (fact 12) with its failure
mode recorded, not silently absorbed.

**D9. Unit decomposition (five serial units; sub-agent-sized steps).**
U1 `unit-01-ma-queue-seam` (backend, **tdd**) → U2
`unit-02-playback-plan-api` (backend) → U3 `unit-03-provider-priority`
(backend) → U4 `unit-04-playback-launch-ui` (frontend) → U5
`unit-05-now-playing-bar` (frontend). **Build steps are the sub-agent
granularity** (the build sessions run Qwen flash-class models): every step
must be completable by one fresh sub-agent session — small file-ownership
lists, frozen contracts quoted in the brief, gates after every step. U1's
tests are the contract the rest of the intent builds against (hence tdd);
U3 is deliberately last of the backend trio because it touches the plan
builder in exactly one place.
WHY: units ≈ one PR/review each; steps ≈ one agent context each; contracts
frozen before fan-out so parallel correctness never depends on a model
guessing an interface.

## Domain model

### Internal seam (`app/playback/`, new)

- `plan.py` — `build_plan(db, user_id, selector) -> Plan`: reads only
  (`get_playlist`/`get_items` for playlists — smart membership flows through
  the frozen rule compiler, zero duplication; `get_track` for `track_id`;
  `music/item_by_uri` + in-scope sibling re-rank for the un-indexed form,
  D4); emits `PlanItem`s with `next_hint` chains. The **only** MA call is
  the un-indexed enrichment.
- `session.py` — `start_playback(db, ma, user_id, selector, player_id)` →
  validate player, compose URIs (indexed rows: `{provider}://track/
  {provider_item_id}`; un-indexed: as given/re-resolved), one
  `queue_play_media(..., option="replace")`, read back via
  `get_active_queue`/`queue_items`, return enriched plan + queue snapshot;
  `queue_snapshot(ma, player_id)` and `player_cmd(ma, player_id, action)`
  wrappers. Intent 7's `play_playlist` service is to call this function.

### Frontend state

- `PlayerPickerDialog` (opened from either launch affordance): one
  `GET /api/players` fetch per open; disabled rows for `available: false`.
- `NowPlayingBar`: owns `{playerId, snapshot, error}`; polls
  `GET /api/players/{playerId}/queue` every `POLL_INTERVAL_MS = 5000`
  (module constant) while mounted and visible; controls POST the whitelisted
  commands and render from the response. Session-scoped (last-started
  player); no cross-component events needed (invariant 28's two `sonduit:*`
  events remain the only cross-component channel — the bar is self-contained
  and must not become a third event channel).

### Data gaps (rendered, not hidden)

- Un-indexed candidate rows carry `track: null` until the telemetry loop
  indexes them (D8.7).
- Queue snapshot is `null`/state `IDLE` for a player that never played —
  the bar renders nothing rather than lying.
- `available: false` players are listed but disabled in the picker (mock
  fixture pins the case).

## Success criteria

- [ ] `GET /api/playback-plan` (all three selectors) returns the §6.3 field
      names in playlist order (static: stored positions; smart: the frozen
      compiler's sort+limit) with **zero MA calls** on the playlist/pinned
      paths (test asserts the MA mock received no command) (pytest).
- [ ] Plan reads never write `tracks` — byte-identical rows after any plan
      GET; un-indexed play leaves indexing to the telemetry trigger
      (asserted absence pre / post) (pytest, invariant 2).
- [ ] `POST /api/playback-plan/play` sends **exactly one**
      `player_queues/play_media` with the ordered URI list,
      `option: "replace"`, to the requested player, and returns the
      readback-enriched items + queue snapshot (payload asserted against the
      MockMA state machine) (pytest).
- [ ] `stream_url` is `null` in plan items; the existing per-item preview
      route still resolves (regression pin, invariant 18).
- [ ] `next_hint` chains correctly (last entry `null`; queue-bound responses
      carry `queue_item_id`s).
- [ ] `player_cmd` route answers only `play_pause|next|previous`; `seek`
      (etc.) → 422; unknown player → structured 404 `player_not_found` on
      play/queue/cmd routes; MA failures → existing 502/503 (pytest).
- [ ] `GET/PUT /api/me/provider-priority`: replace semantics, validations,
      per-user isolation (invariant 6/7), and the D4 re-rank (sibling
      re-rank only for the un-indexed selector; `track_id` pins and playlist
      rows never re-ranked; out-of-scope siblings excluded — invariant 19)
      (pytest, schema v3).
- [ ] "Play on…" launches from the track context menu (all row kinds) and
      the playlist header; picker disables unavailable players; exactly one
      POST fires (vitest + e2e, both Ingress shapes).
- [ ] Now-playing bar: after launch shows item 1 from the mock queue; Next
      → item 2; Play/Pause toggles; controls hit only the whitelisted
      routes; polling observable via fake timers and stops when hidden
      (vitest + e2e).
- [ ] Ingress duality for every new route (invariant 14) (pytest); SPA
      sends no identity headers (invariant 25) (api.test.ts pin extended).
- [ ] All quality gates pass (backend trio for U1–U3; all seven for U4–U5).
- [ ] Container checks (none expected — no Dockerfile change) stay manual
      (human) per the tests-only device policy; N/A recorded in the report.

## Context

- Spec: §1 (playback/output is MA's; §6.3 the seam), §6.3 LOCKED, §6.4
  (offline licensing — untouched here), §7 intent-5 line, US-10.
- Invariants binding this intent: 2 (plan never writes `tracks`), 4
  (dedup key is the re-rank's join key; rows pin provider), 5 (raw SQL), 6/7
  (priority is per-user; identity via header only), 8 (all MA calls through
  `app/ma/`), 9 (never re-stream), 10/14 (Ingress), 18 (MA command-API
  transport, preview semantics), 19 (in-scope only), 23 (specific-class
  handlers), 25 (no client identity), 28 (the two `sonduit:*` events remain
  the only cross-component channel), 29 (context-menu actions ungated).
- Frozen upstream (do not re-derive): the D7 playlist contract +
  `PlaylistNotFound`/`get_items`, the rule compiler (smart membership),
  `app/ma/client.py` transport + `tests/ma_fixtures.py` track/provider
  fixtures, `conftest.client` (temp DB + mocked MA + HA scrub), the
  structured error model, `frontend/src/lib/api.ts` conventions, the
  `VirtualTable`/context-menu/`PlaylistView` surfaces (intent 4).
- B2 disposition: **addressed, not silently fixed** — this intent implements
  the queue-based design B2 named; the blockers entry gets its disposition
  update in the U2 merge report (the blockers *file* is updated by the
  pipeline, not by elaboration).
- Verification policy: tests-only (pytest trio + vitest/e2e against uvicorn
  + the mock-MA server); container work is manual (human).

## Pipeline re-instantiation notes

(For the session that re-instantiates `.agent/overnight-pipeline.md`'s Run
configuration from this intent; the config file itself is not touched by
elaboration.)

- **Unit chain** (strict serial): `unit-01-ma-queue-seam` →
  `unit-02-playback-plan-api` → `unit-03-provider-priority` →
  `unit-04-playback-launch-ui` → `unit-05-now-playing-bar`. Branches
  `ai-dlc/playback-plan-api/<unit slug>`; specs
  `.ai-dlc/playback-plan-api/<unit slug>.md`.
- **Gates**: the seven frontmatter commands. U1–U3 (backend-only) run the
  three backend gates; U4–U5 run all seven. No CI changes (both jobs exist).
- **Build-agent sizing rule (this run is explicit — build agents run Qwen
  flash-class models):** one build step = one fresh sub-agent session. Each
  step in a unit spec names the files it owns, quotes the frozen interfaces
  it must match verbatim (models, command names, fixture ids), and lists the
  gates to re-run. If a step would need to hold more than one module's
  design decisions at once, it is split before the run, not during it.
- **External deps**: none — e2e runs the standalone mock-MA server
  (`backend/tests/mock_ma_server.py`, extended by U1). No live MA/HA; if a
  live instance is ever used manually, it is read-only (AGENTS.md).
- **Review grounding**: docs-mcp `music-assistant` (already indexed) is the
  authority for MA behaviour; `fastapi`, `pydantic`, `httpx`, `aiosqlite`,
  `pytest`, `vitest@3.2.4`, `playwright@1.56.1` pre-indexed from prior runs;
  frontend stack unchanged (intent-4 pins).
- **Prior state**: intents 1–4 merged (PRs #1–#18); main green at 549
  backend tests; frontend 223 unit + 32 e2e (both shapes); the ingress-ui
  manual container item closed 2026-10-30.
