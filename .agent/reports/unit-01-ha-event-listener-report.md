# Phase report — unit-01-ha-event-listener

UNIT 01 (ha-event-listener): COMPLETE

## GO/NO-GO CHECK

- What it was: the unit's completion criteria — `HAConfig.from_env()`
  resolution order pinned; handshake order against a mock HA WS server;
  bootstrap delivered as `(entity_id, None, state)`; only
  `media_player.*` `state_changed` events delivered (negative tests with a
  known-present control); reconnect/re-auth/re-subscribe after server drop;
  HA down at startup / `auth_invalid` → no exception escapes `start()`,
  backoff applied, `connected` reflects state; `stop()` clean (no leaked
  tasks); quality gates green.
- Did you run it: YES
- What you observed: all criteria exercised against an in-test mock HA WS
  server (`websockets.serve` speaking the minimal HA protocol,
  `tests/ha_ws_mock.py`) plus a black-hole TCP listener for the HA-down
  shape; 18 new tests, full suite 124 passed; gates green (tails below).

## OBSERVED — actions you took and results you saw

Config (step 2, commit `0db2f4c`; worktree-verified at that commit:
116 passed, ruff clean):

- `test_ws_url_explicit_override_wins` → `HA_WS_URL` + `SUPERVISOR_TOKEN`
  set → `ws_url` is the explicit override (proxy NOT chosen), token =
  supervisor token, `enabled=True` — criterion 1, override wins.
- `test_ws_url_supervisor_proxy_when_supervisor_token` → only
  `SUPERVISOR_TOKEN` set → `ws://supervisor/core/websocket` (the documented
  app path needs no HA address) — criterion 1, D8.
- `test_ws_url_derived_from_ha_base_url_http` / `_https` →
  `http://ha.local:8123` → `ws://ha.local:8123/api/websocket`;
  `https://ha.example.org` → `wss://ha.example.org/api/websocket` —
  criterion 1, `ws(s)` scheme mapping.
- `test_ws_url_default_base_url` / `test_ws_url_malformed_base_url_falls_back_to_default`
  → no/invalid `HA_BASE_URL` → `ws://homeassistant:8123/api/websocket`.
- `test_token_supervisor_wins_over_access_token` / `test_token_access_token_fallback` /
  `test_no_token_means_disabled` → token order `SUPERVISOR_TOKEN` >
  `HA_ACCESS_TOKEN`; no token → `enabled=False` — criterion 1 (D8).

Listener (step 3, commit `c1a9efd`; gates green at that commit):

- `test_handshake_auth_get_states_subscribe_in_order` → the mock recorded
  exactly `["auth", "get_states", "subscribe_events"]` in that order; the
  auth message carried the configured token; `subscribe_events` carried
  `event_type: "state_changed"`; both commands had integer ids;
  `connected` became True — criterion 2.
- `test_bootstrap_states_are_seed_marker_and_live_events_follow` → with
  `get_states` returning a `media_player.tv` state and a `light.kitchen`
  state, the callback received exactly `("media_player.tv", None,
  <state>)` — the `old_state is None` seed marker, and the light state was
  not delivered; a subsequent injected `state_changed` was delivered as
  `("media_player.tv", <old>, <new>)` with both raw dicts — criterion 3.
- `test_only_media_player_state_changed_events_are_delivered` → known-
  present control first (a valid media_player event IS delivered), then a
  `light.kitchen` `state_changed`, a non-`state_changed` event
  (`call_service`) on a media_player entity, and two malformed
  `media_player` payloads (missing `entity_id`; `new_state` not a dict) →
  none delivered (callback count stayed 1 after a settle); the connection
  survived and a later valid event was still delivered — criterion 4
  (negative tests with the harness-visibility control).
- `test_reconnect_reauths_resubscribes_and_delivers` → after `drop()`
  (mock closes all clients with 1011) the listener showed
  `connected=False`, then opened a second connection whose recorded
  handshake was again `["auth", "get_states", "subscribe_events"]`,
  re-delivered the bootstrap as `("media_player.tv", None, <state>)`, and
  delivered an event injected after the reconnect — criterion 5.
