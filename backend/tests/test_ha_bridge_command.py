"""HA command-bridge router tests (ha-media-player-bridge unit 02, step 1).

Harness: real ``MockHAServer`` + real ``HAEventListener`` (command pair set,
the test_ha_bridge_transport.py ``_connect`` pattern) + real ``Database``
(tmp_path, owned by the ``create_app``/``TestClient`` lifespan) + ``MockMA``
client — playlists seeded through the app API with ``X-Remote-User-Id``
(the test_playback_api.py ``_seed_playlist`` pattern). The observable is
``MockHAServer.fired_events`` (U1's recorded ``fire_event``) plus
``MockMA.requests`` (the MA command log); zero writes are observed as
byte-identity SQL dumps over a side connection (invariant 2, the
test_unindexed_plan_writes_nothing pattern). Command-path cases are injected
via ``server.send_command_event`` (full U1 dispatch); shape-level validation
cases call ``bridge.handle_command`` directly with the frame's ``event``
dict — U1 delivers that dict verbatim (test_ha_bridge_transport.py), so the
direct call is the same input the transport would hand over.
"""

import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.ha.bridge import HaBridge
from app.ha.config import HAConfig
from app.ha.events import COMMAND_EVENT, COMMAND_RESULT_EVENT
from app.ha.listener import HAEventListener
from app.main import create_app
from tests.ha_ws_mock import MockHAServer, wait_for
from tests.ma_fixtures import KITCHEN, MockMA

# A well-formed play_playlist payload (validated subset for the matrix's
# echo assertions; the playlist itself need not exist — validation answers
# before the seam runs).
_BASE = {"action": "play_playlist", "playlist_id": 1, "player_id": KITCHEN, "request_id": "r-1"}


def _play(playlist_id: int, **overrides) -> dict:
    data = {"action": "play_playlist", "playlist_id": playlist_id, "player_id": KITCHEN}
    data.update(overrides)
    return data


async def _drop_state(entity_id, old_state, new_state) -> None:
    """The state channel is not under test here (U1's suite covers it)."""


# ------------------------------------------------------------------ harness


@asynccontextmanager
async def _harness(tmp_path, *, fail_commands: set[str] | None = None):
    """Live bridge over the real transport: MockHAServer + HAEventListener
    (command pair) + the app's Database/MA client (the U2 main.py wiring
    shape — the listener is constructed with a late-bound command_callback
    closure because HAEventListener requires it up front while HaBridge's
    frozen contract takes the listener).
    """
    mock = MockMA()
    server = await MockHAServer(token="tok", fail_commands=set(fail_commands or ())).start()
    try:
        app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
        with TestClient(app) as client:  # lifespan: opens + migrates the DB
            slot: dict = {}

            async def command_callback(event: dict) -> None:
                await slot["bridge"].handle_command(event)

            listener = HAEventListener(
                HAConfig(ws_url=server.uri, token="tok", enabled=True),
                _drop_state,
                command_callback=command_callback,
                command_event_type=COMMAND_EVENT,
            )
            slot["bridge"] = HaBridge(app.state.db, app.state.ma, listener)
            await listener.start()
            await wait_for(lambda: listener.connected)
            # The startup provider-scope reconcile is not a command
            # (test_playback_api.ma_client pattern).
            mock.requests.clear()
            try:
                yield SimpleNamespace(
                    mock=mock,
                    server=server,
                    listener=listener,
                    bridge=slot["bridge"],
                    client=client,
                    db_path=tmp_path / "sonduit.db",
                )
            finally:
                await listener.stop()
    finally:
        await server.stop()


