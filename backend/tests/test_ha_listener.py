"""HAEventListener tests (unit 01).

Guards: the unit's completion criteria — handshake order, bootstrap seed
marker, media_player.* filtering (with known-present controls per the
"harness can see a known-present thing" rule), reconnect/re-subscribe,
backoff behaviour, clean stop — and the intent 2 protocol contract
(verified external facts #2). The mock HA WS server is the observation
device (tests-only verification policy).
"""

import asyncio
import json
from typing import Any
from urllib.parse import quote

import pytest
from websockets.exceptions import ConnectionClosedOK

import app.ha.listener as listener_module
from app.ha.config import HAConfig
from app.ha.listener import HACommandError, HAEventListener
from tests.ha_ws_mock import RESOLVE_MEDIA, BlackHoleServer, MockHAServer, make_state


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


# ---------------------------------------------------------------------------
# Public call() — unit 05 (spec U5-C1): id-correlated pending table on the
# live session, concurrent with the subscribe loop.
# ---------------------------------------------------------------------------

RESOLVE = {"type": RESOLVE_MEDIA, "media_content_id": "media-source://media_source/local/x.flac"}


async def test_public_call_returns_result_and_records_request() -> None:
    server = await MockHAServer(token="tok").start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder)
        await listener.start()
        try:
            await wait_for(lambda: server.subscribed_count >= 1)
            result = await listener.call(dict(RESOLVE))
            assert result == server.resolve_media_result
            # Known-present control against the spec default, not just the mock.
            assert result["mime_type"] == "audio/flac"
            assert "/Music/daft-punk/one.flac" in result["url"]
            last = server.last_requests[RESOLVE_MEDIA]
            assert last["type"] == RESOLVE_MEDIA
            assert last["media_content_id"] == "media-source://media_source/local/x.flac"
            assert isinstance(last["id"], int)  # listener-owned id on the frame
            # The pending table is drained on the success path.
            assert listener._pending == {}
            # An event frame carrying id-like fields is still routed to the
            # callback, untouched by result routing.
            good = make_state("media_player.tv", "playing", media_position=3)
            await server.send_event(
                {
                    "event_type": "state_changed",
                    "data": {"entity_id": "media_player.tv", "old_state": None, "new_state": good},
                    "id": 999,
                }
            )
            await wait_for(lambda: len(recorder.calls) == 1)
            assert recorder.calls[0] == ("media_player.tv", None, good)
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_concurrent_public_calls_do_not_starve_event_delivery() -> None:
    # The unit criterion: several concurrent call()s while a burst of
    # state_changed events is being injected — all results AND all events
    # arrive. Events queued on the socket BEFORE the calls go out are the
    # starvation control: a public path that read the socket itself would
    # consume (and drop) them.
    server = await MockHAServer(token="tok").start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder)
        await listener.start()
        try:
            await wait_for(lambda: server.subscribed_count >= 1)
            n_before, n_after = 5, 3
            pre = [f"media_player.pre{i}" for i in range(n_before)]
            post = [f"media_player.post{i}" for i in range(n_after)]
            for entity_id in pre:
                await server.send_state_changed(entity_id, None, make_state(entity_id, "playing"))

            async def inject_tail() -> None:
                for entity_id in post:
                    await server.send_state_changed(
                        entity_id, None, make_state(entity_id, "playing")
                    )

            calls = [
                listener.call(
                    {
                        "type": RESOLVE_MEDIA,
                        "media_content_id": f"media-source://media_source/local/{i}.flac",
                    }
                )
                for i in range(4)
            ]
            results = await asyncio.gather(*calls, inject_tail())
            assert results[:4] == [server.resolve_media_result] * 4
            await wait_for(lambda: len(recorder.calls) == n_before + n_after)
            assert [call[0] for call in recorder.calls] == pre + post
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_failed_public_call_raises_and_keeps_session_alive() -> None:
    # Per the private-call philosophy, DECIDED+DOCUMENTED: a failed PUBLIC
    # command raises HACommandError to the caller only. The spec says error
    # frames "raise HACommandError"; nothing says end the session, and a
    # transient resolve_media failure must not tear down live telemetry —
    # so the session must survive (asserted below). Bootstrap failures
    # ending the session remains the separate, unchanged bootstrap rule.
    server = await MockHAServer(token="tok", fail_commands={RESOLVE_MEDIA}).start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder)
        await listener.start()
        try:
            await wait_for(lambda: server.subscribed_count >= 1)
            with pytest.raises(HACommandError, match="failed"):
                await listener.call(dict(RESOLVE))
            assert listener._pending == {}  # failed call leaves nothing pending
            assert listener.connected is True
            assert server.connection_count == 1  # no reconnect from a public failure
            # Still receiving events after the failed call.
            good = make_state("media_player.tv", "playing", media_position=7)
            await server.send_state_changed("media_player.tv", None, good)
            await wait_for(lambda: len(recorder.calls) == 1)
            assert recorder.calls[0] == ("media_player.tv", None, good)
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_public_call_raises_when_not_connected() -> None:
    server = await MockHAServer(token="tok").start()
    try:
        recorder = Recorder()
        # Never started.
        listener = _listener(server.uri, recorder)
        with pytest.raises(HACommandError):
            await listener.call(dict(RESOLVE))
        assert server.connection_count == 0  # no connection attempt made
        # Stopped (mid-shutdown state): raises without reconnecting.
        listener = _listener(server.uri, recorder)
        await listener.start()
        await wait_for(lambda: listener.connected)
        await listener.stop()
        with pytest.raises(HACommandError):
            await listener.call(dict(RESOLVE))
        await asyncio.sleep(0.1)
        # The server saw exactly one auth, before the stop — none after.
        auths = [m for msgs in server.received for m in msgs if m["type"] == "auth"]
        assert len(auths) == 1
    finally:
        await server.stop()


