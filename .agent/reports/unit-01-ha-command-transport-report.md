# Report — unit-01 `ha-command-transport` (2026-11-08)

STATUS: IN PROGRESS (Step 1 landed; Step 2 next)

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
