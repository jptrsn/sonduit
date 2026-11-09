"""Mock Home Assistant WebSocket server for the test suite (shared helper).

Speaks the minimal HA WS protocol (intent 2 "Verified external facts" #2
— do not re-derive): auth_required/auth, auth_ok/auth_invalid,
get_states, subscribe_events, media_source/resolve_media, and event
injection. Unit-01 exercises the listener against it; unit-03 reuses it
for end-to-end tests; unit-05 added the resolve_media answer, per-command
last-request recording, and the black-hole knob; the ha-media-player-bridge
unit-01 added per-event-type subscriptions, the recorded fire_event
command, and send_command_event.
"""

import asyncio
import json
import time
from contextlib import suppress
from typing import Any
from urllib.parse import quote

from websockets.asyncio.server import Server, ServerConnection, serve

from app.ha.events import COMMAND_EVENT

TIME_FIRED = "2026-10-15T00:00:00.000000Z"

EVENT_ORIGIN = "LOCAL"
FIRE_EVENT_CONTEXT = {"id": "mock-fire-event-context", "user_id": "supervisor", "parent_id": None}

RESOLVE_MEDIA = "media_source/resolve_media"
DEFAULT_RESOLVE_MEDIA_RESULT = {
    "url": "http://ha.local:8123/media/local/Music/daft-punk/one.flac?sign=<signature>&iss=x&exp=<ts>",
    "mime_type": "audio/flac",
}


def make_state(entity_id: str, state: str, **attributes: Any) -> dict[str, Any]:
    """Build an HA state dict in the shape get_states / state_changed carry."""
    return {
        "entity_id": entity_id,
        "state": state,
        "attributes": attributes,
        "last_changed": TIME_FIRED,
        "state_changed": TIME_FIRED,
    }


