---
status: completed
workflow: default
depends_on: [unit-01-ha-command-transport]
discipline: backend
---

# Unit 02: play_playlist Command — Bridge Router over the Frozen Seam

Intent D3 is normative. The command calls the **frozen seam** —
`app/playback/session.py::start_playback(db, ma, user_id, selector,
player_id)` (its docstring: "The internal seam intent 7 must reuse") —
never the HTTP routes; the seam's own MA-call budget and `option:
"replace"` / `shuffle: false` behaviour are inherited, not re-implemented
(invariants 8/18; intent-5 D6). Zero writes (invariant 2). No options, no
mirror in this unit (U4 adds `sync_playlists` to this file's registry with
explicit scope).

## Frozen contract

- `backend/app/ha/bridge.py` (new): `HaBridge(db, ma, listener)` with
  `async def handle_command(event: dict[str, Any]) -> None` — the exact
  object U1's `command_callback` receives (the frame's `event` dict).
  Flow: validate → resolve user → dispatch → **always** fire exactly one
  `COMMAND_RESULT_EVENT` via `listener.call({"type": "fire_event",
  "event_type": COMMAND_RESULT_EVENT, "event_data": {...}})` (U1's
  recorded `fire_event` is the observable; delivery failure → log, never
  raise — a result that cannot be delivered is not a callback crash).
  Registry: `{"play_playlist": ...}` (U4 extends with `sync_playlists`).
- **Validation** (failure → `invalid_params` result): `data.action`
  string (unknown → `unknown_action`); `playlist_id` int ≥ 1 (bools
  rejected); `player_id` non-empty str; `request_id` optional str of
  length ≤ 64 (invalid → `invalid_params`, never a silent drop — a typo'd
  echo must be visible).
- **Identity:** `event["context"]["user_id"]` →
  `app.db.users.resolve_user_id` (invariant 7 — the same UUID namespace as
  `X-Remote-User-Id`; absent/non-str → `DEFAULT_USER_ID` via the helper's
  own fallback). Ownership check happens **through the seam's per-user
  path**: the selector is `{"playlist_id": playlist_id}` and the repos
  scope by `user_id`, so user B playing user A's id surfaces as the
  seam's `PlaylistNotFound` → `playlist_not_found` (U2 test proves the
  cross-user 404-equivalent).
- **Exception → taxonomy mapping** (the seam's actual surface, verified at
  spec time — session.py:37/66 `PlayerNotFound`; plan.py:288 / `app.db`
  `PlaylistNotFound`; `TrackNotFound` unreachable for this selector form;
  `ValueError` from `_validated` unreachable for a validated payload —
  still mapped to `invalid_params` defensively):
  `PlaylistNotFound` → `playlist_not_found`; `PlayerNotFound` →
  `player_not_found`; `MAConnectionError` → `ma_unreachable`;
  `MAAPIError`/`MAAuthenticationError` → `ma_error`; anything else →
  `internal` (logged with exception).
- **Success result data** (D3 verbatim):
  `{request_id?, ok: true, action: "play_playlist", playlist_id,
  player_id, queue: {queue_id, state, current_index}, items: <len of
  plan items>}` — `queue` is the seam's returned `queue` tuple element;
  `items` is `len(plan.items)`. Error result data:
  `{request_id?, ok: false, action, error_type, error: <short message>,
  playlist_id?, player_id?}` (ids echoed when they validated).
- **`fire_event` is fired with `event_data` = the result data dict only**
  (the HA command frame carries `type`/`event_type`; the fired event's
  `context` is HA's, i.e. the supervisor user — fact 2; the end user is
  carried in the data via the echoed command, never fabricated).
- `backend/app/main.py` (wire): when the listener exists (token
  resolvable), construct `HaBridge(database, ma_client, listener)` and
  pass `command_callback=bridge.handle_command,
  command_event_type=COMMAND_EVENT` into the existing
  `HAEventListener(...)` construction (main.py ~147). No listener → no
  bridge, no second subscribe (intent-6 behaviour, tests untouched).
- `backend/tests/ma_fixtures.py`: **untouched** (reuses intent-5's queue
  commands); `ha_ws_mock.py`: untouched (U1's recording is sufficient).

## Scope

- `backend/app/ha/bridge.py` (new)
- `backend/app/main.py` (wiring lines)
- Tests: `backend/tests/test_ha_bridge_command.py` (new);
  `test_telemetry_app.py` extension (bridge attached iff listener —
  same startup matrix as pipeline/listener);
  `test_ha_bridge_transport.py` untouched

## Build steps

(one fresh sub-agent session per step; gates after each)

- **Step 1 — router core** (`bridge.py`, tests): validation matrix (all
  `invalid_params`/`unknown_action` shapes incl. bool-`playlist_id`,
  `request_id` length), taxonomy mapping with seam exceptions raised via
  MockMA knobs / monkeypatched seam, exactly-one result event per path
  (MockHA `fired_events` count), user resolution from `context.user_id`.
- **Step 2 — happy path + zero writes + wiring** (tests): success shape
  byte-equal D3; `player_queues/play_media` args assertion (inherited
  intent-5 pins: `option == "replace"`, `shuffle is False`);
  cross-user `playlist_not_found`; counter/`tracks`/`playlist_items`
  byte-identity across all branches; main.py wiring both directions
  (listener present/absent).

## Completion Criteria

- [ ] `sonduit_command {action: "play_playlist", playlist_id: <seeded>,
      player_id: "player-1"}` (context.user_id = owner) ⇒ MockMA receives
      `player_queues/play_media` with `option == "replace"` and
      `shuffle == False` for the plan's track URIs, and MockHA records
      **exactly one** `fire_event` of `sonduit_command_result` with
      `ok: true`, echoed `request_id`, and `queue.queue_id/state/
      current_index` + `items` (tests; D3, invariant 23).
- [ ] Every taxonomy branch answers exactly one result event with its
      `error_type` (unknown action incl. non-str action; bad params incl.
      `playlist_id: true`, `player_id: ""`, `request_id` of 65 chars;
      missing playlist via `PlaylistNotFound`; missing player via
      `PlayerNotFound`; `MAConnectionError` → `ma_unreachable`;
      `MAAPIError` → `ma_error`) (tests).
- [ ] Ownership (invariant 7): user B's `context.user_id` + user A's
      playlist_id → `playlist_not_found`; absent `context.user_id` →
      default-user's playlist plays; the user used is observable on the
      MockMA command (assert via the seeded owner rows) (tests).
- [ ] Zero writes: `tracks`, `playlist_items`, play/skip counters,
      `user_ratings` byte-identical before/after every branch (tests;
      invariant 2).
- [ ] No command path composes or inspects a stream URL; B2 tripwire
      green; `ma.get_stream_url` not called (command log) (tests;
      invariant 18).
- [ ] Result-delivery failure (`listener.call` raising) logs and does not
      raise into the transport loop (transport test suite still green)
      (tests; invariant 22 unmodified).
- [ ] `main.py`: bridge + second subscription iff a listener exists;
      tokenless boot unchanged (wiring tests; intent-6 tests untouched).
- [ ] Gates: backend trio; frontend untouched (N/A).
- [ ] NOT VERIFIED: live fire_event admin privilege end-to-end (fact 5) —
      U5's manual smoke list.
