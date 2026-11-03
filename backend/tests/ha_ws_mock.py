"""Mock Home Assistant WebSocket server for the test suite (shared helper).

Speaks the minimal HA WS protocol (intent 2 "Verified external facts" #2
— do not re-derive): auth_required/auth, auth_ok/auth_invalid,
get_states, subscribe_events, media_source/resolve_media, and event
injection. Unit-01 exercises the listener against it; unit-03 reuses it
for end-to-end tests; unit-05 added the resolve_media answer, per-command
last-request recording, and the black-hole knob.
"""

import asyncio
import json
import time
from contextlib import suppress
from typing import Any
from urllib.parse import quote

from websockets.asyncio.server import Server, ServerConnection, serve

TIME_FIRED = "2026-10-15T00:00:00.000000Z"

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


class _Connection:
    def __init__(self, ws: ServerConnection) -> None:
        self.ws = ws
        self.received: list[dict[str, Any]] = []
        self.subscribed = False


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
        """Active connections that have completed subscribe_events."""
        return sum(1 for conn in self._connections if conn.subscribed)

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

    async def send_event(self, event: dict[str, Any]) -> None:
        """Inject one event-bus message to every subscribed connection."""
        message = {
            "type": "event",
            "event": {
                **event,
                "time_fired": TIME_FIRED,
                "context": {"user_id": None},
            },
        }
        for conn in list(self._connections):
            if not conn.subscribed:
                continue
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
                elif mtype in ("get_states", "subscribe_events", RESOLVE_MEDIA):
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
                        conn.subscribed = True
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
