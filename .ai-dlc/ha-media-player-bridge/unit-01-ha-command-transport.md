---
status: completed
workflow: default
depends_on: []
discipline: backend
---

# Unit 01: HA Command Transport — Multi-Event Subscription + Command Delivery (TDD)

Intent D1/D2 are normative: the inbound transport is a second
`subscribe_events` on the **existing** `HAEventListener` (invariant 21 —
no new connection, no second client), one subscription per event type
(fact 1), and the event names are the frozen contract (D2). This unit is
**TDD**: it defines `app/ha/events.py` and the transport shape U2–U4 build
on. No bridge logic, no options, no MA calls in this unit.

## Frozen contract

- `backend/app/ha/events.py` (new):
  `COMMAND_EVENT = "sonduit_command"`,
  `COMMAND_RESULT_EVENT = "sonduit_command_result"`,
  `PLAYBACK_EVENT = "sonduit_playback"`. Exact strings — U2–U4 and every
  automation YAML in U5's docs consume them from here.
- `HAEventListener.__init__` gains **keyword-only** params
  `command_callback: CommandCallback | None = None`,
  `command_event_type: str | None = None`
  (`CommandCallback = Callable[[dict[str, Any]], Awaitable[None]]`).
  Omitting them (the current call sites) must leave behaviour
  **byte-identical to intent 6** — `test_ha_listener.py` passes
  unmodified as the regression criterion.
- With `command_callback` set, `_bootstrap` sends, after the existing
  `state_changed` subscription, a second
  `{"type": "subscribe_events", "event_type": <command_event_type>}`.
  **Either subscription failing (error/non-success result) ends the
  session** — invariant 22's existing semantics now guard two
  subscriptions; reconnect re-runs the whole bootstrap (both subs).
- `_dispatch`: an event frame whose `event.event_type == command_event_type`
  is delivered to `command_callback` with the frame's `event` dict
  (`{"id"?, "event_type", "data", "origin", "time_fired", "context"}`);
  `state_changed` frames keep the existing
  `media_player.` prefix filter → `callback`. The two channels never
  cross. Callback exceptions are logged and swallowed (mirror the existing
  `_safe_call` behaviour) — the read loop survives.
- No change to auth, backoff, `start`/`stop`, `connected`, public
  `call()`, or the seed-marker shape.
- `backend/tests/ha_ws_mock.py` (extend-only, "do not re-derive" header
  stays): `conn.subscribed` becomes per-event-type tracking
  (`subscribed_types: set[str]`); `subscribed_count` keeps its meaning
  (connections subscribed to `state_changed`); `send_event(event,
  event_type=...)` delivers only to connections subscribed to that type
  (existing callers keep working); server-side handling of the client's
  `fire_event` command frame (`{"type": "fire_event", "id", "event_type",
  "event_data"}`) answers the HA-standard result frame
  `{id, type: "result", success: true, result: {"context": <fixed
  fixture context>}}` (the `success` key is the real HA shape — corrected
  at S1, ledger-recorded) and records the full request payload in
  `self.fired_events` for assertions; new
  `send_command_event(data, context_user_id=None, event_type=COMMAND_EVENT)`
  injects a correctly-shaped command frame (with `origin`/`time_fired`
  fixture constants, `context` including `user_id` when given).
  **Existing `send_state_changed`/`send_event` consumers stay green —
  that is the regression criterion.**

## Scope

- `backend/app/ha/events.py` (new)
- `backend/app/ha/listener.py` (constructor params, bootstrap second
  subscribe, dispatch routing)
- Tests: `backend/tests/test_ha_bridge_transport.py` (new);
  `test_ha_listener.py` extended (second-subscribe cases only);
  `backend/tests/ha_ws_mock.py` extensions

## Build steps

(one fresh sub-agent session per step; gates after each)

- **Step 1 — events module + mock extensions** (`events.py`,
  `ha_ws_mock.py`, existing test suites green first): per-type
  subscriptions, recorded `fire_event`, `send_command_event`.
- **Step 2 — transport TDD** (`test_ha_bridge_transport.py` first, then
  `listener.py`): two subscribe frames on connect; command frame routed to
  `command_callback` with the exact `event` dict; state_changed still
  filtered to `media_player.`; custom events never reach the state
  callback and vice versa; callback raise logged + loop alive; second
  subscribe failure → session end → reconnect → both re-subscribed.

## Completion Criteria

- [ ] A fresh connect with `command_callback` set emits exactly
      `auth` → `get_states` → `subscribe_events(state_changed)` →
      `subscribe_events(sonduit_command)` (MockHA request log, order
      asserted; fact 1).
- [ ] `send_command_event({"action": "play_playlist", …},
      context_user_id="…")` delivers that `event` dict to
      `command_callback` once; the media-player callback receives nothing;
      the media-player filter still drops non-`media_player.`
      `state_changed` (tests; invariants 21/23).
- [ ] Command callback raising → one log line, loop keeps serving both
      channels; state callback raising unchanged (tests).
- [ ] Either `subscribe_events` answered with an error frame → connection
      torn down, backoff, reconnect re-establishes both subscriptions
      (invariant 22; MockHA drop + black-hole knobs) (tests).
- [ ] Without `command_callback`: exactly one `subscribe_events`, and
      `test_ha_listener.py` green **unmodified** (git-clean check on that
      file) (regression).
- [ ] MockHA records `fire_event` payloads (type/event_type/event_data/
      context reply) — U2/U3 assertions consume this; existing
      `ha_ws_mock` consumers (intent 6 tests) green unmodified (tests).
- [ ] Gates: backend trio; frontend untouched (N/A).
- [ ] NOT VERIFIED: nothing new — all observable against the mocks; the
      live supervisor-proxy behaviour is U5's standing NOT-VERIFIED list.
