# Report — intent 5 `playback-plan-api` elaboration (2026-10-31)

UNIT playback-plan-api (elaboration): COMPLETE

GO/NO-GO CHECK
  What it was: produce `.ai-dlc/playback-plan-api/intent.md` + unit specs
  covering every decision the task named — the §6.3 seam under MA 2.10.x
  reality (B2), provider/stream-URL assumptions grounded in the
  music-assistant docs/source via docs-mcp and the 2.10.6 tag rather than
  memory; §6 LOCKED decisions untouched (no spec change was needed — the
  §6.3 field names and "short-lived, resolved through Music Assistant"
  wording survive literally, with `stream_url` carrying what MA genuinely
  gives and full playback delegated to the MA queue per B2's disposition);
  invariants respected (2, 4, 5, 6, 7, 8, 9, 10, 14, 18, 19, 23, 25, 28,
  29 — each cited at its decision); AGENTS.md ask-before-adding-a-dependency
  satisfied by shipping **zero** new dependencies backend or frontend
  (D8.6); quality_gates per unit (backend trio U1–U3, all seven U4–U5);
  Completion Criteria phrased as OBSERVED behaviour; build steps sized so
  **one step = one fresh flash-class (Qwen) sub-agent session** (the
  user's construction-time constraint, made a standing rule in
  "Pipeline re-instantiation notes" + the backlog Resume playbook);
  backlog updated (intent 5 row + Resume-playbook paragraph in intent 4's
  shape).
  Did you run it:        YES
  What you observed:
  - All named decisions are locked D-decisions with WHYs in
    `.ai-dlc/playback-plan-api/intent.md`, each recorded as an explicit
    human choice in the 2026-10-31 session: D1 plan + delegated MA-queue
    playback (plan zero-MA; play = one `play_media`, `replace` fixed;
    `stream_url` null → lazy preview); D2 selectors playlist_id xor
    track_id xor (provider,item_id), un-indexed play never writes
    `tracks`; D3 `next_hint` = next-entry identity, no eager URLs;
    D4 `user_provider_priority` (schema v3) with exactly one consumer
    (quality = MA-owned non-goal with evidence); D5 play-launch UI +
    now-playing bar (5 s poll, three whitelisted commands); D6 the frozen
    six-route contract (human-accepted, incl. `music/item_by_uri`
    enrichment and the player pre-check); D7 MockMA behavioural state
    machine; D8 accepted scope guards; D9 five-unit chain with
    sub-agent-sized steps (chosen after an initial mis-tap re-confirmed).
  - The queue-delegation architecture is grounded on a NEW verified fact
    that narrows B2's disposition (below, OBSERVED #3): MA never exposes
    queue-session stream URLs to API clients. No option other than
    delegation was achievable; the impossible option (hidden-queue URL
    minting) is recorded as rejected-by-physics in D1 so no future session
    re-litigates it.

OBSERVED — actions I took and results I saw
  - Read the repo seams the intent builds on: `backend/app/main.py`
    (six routers + four handler registrations), `app/ma/client.py`
    (`_command` transport; `get_stream_url` = preview only),
    `app/ma/config.py` (`MA_STREAM_BASE_URL` port+2), `app/ma/models.py`
    (`StreamUrl.uri` docstring already points intent 5 at it),
    `app/db/playlists.py::get_items` (static + smart membership — the plan
    builder reuses it, no rule-compiler duplication), `app/db/schema.py`
    (v2 + idempotent `migrate` — v3 precedent confirmed),
    `app/db/repositories.py`/`app/db/users.py`, `tests/ma_fixtures.py`
    (`MockMA` commands confirmed: providers/browse/search/preview only —
    **no queue commands**, hence U1), `tests/mock_ma_server.py`,
    `frontend/src/{components,views,lib,e2e}` file lists (real
    file-ownership lists in the unit specs; `TrackContextMenu.tsx` is the
    invariant-29 surface).
  - docs-mcp `music-assistant`: read `www.music-assistant.io/api` in full
    (`player_queues/play_media` + `player_queues/items` examples —
    `queue_id == player_id` unless grouped, limit ≤ 500 documented caution),
    `/usage` (queue semantics), `/faq/tech-info` (Stream Selection:
    highest quality by sample rate → bit depth → codec, local wins ties;
    Track Queueing: native-enqueue vs flow mode — MA's queue engine owns
    playback quality), `/settings/core`, `/audiopipeline`, provider pages
    (per-provider quality settings) → facts 3, 8, 9, 11.
  - MA **2.10.6 source** via `gh api` (tag pinned to the invariant-18 /
    B2 verification baseline; `music-assistant/server` + `music-assistant/models`):
    - `controllers/streams/controller.py`: route table
      `/single/{session_id}/{queue_id}/{queue_item_id}/{player_id}.{fmt}`
      (lines 524–539, 651) and `stream_single_item` handler 404s unless
      `session_id == pq_data.session_id` (677–680) — B2's shape confirmed.
    - `controllers/player_queues/controller.py`: `@api_command` inventory
      (all/get/items/get_active_queue/play_media/play/pause/next/previous/
      seek/play_index/transfer/…); `play_media` signature takes a **list**
      of `MediaItemType | ItemMapping | str` with `option: QueueOption`
      (enum values `play|replace|next|replace_next|add` in models
      `enums.py`); queues created in `on_player_register` (no headless
      queue).
    - `controllers/players/controller.py`: `players/all|get|cmd/play_pause|
      cmd/next|cmd/previous|cmd/volume_set|…` (the D6 whitelist is a real
      subset); command scopes (`QUEUES_READ/CONTROL`, `PLAYERS_READ/CONTROL`).
    - `music_assistant/models/player_queue.py`: full `PlayerQueue` field
      dump — **no session field**; `queue_item.py`: `streamdetails`
      present; `streamdetails.py`: full dump — `path` AND
      `queue_session_id` are `serialize="omit"`; `enums.py` `EventType` —
      no stream-start event. ⇒ **the session URL is unreachable from the
      command API** (fact 5, the decisive one).
    - `controllers/webserver/controller.py`: route list includes `/preview`
      and `/api`, **no `/stream`** (fact 7); `providers/sendspin/` exists
      in 2.10.6 (fact 10, context for the separate mobile clients).
  - Verified the merged backend was green at elaboration time (below,
    GATES) — no code touched; the only writes are under `.ai-dlc/` and
    `.agent/reports/`. Commit `7a3f8a0` carries the six spec files.
  - Read `.agent/verification-protocol.md` + `.agent/reports/
    ingress-ui-elaboration-report.md` and matched the precedent's report
    shape and the ingress-ui frontmatter/unit conventions
    (`workflow: tdd` on U1 mirrors intent 4's U6 precedent;
    `depends_on` chain; per-unit gate applicability in the intent's
    re-instantiation notes).

NOT VERIFIED — implemented but not exercised, and why
  - **No live Music Assistant** (AGENTS.md tests-only policy): every MA
    fact above is documentation + source reading of the 2.10.6 tag, not an
    exercised server. U1–U3 will observe against `MockMA`, whose fidelity
    is exactly these citations; a real-MA smoke of `GET /api/players` /
    plan / play (read-only per AGENTS.md) remains optional human work and
    belongs in U2's report NOT VERIFIED.
  - MA token scope assumption (D8.8 / fact 12): the server does enforce
    `QUEUES_CONTROL`/`PLAYERS_CONTROL` scopes (seen as `required_scope`
    decorators), but whether the configured LLAT carries them was not
    exercised; failure mode recorded (structured 502 `ma_error`).
  - `/preview` and artwork browser-reachability: the e2e mock serves no
    audio/images (intent-4 D8's known limitation inherited); only the
    null/fallback path is observable in tests.
  - The MA dev line (2.11.0.dev* tags) was NOT examined — the intent is
    pinned to the 2.10.x baseline like invariant 18; behaviour on a future
    MA upgrade is outside this record.
  - Container checks: **expected N/A** (no Dockerfile change in any unit);
    if one appears during construction it is manual (human) work per the
    tests-only device policy.

DEVIATIONS — anything not done as the spec'd
  - **D4 re-rank consumer precision (raised for the human, recorded in
    intent.md D4 + U3).** In session, D4(b) was worded "the single-track
    plan resolves the track across the table and uses the highest-priority
    in-scope provider". The written spec applies the re-rank **only** to
    the un-indexed `(provider, item_id)` candidate — `track_id` pins and
    playlist rows are never re-ranked — so no explicit user pick is ever
    silently overridden. If the human wants the broader reading (re-rank
    under `track_id` too), the change is confined to U3 step 2 + two U3
    criteria; everything else is unaffected.
  - None otherwise: the accepted decisions D1(a)/D2(b)/D3(b)/D4(b)/D5(c)/
    D6(accepted)/D7(b)/D8(accepted)/D9(b — re-confirmed after an initial
    mis-tap) are what the files record. The blockers file was NOT touched
    (B2's disposition updates at U2's merge, per the backlog's standing
    rule).

GATES
  cd backend && uv run pytest -q:
    546 passed, 3 skipped, 1 warning in 34.58s
  cd backend && uv run ruff check .:
    All checks passed!
  cd backend && uv run ruff format --check .:
    67 files already formatted
  cd frontend && npm run test:unit:
    Tests  223 passed (223)
  cd frontend && npm run lint:
    (eslint . — clean, no output)
  cd frontend && npm run build:
    ✓ built in 1.42s (pre-existing chunk-size warning)
  cd frontend && npm run test:e2e:
    32 passed (45.5s)
  (Baseline at elaboration time — the elaboration touched no code.)

UNKNOWN — behaviour you could not explain
  - `players/all` payload optionality: `PlayerInfo.powered` was made
    nullable in the frozen U1 contract from the model reading, but the
    exact per-provider serialization wasn't dumped; U1's fixture + tests
    pin the observed shape, so a wrong assumption surfaces there, not in
    U2.
  - MA's plain-text 400 body for `play_media` on an unknown queue: the
    status code was observed in source (aiohttp raises), the human-readable
    detail string the mock imitates is representative, not verbatim.

## Notes for the future run (construction; NOT written to
## `.agent/overnight-pipeline.md`, which is re-instantiated separately)

- Run-configuration inputs are in the intent's "Pipeline re-instantiation
  notes": the five-unit serial chain with slugs/branches/spec paths; gate
  applicability (U1–U3 backend trio, U4–U5 all seven); zero external deps
  (the standalone mock-MA server gains queue commands in U1); review
  grounding unchanged (docs-mcp `music-assistant` + the intent's
  source-cited facts section is the MA authority — fixture-vs-source drift
  is a finding, cite the fact number in review); prior state (intents 1–4
  merged PRs #1–#18; main green at 546+3-skip / 223 / 32).
- The build-agent sizing rule is normative for this run (flash-class
  model): one unit-spec step per sub-agent; if a step needs two modules'
  design decisions at once, it was mis-specified — stop and re-spec
  rather than merge steps.
- U1 is `workflow: tdd`: record the red run in the unit report before
  implementation (the intent-4 U6 precedent).
- At U2's merge: update `.agent/blockers.md` B2's disposition
  ("addressed by intent 5 U2 — queue delegation shipped; the per-item
  full-track URL remains impossible, fact 5") in that same flow.
