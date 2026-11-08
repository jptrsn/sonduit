# Report — unit-01 `ha-command-transport` (2026-11-08)

STATUS: BUILD COMPLETE (Steps 1–2 landed; gates green; awaiting review)

GO/NO-GO CHECK — every Completion Criterion → the OBSERVED entry that
covers it:
  - Two-subscribe bootstrap in exact order (fact 1): Step 2 test 1
    (request-log order + per-type subscriptions).
  - Command frame routed verbatim once; state callback sees nothing;
    media_player filter intact: Step 2 tests 2/3.
  - Non-media_player state_changed dropped by both channels (known-present
    control included): Step 2 test 4.
  - Command-callback exception → one log line, both channels survive:
    Step 2 test 5.
  - Either subscribe failing ends the session; reconnect re-subscribes
    BOTH (invariant 22): Step 2 test 6 + the appended
    test_ha_listener reconnect test.
  - Without command_callback: exactly one subscribe frame; existing
    `test_ha_listener.py` unmodified: Step 2 test 7 + append-only diff
    verified (`git diff 6da4643..66063ee`: 114 insertions, **0 deletions**
    — existing tests byte-identical) + full suite green.
  - MockHA records fire_event payloads + existing `ha_ws_mock` consumers
    (intent 6) green unmodified: Step 1 OBSERVED (targeted 156 passed) +
    full-suite runs.
  - Gates: see GATES. Frontend untouched (N/A — `git status` shows no
    `frontend/` paths).
  Invariants: 21 (one client, request-log proof), 22 (test 6), 23
  (behaviour observed via command logs/caplog, not implementation
  restatement).

NOT VERIFIED — and why
  - A real HA accepting `subscribe_events` for the custom `sonduit_command`
    type through the supervisor proxy (fact 5's admin inference) — mock-
    verified only; live confirmation is U5's manual (human) smoke checklist
    (tests-only device policy).
  - Nothing else — all unit criteria are observable against the mocks.

UNKNOWN
  - none

## Step 1 — events module + mock extensions

OBSERVED
  - Created `backend/app/ha/events.py`: `COMMAND_EVENT =
    "sonduit_command"`, `COMMAND_RESULT_EVENT = "sonduit_command_result"`,
    `PLAYBACK_EVENT = "sonduit_playback"` (verbatim frozen strings,
    provenance docstring).
  - Extended `backend/tests/ha_ws_mock.py` (extend-only, header intact):
    per-connection `subscriptions` (event_type -> subscribe-command id;
    `None` sentinel = all-events subscribe per HA semantics),
    `subscribed_types`/`is_subscribed`/`subscription_id`;
    `subscribed_count` keeps its `state_changed` meaning; `send_event`
    type-filters delivery (frames byte-identical for existing callers);
    `send_command_event(data, context_user_id=None,
    event_type=COMMAND_EVENT)` injects HA-shaped event frames (subscription
    id, `EVENT_ORIGIN`, `TIME_FIRED`, optional `context.user_id`);
    server-side `fire_event` command handling replies the HA-standard
    result frame `{id, type: "result", success: true, result: {"context":
    FIRE_EVENT_CONTEXT}}` and records the full request payload in
    `fired_events`. Black-hole knob + `resolve_media` untouched.
  - Targeted consumers (test_ha_listener, test_telemetry_app,
    test_pipeline, test_sessions_core, test_sessions_skip, test_resolve,
    test_subsonic_media): `156 passed`.
  - Orchestrator re-run (STEP_VERIFIED): full suite `1093 passed, 3
    skipped, 1 warning in 43.49s`; ruff check `All checks passed!`; ruff
    format `102 files already formatted` (= 101 baseline + new events.py);
    `git status --short` shows only the two owned files.

DEVIATIONS
  - Spec's mock-reply sketch `{"ok": true, "result": {...}}` is not the
    real HA result-frame shape; implemented `success: true` per HA core's
    result frame (build agent surfaced it; spec text corrected in the
    step-1 commit; ledger-recorded).
  - Spec's "new `fire_event(...)` client-side handler" clarified as
    server-side handling of the client's `fire_event` command frame (same
    edit).

## Step 2 — transport TDD