async def wait_for(condition, timeout: float = 3.0) -> None:
    """Poll ``condition`` until true; fail the test after ``timeout`` seconds."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"condition not met within {timeout:.1f}s")


class CommandRecorder:
    """Async ``command_callback`` double: records each delivered event dict.

    With ``raise_first`` the first delivery raises — the frozen contract's
    logged-and-swallowed command-callback path.
    """

    def __init__(self, raise_first: bool = False) -> None:
        self.events: list[dict] = []
        self.raise_first = raise_first

    async def __call__(self, event: dict) -> None:
        self.events.append(event)
        if self.raise_first and len(self.events) == 1:
            raise RuntimeError("command callback exploded")


class _Connection:
    def __init__(self, ws: ServerConnection) -> None:
        self.ws = ws
        self.received: list[dict[str, Any]] = []
        # event_type -> id of the subscribe_events command that created the
        # subscription (HA echoes that id as "id" on delivered event frames).
        # The None key is HA's "all events" subscribe (no event_type key).
        self.subscriptions: dict[str | None, Any] = {}

    @property
    def subscribed_types(self) -> set[str | None]:
        return set(self.subscriptions)

    def is_subscribed(self, event_type: str) -> bool:
        return event_type in self.subscriptions or None in self.subscriptions

    def subscription_id(self, event_type: str) -> Any:
        return self.subscriptions.get(event_type, self.subscriptions.get(None))


class MockHAServer:
    """An asyncio ``websockets.serve`` speaking the minimal HA protocol."""

    def __init__(
        self,
        *,
        token: str = "test-token",
        states: list[dict[str, Any]] | None = None,
        fail_commands: set[str] | None = None,
        resolve_media_result: dict[str, Any] | None = None,
        black_hole_commands: set[str] | None = None,
        resolve_media_echo: bool = False,
    ) -> None:
        self.token = token
        self.states = states if states is not None else []
        # Command types (e.g. {"get_states", "subscribe_events"}) that
        # answer with the HA error shape (success: false + error object).
        self.fail_commands = fail_commands if fail_commands is not None else set()
        # Result payload for media_source/resolve_media (unit 05).
        self.resolve_media_result = (
            resolve_media_result
            if resolve_media_result is not None
            else dict(DEFAULT_RESOLVE_MEDIA_RESULT)
        )
        # Command types whose frame is recorded but never answered (the
        # same convention as unknown commands today: silence).
        self.black_hole_commands = black_hole_commands if black_hole_commands is not None else set()
        # When True, the resolve_media answer's url embeds the requested
        # media_content_id (unit-05 review F6: per-call correlation teeth).
        self.resolve_media_echo = resolve_media_echo
        self._server: Server | None = None
        self._connections: list[_Connection] = []
        # One received-message list per accepted connection, in order.
        self.received: list[list[dict[str, Any]]] = []
        # Last request payload per command type, across all connections
        # (unit 05 assertions; frames include the listener-owned "id").
        self.last_requests: dict[str, dict[str, Any]] = {}
        # Full fire_event command payloads the server answered, in order
        # (ha-media-player-bridge U1; black-holed fire_events are not here).
        self.fired_events: list[dict[str, Any]] = []
        self.connection_times: list[float] = []

    @property
    def uri(self) -> str:
        assert self._server is not None, "server not started"
        return f"ws://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    @property
    def connection_count(self) -> int:
        return len(self.received)

    @property
    def subscribed_count(self) -> int:
        """Active connections whose subscriptions cover ``state_changed``.

        Counts ``state_changed`` subscribers only (an all-events ``None``-
        sentinel subscription counts too, per ``is_subscribed``); the
        command-channel subscription is tracked separately in
        ``subscribed_types``.
        """
        return sum(1 for conn in self._connections if conn.is_subscribed("state_changed"))

    async def start(self) -> "MockHAServer":
        self._server = await serve(self._handler, "127.0.0.1", 0)
        return self

    async def stop(self) -> None:
        server, self._server = self._server, None
        if server is None:
            return
        for conn in list(self._connections):
            with suppress(Exception):
                await conn.ws.close()
        server.close()
        await server.wait_closed()

    async def drop(self) -> None:
        """Abnormally drop every client connection (the server-crash shape)."""
        for conn in list(self._connections):
            with suppress(Exception):
                await conn.ws.close(code=1011)

    async def send_state_changed(
        self,
        entity_id: str,
        old_state: dict[str, Any] | None,
        new_state: dict[str, Any] | None,
    ) -> None:
        await self.send_event(
            {
                "event_type": "state_changed",
                "data": {"entity_id": entity_id, "old_state": old_state, "new_state": new_state},
            }
        )

    async def send_event(self, event: dict[str, Any], event_type: str | None = None) -> None:
        """Inject one event-bus message to connections subscribed to the type.

        The delivered type defaults to the event dict's own ``event_type``
        (HA's shape), overridable via ``event_type`` for callers that want
        the frame merged verbatim while steering delivery.
        """
        etype = event.get("event_type", "state_changed") if event_type is None else event_type
        message = {
            "type": "event",
            "event": {
                **event,
                "time_fired": TIME_FIRED,
                "context": {"user_id": None},
            },
        }
        for conn in list(self._connections):
            if not conn.is_subscribed(etype):
                continue
            with suppress(Exception):
                await conn.ws.send(json.dumps(message))

    async def send_command_event(
        self,
        data: dict[str, Any],
        context_user_id: str | None = None,
        event_type: str = COMMAND_EVENT,
    ) -> None:
        """Inject one command-bus event frame to connections subscribed to the type.

        Mirrors HA's delivered frame: the subscription id (the id of the
        ``subscribe_events`` command that created it) as "id", plus the
        fixture ``origin``/``time_fired`` and a context carrying
        ``user_id`` when one is given.
        """
        for conn in list(self._connections):
            if not conn.is_subscribed(event_type):
                continue
            message = {
                "id": conn.subscription_id(event_type),
                "type": "event",
                "event": {
                    "event_type": event_type,
                    "data": data,
                    "origin": EVENT_ORIGIN,
                    "time_fired": TIME_FIRED,
                    "context": {"user_id": context_user_id},
                },
            }
            with suppress(Exception):
                await conn.ws.send(json.dumps(message))

    async def _handler(self, ws: ServerConnection) -> None:
        conn = _Connection(ws)
        self.received.append(conn.received)
        self._connections.append(conn)
        self.connection_times.append(time.monotonic())
        try:
            await ws.send(json.dumps({"type": "auth_required"}))
            async for raw in ws:
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(message, dict):
                    continue
                conn.received.append(message)
                mtype = message.get("type")
                if isinstance(mtype, str):
                    self.last_requests[mtype] = message
                if mtype == "auth":
                    accepted = message.get("access_token") == self.token
                    await ws.send(json.dumps({"type": "auth_ok" if accepted else "auth_invalid"}))
                    if not accepted:
                        # HA closes with 4001 (unauthorized) after auth_invalid.
                        await ws.close(code=4001)
                elif mtype in ("get_states", "subscribe_events", "fire_event", RESOLVE_MEDIA):
                    if mtype in self.fail_commands:
                        result: dict[str, Any] = {
                            "id": message.get("id"),
                            "type": "result",
                            "success": False,
                            "error": {
                                "code": "mock_failure",
                                "message": f"mocked {mtype} failure",
                            },
                        }
                    elif mtype == "get_states":
                        result = {
                            "id": message.get("id"),
                            "type": "result",
                            "success": True,
                            "result": self.states,
                        }
                    elif mtype == "subscribe_events":
                        # Missing event_type key => HA's "all events"
                        # subscribe, tracked under the None sentinel.
                        conn.subscriptions[message.get("event_type")] = message.get("id")
                        result = {
                            "id": message.get("id"),
                            "type": "result",
                            "success": True,
                            "result": None,
                        }
                    elif mtype in self.black_hole_commands:
                        # Recorded above, never answered (unknown-command
                        # convention: silence). Tests drive teardown.
                        continue
                    elif mtype == "fire_event":
                        self.fired_events.append(message)
                        result = {
                            "id": message.get("id"),
                            "type": "result",
                            "success": True,
                            "result": {"context": FIRE_EVENT_CONTEXT},
                        }
                    else:
                        answer = self.resolve_media_result
                        if self.resolve_media_echo:
                            cid = message.get("media_content_id", "")
                            answer = {
                                **self.resolve_media_result,
                                "url": f"http://ha.local:8123/media/signed?cid={quote(str(cid))}&sign=x",
                            }
                        result = {
                            "id": message.get("id"),
                            "type": "result",
                            "success": True,
                            "result": answer,
                        }
                    await ws.send(json.dumps(result))
        finally:
            if conn in self._connections:
                self._connections.remove(conn)


class BlackHoleServer:
    """A TCP listener that accepts and immediately closes (HA down).

    Each listener reconnect attempt shows up as one accepted connection,
    so the connection timestamps are the backoff schedule.
    """

    def __init__(self) -> None:
        self._server: asyncio.Server | None = None
        self.connection_times: list[float] = []

    @property
    def uri(self) -> str:
        assert self._server is not None, "server not started"
        return f"ws://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def start(self) -> "BlackHoleServer":
        self._server = await asyncio.start_server(self._handler, "127.0.0.1", 0)
        return self

    async def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.close()
            await server.wait_closed()

    async def _handler(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connection_times.append(time.monotonic())
        writer.close()
        with suppress(Exception):
            await writer.wait_closed()