async def test_session_end_fails_outstanding_public_call_without_hanging() -> None:
    server = await MockHAServer(token="tok", black_hole_commands={RESOLVE_MEDIA}).start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder, min_delay=5.0)  # no reconnect noise
        await listener.start()
        try:
            await wait_for(lambda: server.subscribed_count >= 1)
            task = asyncio.create_task(
                listener.call(
                    {
                        "type": RESOLVE_MEDIA,
                        "media_content_id": "media-source://media_source/local/ghost.flac",
                    }
                )
            )
            await wait_for(lambda: RESOLVE_MEDIA in server.last_requests)
            await server.drop()  # server closes: session-end must fail the pending call
            with pytest.raises(HACommandError, match="session ended"):
                await asyncio.wait_for(task, timeout=2.0)  # prompt, no hang
            assert listener._pending == {}
            assert listener._pending_types == {}
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_concurrent_public_calls_correlate_results_per_session() -> None:
    # What is pinned (stated in the unit report): the mock answers each
    # connection sequentially, so intra-session out-of-order result arrival
    # cannot be produced without an extra mock knob (not granted by the
    # contract). Pinned instead: two listeners whose first public calls
    # collide on the same id (both _next_id reach 3) resolve every call
    # against their OWN session's pending table — colliding ids cannot
    # cross-wire results across sessions, and each request's own server's
    # configured result comes back.
    res_a = {"url": "http://ha.local/a.flac", "mime_type": "audio/flac"}
    res_b = {"url": "http://ha.local/b.flac", "mime_type": "audio/flac"}
    server_a = await MockHAServer(token="tok", resolve_media_result=res_a).start()
    server_b = await MockHAServer(token="tok", resolve_media_result=res_b).start()
    try:
        listener_a = _listener(server_a.uri, Recorder())
        listener_b = _listener(server_b.uri, Recorder())
        await listener_a.start()
        await listener_b.start()
        try:
            await wait_for(
                lambda: server_a.subscribed_count >= 1 and server_b.subscribed_count >= 1
            )

            def resolve(server_tag: str, name: str) -> dict:
                return {
                    "type": RESOLVE_MEDIA,
                    "media_content_id": f"media-source://media_source/local/{server_tag}-{name}",
                }

            results = await asyncio.gather(
                listener_a.call(resolve("a", "1.flac")),
                listener_b.call(resolve("b", "1.flac")),
                listener_a.call(resolve("a", "2.flac")),
                listener_b.call(resolve("b", "2.flac")),
            )
            assert results[0] == res_a
            assert results[1] == res_b
            assert results[2] == res_a
            assert results[3] == res_b
            assert server_a.last_requests[RESOLVE_MEDIA]["media_content_id"] in (
                "media-source://media_source/local/a-1.flac",
                "media-source://media_source/local/a-2.flac",
            )
            assert server_b.last_requests[RESOLVE_MEDIA]["media_content_id"] in (
                "media-source://media_source/local/b-1.flac",
                "media-source://media_source/local/b-2.flac",
            )
        finally:
            await listener_a.stop()
            await listener_b.stop()
    finally:
        await server_a.stop()
        await server_b.stop()


# ---------------------------------------------------------------------------
# Review round 1: F2 (connected only after bootstrap), F4 (bounded public
# wait), F6 (per-call correlation teeth).
# ---------------------------------------------------------------------------


