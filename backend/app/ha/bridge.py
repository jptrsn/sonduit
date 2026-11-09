"""HA command bridge: the ``sonduit_command`` event-bus router.

Unit spec: .ai-dlc/ha-media-player-bridge/unit-02-play-playlist-service.md
("Frozen contract"); intent.md D3 is normative for the command surface and
the result taxonomy. ``HaBridge.handle_command`` is the exact object U1's
``command_callback`` receives — the frame's ``event`` dict
(``{"event_type", "data", "origin", "time_fired", "context"}``); U1
delivers it verbatim outside the ``media_player.`` filter
(test_ha_bridge_transport.py). Flow: validate → resolve user → dispatch →
ALWAYS fire exactly one ``COMMAND_RESULT_EVENT`` through the listener's
public ``call()`` (intent-6 U5's seam, reused verbatim — invariant 21's
single client).

The command path calls the **frozen seam**
(``app/playback/session.py::start_playback``, "the internal seam intent 7
must reuse") — never the HTTP routes; the seam's MA-call budget and
``option: "replace"``/``shuffle: false`` behaviour are inherited, not
re-implemented (invariants 8/18, intent-5 D6). Zero writes (invariant 2):
nothing here opens a transaction. No command path composes or inspects a
stream URL (invariant 18 / B2). No HA/MA calls beyond the seam plus the
single ``fire_event``. A result that cannot be delivered (``HACommandError``
from ``listener.call``) is logged, never raised into the transport callback
— the loop's own ``_safe_call_command`` discipline (invariant 22 semantics
unchanged).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from app.db import PlaylistNotFound, resolve_user_id
from app.ha.events import COMMAND_RESULT_EVENT
from app.ma.client import MAAPIError, MAAuthenticationError, MAConnectionError
from app.playback.session import PlayerNotFound, start_playback

if TYPE_CHECKING:
    from app.db.database import Database
    from app.ha.listener import HAEventListener
    from app.ma.client import MusicAssistantClient
    from app.media_source.mirror import MirrorCoordinator

logger = logging.getLogger(__name__)

# D3: request_id is an optional str of at most 64 characters; invalid is a
# visible invalid_params, never a silent drop (a typo'd echo must show).
MAX_REQUEST_ID_LENGTH = 64

# D3 verbatim: queue is {queue_id, state, current_index}.
_QUEUE_KEYS = ("queue_id", "state", "current_index")

# Registry entry: (user_id, validated params) -> success result data.
ActionHandler = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]

# Per-action payload schema (U4). play_playlist keeps the frozen contract's
# required fields; sync_playlists carries none (its only payload is the
# universal action + optional request_id, so a clean sync omits
# playlist_id/player_id and must NOT be rejected for their absence). Valid
# playlist_id/player_id are still echoed for legacy/unregistered payloads
# (matches unit-02's pinned validation matrix).
_REQUIRED_FIELDS: dict[str, frozenset[str]] = {
    "play_playlist": frozenset({"playlist_id", "player_id"}),
    "sync_playlists": frozenset(),
}


class ActionDisabled(Exception):
    """Handler-internal signal (U4): the action is registered but not
    offered (sync_playlists while the mirror option is off) — _route maps
    it to the frozen D3 ``disabled`` member, preserving the echo dict."""


def _error_result(error_type: str, message: str, **echo: Any) -> dict[str, Any]:
    """Error result data (D3 verbatim): ``{request_id?, ok: false, action,
    error_type, error, playlist_id?, player_id?}`` — ids echoed only when
    they validated (the ``echo`` dict carries exactly the validated subset).
    """
    return {"ok": False, "error_type": error_type, "error": message, **echo}


class HaBridge:
    """Command router over the frozen playback seam (unit-02 frozen contract).

    ``handle_command`` answers every delivered command with exactly one
    ``fire_event`` of ``COMMAND_RESULT_EVENT`` on every path — validation
    failure, taxonomy failure, or success.
    """

    def __init__(
        self,
        db: "Database",
        ma: "MusicAssistantClient",
        listener: "HAEventListener",
        mirror: "MirrorCoordinator | None" = None,
    ) -> None:
        self._db = db
        self._ma = ma
        self._listener = listener
        # U4: the playlist mirror (option-gated; None when off — the
        # sync_playlists action then answers the D3 `disabled` member).
        self._mirror = mirror
        # v1 whitelist (D3). Instance-level mapping, no registry framework.
        self._actions: dict[str, ActionHandler] = {
            "play_playlist": self._play_playlist,
            "sync_playlists": self._sync_playlists,
        }
        # Strong refs to in-flight result fires (U1's read-loop ordering note
        # on ``handle_command``): each handle_command call schedules exactly
        # one fire task.
        self._pending_fires: set[asyncio.Task[None]] = set()

    def register(self, action: str, handler: ActionHandler) -> None:
        """Extension seam for U4 (``sync_playlists``) on this registry."""
        self._actions[action] = handler

    async def drain(self) -> None:
        """Await every scheduled result fire (app shutdown).

        The lifespan calls this **before** ``listener.stop()`` so a fire
        still pending at shutdown is delivered rather than lost with the
        loop — the frozen contract's "always exactly one result event"
        holds through the shutdown window (unit-02 review round 1).
        """
        if self._pending_fires:
            await asyncio.gather(*list(self._pending_fires), return_exceptions=True)

    async def handle_command(self, event: dict[str, Any]) -> None:
        """Route one delivered ``sonduit_command`` event (frozen contract).

        ``handle_command`` is itself awaited inside U1's ``_dispatch`` (the
        session's **sole reader** — see ``HAEventListener.call``'s docstring:
        replies are matched by ``_dispatch``, never by ``call`` itself). So
        awaiting the result ``listener.call`` inline would block the very
        loop that must deliver its result frame, deadlocking the session
        forever. The single result fire is therefore scheduled as a task:
        exactly one ``fire_event`` per ``handle_command`` call is preserved
        (the strong-refs set holds it until completion), while the read loop
        stays free to resolve ``call``.
        """
        result = await self._route(event)
        task = asyncio.create_task(self._fire(result))
        self._pending_fires.add(task)
        task.add_done_callback(self._pending_fires.discard)

    # ------------------------------------------------------------- routing

    async def _route(self, event: dict[str, Any]) -> dict[str, Any]:
        """Validate → resolve user → dispatch; returns the result data.

        Validation is field-independent: every well-formed field lands in
        ``echo`` (D3: "ids echoed only when they validated", request_id
        "echoed when valid") while the first failing check (in this
        precedence: action, request_id, playlist_id, player_id) decides the
        single error result — a bad playlist_id still echoes the valid
        player_id/request_id, and a malformed request_id is never silently
        dropped (frozen contract).
        """
        data = event.get("data") if isinstance(event, dict) else None
        if not isinstance(data, dict):
            return _error_result("invalid_params", "command data must be an object")

        echo: dict[str, Any] = {}
        first_error: tuple[str, str] | None = None

        action = data.get("action")
        if isinstance(action, str):
            echo["action"] = action
            if action not in self._actions and first_error is None:
                first_error = ("unknown_action", f"action {action!r} is not registered")
        elif first_error is None:
            first_error = ("invalid_params", "action must be a string")

        # Optional str of at most MAX_REQUEST_ID_LENGTH; absent/None is
        # simply not supplied, present-but-invalid is a visible
        # invalid_params (never a silent drop).
        request_id = data.get("request_id")
        if request_id is not None:
            if isinstance(request_id, str) and len(request_id) <= MAX_REQUEST_ID_LENGTH:
                echo["request_id"] = request_id
            elif first_error is None:
                first_error = (
                    "invalid_params",
                    f"request_id must be a str of at most {MAX_REQUEST_ID_LENGTH} characters",
                )

        # Per-action payload schema (U4): valid fields are always echoed
        # (unit-02's pinned matrix echoes them even for an unregistered
        # action); a missing/malformed field is a visible invalid_params
        # only when the action's own schema requires it -- play_playlist
        # carries the frozen contract's pair, sync_playlists neither.
        required = (
            _REQUIRED_FIELDS.get(action, frozenset()) if isinstance(action, str) else frozenset()
        )

        playlist_id = data.get("playlist_id")
        # Bools are ints — True would validate as 1 without this guard
        # (frozen contract: reject bools).
        if isinstance(playlist_id, bool) or not isinstance(playlist_id, int) or playlist_id < 1:
            if "playlist_id" in required and first_error is None:
                first_error = ("invalid_params", "playlist_id must be an int >= 1")
        else:
            echo["playlist_id"] = playlist_id

        player_id = data.get("player_id")
        if not isinstance(player_id, str) or not player_id:
            if "player_id" in required and first_error is None:
                first_error = ("invalid_params", "player_id must be a non-empty string")
        else:
            echo["player_id"] = player_id

        if first_error is not None:
            return _error_result(*first_error, **echo)

        # Invariant 7: the end user rides the inbound event's context (fact 2
        # — the fired event's context is HA's supervisor user, never the end
        # user). Same namespace as X-Remote-User-Id; absent/non-str falls
        # back to "default" through resolve_user_id's own fallback (the
        # helper calls .strip(), so only str reaches it).
        context = event.get("context")
        raw_user = context.get("user_id") if isinstance(context, dict) else None
        user_id = resolve_user_id(raw_user if isinstance(raw_user, str) else None)

        handler = self._actions[action]
        try:
            success = await handler(user_id, {"playlist_id": playlist_id, "player_id": player_id})
        except ActionDisabled as exc:
            # D3 frozen member: the action is registered but not offered
            # (sync_playlists while the mirror option is off).
            return _error_result("disabled", str(exc), **echo)
        except PlaylistNotFound as exc:
            # Ownership rides the seam's per-user path (invariant 7): user B
            # playing user A's id surfaces here as the 404-equivalent.
            return _error_result("playlist_not_found", str(exc), **echo)
        except PlayerNotFound as exc:
            return _error_result("player_not_found", str(exc), **echo)
        except MAConnectionError as exc:
            return _error_result("ma_unreachable", str(exc), **echo)
        except (MAAPIError, MAAuthenticationError) as exc:
            # MA refused the command (D3; MAAuthenticationError is MAAPIError's
            # 401/403 subclass — both named per the spec's mapping).
            return _error_result("ma_error", str(exc), **echo)
        except ValueError as exc:
            # Defensive (frozen contract): the seam's _validated only refuses
            # malformed selector shapes and the bridge always supplies a
            # validated {"playlist_id": ...} form — unreachable for a
            # validated payload, still mapped.
            return _error_result("invalid_params", str(exc), **echo)
        except Exception:
            # Anything else (TrackNotFound included — unreachable for the
            # playlist selector form) → internal, logged with the exception.
            logger.exception("sonduit_command action %r raised", action)
            return _error_result("internal", "internal error", **echo)
        if "request_id" in echo:
            return {"request_id": echo["request_id"], **success}
        return success

    # ------------------------------------------------------------ handlers

    async def _play_playlist(self, user_id: str, params: dict[str, Any]) -> dict[str, Any]:
        """play_playlist handler (D3): calls the frozen seam — never the
        routes — and projects the success result data verbatim. ``queue`` is
        the seam's returned queue element, ``items`` its plan length.
        """
        plan, queue = await start_playback(
            self._db,
            self._ma,
            user_id,
            {"playlist_id": params["playlist_id"]},
            params["player_id"],
        )
        return {
            "ok": True,
            "action": "play_playlist",
            "playlist_id": params["playlist_id"],
            "player_id": params["player_id"],
            "queue": {key: queue[key] for key in _QUEUE_KEYS},
            "items": len(plan.items),
        }

    async def _sync_playlists(self, user_id: str, params: dict[str, Any]) -> dict[str, Any]:
        """sync_playlists handler (U4, D5): schedules the coalesced mirror
        sync fire-and-forget and answers success **immediately** — the
        command result never awaits MA (the sync itself is observable on the
        MockMA log). Option off (no coordinator) → the frozen D3 ``disabled``
        member via ActionDisabled (the action is not offered)."""
        if self._mirror is None:
            raise ActionDisabled("playlist mirror option is off")
        self._mirror.request_sync()
        return {"ok": True, "action": "sync_playlists"}

    # -------------------------------------------------------------- result

    async def _fire(self, result: dict[str, Any]) -> None:
        """Fire exactly one ``COMMAND_RESULT_EVENT`` per command (frozen
        contract). A result that cannot be delivered (``HACommandError`` from
        the listener's public ``call()``) is logged and NEVER raised into
        the transport callback — a delivery failure is not a callback crash.
        """
        try:
            await self._listener.call(
                {"type": "fire_event", "event_type": COMMAND_RESULT_EVENT, "event_data": result}
            )
        except Exception:
            logger.exception("failed to deliver %s result", COMMAND_RESULT_EVENT)