OBSERVED
  - TDD red (tests written first, verbatim): '8 failed, 20 passed, 1
    warning in 2.00s' — the 8 failures were the 6 new-behaviour tests in
    test_ha_bridge_transport.py plus the 2 appended tests in
    test_ha_listener.py, all 'TypeError: HAEventListener.__init__() got
    an unexpected keyword argument 'command_callback''. The
    no-command_callback byte-identical regression test passed already
    (guards existing behaviour; nothing to turn red).
  - GREEN targeted (verbatim): '28 passed, 1 warning in 2.95s'
    (test_ha_bridge_transport.py + test_ha_listener.py).
  - GREEN full (verbatim): '1102 passed, 3 skipped, 1 warning in
    44.72s' (baseline 1093 passed / 3 skipped + 9 new tests).
  - Gates: ruff check 'All checks passed!'; ruff format --check '103
    files already formatted' (the three owned files were run through
    ruff format after --check flagged them; no behavioural change).
  - Implementation (backend/app/ha/listener.py): module-level
    'CommandCallback = Callable[[dict[str, Any]], Awaitable[None]]';
    keyword-only 'command_callback'/'command_event_type' ctor params;
    _bootstrap sends, after the state_changed subscribe and only when
    both params are set, exactly '{"type": "subscribe_events",
    "event_type": <command_event_type>}' via the SAME _call — either
    subscription's error/non-success raises HACommandError into the
    existing bootstrap-failure session-end path (invariant 22 now guards
    two subs; reconnect re-runs the whole bootstrap); _dispatch routes
    'event["event_type"] == command_event_type' to the new
    _safe_call_command (one logger.exception line, swallowed, read loop
    survives) BEFORE and outside the media_player. prefix filter, then
    returns; state_changed keeps the existing filter → callback.
    Auth/backoff/start/stop/connected/call/_call/_safe_call/seed
    markers/ha_ws_mock.py untouched.
  - What each new test in test_ha_bridge_transport.py proves:
    1. fresh_connect_subscribes_both_event_types_in_order — request log
       is exactly auth → get_states → subscribe_events(state_changed) →
       subscribe_events(sonduit_command), second frame key-for-key
       (minus listener-owned id), subscribed_types == {state_changed,
       sonduit_command}, subscribed_count == 1 (fact 1, one sub per type).
    2. command_event_delivers_exact_event_dict_to_command_callback —
       send_command_event({"action": "play_playlist"},
       context_user_id="u1") delivers the frame's event dict verbatim
       (event_type/data/origin/time_fired/context) exactly once; state
       callback empty (channel isolation + once-only delivery).
    3. media_player_state_changed_reaches_only_the_state_callback —
       state frame → state callback with exact (entity, old, new) tuple;
       command callback empty (isolation, other direction).
    4. non_media_player_state_changed_is_dropped_by_both_channels —
       light.kitchen state_changed dropped by the unchanged filter and
       never leaks to the command channel; known-present control
       (media_player event still flows) rules out a dead loop.
    5. raising_command_callback_is_logged_once_and_loop_survives —
       caplog: exactly one ERROR from app.ha.listener mentioning
       "command"; both channels deliver afterwards; connected stays
       True (_safe_call discipline mirrored for the command channel).
    6. second_subscribe_failure_ends_session_and_reconnect_resubscribes_both
       — the command-subscribe result rewritten to an HA error frame
       ends the session (connection_count grows), the request log shows
       the FULL bootstrap a second time (auth, get_states, both
       subscribe_events), both subscriptions live again, both channels
       functional post-reconnect (invariant 22 over two subs).
    7. without_command_callback_bootstrap_is_byte_identical — exactly
       one subscribe_events across ALL connection logs, subscribed_count
       == 1, subscribed_types == {state_changed}, seed marker intact
       (regression criterion; complements the unmodified 26 existing
       test_ha_listener tests).
  - Appended tests in test_ha_listener.py (append-only; no existing line
    touched): test_reconnect_reestablishes_both_subscriptions_with_command_callback
    (server.drop() → reconnect → full bootstrap twice, both channels
    deliver, exact event dict + exact state tuple) and
    test_one_subscribe_frame_per_event_type_with_command_callback
    (subscribe-count parity: exactly two subscribe_events frames across
    all connections, one per event type, subscribed_count == 1).

DEVIATIONS
  - Task brief said to use "the mock's existing command-blacklist/failure
    knob" for the second-subscribe error frame; 'fail_commands' keys on
    the command TYPE only and both subscriptions share the type
    'subscribe_events' — setting it fails the state_changed subscribe
    before the second frame is ever sent. Implemented instead with a
    per-test server-side ws proxy that rewrites the first
    command-subscribe RESULT frame to the HA error shape — the
    established _HeldConnection precedent from this suite's own
    test_ha_listener.py — with a SERVER-wide one-shot flag (the
    listener's command-subscribe id is session-global via _next_id, so
    a per-proxy flag would fail every reconnect's command subscribe
    too). ha_ws_mock.py stayed untouched (not an owned file).
  - Red→green iteration corrected two self-contradictory conditions in
    MY OWN new tests (never existing ones, no weakening): the command
    recorder raised on every event while test 5 asserted one total log
    line (recorder now raises on the first event only; test still
    asserts exactly one ERROR line per raising call, loop survival, and
    both channels afterwards), and a reconnect-test wait on
    old_state-is-not-None for a frame sent with old_state=None (now
    exact call-count == 3 plus exact call tuple).
  - Spec observations (reported, NOT fixed — frozen-contract gaps for
    the orchestrator): (a) spec does not define command_callback set
    with command_event_type=None; implemented fail-closed — no second
    subscribe frame, callback unreachable (never a silent all-events
    subscribe, never a half-subscribed zombie). (b) spec does not
    define command_event_type == "state_changed"; implemented per
    "the two channels never cross" — the command channel consumes the
    frame and the state callback starves (degenerate config, U2-U4
    never pass state_changed).

GATES (orchestrator's own final verbatim runs, BUILD_VERIFIED)
  uv run pytest -q:              `1102 passed, 3 skipped, 1 warning in 44.62s`
                                 (baseline 1093/3 + 9 new tests)
  uv run ruff check .:           `All checks passed!`
  uv run ruff format --check .:  `103 files already formatted`
  frontend quartet: N/A — no unit file under frontend/ (git status clean
  of frontend paths).
  Commits: 6da4643 (S1), 66063ee (S2); tree clean, pushed.