def _seed_playlist(client: TestClient, *, user: str | None = None, name: str = "PL", n: int = 3):
    """Seed via POST /api/playlists, per-user via X-Remote-User-Id (the
    test_playback_api.py pattern; invariant 7's header namespace)."""
    items = [
        {
            "provider": "local",
            "provider_item_id": f"{name}-k{i}",
            "title": f"Track {i}",
            "duration": 100 + i,
        }
        for i in range(n)
    ]
    headers = {"X-Remote-User-Id": user} if user else None
    response = client.post("/api/playlists", json={"name": name, "items": items}, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


def _event(data, context: dict | None = None) -> dict:
    """The frame's event dict as U1's command_callback receives it."""
    return {
        "event_type": COMMAND_EVENT,
        "data": data,
        "origin": "LOCAL",
        "time_fired": "2026-11-08T00:00:00.000000Z",
        "context": context if context is not None else {},
    }


def _result_entry(h, index: int) -> dict:
    """Assert one recorded fire_event of the result type; return its data."""
    entry = h.server.fired_events[index]
    assert entry["type"] == "fire_event"
    assert entry["event_type"] == COMMAND_RESULT_EVENT
    return entry["event_data"]


def _ma_args(h, command: str) -> list[dict]:
    """Args of every MockMA request with that command (the
    test_playback_api._args_for pattern)."""
    return [body["args"] for _, body in h.mock.requests if body.get("command") == command]


async def _drain(h) -> None:
    """Let the bridge's scheduled result-fire tasks finish (the fire runs on
    a task so the listener's sole reader stays free to resolve
    ``listener.call`` — see bridge.handle_command's docstring)."""
    await wait_for(lambda: not h.bridge._pending_fires)


async def _send(h, data, *, context_user_id=None) -> dict:
    """Inject via the transport (U1 dispatch → bridge); pin exactly one
    result event for this command and return its event_data."""
    base = len(h.server.fired_events)
    await h.server.send_command_event(data, context_user_id=context_user_id)
    await wait_for(lambda: len(h.server.fired_events) == base + 1)
    await _settle(h, base + 1)
    return _result_entry(h, base)


async def _handle(h, data, *, context: dict | None = None) -> dict:
    """Shape-level direct call with the frame's event dict; same
    exactly-one-result pin."""
    base = len(h.server.fired_events)
    await h.bridge.handle_command(_event(data, context))
    await _drain(h)
    await _settle(h, base + 1)
    return _result_entry(h, base)


async def _settle(h, expected: int) -> None:
    """Exactly-one teeth: drain any still-scheduled fire, then a short
    settle proves no second frame arrives."""
    await _drain(h)
    await asyncio.sleep(0.1)
    assert len(h.server.fired_events) == expected


# ---------------------------------------------------------------- zero write

_TABLES = ("tracks", "playlist_items", "user_ratings", "playlists")


def _dump(db_path) -> dict:
    """Full SELECT dumps + the play/skip counter columns of every track row
    (side connection; WAL readers see everything the app committed)."""
    con = sqlite3.connect(db_path)
    try:
        dumps = {
            table: con.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in _TABLES
        }
        dumps["counters"] = con.execute(
            "SELECT id, play_count, skip_count FROM tracks ORDER BY rowid"
        ).fetchall()
        return dumps
    finally:
        con.close()


@contextmanager
def _zero_writes(db_path):
    """Invariant 2: no command-path branch writes tracks, playlist_items,
    user_ratings or the playlists table, and never moves the play/skip
    counters."""
    before = _dump(db_path)
    yield
    assert _dump(db_path) == before


# ------------------------------------------------------- validation matrix

# The playlist-invalid arms echo the same shape (the offending key is the
# only difference); the player/request-invalid arms drop the matching key.
_NO_PID = {
    "ok": False,
    "error_type": "invalid_params",
    "action": "play_playlist",
    "request_id": "r-1",
    "player_id": KITCHEN,
}
_NO_PLAYER = {
    "ok": False,
    "error_type": "invalid_params",
    "action": "play_playlist",
    "request_id": "r-1",
    "playlist_id": 1,
}
_NO_REQUEST = {
    "ok": False,
    "error_type": "invalid_params",
    "action": "play_playlist",
    "playlist_id": 1,
    "player_id": KITCHEN,
}

# (data, expected result data minus the free-form `error` message).
_MATRIX = [
    pytest.param(
        "play_playlist", {"ok": False, "error_type": "invalid_params"}, id="data-non-dict"
    ),
    pytest.param(None, {"ok": False, "error_type": "invalid_params"}, id="data-missing"),
    pytest.param({}, {"ok": False, "error_type": "invalid_params"}, id="action-missing"),
    # Every field validates independently, so the other (valid) fields of a
    # case are echoed regardless of which check failed (D3 echo rule).
    pytest.param(
        {**_BASE, "action": 42},
        {
            "ok": False,
            "error_type": "invalid_params",
            "request_id": "r-1",
            "playlist_id": 1,
            "player_id": KITCHEN,
        },
        id="action-non-str",
    ),
    pytest.param(
        {**_BASE, "action": "play_playlist_two"},
        {
            "ok": False,
            "error_type": "unknown_action",
            "action": "play_playlist_two",
            "request_id": "r-1",
            "playlist_id": 1,
            "player_id": KITCHEN,
        },
        id="action-unregistered",
    ),
    pytest.param(
        {k: v for k, v in _BASE.items() if k != "playlist_id"}, _NO_PID, id="playlist-id-missing"
    ),
    pytest.param({**_BASE, "playlist_id": 0}, _NO_PID, id="playlist-id-zero"),
    pytest.param({**_BASE, "playlist_id": -1}, _NO_PID, id="playlist-id-negative"),
    pytest.param({**_BASE, "playlist_id": True}, _NO_PID, id="playlist-id-true"),
    pytest.param({**_BASE, "playlist_id": False}, _NO_PID, id="playlist-id-false"),
    pytest.param({**_BASE, "playlist_id": "5"}, _NO_PID, id="playlist-id-string"),
    pytest.param({**_BASE, "playlist_id": 1.5}, _NO_PID, id="playlist-id-float"),
    pytest.param({**_BASE, "player_id": ""}, _NO_PLAYER, id="player-id-empty"),
    pytest.param({**_BASE, "player_id": 42}, _NO_PLAYER, id="player-id-non-str"),
    pytest.param(
        {k: v for k, v in _BASE.items() if k != "player_id"}, _NO_PLAYER, id="player-id-missing"
    ),
    pytest.param({**_BASE, "request_id": "x" * 65}, _NO_REQUEST, id="request-id-65-chars"),
    pytest.param({**_BASE, "request_id": 42}, _NO_REQUEST, id="request-id-non-str"),
]


@pytest.mark.parametrize(("data", "expected"), _MATRIX)
async def test_validation_matrix_one_result_event_zero_ma(tmp_path, data, expected):
    """Frozen contract + D3: every malformed shape answers exactly one
    COMMAND_RESULT_EVENT with invalid_params/unknown_action — never a
    second frame, never a silent request_id drop (65 chars / non-str are
    visible invalid_params), bool playlist_id rejected (bools are ints),
    ids echoed only when they validated. The seam is never reached: zero
    MA commands (invariants 8/18) and zero writes (invariant 2)."""
    async with _harness(tmp_path) as h:
        with _zero_writes(h.db_path):
            event_data = await _handle(h, data)
            assert [body.get("command") for _, body in h.mock.requests] == []
        got = {k: v for k, v in event_data.items() if k != "error"}
        assert got == expected
        assert isinstance(event_data["error"], str) and event_data["error"]


# --------------------------------------------------------------- success


async def test_success_result_is_the_d3_shape_with_request_id_echo(tmp_path):
    """D3 verbatim success data: {request_id, ok: true, action,
    playlist_id, player_id, queue {queue_id, state, current_index}, items}
    — queue keys exactly the three frozen keys, items == the seeded item
    count, request_id echoed (invariant 23's observable: the fired event,
    not the response body). The play_media command is observed on MockMA
    (the deep arg pins are S2's inherited intent-5 assertions)."""
    async with _harness(tmp_path) as h:
        pid = _seed_playlist(h.client, user="alice", name="Home", n=3)
        with _zero_writes(h.db_path):
            event_data = await _send(h, _play(pid, request_id="req-42"), context_user_id="alice")
            assert event_data == {
                "request_id": "req-42",
                "ok": True,
                "action": "play_playlist",
                "playlist_id": pid,
                "player_id": KITCHEN,
                "queue": {"queue_id": KITCHEN, "state": "playing", "current_index": 0},
                "items": 3,
            }
            play_args = _ma_args(h, "player_queues/play_media")
            assert len(play_args) == 1  # exactly one play (the seam owns the budget)
            # No request_id supplied -> no request_id key (echoed only when
            # supplied, D3).
            second = await _send(h, _play(pid), context_user_id="alice")
            assert second["ok"] is True and "request_id" not in second


async def test_request_id_of_exactly_64_chars_is_accepted(tmp_path):
    """D3 'str <= 64' boundary (review round 1, Minor 2): exactly 64 is
    legal and echoed. The validation matrix pins the 65-char *rejection*;
    an off-by-one (<= 63) would keep that green while dropping valid
    echoes, so the legal edge is pinned here too."""
    async with _harness(tmp_path) as h:
        pid = _seed_playlist(h.client, user="alice", name="Edge", n=1)
        rid = "x" * 64
        event_data = await _send(h, _play(pid, request_id=rid), context_user_id="alice")
        assert event_data["ok"] is True and event_data["request_id"] == rid


async def test_drain_delivers_pending_result_fire_before_stop(tmp_path):
    """Shutdown-window delivery (review round 1, Minor 1 / frozen contract
    'always exactly one result event'): a fire scheduled by
    ``handle_command`` but not yet completed is delivered by ``drain()``
    before the listener stops — the strong-ref task is neither dropped nor
    lost with the loop. ``drain()`` is the lifespan's shutdown hook
    (main.py); observed as the MockHA-recorded frame."""
    async with _harness(tmp_path) as h:
        pid = _seed_playlist(h.client, user="alice", name="Drain", n=2)
        before = len(h.server.fired_events)
        await h.bridge.handle_command(_event(_play(pid, request_id="d"), {"user_id": "alice"}))
        await h.bridge.drain()
        entry = _result_entry(h, before)
        assert entry["ok"] is True and entry["request_id"] == "d"


# ---------------------------------------------------------------- taxonomy


async def test_taxonomy_unknown_playlist_is_playlist_not_found(tmp_path):
    """D3: the seam's PlaylistNotFound (missing id) → exactly one
    playlist_not_found result; validated ids + action + request_id echoed."""
    async with _harness(tmp_path) as h:
        with _zero_writes(h.db_path):
            event_data = await _send(h, _play(999999, request_id="r"), context_user_id=None)
    assert event_data == {
        "request_id": "r",
        "ok": False,
        "action": "play_playlist",
        "error_type": "playlist_not_found",
        "error": "playlist 999999 not found",
        "playlist_id": 999999,
        "player_id": KITCHEN,
    }


async def test_cross_user_playlist_surfaces_as_not_found(tmp_path):
    """Invariant 7: user B's context.user_id + user A's playlist_id → the
    seam's per-user scoping answers playlist_not_found (404-equivalent,
    never a leak). Harness visibility (the negative-result trap): the
    owner's own command plays the same id."""
    async with _harness(tmp_path) as h:
        pid = _seed_playlist(h.client, user="alice", name="Private", n=2)
        with _zero_writes(h.db_path):
            event_data = await _send(h, _play(pid), context_user_id="bob")
            assert event_data["ok"] is False
            assert event_data["error_type"] == "playlist_not_found"
            assert event_data["playlist_id"] == pid
            # Control: the owner still plays it (absence above was scoping,
            # not a dead bridge).
            mine = await _send(h, _play(pid), context_user_id="alice")
            assert mine["ok"] is True and mine["items"] == 2


async def test_taxonomy_unknown_player_is_player_not_found(tmp_path):
    """D3: the seam's PlayerNotFound existence pre-check → player_not_found,
    and it precedes any queue command (zero play_media in the log)."""
    async with _harness(tmp_path) as h:
        pid = _seed_playlist(h.client, name="PL", n=1)
        with _zero_writes(h.db_path):
            event_data = await _send(h, _play(pid, player_id="ghost-speaker"), context_user_id=None)
            assert event_data["ok"] is False
            assert event_data["error_type"] == "player_not_found"
            assert event_data["player_id"] == "ghost-speaker"
            assert event_data["playlist_id"] == pid
            assert _ma_args(h, "player_queues/play_media") == []


@pytest.mark.parametrize(
    ("fail", "error_type"),
    [
        pytest.param("connect", "ma_unreachable", id="ma-down"),
        pytest.param("http500", "ma_error", id="ma-500"),
        pytest.param("http401", "ma_error", id="ma-refused-auth"),
    ],
)
async def test_taxonomy_ma_failures_map_through_knobs(tmp_path, fail, error_type):
    """D3: MAConnectionError → ma_unreachable; MAAPIError and its
    MAAuthenticationError subclass (401) → ma_error — driven through the
    MockMA `fail` knobs, not a monkeypatch (the mock refuses MA-side)."""
    async with _harness(tmp_path) as h:
        pid = _seed_playlist(h.client, name="PL", n=1)
        h.mock.fail = fail
        with _zero_writes(h.db_path):
            event_data = await _send(h, _play(pid), context_user_id=None)
    assert event_data["ok"] is False
    assert event_data["error_type"] == error_type
    assert event_data["playlist_id"] == pid and event_data["player_id"] == KITCHEN


async def test_taxonomy_unexpected_seam_raise_is_internal_and_logged(tmp_path, caplog, monkeypatch):
    """Frozen contract: anything the taxonomy does not name → internal,
    logged with the exception (the seam-raise is the spec-sanctioned
    injection), and handle_command never raises into the transport — U1's
    own "command callback failed" line must NOT appear."""

    async def boom(*args, **kwargs):
        raise RuntimeError("seam exploded")

    monkeypatch.setattr("app.ha.bridge.start_playback", boom)
    async with _harness(tmp_path) as h:
        with caplog.at_level(logging.ERROR, logger="app.ha.bridge"):
            with _zero_writes(h.db_path):
                event_data = await _send(h, _play(1), context_user_id=None)
        assert event_data["ok"] is False
        assert event_data["error_type"] == "internal"
        assert event_data["playlist_id"] == 1
        errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
        assert any(r.name == "app.ha.bridge" for r in errors)  # logged with exc_info
        assert not [r for r in caplog.records if "command callback failed" in r.getMessage()]


async def test_taxonomy_value_error_from_seam_maps_defensively(tmp_path, monkeypatch):
    """Frozen contract (defensive arm): a ValueError from the seam's
    _validated maps to invalid_params (unreachable for the validated
    {"playlist_id": ...} payload — mapped anyway, raised via the
    spec-sanctioned monkeypatched seam)."""

    async def bad_selector(*args, **kwargs):
        raise ValueError("exactly one selector form is required")

    monkeypatch.setattr("app.ha.bridge.start_playback", bad_selector)
    async with _harness(tmp_path) as h:
        with _zero_writes(h.db_path):
            event_data = await _send(h, _play(1), context_user_id=None)
    assert event_data["ok"] is False
    assert event_data["error_type"] == "invalid_params"


# ------------------------------------------------------ delivery failure


async def test_result_delivery_failure_is_logged_never_raises(tmp_path, caplog):
    """Frozen contract: a fire_event the server refuses (HACommandError
    from the public call() — the MockHA fail_commands knob) is logged by the
    bridge and NEVER raised into the transport callback; the session
    survives (invariant 22 unchanged — a failed public call ends no
    session) and a subsequent command still processes end to end."""
    async with _harness(tmp_path, fail_commands={"fire_event"}) as h:
        pid = _seed_playlist(h.client, name="PL", n=1)
        data = _play(pid)
        with _zero_writes(h.db_path):
            with caplog.at_level(logging.ERROR, logger="app.ha.bridge"):
                await h.bridge.handle_command(_event(data))  # direct: must not raise
                # The scheduled fire attempts delivery, fails, and logs.
                await wait_for(
                    lambda: any(r.name == "app.ha.bridge" for r in caplog.records),
                    timeout=5.0,
                )
            assert h.server.fired_events == []  # the refused frame is not recorded
            errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
            assert any(r.name == "app.ha.bridge" for r in errors)  # logged once by the bridge
            assert not [r for r in caplog.records if "command callback failed" in r.getMessage()]
            assert h.listener.connected is True
            # The command itself was processed (the seam ran despite the
            # dead-end delivery): the play reached MockMA.
            assert any(
                body.get("command") == "player_queues/play_media" for _, body in h.mock.requests
            )
            # Loop survives: clear the fault, a subsequent valid command
            # still dispatches AND its result event lands.
            h.server.fail_commands.clear()
            event_data = await _send(h, data, context_user_id=None)
            assert event_data["ok"] is True


# ---------------------------------------------------------------- identity


async def test_identity_resolves_from_context_user_id(tmp_path):
    """Invariant 7: the user comes from the event's context (never the
    session user) through resolve_user_id — the same namespace as
    X-Remote-User-Id. str owner id plays their playlist (observed as their
    seeded rows' URIs on the play_media command); absent user_id and a
    non-str user_id (42) both fall back to the default user without
    crashing, via the helper's own fallback."""
    async with _harness(tmp_path) as h:
        default_pid = _seed_playlist(h.client, name="Home", n=2)
        alice_pid = _seed_playlist(h.client, user="alice", name="Alice", n=3)
        with _zero_writes(h.db_path):
            # str user_id of the owner → their playlist, their rows.
            event_data = await _send(h, _play(alice_pid), context_user_id="alice")
            assert event_data["ok"] is True and event_data["items"] == 3
            play_args = [
                body["args"]
                for _, body in h.mock.requests
                if body.get("command") == "player_queues/play_media"
            ]
            assert play_args[-1]["media"] == [f"local://track/Alice-k{i}" for i in range(3)]
            # context.user_id None (send_command_event's default) → default
            # user's playlist plays.
            event_data = await _send(h, _play(default_pid), context_user_id=None)
            assert event_data["ok"] is True and event_data["items"] == 2
            # No context key at all → same default fallback (shape-level).
            event_data = await _handle(h, _play(default_pid), context=None)
            assert event_data["ok"] is True and event_data["items"] == 2
            # Non-str user_id: no crash — resolve_user_id is fed None and
            # applies its own "default" fallback.
            event_data = await _send(h, _play(default_pid), context_user_id=42)
            assert event_data["ok"] is True and event_data["items"] == 2


# ------------------------------------------------- S2: deep pins + zero writes
#
# Step 2 (unit spec): the inherited intent-5 play_media arg pins observed
# through the bridge path — byte-equal to
# test_playback_api.py::test_play_playlist_single_play_media_call_and_enriched_readback's
# frozen arg set (D6; shuffle:False per the 2026-11-04 F3 resolution) — and
# the explicit success-branch zero-write pin (invariant 2: the seam writes
# nothing; play/skip counters move ONLY via telemetry, never the command).


def _seed_frozen_playlist(client: TestClient, *, user: str | None = None):
    """Seed the intent-5 frozen playlist (the test_playback_api.py
    _seed_playlist verbatim: provider_item_id f"k{i}") so the deep
    play_media args are byte-equal to that suite's frozen set
    (local://track/k0|k1|k2)."""
    items = [
        {
            "provider": "local",
            "provider_item_id": f"k{i}",
            "title": f"Track {i}",
            "duration": 100 + i,
        }
        for i in range(3)
    ]
    headers = {"X-Remote-User-Id": user} if user else None
    response = client.post(
        "/api/playlists", json={"name": "FROZEN", "items": items}, headers=headers
    )
    assert response.status_code == 201
    return response.json()["id"]


async def test_play_media_args_are_the_frozen_intent5_set(tmp_path):
    """Criterion 1 + inherited intent-5 pins (test_playback_api.py:327): a
    play_playlist command for a seeded playlist sends EXACTLY ONE
    player_queues/play_media whose args equal the frozen set — seed-order
    URIs k0/k1/k2, option "replace", shuffle False — observed through the
    bridge (the seam owns the budget; never re-implemented, invariants
    8/18). The result event carries items == 3 and exactly the three
    frozen queue keys (the full D3 success shape is pinned by S1's
    success test — not restated here)."""
    async with _harness(tmp_path) as h:
        pid = _seed_frozen_playlist(h.client)
        before = len(h.mock.requests)
        with _zero_writes(h.db_path):
            event_data = await _send(h, _play(pid))
            assert _ma_args(h, "player_queues/play_media") == [
                {
                    "queue_id": KITCHEN,
                    "media": ["local://track/k0", "local://track/k1", "local://track/k2"],
                    "option": "replace",
                    "shuffle": False,
                }
            ]  # EXACTLY one, args verbatim (D6)
            # Criterion 5 / invariant 18 / B2: the command path's TOTAL MA
            # traffic is the seam's own four commands (existence pre-check
            # + play + readback) — no per-item stream/URL-resolution
            # command ever appears (MA 2.10.x has none; the B2 tripwire
            # pins the mock's shape).
            assert sorted(body.get("command") for _, body in h.mock.requests[before:]) == [
                "player_queues/get_active_queue",
                "player_queues/items",
                "player_queues/play_media",
                "players/all",
            ]
        assert event_data["ok"] is True
        assert event_data["items"] == 3
        assert set(event_data["queue"]) == {"queue_id", "state", "current_index"}


async def test_success_command_writes_nothing(tmp_path):
    """Criterion 2 / invariant 2 (the seam writes nothing): a fully
    successful play_playlist leaves tracks, playlist_items, user_ratings,
    playlists and the (id, play_count, skip_count) tuple byte-identical
    across the run (side-connection SELECT dumps, the
    test_unindexed_plan_writes_nothing pattern). The counters moving ONLY
    via telemetry (unit-03) means they must be untouched by the command —
    and the MockMA log proves the command actually played, so a vacuous
    pass (a dead bridge leaving the DB "unchanged") is ruled out."""
    async with _harness(tmp_path) as h:
        pid = _seed_frozen_playlist(h.client)
        before = _dump(h.db_path)
        event_data = await _send(h, _play(pid))
        assert event_data["ok"] is True and event_data["items"] == 3
        assert any(body.get("command") == "player_queues/play_media" for _, body in h.mock.requests)
        assert _dump(h.db_path) == before


# ------------------------------------------------------- sync_playlists (U4)


async def test_sync_playlists_answers_ok_immediately_and_syncs_background(
    tmp_path,
) -> None:
    """U4/D5: the command answers {request_id, ok: true, action}
    immediately -- the mirror sync runs in the background (observed as the
    coordinator's request_sync being called; its reconcile behaviour is
    pinned in test_media_source_mirror.py). The command path itself issues
    no MA commands."""
    calls: list[int] = []

    class _StubMirror:
        def request_sync(self) -> None:
            calls.append(1)

    async with _harness(tmp_path) as h:
        h.bridge._mirror = _StubMirror()
        event_data = await _send(h, {"action": "sync_playlists", "request_id": "s1"})
        assert event_data == {"request_id": "s1", "ok": True, "action": "sync_playlists"}
        assert calls == [1]
        assert [body.get("command") for _, body in h.mock.requests] == []


async def test_sync_playlists_disabled_without_mirror(tmp_path) -> None:
    """Option off (no coordinator wired -- main.py never constructs it):
    ok: false with the frozen D3 member `disabled`, request_id echoed, no
    MA traffic (unit-04 spec trigger bullet / invariant 20)."""
    async with _harness(tmp_path) as h:
        assert h.bridge._mirror is None  # the harness wires none
        event_data = await _send(h, {"action": "sync_playlists", "request_id": "s2"})
        assert event_data["ok"] is False
        assert event_data["error_type"] == "disabled"
        assert event_data["action"] == "sync_playlists"
        assert event_data["request_id"] == "s2"
        assert isinstance(event_data["error"], str) and event_data["error"]
        assert [body.get("command") for _, body in h.mock.requests] == []


async def test_sync_playlists_validation_reuses_the_frozen_rules(tmp_path) -> None:
    """The per-action payload schema (U4) must not erode the frozen rules:
    sync_playlists carries no playlist_id/player_id (their absence is
    legal), but a malformed request_id stays a visible invalid_params and
    an unregistered sibling action still answers unknown_action."""
    async with _harness(tmp_path) as h:
        bad_request = await _send(h, {"action": "sync_playlists", "request_id": 42})
        assert bad_request["error_type"] == "invalid_params"
        assert "request_id" not in bad_request  # never silently dropped
        assert bad_request["action"] == "sync_playlists"
        sibling = await _send(h, {"action": "sync_playlist"})  # typo'd name
        assert sibling["error_type"] == "unknown_action"


async def test_sync_playlists_ignores_fields_it_does_not_require(tmp_path) -> None:
    """Review r1 Nit 5 (pinning the per-action payload schema from the
    outside): sync_playlists does not require playlist_id/player_id — a
    valid pair riding along is silently absent from the success result
    (echo applies to error paths only), and a garbage pair changes
    nothing: same exact ok result."""

    class _StubMirror:
        def request_sync(self) -> None:
            pass

    async with _harness(tmp_path) as h:
        h.bridge._mirror = _StubMirror()
        ok_valid = await _send(
            h,
            {
                "action": "sync_playlists",
                "request_id": "s3",
                "playlist_id": "42",
                "player_id": "player-1",
            },
        )
        assert ok_valid == {"request_id": "s3", "ok": True, "action": "sync_playlists"}
        ok_garbage = await _send(
            h,
            {
                "action": "sync_playlists",
                "request_id": "s4",
                "playlist_id": {"bad": True},
                "player_id": 12.5,
            },
        )
        assert ok_garbage == {"request_id": "s4", "ok": True, "action": "sync_playlists"}
