# Unit 02 (play-playlist-service) — report

## Step 1 — router core

Status: COMPLETE (files: `backend/app/ha/bridge.py` NEW, `backend/tests/test_ha_bridge_command.py` NEW; commit SHA: pending (orchestrator))

GO/NO-GO CHECK
  What it was:     the router answers every injected/`handle_command`-delivered
                   command with exactly one `sonduit_command_result`
                   (`MockHAServer.fired_events` is the observable; U1's
                   recorded `fire_event`).
  Did you run it:  YES
  What you observed: every test path grew `fired_events` by exactly one per
                   command (settle + drain asserts), with the D3 result
                   shape on the success arm and its `error_type` on every
                   failure arm.

OBSERVED — actions you took and results you saw
  - Harness: real `MockHAServer` + real `HAEventListener` (command pair via a
    late-bound command_callback closure — the U2 main.py wiring shape) +
    `create_app`/`TestClient`-owned `Database` + `MockMA`; seeds via
    `POST /api/playlists` with `X-Remote-User-Id`; MA log cleared post-startup
    (the reconcile's `providers` call excluded) — same patterns as
    test_ha_bridge_transport.py / test_playback_api.py.
  - Validation matrix (16 param cases, direct `handle_command` with the
    frame's event dict) → each answered exactly one result event: non-dict /
    missing `data`, missing / non-str `action` → `invalid_params`;
    unregistered str action → `unknown_action`; `playlist_id` missing / 0 /
    -1 / `True` / `False` / `"5"` / `1.5` → `invalid_params` (bools rejected:
    `True` does not pass as 1); `player_id` `""` / 42 / missing →
    `invalid_params`; `request_id` 65 chars / 42 → `invalid_params` echoed
    WITHOUT `request_id` (never a silent drop). Every case: `MockMA.requests`
    empty (the seam is never reached — invariants 8/18) and
    `tracks`/`playlist_items`/`user_ratings`/`playlists` + play/skip counter
    dumps byte-identical (invariant 2).
  - Success (transport-injected `sonduit_command`, context user `alice`, 3
    seeded items, `request_id: "req-42"`) → fired event_data == exactly
    `{request_id: "req-42", ok: true, action: "play_playlist", playlist_id,
    player_id: "kitchen-speaker", queue: {queue_id: "kitchen-speaker",
    state: "playing", current_index: 0}, items: 3}`; MockMA saw exactly one
    `player_queues/play_media`; a second command without `request_id` →
    result without the key (echo only when supplied, D3).
  - `PlaylistNotFound` arms: unknown id 999999 → one `playlist_not_found`
    result with ids/action/request_id echoed; cross-user (playlist owned by
    `alice`, command context `user_id: "bob"`) → `playlist_not_found`, and
    the same command as `alice` → `ok: true` (negative-result control: the
    404-equivalent is per-user scoping, not a dead bridge — invariant 7).
  - `PlayerNotFound`: `player_id: "ghost-speaker"` → `player_not_found` with
    zero `player_queues/play_media` args (the seam's pre-check precedes the
    queue command).
  - MA taxonomy through the MockMA `fail` knobs (no monkeypatch): `connect` →
    `ma_unreachable`; `http500` (`MAAPIError`) and `http401`
    (`MAAuthenticationError`, the 401/403 subclass) → `ma_error`; ids echoed.
  - `internal` + defensive `ValueError`: seam monkeypatched (spec-sanctioned)
    to raise `RuntimeError("seam exploded")` → `ok: false` `internal`, one
    `logger.exception` line on `app.ha.bridge`, and NO
    "command callback failed" line from `app.ha.listener` (handle_command did
    not raise into the transport); `ValueError` arm → `invalid_params`.
  - Delivery failure (`MockHAServer(fail_commands={"fire_event"})`):
    `handle_command` did not raise; `fired_events` stayed empty (the refused
    frame is not recorded); one ERROR line from `app.ha.bridge`;
    `listener.connected` still True (public-call failure ends no session —
    invariant 22); the play still reached MockMA (command processed); after
    clearing the fault a subsequent command dispatched AND its result event
    landed (loop survives).
  - Identity (invariant 7): `context.user_id` owner-str → owner's rows
    observed as their URIs on the `play_media` args
    (`local://track/Alice-k{0,1,2}`); `user_id: None`, absent `context`
    (direct shape-level call), and non-str `user_id: 42` all played the
    default user's playlist (`ok: true`, items 2) without crashing —
    non-str reaches `resolve_user_id` as `None` (the helper's own
    `DEFAULT_USER_ID` fallback; `users.py` untouched).
  - Deadlock finding (pre-designed around, then repro-verified): a standalone
    script showed the bridge awaiting `listener.call` INLINE inside the
    command callback hangs forever — `handle_command` is itself awaited by
    U1's `_dispatch`, the session's sole reader, and `call()`'s result frame
    is only resolved by that reader (30 s timeout in the repro; the first
    command's `fired_events` entry alone masked it server-side). Script
    deleted; the finding is what drove the scheduled-fire design below.

NOT VERIFIED — implemented but not exercised, and why
  - Live `fire_event` admin privilege end-to-end (fact 5) — U5's manual smoke
    list (container/device checks are manual per the tests-only policy).
  - `main.py` wiring (bridge + second subscription iff a listener exists) and
    the `test_telemetry_app.py` extension — Step 2's scope; this step owns
    exactly bridge.py + its test file.
  - Deep `player_queues/play_media` arg pins (`option == "replace"`,
    `shuffle is False`) — Step 2 (S2) inherits the intent-5 pins; here only
    the one-play count and the media URIs were pinned.

DEVIATIONS — anything not done as the unit specified
  - The frozen flow says "ALWAYS fire exactly one COMMAND_RESULT_EVENT via
    `await listener.call(...)`". The inline await of `listener.call` is
    retained inside `_fire`, but the single fire is SCHEDULED
    (`asyncio.create_task`, strong-refs in `_bridge._pending_fires`) instead
    of awaited inside `handle_command`: `handle_command` is awaited by U1's
    `_dispatch` — the sole socket reader — so an inline await deadlocks the
    session against the very result frame it must read (repro above;
    U1's `call()` docstring scopes it to "safe to call concurrently from
    request handlers while the subscribe loop runs"). Every observable of
    the contract is kept: exactly one `fire_event` per `handle_command` call
    on every path, delivery failure logged (`logger.exception`) and never
    raised into the transport callback. Flagged for review: any U1-side
    alternative (dispatching command callbacks as tasks) would let this
    collapse back to a plain `await`; the bridge works with either.
  - `backend/app/main.py` wiring and `test_telemetry_app.py`: untouched
    (Step 2 per the unit spec's step split; also outside this agent's two
    owned files).
  - Validation-error precedence (which single `error` message when several
    fields are malformed) is not spec'd: implemented as first-failure over
    action → request_id → playlist_id → player_id, while ALL validated
    fields are echoed regardless (D3's "ids echoed only when they validated"
    / "request_id echoed when valid" applied per-field).

GATES
  uv run pytest -q:
    1135 passed, 3 skipped, 1 warning in 50.37s   (baseline 1107/3 + 28 new)
    targeted: 28 passed, 1 warning in 4.52s (ran twice, stable)
  uv run ruff check .:
    All checks passed!
  uv run ruff format --check .:
    105 files already formatted

UNKNOWN — behaviour you could not explain
  - none

## Step 2 — happy path + zero writes + wiring

FILES — created/modified (owned: main.py wiring lines only, the two test files)
  - `backend/app/main.py` (modified, wiring only): `from app.ha.bridge
    import HaBridge` + `from app.ha.events import COMMAND_EVENT` added to
    the top-level import block; inside the existing `if ha.enabled:` block
    the listener is constructed with `command_callback=lambda event:
    bridge.handle_command(event), command_event_type=COMMAND_EVENT` (deferred
    closure over the later-constructed `bridge`), then `bridge =
    HaBridge(database, ma, listener)`; `bridge: HaBridge | None = None`
    declared beside pipeline/listener; `application.state.ha_bridge =
    bridge` added next to `application.state.ha_listener`. Tokenless /
    HA-disabled ⇒ listener and bridge both stay None, no second subscribe
    (nothing else changed; S1's/telemetry's existing wiring lines untouched).
  - `backend/tests/test_ha_bridge_command.py` (extended, appended section
    only — S1's tests/imports untouched): `_seed_frozen_playlist` (the
    test_playback_api `_seed_playlist` verbatim: provider_item_id `f"k{i}"`)
    + `test_play_media_args_are_the_frozen_intent5_set` +
    `test_success_command_writes_nothing`.
  - `backend/tests/test_telemetry_app.py` (extended, appended-only — zero
    existing lines modified, including the import block; the S2 tests carry
    function-local imports for the frozen U1 names `COMMAND_EVENT` /
    `COMMAND_RESULT_EVENT` and `KITCHEN`):
    `test_ha_enabled_startup_subscribes_both_channels_and_round_trips` +
    `test_tokenless_startup_attaches_neither_listener_nor_bridge`.

OBSERVED — action → result, per criterion
  - Criterion 1 (deep play_media pins via the bridge, inherited intent-5):
    `sonduit_command {action: play_playlist, playlist_id: <seeded k0/k1/k2>,
    player_id: kitchen-speaker}` (default user) ⇒ MockMA received EXACTLY
    ONE `player_queues/play_media` whose args dict equals the intent-5
    frozen set byte-equal (structure copied from
    test_playback_api.py:327): `{"queue_id": KITCHEN, "media":
    ["local://track/k0","local://track/k1","local://track/k2"], "option":
    "replace", "shuffle": False}` — seed order preserved; observed through
    the bridge path, not HTTP. Result event: `items == 3`, `queue` keys
    exactly {queue_id, state, current_index} (full D3 shape left to S1's
    success test — no duplicate full-shape pin).
  - Criterion 2 (zero writes, success branch): side-connection SELECT
    dumps (the `_dump`/`_zero_writes` helper: tracks, playlist_items,
    user_ratings, playlists + (id, play_count, skip_count)) byte-identical
    before/after a successful command run; the MockMA log proves the
    command really played (anti-vacuous-pass control). Counters move only
    via telemetry (invariant 2).
  - Criterion 3 (cross-user) / 6 (delivery failure): already covered by S1
    (`test_cross_user_playlist_surfaces_as_not_found`,
    `test_result_delivery_failure_is_logged_never_raises`) — not
    duplicated per the step brief.
  - Criterion 7 (wiring both directions, through real `create_app`):
    HA-enabled + MockHAServer ⇒ after lifespan startup the single
    connection (invariant 21) shows subscriptions to BOTH `state_changed`
    (via `subscribed_count == 1`) and `sonduit_command` (U1's
    `conn.is_subscribed` surface); `app.state.ha_bridge is not None`; full
    round-trip: playlist seeded via POST /api/playlists (default user) ⇒
    `server.send_command_event({action: play_playlist, playlist_id,
    player_id: KITCHEN})` ⇒ `fired_events` records exactly one
    `sonduit_command_result` with `ok: True`, `action: play_playlist`,
    `items: 2`, `queue.queue_id == KITCHEN` — the acceptance-shaped proof
    the lambda→bridge→seam→fire_event chain is live end-to-end.
    Tokenless (HA_WS_URL at a live mock, no tokens) ⇒ `ha_listener is
    None`, `ha_bridge is None`, `server.connection_count == 0` (no
    subscribe of sonduit_command either), `fired_events == []` — intent-6
    behaviour untouched.

ASSUMPTIONS
  - `resolve_user_id(None)` fallback = default user (S1-pinned): the
    telemetry round-trip seeds without `X-Remote-User-Id` and injects with
    `send_command_event`'s default `context_user_id=None` — same namespace.
  - The lambda returning `bridge.handle_command(event)`'s coroutine
    satisfies U1's `CommandCallback = Callable[[dict], Awaitable[None]]`
    (coroutine objects implement Awaitable); no mypy gate exists in the
    trio.

DEVIATIONS
  - Wiring closure: the frozen contract's literal
    `command_callback=bridge.handle_command` is impossible at listener
    construction (HaBridge takes the listener — chicken-and-egg); the
    step brief sanctioned the deferred lambda. Chosen over a module-level
    closure factory: minimal diff, and the lambda is invoked only from a
    delivered event, long after `bridge` is bound in `create_app`.
  - `test_telemetry_app.py` import block left byte-identical per the
    append-only constraint ⇒ the two frozen-name/KITCHEN imports are
    function-local in the round-trip test (top-level merge would have
    tripped ruff I001 against the untouched block). Noted for review.
  - No existing test lines modified in either test file (deep pins are new
    tests, not edits of S1's success test).

NOT VERIFIED
  - Live `fire_event` admin privilege end-to-end (fact 5) — U5's manual
    smoke list (unchanged from S1).
  - Container checks (docker build / compose up) — manual per tests-only
    policy.

GATES
  uv run pytest -q:
    1139 passed, 3 skipped, 1 warning in 61.07s   (baseline 1135/3 + 4 new)
    targeted: 37 passed, 1 warning in 36.12s / 36.11s (ran twice, stable)
  uv run ruff check .:
    All checks passed!
  uv run ruff format --check .:
    105 files already formatted

UNKNOWN — behaviour you could not explain
  - none

commit SHA: pending (orchestrator)

---

STATUS: BUILD COMPLETE (Steps 1–2 landed; gates green; awaiting review)

GO/NO-GO CHECK — every unit-02 Completion Criterion → the OBSERVED entry:
  - Criterion 1 (play_playlist → seam → MockMA play_media replace/shuffle
    false + exactly one ok:true result with request_id/queue/items):
    Step 1 success test + Step 2 `test_play_media_args_are_the_frozen_
    intent5_set` (args byte-equal to test_playback_api.py:327).
  - Criterion 2 (every taxonomy branch → exactly one result event with its
    error_type; validation incl. bool-`playlist_id`/65-char `request_id`):
    Step 1 validation matrix (16 cases) + taxonomy tests.
  - Criterion 3 (ownership, invariant 7): Step 1 cross-user
    `playlist_not_found` (owner plays same id); non-str/absent context →
    `default` fallback.
  - Criterion 4 (zero writes byte-identity): Step 1 all branches + Step 2
    `test_success_command_writes_nothing` (SELECT dumps on tracks/
    playlist_items/user_ratings/playlists/counters).
  - Criterion 5 (no stream URL; B2; get_stream_url never called): bridge.py
    has zero stream/URL references (grep-verified) + orchestrator added the
    happy-path TOTAL-command pin (only the seam's four commands:
    players/all, play_media, get_active_queue, items — no stream/URL
    resolution); B2 tripwire green in the full suite.
  - Criterion 6 (result-delivery failure logs, never raises): Step 1
    `fail_commands={"fire_event"}` → no raise, session alive, later
    round-trip works.
  - Criterion 7 (main.py wiring both directions): Step 2 startup matrix in
    test_telemetry_app (HA-enabled ⇒ dual subscription + live round-trip
    through real create_app + ha_bridge set; tokenless ⇒ no listener/bridge,
    no WS).
  - Gates: backend trio below; no frontend/ files (`git diff main...HEAD
    --name-only` clean of frontend/).

NOT VERIFIED — and why
  - Live fire_event admin privilege end-to-end through the supervisor proxy
    (fact 5) — mock-verified only; live confirmation is U5's manual (human)
    smoke checklist (tests-only device policy).
  - The real MA `player_queues/play_media` accepting the frozen arg set —
    intent-5 fact-11 pins, MockMA-verified (source-verified at elaboration).

UNKNOWN — none

GATES (orchestrator's own final verbatim runs, post-review-round-1)
  uv run pytest -q:              `1141 passed, 3 skipped, 1 warning in 60.62s`
  uv run ruff check .:           `All checks passed!`
  uv run ruff format --check .:  `105 files already formatted`
  Commits: c7677d2 (S1), fd13ca8 (S2), 672cf1b (criterion-5 pin + report),
  + post-round-1 fixes (drain + boundary tests); pushed. BUILD_VERIFIED
  gates were 1139/3-skip; reviewer run (worktree, env-conditional skips
  active): 1142 passed/0-skip. frontend quartet N/A (no frontend/ files).

DEVIATIONS (unit-level, consolidated)
  - Fire scheduled as a strong-ref'd asyncio task rather than awaited inline:
    `handle_command` is awaited by `_dispatch`, the sole reader that resolves
    the public `call()`'s pending future — an inline await self-deadlocks.
    "Exactly one result event" stays observable (drain-before-assert).
    Accepted by the orchestrator after reviewing the reasoning; flagged for
    review round 1.
  - main.py wiring uses a deferred closure (`lambda event: bridge.handle_
    command(event)`) to break the listener↔bridge construction cycle while
    keeping both frozen constructor signatures; bound before any event can
    arrive.

---

## Review round 1 — APPROVE (orchestrator-posted; post-approval fixes below)

Reviewer: independent sub-agent, worktree at head 672cf1b, gates re-run
(1142 passed/0-skip in that env — 3 report-skips are env-conditional).
Mutation probes: no-op `_fire` fails all 31 command-path tests; double-fire
fails deterministically; deadlock claim independently re-derived from
listener.py and confirmed real. docs-mcp grounded: HA fire_event shape and
MA play_media args match real contracts; no fixture divergence. Findings:
no Major.

Post-approval fixes (this section's commit):
  - Minor 1 (pending fires lost at shutdown): added `HaBridge.drain()`
    (gathers `_pending_fires`, return_exceptions) and the lifespan now
    awaits it **before** `listener.stop()` (main.py). New test
    `test_drain_delivers_pending_result_fire_before_stop` observes the
    scheduled fire landing via MockHA `fired_events`.
  - Minor 2 (request_id 64 legal edge untested): added
    `test_request_id_of_exactly_64_chars_is_accepted` (echo + ok:true);
    off-by-one (`<= 63`) now fails the suite.
  - Nit 3 (action omitted from error results when `data`/`action`
    malformed): accepted as-is — a non-str/missing action cannot be echoed.
    **Echo rule for U5 automation authors: `action` is present in the
    result only when the action was a string; key on `ok`/`error_type`,
    never unconditionally on `action`.**
  - Nit 4: the inline-await deadlock trap stays documented in
    `handle_command`'s docstring (load-bearing for U4).
