"""HA command-transport tests (ha-media-player-bridge unit 01, step 2).

Guards the unit's frozen contract: one HA client (invariant 21) carrying
two ``subscribe_events`` — one per event type (fact 1) — with the command
channel routed to ``command_callback`` before/outside the ``media_player.``
filter, the two channels never crossing, command-callback exceptions
logged and swallowed, and EITHER bootstrap subscription failing ending the
session (invariant 22) with reconnect re-establishing both subscriptions.
Verification is against MockHAServer only (tests-only policy).
"""

import asyncio
import json
import logging
from contextlib import suppress

import pytest
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

from app.ha.config import HAConfig
from app.ha.events import COMMAND_EVENT, COMMAND_RESULT_EVENT
from app.ha.listener import STATE_CHANGED, HACommandError, HAEventListener
from tests.ha_ws_mock import (
    EVENT_ORIGIN,
    FIRE_EVENT_CONTEXT,
    TIME_FIRED,
    CommandRecorder,
    MockHAServer,
    make_state,
    wait_for,
)


class StateRecorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict | None, dict | None]] = []

    async def __call__(
        self, entity_id: str, old_state: dict | None, new_state: dict | None
    ) -> None:
        self.calls.append((entity_id, old_state, new_state))


def _subscribed_types(server: MockHAServer) -> set[str | None]:
    types: set[str | None] = set()
    for conn in server._connections:
        types |= conn.subscribed_types
    return types


def _command_listener(
    server_uri: str,
    state_recorder: StateRecorder,
    command_recorder: CommandRecorder,
    **kwargs,
) -> HAEventListener:
    config = HAConfig(ws_url=server_uri, token="tok", enabled=True)
    return HAEventListener(
        config,
        state_recorder,
        command_callback=command_recorder,
        command_event_type=COMMAND_EVENT,
        **kwargs,
    )


async def _connect(
    server: MockHAServer,
    command_recorder: CommandRecorder,
    **kwargs,
) -> tuple[StateRecorder, HAEventListener]:
    state_recorder = StateRecorder()
    listener = _command_listener(server.uri, state_recorder, command_recorder, **kwargs)
    await listener.start()
    await wait_for(lambda: {STATE_CHANGED, COMMAND_EVENT} <= _subscribed_types(server))
    return state_recorder, listener