- `test_ha_down_at_startup_retries_with_exponential_backoff` → listener
  pointed at a black-hole TCP listener (accept-then-close): `start()`
  returned without raising, `connected` stayed False, connection
  timestamps showed gaps ≈ 0.02/0.04/0.08 s (non-decreasing, capped at the
  0.08 s `max_delay` override) — retries with applied backoff; `stop()`
  mid-backoff left no `ha-event-listener` task behind — criterion 6
  (backoff half) + criterion 7 (stop half).
- `test_auth_invalid_uses_longer_constant_backoff` → wrong token → mock
  answered `auth_invalid` and closed with 4001 (the HA shape); the gap
  between the two connection attempts was ≥ 0.25 s — the 0.3 s
  `auth_failed_delay` override, not the 0.02/0.05 s connection-failure
  chain; `connected` never True — criterion 6 (auth_invalid half, D7).
- `test_disabled_config_makes_no_connection_attempt` → `enabled=False` →
  `start()` made zero connections to the running mock (count stayed 0),
  `connected` stayed False — criterion 1 scope item.
- `test_stop_closes_connection_and_leaves_no_tasks` → `stop()` on a
  connected listener → `connected=False`, no task named
  `ha-event-listener` remained in `asyncio.all_tasks()`; a second
  `stop()` was a no-op — criterion 7 (teardown assertion).

Full suite stability: `uv run pytest -q` run 5 consecutive times, 124
passed each (11.4–11.5 s) — no timing flakiness observed in the WS
tests.

Review round 1 (F1 — a `success: false` command result must end the
session; commit `c219a1b`):

- `test_failed_get_states_ends_session_and_reconnects` → mock answers
  `get_states` with HA's documented error shape (`success: false` +
  `error` object, per the HA WS API docs "Error handling"): the listener
  opened a second connection (the first session ended on the failure),
  `connected` settled back to `False` between attempts, `recorder.calls
  == []` (no seeds from a failed bootstrap), and
  `server.subscribed_count == 0` (`subscribe_events` was never sent
  after the failed `get_states`).
- `test_failed_subscribe_events_ends_session_and_reconnects` → mock
  fails only `subscribe_events`: the bootstrap seed WAS still delivered
  as `("media_player.tv", None, <state>)` (known-present control that
  the callback path works), then the session ended — a second
  connection was opened, `connected` back to `False`,
  `subscribed_count == 0`, and an injected `state_changed` produced no
  delivery (no live events can reach an unsubscribed listener).
- Discrimination check (negative-result trap): with the pre-fix
  `listener.py` in place and the new mock mode as the driver, both tests
  FAIL (10 s `wait_for` timeouts — the old code stays on connection 1
  with `connected=True`, the zombie shape). On the fixed listener both
  pass.
- Full suite re-run after the fix: 126 passed, 11.73 s (124 + 2 new);
  `tests/test_ha_listener.py` alone 10 passed.

## NOT VERIFIED — implemented but not exercised, and why

- `docker build` / `docker compose up` and the listener running against a
  real Home Assistant (Supervisor proxy `ws://supervisor/core/websocket`
  or a direct `wss` URL): manual (human) verification per the tests-only
  device policy (2026-10-12). The wire protocol is exercised against the
  in-test mock, which speaks the intent's "Verified external facts" #2
  shape; fixture drift against a live HA is the residual risk (the exact
  message shapes are asserted in the tests so drift fails loudly).
- TLS (`wss://`) end-to-end: the config derivation for `https` base URLs is
  tested, but no test performs a TLS WS handshake (the mock is plaintext
  on 127.0.0.1).
- `websockets` keepalive ping/pong over a long-lived real connection and
  behaviour across HA restarts of more than a few reconnect cycles: the
  loop logic is deterministic and the reconnect path is tested once;
  long-run behaviour is the same code path, just not time-compressed.
- `app/main.py` wiring of the listener (unit-03): out of scope for this
  unit by spec ("No changes to `app/main.py` in this unit").

## DEVIATIONS — anything not done as the unit specified

- Backoff detail: after `auth_invalid` the delay is a constant
  `auth_failed_delay` (60 s) for subsequent failures of *any* kind until a
  session authenticates (which resets the chain to 1 s) — the unit says
  "60 s after `auth_invalid`" without specifying interaction with the
  doubling chain; a constant 60 s while the token is still wrong is the
  minimal reading that can never fall back to fast retries.
