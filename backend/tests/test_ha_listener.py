"""HAEventListener tests (unit 01).

Guards: the unit's completion criteria — handshake order, bootstrap seed
marker, media_player.* filtering (with known-present controls per the
"harness can see a known-present thing" rule), reconnect/re-subscribe,
backoff behaviour, clean stop — and the intent 2 protocol contract
(verified external facts #2). The mock HA WS server is the observation
device (tests-only verification policy).
"""

import asyncio

from app.ha.config import HAConfig
from app.ha.listener import HAEventListener
from tests.ha_ws_mock import BlackHoleServer, MockHAServer, make_state


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict | None, dict | None]] = []

    async def __call__(
        self, entity_id: str, old_state: dict | None, new_state: dict | None
    ) -> None:
        self.calls.append((entity_id, old_state, new_state))


async def wait_for(condition, timeout: float = 3.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"condition not met within {timeout:.1f}s")


def _listener(server_uri: str, recorder: Recorder, **backoff) -> HAEventListener:
    config = HAConfig(ws_url=server_uri, token="tok", enabled=True)
    return HAEventListener(config, recorder, **backoff)


async def test_handshake_auth_get_states_subscribe_in_order() -> None:
    tv = make_state("media_player.tv", "playing", media_content_id="spotify--s://track/1")
    server = await MockHAServer(token="tok", states=[tv]).start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder)
        await listener.start()
        try:
            # Wait for the full handshake to be observable, not just auth_ok:
            # `connected` flips at auth_ok, before get_states/subscribe_events
            # are sent, so reading `received[0]` immediately after `connected`
            # races the bootstrap (intermittent ['auth']-only reads under load).
            await wait_for(lambda: server.subscribed_count >= 1)
            assert listener.connected is True
            messages = server.received[0]
            assert [m["type"] for m in messages] == ["auth", "get_states", "subscribe_events"]
            assert messages[0]["access_token"] == "tok"
            assert isinstance(messages[1]["id"], int)
            assert messages[2]["event_type"] == "state_changed"
        finally:
            await listener.stop()
        assert listener.connected is False
    finally:
        await server.stop()


async def test_bootstrap_states_are_seed_marker_and_live_events_follow() -> None:
    tv = make_state("media_player.tv", "playing", media_content_id="spotify--s://track/1")
    light = make_state("light.kitchen", "on")
    server = await MockHAServer(token="tok", states=[tv, light]).start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder)
        await listener.start()
        try:
            await wait_for(lambda: len(recorder.calls) >= 1)
            # Only the media_player state, with old_state=None (seed marker).
            assert recorder.calls == [("media_player.tv", None, tv)]
            await wait_for(lambda: server.subscribed_count >= 1)
            old = make_state("media_player.tv", "playing", media_position=12)
            new = make_state("media_player.tv", "paused", media_position=12)
            await server.send_state_changed("media_player.tv", old, new)
            await wait_for(lambda: len(recorder.calls) >= 2)
            assert recorder.calls[1] == ("media_player.tv", old, new)
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_only_media_player_state_changed_events_are_delivered() -> None:
    server = await MockHAServer(token="tok").start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder)
        await listener.start()
        try:
            await wait_for(lambda: server.subscribed_count >= 1)
            # Known-present control: a valid media_player event IS delivered.
            good = make_state("media_player.tv", "playing", media_content_id="spotify--s://track/1")
            await server.send_state_changed("media_player.tv", None, good)
            await wait_for(lambda: len(recorder.calls) == 1)

            # A different domain: not delivered.
            light = make_state("light.kitchen", "on")
            await server.send_state_changed("light.kitchen", None, light)
            # A non-state_changed event: not delivered.
            await server.send_event(
                {"event_type": "call_service", "data": {"entity_id": "media_player.tv"}}
            )
            # Malformed payloads: not delivered.
            await server.send_event({"event_type": "state_changed", "data": {"new_state": good}})
            await server.send_event(
                {
                    "event_type": "state_changed",
                    "data": {
                        "entity_id": "media_player.tv",
                        "old_state": None,
                        "new_state": "not-a-dict",
                    },
                }
            )
            await asyncio.sleep(0.2)
            assert len(recorder.calls) == 1

            # The connection survived the malformed input.
            paused = make_state(
                "media_player.tv", "paused", media_content_id="spotify--s://track/1"
            )
            await server.send_state_changed("media_player.tv", good, paused)
            await wait_for(lambda: len(recorder.calls) == 2)
            assert recorder.calls[1] == ("media_player.tv", good, paused)
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_reconnect_reauths_resubscribes_and_delivers() -> None:
    tv = make_state("media_player.tv", "playing", media_content_id="spotify--s://track/1")
    server = await MockHAServer(token="tok", states=[tv]).start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder, min_delay=0.05)
        await listener.start()
        try:
            await wait_for(lambda: listener.connected)
            await wait_for(lambda: len(recorder.calls) == 1)  # bootstrap delivered
            await server.drop()
            await wait_for(lambda: not listener.connected)
            # The second connection went through the full handshake again.
            await wait_for(
                lambda: (
                    len(server.received) >= 2
                    and [m.get("type") for m in server.received[1]]
                    == ["auth", "get_states", "subscribe_events"]
                )
            )
            await wait_for(lambda: listener.connected)
            # Re-bootstrap re-seeds with the old_state-is-None marker.
            await wait_for(lambda: len(recorder.calls) == 2)
            assert recorder.calls[1] == ("media_player.tv", None, tv)
            # Events flowing after the reconnect are delivered.
            old = make_state("media_player.tv", "playing", media_position=5)
            new = make_state("media_player.tv", "playing", media_position=6)
            await server.send_state_changed("media_player.tv", old, new)
            await wait_for(lambda: len(recorder.calls) == 3)
            assert recorder.calls[2] == ("media_player.tv", old, new)
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_ha_down_at_startup_retries_with_exponential_backoff() -> None:
    hole = await BlackHoleServer().start()
    try:
        listener = _listener(
            hole.uri, Recorder(), min_delay=0.02, max_delay=0.08, auth_failed_delay=0.5
        )
        await listener.start()  # must not raise (intent D7)
        try:
            assert listener.connected is False
            await wait_for(lambda: len(hole.connection_times) >= 4, timeout=5.0)
            times = hole.connection_times[:4]
            gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
            for later, earlier in zip(gaps, gaps[:-1], strict=False):
                assert later >= earlier * 0.7  # non-decreasing (timing slack)
            assert all(gap <= 0.08 + 0.05 for gap in gaps)  # capped at max_delay
            assert listener.connected is False
        finally:
            await listener.stop()
        leaked = [t for t in asyncio.all_tasks() if t.get_name() == "ha-event-listener"]
        assert leaked == []  # no leaked tasks after a clean stop mid-backoff
    finally:
        await hole.stop()