async def test_fresh_connect_subscribes_both_event_types_in_order() -> None:
    # Fact 1 + frozen contract: exactly auth -> get_states ->
    # subscribe_events(state_changed) -> subscribe_events(sonduit_command)
    # on a fresh connect, one subscription per event type.
    server = await MockHAServer(token="tok").start()
    try:
        _, listener = await _connect(server, CommandRecorder())
        try:
            assert listener.connected is True
            messages = server.received[0]
            assert [m["type"] for m in messages] == [
                "auth",
                "get_states",
                "subscribe_events",
                "subscribe_events",
            ]
            assert [m.get("event_type") for m in messages[2:]] == [STATE_CHANGED, COMMAND_EVENT]
            second = messages[3]
            assert {k: v for k, v in second.items() if k != "id"} == {
                "type": "subscribe_events",
                "event_type": COMMAND_EVENT,
            }
            assert isinstance(second["id"], int)
            # One subscription per event type, and only these two.
            assert _subscribed_types(server) == {STATE_CHANGED, COMMAND_EVENT}
            assert server.subscribed_count == 1
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_command_event_delivers_exact_event_dict_to_command_callback() -> None:
    # send_command_event(data, context_user_id=...) delivers the frame's
    # `event` dict verbatim (event_type/data/origin/time_fired/context) to
    # command_callback exactly once; the state callback receives nothing.
    server = await MockHAServer(token="tok").start()
    try:
        commands = CommandRecorder()
        states, listener = await _connect(server, commands)
        try:
            data = {"action": "play_playlist"}
            await server.send_command_event(data, context_user_id="u1")
            await wait_for(lambda: len(commands.events) == 1)
            assert commands.events == [
                {
                    "event_type": COMMAND_EVENT,
                    "data": data,
                    "origin": EVENT_ORIGIN,
                    "time_fired": TIME_FIRED,
                    "context": {"user_id": "u1"},
                }
            ]
            await asyncio.sleep(0.15)
            assert len(commands.events) == 1  # delivered once, not duplicated
            assert states.calls == []  # channels do not cross
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_media_player_state_changed_reaches_only_the_state_callback() -> None:
    server = await MockHAServer(token="tok").start()
    try:
        commands = CommandRecorder()
        states, listener = await _connect(server, commands)
        try:
            old = make_state("media_player.tv", "playing", media_position=1)
            new = make_state("media_player.tv", "paused", media_position=2)
            await server.send_state_changed("media_player.tv", old, new)
            await wait_for(lambda: len(states.calls) == 1)
            assert states.calls[0] == ("media_player.tv", old, new)
            await asyncio.sleep(0.15)
            assert commands.events == []  # state frames never reach the command channel
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_non_media_player_state_changed_is_dropped_by_both_channels() -> None:
    # Existing filter is unchanged (invariant 23's domain boundary): a
    # light.* state_changed reaches the state callback nowhere, and a
    # state_changed frame never leaks into the command callback either.
    server = await MockHAServer(token="tok").start()
    try:
        commands = CommandRecorder()
        states, listener = await _connect(server, commands)
        try:
            kitchen = make_state("light.kitchen", "on")
            await server.send_state_changed("light.kitchen", None, kitchen)
            await asyncio.sleep(0.15)
            assert states.calls == []
            assert commands.events == []
            # Known-present control: the harness still delivers a real
            # media_player event (absence above is the filter, not a dead loop).
            good = make_state("media_player.tv", "playing")
            await server.send_state_changed("media_player.tv", None, good)
            await wait_for(lambda: len(states.calls) == 1)
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_raising_command_callback_is_logged_once_and_loop_survives(caplog) -> None:
    # Mirrors _safe_call discipline: one logger.exception line, the read
    # loop keeps serving BOTH channels afterwards.
    server = await MockHAServer(token="tok").start()
    try:
        commands = CommandRecorder(raise_first=True)
        states, listener = await _connect(server, commands)
        try:
            with caplog.at_level(logging.ERROR, logger="app.ha.listener"):
                await server.send_command_event({"action": "boom"})
                await wait_for(lambda: len(commands.events) == 1)
                await asyncio.sleep(0.1)
                errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
                assert len(errors) == 1
                assert "command" in errors[0].getMessage().lower()
                # Both channels still alive after the swallowed exception.
                await server.send_command_event({"action": "second"})
                await wait_for(lambda: len(commands.events) == 2)
                good = make_state("media_player.tv", "playing")
                await server.send_state_changed("media_player.tv", None, good)
                await wait_for(lambda: len(states.calls) == 1)
                assert listener.connected is True
                errors_after = [r for r in caplog.records if r.levelno >= logging.ERROR]
                assert len(errors_after) == 1  # one line per raising call; none invented
        finally:
            await listener.stop()
    finally:
        await server.stop()