- The mock closes with 4001 after `auth_invalid` (HA's real shape); the
  listener treats the `auth_invalid` *message* as the signal (the close
  code is not inspected), so a mock that stayed open would behave the
  same.
- `HAConfig.from_env()` derives `ws_url` even when no token is resolvable
  (`enabled=False`): the unit pins `enabled` on token presence only;
  deriving the URL keeps the config object total and makes the disabled
  case inspectable.

## GATES

`uv run pytest -q` (verbatim tail, final tree):

```
....................................................                     [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/fastapi/testclient.py:1
  /Users/oblivious/Documents/sonduit/backend/.venv/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture/warnings.html
124 passed, 1 warning in 11.47s
```

`uv run ruff check .` (verbatim tail):

```
All checks passed!
```

`uv run ruff format --check .` (verbatim tail):

```
42 files already formatted
```

## UNKNOWN — behaviour you could not explain

- none. (The single pytest warning is the pre-existing starlette
  TestClient deprecation inside `fastapi/testclient.py`, unchanged from
  U1–U4 of intent 1.)

## ASSUMPTIONS

- "Invoke an async callback with `(entity_id, old_state, new_state)`" →
  the callback is a plain `Callable[[str, dict | None, dict | None],
  Awaitable[None]]` (no extra context/flags), matching unit-02/03's
  `seed(entity_id, state)` / `feed(entity_id, old_state, new_state)`
  shapes.
- Bootstrap states are delivered before `subscribe_events` is sent (the
  unit: "send get_states, deliver …; then subscribe_events"); events
  cannot exist before the subscription, so nothing is lost.
- A `get_states`/`subscribe_events` result with `success: false` is logged
  and the session ends (→ reconnect with backoff); no special retry
  semantics are specified for failed commands.
- Backoff overrides (`min_delay`, `max_delay`, `auth_failed_delay`,
  `open_timeout`) are constructor kwargs of `HAEventListener` — the
  unit's "test with short backoff override" implies an injectable
  schedule; production defaults remain 1 s / 30 s / 60 s.

## BLOCKERS

- none new. B1 (ingress source-IP filtering) and B2 (queue-flow stream
  URLs) remain open and untouched.

## Commits (all pushed)

- `a516030` chore(deps): add websockets for the HA WS event listener
  (worktree-verified at that commit: 106 passed, ruff clean)
- `0db2f4c` feat(ha): HAConfig env resolution for the HA WebSocket API
  (worktree-verified at that commit: 116 passed, ruff clean)
- `c1a9efd` feat(ha): HA WebSocket event listener with reconnect backoff
  (gates green at that commit: 124 passed, ruff clean)
- `c219a1b` fix(ha): end the WS session when get_states/subscribe_events
  fail (review round 1, F1; gates green at that commit: 126 passed,
  ruff clean)

## Review round 1

- FINDING F1 (major, fact): fixed (commit `c219a1b`). A `success: false`
  result for `get_states`/`subscribe_events` now raises `HACommandError`
  from `_call` instead of logging and returning `None`: the session ends
  (`_session`'s `finally` clears `connected`), `_run_loop` maps the raise
  to the existing `"error"` outcome → reconnect with backoff, and
  `_bootstrap` never sends `subscribe_events` after a failed
  `get_states`. This makes the code match the ASSUMPTIONS above ("the
  session ends (→ reconnect with backoff)") — the alternative (keeping
  continue-on-error) was not viable: the zombie `connected: true`
  with zero delivery is the exact shape D7/D10's "connected reflects
  state" exists to prevent, and nothing in the unit spec or invariants
  sanctions it. `MockHAServer` gained `fail_commands` (answers with HA's
  documented error shape, verified against the HA WS API docs
  "Error handling"); two new tests pin reconnect + no-zombie for both
  commands, both verified to fail against the pre-fix listener.
  Invariant 22 records the settled behaviour.
- GATES re-run tails (final tree, verbatim):

```
$ uv run pytest -q
......................................................                   [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/fastapi/testclient.py:1
  /Users/oblivious/Documents/sonduit/backend/.venv/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture/warnings.html
126 passed, 1 warning in 11.74s
```

```
$ uv run ruff check .
All checks passed!
```

```
$ uv run ruff format --check .
42 files already formatted
```

- OBSERVED additions (behaviour changed): see the "Review round 1"
  block appended to the OBSERVED section above (both new tests, the
  pre-fix discrimination run, and the 126-passed full suite).