class _HeldConnection:
    """ServerConnection proxy: holds the get_states RESULT send on a gate.

    The request frames flow untouched (MockHA still records them byte-
    identical — the gate is send-side only), so the bootstrap window stays
    open with everything else about the session live.
    """

    def __init__(self, ws, gate: asyncio.Event, seen: asyncio.Event) -> None:
        self._ws = ws
        self._gate = gate
        self._seen = seen
        self._get_states_ids: set[Any] = set()

    async def __aiter__(self):
        # Mirrors websockets' Connection.__aiter__ (recv-loop, ConnectionClosedOK
        # ends iteration) while inspecting each frame for the gated get_states.
        try:
            while True:
                raw = await self._ws.recv()
                try:
                    message = json.loads(raw)
                except ValueError:
                    yield raw
                    continue
                if isinstance(message, dict) and message.get("type") == "get_states":
                    self._get_states_ids.add(message.get("id"))
                    self._seen.set()
                yield raw
        except ConnectionClosedOK:
            return

    async def send(self, data):
        try:
            message = json.loads(data)
        except (TypeError, ValueError):
            message = None
        if (
            isinstance(message, dict)
            and message.get("type") == "result"
            and message.get("id") in self._get_states_ids
        ):
            await self._gate.wait()
        return await self._ws.send(data)

    def __getattr__(self, name):
        return getattr(self._ws, name)