class _CommandSubscribeErrorOnce:
    """Server-side ws proxy: answers the FIRST sonduit_command subscribe
    with an HA error frame (success: false).

    The mock's ``fail_commands`` knob is command-type keyed, and both
    subscriptions share the type ``subscribe_events`` — setting it would
    fail the state_changed subscribe too and stop bootstrap before the
    second frame is ever sent. This proxy keeps the failure specific to
    the second (command) subscription; established _HeldConnection-style
    pattern, ha_ws_mock.py untouched. The one-shot flag is SERVER-wide
    (the listener's command-subscribe id differs on every session, so a
    per-proxy flag would fail every reconnect's command subscribe too).
    """

    def __init__(self, ws, server: "_CommandSubscribeFailingServer") -> None:
        self._ws = ws
        self._server = server
        self._command_sub_ids: set = set()

    async def __aiter__(self):
        # Async generator function (yield-based): calling it returns the
        # async generator that ``async for raw in ws`` iterates.
        try:
            while True:
                raw = await self._ws.recv()
                try:
                    message = json.loads(raw)
                except ValueError:
                    yield raw
                    continue
                if (
                    isinstance(message, dict)
                    and message.get("type") == "subscribe_events"
                    and message.get("event_type") == COMMAND_EVENT
                ):
                    self._command_sub_ids.add(message.get("id"))
                yield raw
        except ConnectionClosed:
            return

    async def send(self, data):
        try:
            message = json.loads(data)
        except (TypeError, ValueError):
            message = None
        if (
            self._server.command_sub_fails_left > 0
            and isinstance(message, dict)
            and message.get("type") == "result"
            and message.get("id") in self._command_sub_ids
        ):
            self._server.command_sub_fails_left -= 1
            return await self._ws.send(
                json.dumps(
                    {
                        "id": message.get("id"),
                        "type": "result",
                        "success": False,
                        "error": {
                            "code": "mock_failure",
                            "message": "mocked command subscribe failure",
                        },
                    }
                )
            )
        return await self._ws.send(data)

    def __getattr__(self, name):
        return getattr(self._ws, name)


class _CommandSubscribeFailingServer(MockHAServer):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        # Server-wide one-shot: exactly the FIRST command subscribe of the
        # FIRST session is answered with an error frame; every reconnect
        # after that completes normally.
        self.command_sub_fails_left = 1

    async def _handler(self, ws) -> None:
        await super()._handler(_CommandSubscribeErrorOnce(ws, self))


async def test_second_subscribe_failure_ends_session_and_reconnect_resubscribes_both() -> None:
    # Invariant 22 extended to two subscriptions: the command
    # subscribe_events answered with an error frame ends the session (no
    # connected-but-half-subscribed zombie); the reconnect re-runs the
    # WHOLE bootstrap — request log shows the full bootstrap twice and
    # both subscriptions are live again afterwards.
    server = await _CommandSubscribeFailingServer(token="tok").start()
    try:
        commands = CommandRecorder()
        state_recorder = StateRecorder()
        listener = _command_listener(server.uri, state_recorder, commands, min_delay=0.02)
        await listener.start()
        try:
            # Failed first session: the command subscribe never went live...
            await wait_for(lambda: server.connection_count >= 2, timeout=5.0)
            # ...and the reconnect completed the FULL bootstrap again.
            await wait_for(
                lambda: (
                    len(server.received) >= 2
                    and [m.get("type") for m in server.received[1]]
                    == ["auth", "get_states", "subscribe_events", "subscribe_events"]
                )
            )
            await wait_for(lambda: {STATE_CHANGED, COMMAND_EVENT} <= _subscribed_types(server))
            await wait_for(lambda: listener.connected)
            assert server.subscribed_count == 1
            assert server.command_sub_fails_left == 0  # the injected failure was the trigger
            # Both channels are live on the reconnected session.
            await server.send_command_event({"action": "after_reconnect"})
            await wait_for(lambda: len(commands.events) == 1)
            good = make_state("media_player.tv", "playing")
            await server.send_state_changed("media_player.tv", None, good)
            await wait_for(lambda: len(state_recorder.calls) >= 1)
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_without_command_callback_bootstrap_is_byte_identical() -> None:
    # Regression (spec: omitting the params leaves intent-6 behaviour):
    # exactly ONE subscribe_events frame ever, subscribed_count == 1.
    tv = make_state("media_player.tv", "playing", media_content_id="spotify--s://track/1")
    server = await MockHAServer(token="tok", states=[tv]).start()
    try:
        states = StateRecorder()
        config = HAConfig(ws_url=server.uri, token="tok", enabled=True)
        listener = HAEventListener(config, states)
        await listener.start()
        try:
            await wait_for(lambda: server.subscribed_count >= 1)
            await asyncio.sleep(0.15)  # settle: no second subscribe creeps in
            messages = server.received[0]
            assert [m["type"] for m in messages] == ["auth", "get_states", "subscribe_events"]
            assert messages[2]["event_type"] == STATE_CHANGED
            subs = [m for conn in server.received for m in conn if m["type"] == "subscribe_events"]
            assert len(subs) == 1
            assert server.subscribed_count == 1
            assert _subscribed_types(server) == {STATE_CHANGED}
            assert states.calls == [("media_player.tv", None, tv)]
        finally:
            await listener.stop()
    finally:
        await server.stop()


