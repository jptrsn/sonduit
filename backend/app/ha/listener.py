"""WebSocket client for the Home Assistant event bus (intent 2, unit 01).

The transport half of the telemetry loop: connects to HA's WebSocket API
(Supervisor proxy or direct), authenticates with the supervisor/long-lived
token, bootstraps current states via ``get_states``, subscribes to
``state_changed``, and delivers ``media_player.*`` state changes to an
async callback. Reconnects forever with exponential backoff; never blocks
app start (intent D7). No DB access, no session logic (units 02/03).

Protocol contract (intent 2 "Verified external facts" #2 — do not
re-derive): connect → ``auth_required`` → ``{"type": "auth",
"access_token": ...}`` → ``auth_ok``/``auth_invalid``; then
``get_states`` returns all current states and ``subscribe_events`` with
``event_type: "state_changed"`` streams
``{"type": "event", "event": {...}}`` messages.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

from websockets.asyncio.client import ClientConnection, connect

from .config import HAConfig

logger = logging.getLogger(__name__)

# Callback receiving (entity_id, old_state, new_state) with the raw state
# dicts. old_state is None for bootstrap states from get_states — the
# seed marker units 02/03 key on.
StateCallback = Callable[[str, dict[str, Any] | None, dict[str, Any] | None], Awaitable[None]]

# Callback receiving the raw ``event`` dict of a command-bus frame (the
# ha-media-player-bridge unit-01 frozen contract):
# {"id"?, "event_type", "data", "origin", "time_fired", "context"}.
CommandCallback = Callable[[dict[str, Any]], Awaitable[None]]

MEDIA_PLAYER_PREFIX = "media_player."
STATE_CHANGED = "state_changed"

DEFAULT_MIN_DELAY = 1.0
DEFAULT_MAX_DELAY = 30.0
DEFAULT_AUTH_FAILED_DELAY = 60.0
DEFAULT_OPEN_TIMEOUT = 10.0

# Bound on the public call() wait (review round 1 F4): a half-open session
# (alive socket, answers never arriving) must not hang the caller forever.
_CALL_TIMEOUT_SECONDS = 30.0

_TASK_NAME = "ha-event-listener"


class HACommandError(Exception):
    """HA answered a WS command with ``success: false``.

    The session cannot complete its contract (bootstrap/subscribe) and
    ends; the reconnect loop retries with backoff. A failed command must
    never degrade the listener to a connected-but-unsubscribed state.
    """


class HAEventListener:
    """Delivers HA ``media_player.*`` state changes to an async callback.

    ``start()`` spawns the (re)connect loop as a background task and never
    raises: HA being down or the token being wrong degrades to retries.
    Backoff: connection failures double the delay from ``min_delay`` up to
    ``max_delay``; after ``auth_invalid`` the delay is a constant
    ``auth_failed_delay`` (a wrong token will not fix itself) until a
    session authenticates, which resets the chain to ``min_delay``. A
    ``success: false`` result from ``get_states``/``subscribe_events``
    ends the session the same way (``HACommandError`` → backoff → retry);
    the listener never runs a connected-but-unsubscribed session.
    """

    def __init__(
        self,
        config: HAConfig,
        callback: StateCallback,
        *,
        min_delay: float = DEFAULT_MIN_DELAY,
        max_delay: float = DEFAULT_MAX_DELAY,
        auth_failed_delay: float = DEFAULT_AUTH_FAILED_DELAY,
        open_timeout: float = DEFAULT_OPEN_TIMEOUT,
        command_callback: CommandCallback | None = None,
        command_event_type: str | None = None,
    ) -> None:
        if (command_callback is None) != (command_event_type is None):
            raise ValueError(
                "command_callback and command_event_type must be set together: got "
                f"command_callback={'set' if command_callback is not None else 'None'}, "
                f"command_event_type={'set' if command_event_type is not None else 'None'}"
            )
        self._config = config
        self._callback = callback
        self._command_callback = command_callback
        self._command_event_type = command_event_type
        self._min_delay = min_delay
        self._max_delay = max_delay
        self._auth_failed_delay = auth_failed_delay
        self._open_timeout = open_timeout
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._ws: ClientConnection | None = None
        self._connected = False
        self._next_id = 1
        # Public-call pending table: command id -> future awaiting the
        # matching result frame (populated only by the public call(); the
        # bootstrap-private _call reads the socket directly and never
        # registers here). _pending_types carries the command type per id
        # for the error/teardown messages.
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._pending_types: dict[int, Any] = {}

    @property
    def enabled(self) -> bool:
        return self._config.enabled

    @property
    def connected(self) -> bool:
        """True while an authenticated session is reading the event bus."""
        return self._connected

    async def start(self) -> None:
        """Start the (re)connect loop. A no-op when disabled or running."""
        if not self._config.enabled or self._task is not None:
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run_loop(), name=_TASK_NAME)

    async def stop(self) -> None:
        """Close the connection and cancel the loop; safe to call twice."""
        self._stop.set()
        task, self._task = self._task, None
        if task is None:
            self._connected = False
            return
        ws, self._ws = self._ws, None
        if ws is not None:
            with suppress(Exception):
                await ws.close()
        task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await task
        self._connected = False

    async def call(self, message: dict[str, Any]) -> Any:
        """Send an id'd command on the live session and return its result.

        Unit 05 (spec U5-C1): safe to call concurrently from request
        handlers while the subscribe loop runs. Replies are matched through
        the id-correlated ``_pending`` table; this path never reads the
        socket itself (the subscribe loop stays the sole reader), so it
        cannot starve ``_dispatch``. A ``success: false`` reply raises
        ``HACommandError`` to the caller only — unlike the bootstrap
        commands, a failed public call does not end the session. Not
        connected (including the whole bootstrap window — the property is
        only true once the subscribe loop owns the socket), no live
        websocket, or stopping raises ``HACommandError`` immediately
        (callers map it to the Subsonic error 0). The wait is bounded by
        ``_CALL_TIMEOUT_SECONDS``: a half-open session (answers never
        arriving) raises ``HACommandError`` instead of hanging forever.
        """
        ws = self._ws
        if not self._connected or ws is None or self._stop.is_set():
            raise HACommandError("not connected")
        message_id = self._next_id
        self._next_id += 1
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[message_id] = fut
        self._pending_types[message_id] = message.get("type")
        try:
            await ws.send(json.dumps({**message, "id": message_id}))
            try:
                return await asyncio.wait_for(fut, _CALL_TIMEOUT_SECONDS)
            except TimeoutError:
                raise HACommandError(
                    f"HA WS command {message.get('type')!r} timed out"
                    f" after {_CALL_TIMEOUT_SECONDS}s"
                ) from None
        finally:
            self._pending.pop(message_id, None)
            self._pending_types.pop(message_id, None)

    async def _run_loop(self) -> None:
        delay = self._min_delay
        auth_failed = False
        while not self._stop.is_set():
            try:
                outcome = await self._session()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("HA event listener session failed", exc_info=True)
                outcome = "error"
            self._connected = False
            if self._stop.is_set():
                break
            if outcome == "auth_invalid":
                auth_failed = True
                sleep_for = self._auth_failed_delay
            elif outcome == "connected":
                auth_failed = False
                delay = self._min_delay
                sleep_for = delay
            elif auth_failed:
                sleep_for = self._auth_failed_delay
            else:
                sleep_for = delay
                delay = min(delay * 2, self._max_delay)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=sleep_for)
            except TimeoutError:
                pass

    async def _session(self) -> str:
        """Run one connection attempt; return its outcome.

        Outcomes: ``"connected"`` (authenticated, then the connection
        ended), ``"auth_invalid"`` (token rejected), ``"error"``
        (handshake or protocol failure).
        """
        async with connect(self._config.ws_url, open_timeout=self._open_timeout) as ws:
            self._ws = ws
            try:
                first = await self._recv_json(ws)
                if not isinstance(first, dict) or first.get("type") != "auth_required":
                    logger.warning("HA WS handshake did not start with auth_required: %r", first)
                    return "error"
                await ws.send(json.dumps({"type": "auth", "access_token": self._config.token}))
                reply = await self._recv_json(ws)
                if not isinstance(reply, dict) or reply.get("type") != "auth_ok":
                    if isinstance(reply, dict) and reply.get("type") == "auth_invalid":
                        logger.warning(
                            "HA rejected the access token; backing off for %.0fs",
                            self._auth_failed_delay,
                        )
                        return "auth_invalid"
                    logger.warning("HA WS auth handshake failed: %r", reply)
                    return "error"
                # Only AFTER bootstrap completes: during bootstrap the
                # private _call is the sole reader and its ignore-arm
                # discards public-call result frames, so a public call()
                # accepted in that window would hang until teardown. The
                # property means "authenticated session READING THE EVENT
                # BUS" — true only once the subscribe loop owns the socket.
                await self._bootstrap(ws)
                self._connected = True
                async for raw in ws:
                    await self._dispatch(raw)
                return "connected"
            finally:
                self._connected = False
                self._fail_pending()
                if self._ws is ws:
                    self._ws = None

    async def _bootstrap(self, ws: ClientConnection) -> None:
        """get_states → deliver media_player states as seeds → subscribe.

        A ``success: false`` result raises ``HACommandError`` (the session
        ends → reconnect with backoff); the listener never sends
        ``subscribe_events`` after a failed bootstrap.
        """
        states = await self._call(ws, {"type": "get_states"})
        if isinstance(states, list):
            for state in states:
                if not isinstance(state, dict):
                    continue
                entity_id = state.get("entity_id")
                if isinstance(entity_id, str) and entity_id.startswith(MEDIA_PLAYER_PREFIX):
                    await self._safe_call(entity_id, None, state)
        await self._call(ws, {"type": "subscribe_events", "event_type": STATE_CHANGED})
        # ha-media-player-bridge U1 frozen contract: a second subscription
        # on the SAME connection (invariant 21 — no second client), one per
        # event type. Either subscribe failing raises HACommandError here,
        # and the existing bootstrap-failure path ends the session
        # (invariant 22); reconnect re-runs the whole bootstrap.
        if self._command_callback is not None and self._command_event_type is not None:
            await self._call(
                ws, {"type": "subscribe_events", "event_type": self._command_event_type}
            )

    async def _call(self, ws: ClientConnection, message: dict[str, Any]) -> Any:
        """Send an id'd command and await its result message.

        Raises ``HACommandError`` on a ``success: false`` result, ending
        the session (the reconnect loop retries with backoff) instead of
        degrading it to a connected-but-unsubscribed zombie.
        """
        message_id = self._next_id
        self._next_id += 1
        await ws.send(json.dumps({**message, "id": message_id}))
        while True:
            reply = await self._recv_json(ws)
            if (
                isinstance(reply, dict)
                and reply.get("type") == "result"
                and reply.get("id") == message_id
            ):
                if reply.get("success") is False:
                    raise HACommandError(
                        f"HA WS command {message.get('type')!r} failed: {reply.get('error')!r}"
                    )
                return reply.get("result")
            # Unexpected message before the result (possible only before the
            # subscription exists); ignore it.

    async def _dispatch(self, raw: str | bytes) -> None:
        """Route one received frame: result frames to pending calls, events
        to the callback."""
        try:
            message = json.loads(raw)
        except ValueError:
            logger.debug("dropping unparseable HA WS message", exc_info=True)
            return
        if not isinstance(message, dict):
            return
        if message.get("type") == "result":
            self._resolve_pending(message)
            return
        if message.get("type") != "event":
            return
        event = message.get("event")
        if not isinstance(event, dict):
            return
        # Command channel first and OUTSIDE the media_player. filter: a
        # command frame is delivered verbatim to command_callback; the two
        # channels never cross (frozen contract).
        if (
            self._command_callback is not None
            and self._command_event_type is not None
            and event.get("event_type") == self._command_event_type
        ):
            await self._safe_call_command(event)
            return
        if event.get("event_type") != STATE_CHANGED:
            return
        data = event.get("data")
        if not isinstance(data, dict):
            return
        entity_id = data.get("entity_id")
        if not isinstance(entity_id, str) or not entity_id.startswith(MEDIA_PLAYER_PREFIX):
            return
        old_state = data.get("old_state")
        new_state = data.get("new_state")
        if old_state is not None and not isinstance(old_state, dict):
            return
        if new_state is not None and not isinstance(new_state, dict):
            return
        await self._safe_call(entity_id, old_state, new_state)

    def _resolve_pending(self, reply: dict[str, Any]) -> None:
        """Deliver a result frame to its waiting public call(), if any.

        Unknown ids are ignored, not errors: bootstrap-era results (the
        private _call reads them off the socket directly) and stale results
        whose future was already popped or failed at session end land here.
        The success predicate mirrors the private _call.
        """
        message_id = reply.get("id")
        fut = self._pending.pop(message_id, None)
        command = self._pending_types.pop(message_id, None)
        if fut is None or fut.done():
            return
        if reply.get("success") is False:
            fut.set_exception(
                HACommandError(f"HA WS command {command!r} failed: {reply.get('error')!r}")
            )
        else:
            fut.set_result(reply.get("result"))

    def _fail_pending(self) -> None:
        """Fail every outstanding public call(): the session is gone.

        No caller may hang across a reconnect; the table is cleared so a
        late result on a future session cannot revive a dead pending.
        """
        for message_id, fut in self._pending.items():
            if fut.done():
                continue
            command = self._pending_types.get(message_id)
            fut.set_exception(HACommandError(f"HA WS session ended before {command!r} completed"))
        self._pending.clear()
        self._pending_types.clear()

    async def _safe_call(
        self, entity_id: str, old_state: dict[str, Any] | None, new_state: dict[str, Any] | None
    ) -> None:
        try:
            await self._callback(entity_id, old_state, new_state)
        except Exception:
            logger.exception("HA state callback failed for %s", entity_id)

    async def _safe_call_command(self, event: dict[str, Any]) -> None:
        # Mirror _safe_call's discipline for the command channel: one log
        # line, exception swallowed, the read loop survives (frozen contract).
        try:
            await self._command_callback(event)
        except Exception:
            logger.exception("HA command callback failed for %s", self._command_event_type)

    @staticmethod
    async def _recv_json(ws: ClientConnection) -> Any:
        return json.loads(await ws.recv())
