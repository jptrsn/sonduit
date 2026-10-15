---
status: completed
workflow: default
depends_on: []
discipline: backend
---

# Unit 01: HA Event Listener (WebSocket)

The transport half of intent 2: an asyncio WebSocket client for the Home
Assistant event bus. Connects (Supervisor proxy or direct), authenticates
with the supervisor/long-lived token, bootstraps current states, subscribes
to `state_changed`, and delivers `media_player.*` state changes to a
callback. Reconnects forever with backoff; never blocks app start. No DB
access, no session logic — those are unit-02/03.

The intent's "Verified external facts" section (HA WS protocol, auth
handshake, `get_states`, `subscribe_events`) is the contract; do not
re-derive it.

## Scope

- **New dependency `websockets`** (asyncio WS client) in
  `backend/pyproject.toml` + `uv.lock` (the intent flags it; it is the only
  new runtime dep in this intent).
- `backend/app/ha/` module:
  - `config.py` — `HAConfig.from_env()` (style of `app/ma/config.py`):
    - `ws_url`: `HA_WS_URL` env if set; else `ws://supervisor/core/websocket`
      when `SUPERVISOR_TOKEN` is present; else derived from `HA_BASE_URL`
      (default `http://homeassistant:8123`) as `ws(s)://<host>/api/websocket`.
    - `token`: `SUPERVISOR_TOKEN`, else `HA_ACCESS_TOKEN`.
    - `enabled`: True iff a token is resolvable.
  - `listener.py` — `HAEventListener`:
    - Handshake: wait for `auth_required`, send
      `{"type": "auth", "access_token": …}`, accept `auth_ok`, treat
      `auth_invalid` as a connection failure (longer backoff).
    - On every (re)connect: send `get_states`, deliver the resulting states
      as bootstrap; then `subscribe_events` with
      `event_type: "state_changed"`.
    - Delivery: for each `state_changed` event whose `entity_id` starts with
      `media_player.`, invoke an async callback with
      `(entity_id, old_state, new_state)` (the raw state dicts). Bootstrap
      states from `get_states` are delivered through the same callback as
      `(entity_id, None, state)` — **`old_state is None` is the
      bootstrap/seed marker** everything downstream keys on. Everything
      else is ignored.
    - Reconnect loop: exponential backoff 1 s → 30 s cap (60 s after
      `auth_invalid`); the loop runs as a task and can be stopped cleanly.
    - `start()` / `stop()` lifecycle; `connected` property.
    - When `enabled` is False: no connection attempt, `connected` stays
      False.
- No changes to `app/main.py` in this unit (wiring is unit-03).
- Tests use a **mock HA WS server**: an asyncio `websockets.serve` in the
  test suite speaking the minimal HA protocol (auth_required/auth_ok,
  `get_states`, `subscribe_events` result, injected `event` messages). The
  mock is a shared test helper (it is reused in unit-03's end-to-end tests).

## Completion Criteria

- [ ] `HAConfig.from_env()` resolution order is pinned by tests:
      `HA_WS_URL` override > supervisor proxy (when `SUPERVISOR_TOKEN`
      present) > `HA_BASE_URL`-derived; token `SUPERVISOR_TOKEN` >
      `HA_ACCESS_TOKEN`; no token → `enabled=False` (intent D8).
- [ ] Handshake against the mock server: `auth_required` → auth message
      carries the token → `auth_ok` → `get_states` sent → `subscribe_events`
      sent (test asserts the mock received them in order).
- [ ] Bootstrap states from `get_states` are delivered as
      `(entity_id, None, state)` (the seed marker), before/alongside live
      events (test).
- [ ] Only `media_player.*` `state_changed` events are delivered; a
      `light.*` `state_changed`, a non-`state_changed` event, and a
      `media_player`-domain event with a malformed payload are not delivered
      (negative tests, per the "harness can see a known-present thing"
      rule).
- [ ] Server disconnects mid-session → listener re-connects, re-auths,
      re-sends `get_states` + `subscribe_events`, and events flowing after
      the reconnect are delivered (test drops the mock connection and
      re-injects events).
- [ ] HA down at startup / `auth_invalid` → no exception escapes
      `start()`; backoff delays are applied (test with short backoff
      override); `connected` reflects state.
- [ ] `stop()` closes the connection and cancels the loop cleanly (no
      leaked tasks; asserted in test teardown).
- [ ] Quality gates pass: pytest, ruff check, ruff format.