# ---------------------------------------------------------------------------
# Review round 1: F1 (fire_event coverage through the public call() seam),
# F2 (half-configured command params), F4 (mock send_event override +
# all-events sentinel self-coverage).
# ---------------------------------------------------------------------------


async def test_fire_event_via_public_call_records_payload_and_replies_context() -> None:
    # Frozen-contract criterion "(tests)": U2/U3 fire command results
    # through the listener's public call() — the mock's server-side
    # fire_event handling must reply the HA-standard result frame and
    # record the full request payload. The fail_commands test below is the
    # negative control giving the `success` key teeth (a success:false
    # answer raises instead of returning).
    server = await MockHAServer(token="tok").start()
    try:
        _, listener = await _connect(server, CommandRecorder())
        try:
            event_data = {"entity_id": "media_player.tv", "accepted": True}
            result = await listener.call(
                {
                    "type": "fire_event",
                    "event_type": COMMAND_RESULT_EVENT,
                    "event_data": event_data,
                }
            )
            # call() returns the result frame's `result` only when
            # success is not false; the context is the fixed fixture.
            assert result == {"context": FIRE_EVENT_CONTEXT}
            assert len(server.fired_events) == 1
            entry = server.fired_events[0]
            assert {k: v for k, v in entry.items() if k != "id"} == {
                "type": "fire_event",
                "event_type": COMMAND_RESULT_EVENT,
                "event_data": event_data,
            }
            assert isinstance(entry["id"], int)  # listener-owned id recorded
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_fire_event_reply_frame_is_ha_standard_with_success_true() -> None:
    # The mock's fire_event reply must match the HA-documented result frame
    # (docs/api/websocket: {id, type: "result", success: true, result:
    # {context}}) key-for-key. The public call() collapses this to `result`
    # and only treats success=False as failure, so deleting `success: True`
    # would stay green without this raw-client pin (mirrors the
    # subscribe_events frame assertion).
    server = await MockHAServer(token="tok").start()
    ws = await connect(server.uri)
    try:
        assert json.loads(await ws.recv())["type"] == "auth_required"
        await ws.send(json.dumps({"type": "auth", "access_token": "tok"}))
        assert json.loads(await ws.recv())["type"] == "auth_ok"
        await ws.send(
            json.dumps(
                {
                    "type": "fire_event",
                    "id": 4242,
                    "event_type": COMMAND_RESULT_EVENT,
                    "event_data": {"ok": True},
                }
            )
        )
        reply = json.loads(await ws.recv())
        assert reply == {
            "id": 4242,
            "type": "result",
            "success": True,
            "result": {"context": FIRE_EVENT_CONTEXT},
        }
        assert server.fired_events == [
            {
                "type": "fire_event",
                "id": 4242,
                "event_type": COMMAND_RESULT_EVENT,
                "event_data": {"ok": True},
            }
        ]
    finally:
        await ws.close()
        await server.stop()