class _GatedServer(MockHAServer):
    """MockHAServer whose get_states answer is gated until release."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.gate = asyncio.Event()
        self.get_states_seen = asyncio.Event()

    async def _handler(self, ws) -> None:
        await super()._handler(_HeldConnection(ws, self.gate, self.get_states_seen))


async def test_public_call_refused_until_bootstrap_completes() -> None:
    # Review round 1 (F2): _connected must flip only AFTER _bootstrap
    # (get_states + subscribe_events) completes — the private _call is the
    # sole reader during bootstrap and its ignore-arm DISCARDS a public
    # call's result frame, so a call() issued in the window would hang
    # until teardown. In the window: connected is False and call() answers
    # HACommandError("not connected") promptly (media_api maps it to the
    # not-connected 0); after release: subscribed, connected, call works.
    server = await _GatedServer(token="tok").start()
    try:
        recorder = Recorder()
        listener = _listener(server.uri, recorder)
        await listener.start()
        try:
            await wait_for(lambda: server.get_states_seen.is_set())  # in flight, held
            assert listener.connected is False
            with pytest.raises(HACommandError, match="not connected"):
                await asyncio.wait_for(listener.call(dict(RESOLVE)), timeout=2.0)
            assert listener._pending == {}  # refused, never registered a future
            server.gate.set()
            await wait_for(lambda: server.subscribed_count >= 1)
            assert listener.connected is True
            result = await asyncio.wait_for(listener.call(dict(RESOLVE)), timeout=2.0)
            assert result == server.resolve_media_result
        finally:
            server.gate.set()  # idempotent: never strand the gated handler on failure
            await listener.stop()
    finally:
        await server.stop()


async def test_public_call_times_out_on_a_half_open_session(monkeypatch) -> None:
    # Review round 1 (F4): black-hole command WITHOUT a drop — the session
    # is alive but the answer never arrives (half-open). The public wait is
    # bounded by _CALL_TIMEOUT_SECONDS: HACommandError mentioning the
    # timeout, pending drained, session still connected, and a subsequent
    # well-formed call still works (timeout monkeypatched back).
    tv = make_state("media_player.tv", "playing", media_content_id="spotify--s://track/1")
    server = await MockHAServer(
        token="tok", states=[tv], black_hole_commands={RESOLVE_MEDIA}
    ).start()
    try:
        listener = _listener(server.uri, Recorder())
        await listener.start()
        try:
            await wait_for(lambda: server.subscribed_count >= 1)
            monkeypatch.setattr(listener_module, "_CALL_TIMEOUT_SECONDS", 0.2, raising=False)
            with pytest.raises(HACommandError, match="timed out"):
                await asyncio.wait_for(listener.call(dict(RESOLVE)), timeout=2.0)
            assert listener._pending == {}  # the timed-out future was popped
            assert listener.connected is True  # only the call died, not the session
            monkeypatch.setattr(listener_module, "_CALL_TIMEOUT_SECONDS", 30.0, raising=False)
            # Known-present control: the session still answers commands.
            result = await asyncio.wait_for(listener.call({"type": "get_states"}), timeout=2.0)
            assert result == [tv]
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_concurrent_calls_answer_with_their_own_media_content_id() -> None:
    # Review round 1 (F6): correlation teeth — the echo server embeds the
    # REQUESTED media_content_id into the answer url, so an id-ignoring
    # (LIFO/FIFO) pending table cannot pass: each of four gathered calls
    # must receive the result carrying its OWN cid.
    server = await MockHAServer(token="tok", resolve_media_echo=True).start()
    try:
        listener = _listener(server.uri, Recorder())
        await listener.start()
        try:
            await wait_for(lambda: server.subscribed_count >= 1)
            cids = [
                f"media-source://media_source/local/{name}.flac"
                for name in ("one", "two", "three", "four")
            ]
            results = await asyncio.gather(
                *(listener.call({"type": RESOLVE_MEDIA, "media_content_id": cid}) for cid in cids)
            )
            for cid, result in zip(cids, results, strict=True):
                expected = f"http://ha.local:8123/media/signed?cid={quote(cid)}&sign=x"
                assert result["url"] == expected
            assert all(r["mime_type"] == "audio/flac" for r in results)
        finally:
            await listener.stop()
    finally:
        await server.stop()


# ---------------------------------------------------------------------------
# ha-media-player-bridge unit 01 (appended): second-subscribe cases with
# command_callback set (frozen contract: two subscribe_events on the ONE
# client, invariant 21; reconnect re-runs the whole bootstrap).
# ---------------------------------------------------------------------------


class CommandRecorder:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def __call__(self, event: dict) -> None:
        self.events.append(event)


async def test_reconnect_reestablishes_both_subscriptions_with_command_callback() -> None:
    from app.ha.events import COMMAND_EVENT
    from tests.ha_ws_mock import EVENT_ORIGIN, TIME_FIRED

    tv = make_state("media_player.tv", "playing", media_content_id="spotify--s://track/1")
    server = await MockHAServer(token="tok", states=[tv]).start()
    try:
        recorder = Recorder()
        commands = CommandRecorder()
        config = HAConfig(ws_url=server.uri, token="tok", enabled=True)
        listener = HAEventListener(
            config,
            recorder,
            command_callback=commands,
            command_event_type=COMMAND_EVENT,
            min_delay=0.05,
        )
        await listener.start()
        try:

            def both_subscribed() -> bool:
                return any(
                    {"state_changed", COMMAND_EVENT} <= conn.subscribed_types
                    for conn in server._connections
                )

            await wait_for(both_subscribed)
            await server.drop()
            await wait_for(lambda: not listener.connected)
            # The reconnect re-ran the WHOLE bootstrap: both subscribe
            # frames are present on the second connection.
            await wait_for(
                lambda: (
                    len(server.received) >= 2
                    and [m.get("type") for m in server.received[1]]
                    == ["auth", "get_states", "subscribe_events", "subscribe_events"]
                )
            )
            await wait_for(both_subscribed)
            await wait_for(lambda: listener.connected)
            # Both channels are live again after the reconnect.
            data = {"action": "resume"}
            await server.send_command_event(data, context_user_id="u1")
            await wait_for(lambda: len(commands.events) == 1)
            assert commands.events[0] == {
                "event_type": COMMAND_EVENT,
                "data": data,
                "origin": EVENT_ORIGIN,
                "time_fired": TIME_FIRED,
                "context": {"user_id": "u1"},
            }
            new = make_state("media_player.tv", "paused")
            await server.send_state_changed("media_player.tv", None, new)
            # Two bootstrap seeds (initial + reconnect) + this live event.
            await wait_for(lambda: len(recorder.calls) == 3)
            assert recorder.calls[-1] == ("media_player.tv", None, new)
        finally:
            await listener.stop()
    finally:
        await server.stop()


async def test_one_subscribe_frame_per_event_type_with_command_callback() -> None:
    # Subscribe-count parity (fact 1): exactly two subscribe_events frames
    # across the connection, one per event type, no duplicates; the
    # state_changed-only count (subscribed_count) stays 1.
    from app.ha.events import COMMAND_EVENT

    server = await MockHAServer(token="tok").start()
    try:
        recorder = Recorder()
        commands = CommandRecorder()
        config = HAConfig(ws_url=server.uri, token="tok", enabled=True)
        listener = HAEventListener(
            config,
            recorder,
            command_callback=commands,
            command_event_type=COMMAND_EVENT,
        )
        await listener.start()
        try:
            await wait_for(
                lambda: any(
                    {"state_changed", COMMAND_EVENT} <= conn.subscribed_types
                    for conn in server._connections
                )
            )
            await asyncio.sleep(0.15)  # settle: nothing else subscribes
            subs = [
                m for conn in server.received for m in conn if m.get("type") == "subscribe_events"
            ]
            assert [m.get("event_type") for m in subs] == ["state_changed", COMMAND_EVENT]
            assert server.subscribed_count == 1
        finally:
            await listener.stop()
    finally:
        await server.stop()