async def test_auth_invalid_uses_longer_constant_backoff() -> None:
    server = await MockHAServer(token="correct").start()
    try:
        config = HAConfig(ws_url=server.uri, token="wrong", enabled=True)
        listener = HAEventListener(
            config, Recorder(), min_delay=0.02, max_delay=0.05, auth_failed_delay=0.3
        )
        await listener.start()
        try:
            await wait_for(lambda: server.connection_count >= 2, timeout=5.0)
            gap = server.connection_times[1] - server.connection_times[0]
            assert gap >= 0.25  # auth_failed_delay, not the 0.02/0.05 chain
            assert listener.connected is False
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_disabled_config_makes_no_connection_attempt() -> None:
    server = await MockHAServer(token="tok").start()
    try:
        config = HAConfig(ws_url=server.uri, token="", enabled=False)
        listener = HAEventListener(config, Recorder())
        await listener.start()
        await asyncio.sleep(0.1)
        assert server.connection_count == 0
        assert listener.connected is False
        await listener.stop()
        assert listener.connected is False
    finally:
        await server.stop()


async def test_stop_closes_connection_and_leaves_no_tasks() -> None:
    tv = make_state("media_player.tv", "playing", media_content_id="spotify--s://track/1")
    server = await MockHAServer(token="tok", states=[tv]).start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder)
        await listener.start()
        await wait_for(lambda: listener.connected)
        await listener.stop()
        assert listener.connected is False
        leaked = [t for t in asyncio.all_tasks() if t.get_name() == "ha-event-listener"]
        assert leaked == []  # no leaked tasks
        await listener.stop()  # idempotent
    finally:
        await server.stop()


async def test_failed_get_states_ends_session_and_reconnects() -> None:
    # Review round 1 (F1) + unit report ASSUMPTIONS: a success:false
    # result ends the session (→ reconnect with backoff), and the
    # listener never degrades to a connected-but-unsubscribed state
    # (invariant 21 "connected reflects state", D7/D10).
    tv = make_state("media_player.tv", "playing", media_content_id="spotify--s://track/1")
    server = await MockHAServer(token="tok", states=[tv], fail_commands={"get_states"}).start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder, min_delay=0.02, max_delay=0.08)
        await listener.start()
        try:
            # The failed session ended: a second connection was opened
            # (in the old code the session ran on the first connection
            # forever and this never happened).
            await wait_for(lambda: server.connection_count >= 2, timeout=5.0)
            # No zombie: connected settles back to False between attempts.
            await wait_for(lambda: not listener.connected)
            assert recorder.calls == []  # no seeds from a failed bootstrap
            assert server.subscribed_count == 0  # subscribe never sent
        finally:
            await listener.stop()
        assert listener.connected is False
    finally:
        await server.stop()


async def test_failed_subscribe_events_ends_session_and_reconnects() -> None:
    # Review round 1 (F1) + unit report ASSUMPTIONS: a failed
    # subscribe_events must end the session (→ reconnect with backoff),
    # not run the read loop with connected=True while unsubscribed.
    tv = make_state("media_player.tv", "playing", media_content_id="spotify--s://track/1")
    server = await MockHAServer(
        token="tok", states=[tv], fail_commands={"subscribe_events"}
    ).start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder, min_delay=0.02, max_delay=0.08)
        await listener.start()
        try:
            # Known-present control: get_states succeeded, so the
            # bootstrap seed IS delivered (old_state=None marker).
            await wait_for(lambda: len(recorder.calls) >= 1)
            assert recorder.calls[0] == ("media_player.tv", None, tv)
            # But the failed subscription ended the session: the
            # listener reconnected (the old zombie stayed on connection 1).
            await wait_for(lambda: server.connection_count >= 2, timeout=5.0)
            await wait_for(lambda: not listener.connected)
            assert server.subscribed_count == 0  # no connection ever subscribed
            # No live events reach an unsubscribed listener: the
            # user-visible "telemetry silently dead" shape is impossible.
            old = make_state("media_player.tv", "playing", media_position=1)
            new = make_state("media_player.tv", "playing", media_position=2)
            await server.send_state_changed("media_player.tv", old, new)
            await asyncio.sleep(0.15)
            assert not any(
                call[0] == "media_player.tv" and call[1] is not None for call in recorder.calls
            )
        finally:
            await listener.stop()
        assert listener.connected is False
    finally:
        await server.stop()