async def test_fire_event_failure_via_public_call_raises_and_is_not_recorded() -> None:
    # The fail_commands knob must answer a fire_event frame with the HA
    # error shape: the public call() raises HACommandError (mirroring the
    # documented public-call semantics — caller-only failure, session
    # alive) and nothing lands in fired_events (record happens only on the
    # success branch).
    server = await MockHAServer(token="tok", fail_commands={"fire_event"}).start()
    try:
        _, listener = await _connect(server, CommandRecorder())
        try:
            with pytest.raises(HACommandError, match="fire_event"):
                await listener.call(
                    {
                        "type": "fire_event",
                        "event_type": COMMAND_RESULT_EVENT,
                        "event_data": {"nope": True},
                    }
                )
            assert server.fired_events == []
            assert listener.connected is True  # public failure ends no session
            assert listener._pending == {}
        finally:
            await listener.stop()
    finally:
        await server.stop()


def test_half_configured_command_params_raise_value_error() -> None:
    # Review round 1 (F2): exactly one of the pair set used to be silently
    # fail-closed (no subscribe, no dispatch, no log) — a U2 wiring typo
    # would ship a bridge that never receives commands. It is now a loud
    # ValueError naming both params. Neither-set stays byte-identical
    # (test_without_command_callback_bootstrap_is_byte_identical) and
    # both-set works as specced (every test above).
    config = HAConfig(ws_url="ws://127.0.0.1:1", token="tok", enabled=True)
    with pytest.raises(ValueError, match="command_callback and command_event_type"):
        HAEventListener(config, StateRecorder(), command_callback=CommandRecorder())
    with pytest.raises(ValueError, match="command_callback and command_event_type"):
        HAEventListener(config, StateRecorder(), command_event_type=COMMAND_EVENT)


async def test_mock_send_event_type_override_and_all_events_sentinel() -> None:
    # Harness self-coverage (the two branches existing consumers never
    # exercise): send_event's event_type override steers delivery to that
    # type's subscribers ONLY (the event dict itself is merged verbatim),
    # and an all-events subscribe (no event_type key -> None sentinel)
    # receives every frame. A and all_events are the known-present
    # controls for c's silence.
    server = await MockHAServer(token="tok").start()

    async def subscribe(event_type: str | None, message_id: int) -> ClientConnection:
        ws = await connect(server.uri)
        assert json.loads(await ws.recv())["type"] == "auth_required"
        await ws.send(json.dumps({"type": "auth", "access_token": "tok"}))
        assert json.loads(await ws.recv())["type"] == "auth_ok"
        frame = {"type": "subscribe_events", "id": message_id}
        if event_type is not None:
            frame["event_type"] = event_type
        await ws.send(json.dumps(frame))
        result = json.loads(await ws.recv())
        assert result == {"id": message_id, "type": "result", "success": True, "result": None}
        return ws

    sub_a = await subscribe("custom_a", 1)  # target of the override
    sub_all = await subscribe(None, 2)  # HA "all events" sentinel
    sub_c = await subscribe("custom_c", 3)  # must not see the custom_a frame
    try:
        assert [conn.subscribed_types for conn in server._connections] == [
            {"custom_a"},
            {None},
            {"custom_c"},
        ]
        event = {"event_type": "custom_c", "data": {"n": 1}}
        await server.send_event(event, event_type="custom_a")
        frame_a = json.loads(await asyncio.wait_for(sub_a.recv(), 2.0))
        assert frame_a["type"] == "event"
        assert frame_a["event"]["event_type"] == "custom_c"  # dict merged verbatim
        assert frame_a["event"]["data"] == {"n": 1}
        frame_all = json.loads(await asyncio.wait_for(sub_all.recv(), 2.0))
        assert frame_all["event"]["event_type"] == "custom_c"  # all-events gets it too
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(sub_c.recv(), 0.2)
    finally:
        for ws in (sub_a, sub_all, sub_c):
            with suppress(Exception):
                await ws.close()
        await server.stop()
