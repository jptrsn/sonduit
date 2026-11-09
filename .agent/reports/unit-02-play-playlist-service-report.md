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
