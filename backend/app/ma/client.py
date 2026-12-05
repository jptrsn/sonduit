"""Async client for the Music Assistant command API.

All Music Assistant calls in sonduit go through this module (invariant 8).

Transport (verified against MA 2.10.6 source + music-assistant docs,
2026-10-13): MA serves every command at ``POST {base}/api`` with a JSON body
``{"message_id": ..., "command": ..., "args": {...}}`` and
``Authorization: Bearer <token>``. Results come back as raw JSON (no
envelope); failures are plain-text HTTP errors (400/401/403/500). MA has no
REST routes and — in 2.10.x — no per-item full-track stream URL command;
full-track stream URLs are queue-session URLs minted at playback start
(invariant 18, blocker B2).
"""

import uuid
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Literal

import httpx

from . import normalize
from .config import MAConfig
from .credentials import MaAuthState
from .models import (
    BrowseItem,
    PlayerInfo,
    ProviderInfo,
    QueueItemInfo,
    QueueSnapshot,
    SearchResult,
    StreamUrl,
)


class MAError(Exception):
    """Base class for Music Assistant client errors."""


class MAConnectionError(MAError):
    """MA could not be reached (connection refused, DNS, timeout)."""


class MAAPIError(MAError):
    """MA answered with an HTTP error status."""

    def __init__(self, status_code: int, detail: str, command: str) -> None:
        super().__init__(f"MA command {command!r} failed with HTTP {status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail
        self.command = command


class MAAuthenticationError(MAAPIError):
    """MA rejected the access token (HTTP 401/403)."""


class MusicAssistantClient:
    """Minimal async client for the MA commands sonduit needs (unit 03)."""

    def __init__(
        self,
        config: MAConfig,
        transport: httpx.AsyncBaseTransport | None = None,
        auth_state: MaAuthState | None = None,
    ) -> None:
        self._config = config
        # Kept for with_access_token(): a sibling client has to ride the SAME
        # transport, or a test-injected MockTransport would not see it (and a
        # production client would silently grow a second connection pool).
        self._transport = transport
        headers: dict[str, str] = {}
        if config.has_token:
            headers["Authorization"] = f"Bearer {config.access_token}"
        self._http = httpx.AsyncClient(
            base_url=config.base_url,
            headers=headers,
            timeout=config.timeout,
            transport=transport,
        )
        # U05's needs-reauth observability (None = this client is not wired to
        # the status surface, e.g. the standalone client-level tests): every
        # command then behaves exactly as it did before U05.
        self._auth_state = auth_state

    def note_auth_state(self, state: MaAuthState | None) -> None:
        """Attach (or detach) the process-wide needs-reauth flag (U05).

        A method rather than a constructor argument because ``create_app`` may
        build the client at import/module scope in tests — the injected
        ``ma_client=`` override and a per-app ``MaAuthState`` have to be able to
        meet after construction. Attaching is not evidence of anything, so it
        never clears the flag (see ``MaAuthState.attach``).
        """
        self._auth_state = state

    @property
    def auth_state(self) -> MaAuthState | None:
        """The attached needs-reauth flag, if any (tests and the factory seam)."""
        return self._auth_state

    def with_access_token(self, access_token: str) -> "MusicAssistantClient":
        """A SIBLING client on the same base URL and transport, as ``access_token``.

        U05's callback needs to speak to MA with MA's short-lived *session* token
        while the app's own client stays on the stored/option credential, and it
        must not grow a second connection pool or dodge a test-injected
        ``MockTransport`` — so the sibling reuses this client's transport rather
        than re-resolving anything. The sibling carries no ``MaAuthState``: a
        session-token exchange says nothing about whether the live credential
        works, so it must not move the needs-reauth flag.
        """
        return MusicAssistantClient(
            MAConfig(
                base_url=self._config.base_url,
                access_token=access_token,
                stream_base_url=self._config.stream_base_url,
                timeout=self._config.timeout,
            ),
            transport=self._transport,
        )

    def set_access_token(self, access_token: str) -> None:
        """Point this client at ``access_token`` (U05's resolution seam).

        Called by :func:`app.ma.credentials.apply_ma_token` at startup and after a
        completed sign-in or disconnect, so the live client always carries what
        the resolution order says. Empty/blank removes the ``Authorization``
        header entirely — invariant 18's "header omitted when the token is
        empty", which is what keeps the tokenless request bytes unchanged.
        """
        token = access_token.strip()
        self._config = replace(self._config, access_token=token)
        if token:
            self._http.headers["Authorization"] = f"Bearer {token}"
        else:
            self._http.headers.pop("Authorization", None)

    async def aclose(self) -> None:
        await self._http.aclose()

    @property
    def base_url(self) -> str:
        """The configured MA base URL (for the shared normalize.artwork_url
        resolver — invariant 8)."""
        return self._config.base_url

    async def _command(self, command: str, args: dict[str, Any]) -> Any:
        """Call one MA command and return its raw JSON result."""
        payload = {"message_id": uuid.uuid4().hex, "command": command, "args": args}
        try:
            response = await self._http.post("/api", json=payload)
        except httpx.TimeoutException as exc:
            raise MAConnectionError(f"timed out calling MA command {command!r}: {exc}") from exc
        except httpx.TransportError as exc:
            raise MAConnectionError(f"could not reach MA: {exc}") from exc
        if response.status_code in (401, 403):
            # U05's needs-reauth observability: 401/403 is the only signal MA
            # gives that the credential itself is dead, and the flag is raised
            # here — the single point every command passes through — rather than
            # at each call site.
            if self._auth_state is not None:
                self._auth_state.note_auth_error()
            raise MAAuthenticationError(response.status_code, response.text, command)
        if response.status_code >= 400:
            raise MAAPIError(response.status_code, response.text, command)
        if self._auth_state is not None:
            self._auth_state.note_success()
        return response.json()

    async def list_providers(self, provider_type: str | None = None) -> list[ProviderInfo]:
        """All MA provider instances (``providers`` command).

        Active and inactive both included; callers decide what to show.
        """
        args: dict[str, Any] = {}
        if provider_type:
            args["provider_type"] = provider_type
        raw = await self._command("providers", args)
        return [normalize.normalize_provider(item) for item in raw]

    async def browse(
        self, provider: str | None = None, path: str | None = None
    ) -> list[BrowseItem]:
        """Browse MA's media tree (``music/browse`` command, path-based).

        ``browse()`` lists the root (one folder per browsable provider);
        ``browse(provider=...)`` descends into that provider's top level
        (MA root path ``<instance_id>://``); ``browse(path=...)`` descends
        further by full browse path (e.g. ``local--1://Music``).
        """
        if provider is not None and path is None:
            path = f"{provider}://"
        args: dict[str, Any] = {} if path is None else {"path": path}
        raw = await self._command("music/browse", args)
        return [normalize.normalize_browse_item(item, self._config.base_url) for item in raw]

    async def search(self, query: str, providers: list[str] | None = None) -> list[SearchResult]:
        """Search MA (``music/search`` command), combined across media types.

        ``providers`` restricts results to those provider instances (MA
        ``providers`` arg); otherwise the search spans all searchable
        providers.
        """
        args: dict[str, Any] = {
            "search_query": query,
            "media_types": ["artist", "album", "track", "playlist", "radio"],
            "limit": 50,
        }
        if providers:
            args["providers"] = list(providers)
        raw = await self._command("music/search", args)
        return normalize.normalize_search_results(raw, self._config.base_url)

    async def get_stream_url(
        self, provider: str, provider_item_id: str, quality: str | None = None
    ) -> StreamUrl:
        """Short-lived, token-bearing stream URL for an item (MA 2.10.x).

        MA provides no per-item full-track stream URL command; the
        item-keyed URL it does provide is the preview token URL
        (``music/tracks/preview``), which MA hosts at
        ``/preview?token=<token>`` (60s TTL) or serves from the provider
        (absolute URL, e.g. Spotify pre-releases). Full-track playback is a
        queue flow (blocker B2, intent 5). ``quality`` is echoed back —
        preview has no quality parameter.
        """
        url = await self._command(
            "music/tracks/preview",
            {"provider_instance_id_or_domain": provider, "item_id": provider_item_id},
        )
        if isinstance(url, str) and url and not url.startswith(("http://", "https://")):
            url = f"{self._config.base_url}{url}"  # MA-hosted, intentionally relative
        return StreamUrl(
            stream_url=url if isinstance(url, str) else "",
            uri=f"{provider}://track/{provider_item_id}",
            quality=quality,
        )

    def get_artwork_url(self, provider: str, item: Mapping[str, Any]) -> str | None:
        """Artwork URL for a raw MA media item (album/track/artist).

        ``provider`` is accepted for call-site symmetry; the item itself
        carries it. Returns the imageproxy URL, the remote path, or None
        when only a local file path is available.
        """
        return normalize.artwork_url(dict(item), self._config.base_url)

    async def list_players(self) -> list[PlayerInfo]:
        """All MA players (``players/all`` command, unit 01 criterion 1).

        MA 2.10.6 ``controllers/players/controller.py``; the playback-plan
        picker (intent 5) lists these and disables unavailable ones
        (invariant 18: command API only).
        """
        raw = await self._command("players/all", {})
        return [normalize.normalize_player(item) for item in raw]

    async def get_item_by_uri(self, uri: str) -> dict | None:
        """Raw MA media item for an MA URI (``music/item_by_uri`` command).

        Returns MA's JSON dict **unchanged** (U2's enrichment normalizes).
        MA answers HTTP 404 plain text when no item matches the URI — that
        alone maps to None (unit 01 criterion 6); every other error,
        including auth failures, re-raises.
        """
        try:
            return await self._command("music/item_by_uri", {"uri": uri})
        except MAAPIError as exc:
            if exc.status_code == 404:
                return None
            raise

    async def queue_play_media(
        self, queue_id: str, media_uris: list[str], option: str = "replace"
    ) -> None:
        """Start/replace queue playback in one call (``player_queues/play_media``).

        Args exactly ``{"queue_id", "media", "option", "shuffle": False}``
        (MA 2.10.6 ``controllers/player_queues/controller.py``; intent 5
        facts 2-3). ``shuffle`` is sent ``False`` deliberately (human
        decision 2026-11-04, resolving intent-5 U2 review F3): omitting it
        lets MA follow the queue's own persisted shuffle state, and a
        queue left shuffled elsewhere would play a positional plan out of
        order. v1 ships no shuffle control (D8.4), so no param is exposed.
        The full-track queue-session URL is minted here (invariant 18,
        blocker B2) — this is the only way to start full playback. MA
        returns a null result (``web.json_response(None)``), which the
        method discards.
        """
        await self._command(
            "player_queues/play_media",
            {
                "queue_id": queue_id,
                "media": list(media_uris),
                "option": option,
                "shuffle": False,
            },
        )

    async def get_active_queue(self, player_id: str) -> QueueSnapshot | None:
        """The player's active queue (``player_queues/get_active_queue``).

        MA types the result ``PlayerQueue | None`` and answers the JSON
        document ``null`` for a player with no queue (2.10.6 webserver
        ``_localized_json_response``) — null becomes None, otherwise the
        dict is normalized to a ``QueueSnapshot``.
        """
        raw = await self._command("player_queues/get_active_queue", {"player_id": player_id})
        if raw is None:
            return None
        return normalize.normalize_queue_snapshot(raw, self._config.base_url)

    async def queue_items(self, queue_id: str, limit: int = 500) -> list[QueueItemInfo]:
        """Queue contents (``player_queues/items`` command, unit 01 criterion 5).

        Args ``{"queue_id", "limit", "offset": 0}``; MA's docs caution
        against ``limit`` > 500 (intent 5 fact 11) so it is clamped here.
        """
        raw = await self._command(
            "player_queues/items",
            {"queue_id": queue_id, "limit": min(max(limit, 0), 500), "offset": 0},
        )
        return [normalize.normalize_queue_item(item, self._config.base_url) for item in raw]

    async def player_cmd(
        self, player_id: str, action: Literal["play_pause", "next", "previous"]
    ) -> None:
        """Transport controls (``players/cmd/{action}`` commands, unit 01
        criterion 4).

        The ``Literal`` whitelist **is** the contract (intent 5 D6) — only
        these three actions exist on this seam; MA 2.10.6 args are
        ``{"player_id"}``. MA returns a null result (see
        ``queue_play_media``), which the method discards.
        """
        await self._command(f"players/cmd/{action}", {"player_id": player_id})

    # -- auth surface (app-distribution unit 05, intent F6 / D5) ----------------
    # ONE command, and the intent's only credential-creation write. Invariant 2
    # / invariant 30's D5 qualification: this is not the playlist-mirror write
    # surface — it is reachable only from the sign-in callback
    # (``app/ma_auth.py``), and there is no ``auth/token/revoke`` (no token id is
    # persisted, so revocation stays a manual MA Settings → Profile step).

    async def create_token(self, name: str) -> str:
        """Mint a long-lived access token (``auth/token/create`` command).

        Shape source: ``music-assistant/client`` v1.8.1
        ``music_assistant_client/auth.py:26-40``::

            async def create_token(self, name: str, user_id: str | None = None) -> str:
                result: str = await self.client.send_command(
                    "auth/token/create", name=name, user_id=user_id
                )
                return result

        Read at that tag on 2026-12-05: ``name`` is required and ``user_id`` is
        **admin-only**, so it is deliberately absent from this signature — a
        non-admin minting tokens for other users would be a privilege escalation,
        and sonduit only ever needs its own. MA returns the token STRING as raw
        JSON (the client returns it verbatim; do not log it, intent D4).
        """
        result = await self._command("auth/token/create", {"name": name})
        return result if isinstance(result, str) else ""

    # -- playlist mirror surface (unit 04, intent facts 9/10/11/12) ----------
    # One command per method: the client never polls or waits (the
    # MirrorCoordinator in app/media_source/mirror.py owns the task-poll
    # loop against the consts below).

    async def playlist_library_items(
        self,
        provider: str | None = None,
        search: str | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> list[dict]:
        """Library playlists (``music/playlists/library_items`` command).

        MA 2.10.6 ``controllers/music/media/base.py:198-203`` registers
        ``library_items`` under ``api_base`` "playlists" (args incl.
        ``provider``, ``search``, ``limit`` default **500**, ``offset``,
        ``order_by`` — intent fact 9). Returns MA's raw ``Playlist`` dicts
        **unchanged** — each carries at least ``item_id``, ``name``,
        ``uri``, ``provider`` (music-assistant-models ``Playlist``; fact
        11). No normalization here: the mirror coordinator reads them raw.
        """
        return await self._command(
            "music/playlists/library_items",
            {"provider": provider, "search": search, "limit": limit, "offset": offset},
        )

    async def playlist_create(self, name: str) -> dict:
        """Create a playlist (``music/playlists/create_playlist`` command).

        MA 2.10.6 ``controllers/music/media/playlists.py:80-84`` registers
        ``create_playlist(name, media_types?, provider_instance_or_domain?)``;
        omitting both optional args defaults to the **builtin** provider
        (playlists.py:160-173, fact 9). MA enforces ``is_safe_name``
        (``helpers/security.py:33-35`` — ``/``, ``\\``, ``..`` rejected →
        command error → ``MAAPIError``, fact 12). Returns the created
        ``Playlist`` dict **unchanged** (carries ``item_id`` and ``uri``).
        """
        return await self._command("music/playlists/create_playlist", {"name": name})

    async def playlist_add_tracks(self, db_playlist_id: int, uris: list[str]) -> dict:
        """Queue adding track URIs to a playlist
        (``music/playlists/add_playlist_tracks`` command).

        MA 2.10.6 ``controllers/music/media/playlists.py:88-92`` registers
        ``add_playlist_tracks(db_playlist_id, uris)`` and it returns a
        ``BackgroundTask`` (fact 9/10 — MA's own
        ``player_queues/save_as_playlist`` is exactly this create+add pair,
        the mirror's precedent). Returns the task dict **unchanged**
        (``{"id": ..., "status": ...}``); completion is observed by polling
        ``task_get`` — no waiting here.
        """
        return await self._command(
            "music/playlists/add_playlist_tracks",
            {"db_playlist_id": db_playlist_id, "uris": uris},
        )

    async def playlist_remove(self, db_playlist_id: int) -> None:
        """Delete a library playlist (``music/playlists/remove`` command).

        MA 2.10.6 ``controllers/music/media/base.py:230-234`` registers
        ``remove_item_from_library(item_id, recursive=True)`` under
        ``api_base`` "playlists" — the db id travels as ``item_id``;
        ``recursive`` is omitted so MA's default (True) applies. MA returns
        None (discarded); a missing id is a command error → ``MAAPIError``.
        """
        await self._command("music/playlists/remove", {"item_id": db_playlist_id})

    async def task_get(self, task_id: str) -> dict:
        """Poll one background task (``tasks/get`` command).

        MA 2.10.6 ``controllers/tasks/controller.py:138-141``
        ``get_task(task_id)`` returns the ``BackgroundTask``
        (music-assistant-models ``background_task.py``: ``id`` +
        ``status``). ``TaskStatus`` values: ``success``/``partial_success``
        are done, ``failed``/``cancelled`` terminal failures,
        ``pending``/``running``/``idle``/``unknown`` in flight; MA
        serializes the lowercase enum value, but classify
        case-insensitively (see the consts below). Returns the dict
        **unchanged**.
        """
        return await self._command("tasks/get", {"task_id": task_id})

    async def playlist_tracks(
        self, item_id: int | str, provider_instance_id_or_domain: str = "builtin"
    ) -> list[dict]:
        """A playlist's playable items (``music/playlists/playlist_tracks``).

        MA 2.10.6 ``controllers/music/media/playlists.py:126-132``
        ``tracks(item_id, provider_instance_id_or_domain, force_refresh,
        allow_dynamic_tracks)`` — registered at ``playlists.py:86-88``;
        the two defaulted args keep their MA defaults (``False``) by
        omission (intent fact 9). Returns the serialized
        ``PlaylistPlayableItem`` list **unchanged** — each carries at
        least ``uri`` (the mirror compares the ordered ``uri`` list;
        music-assistant-models, fact 11).
        """
        return await self._command(
            "music/playlists/playlist_tracks",
            {
                "item_id": item_id,
                "provider_instance_id_or_domain": provider_instance_id_or_domain,
            },
        )


# Background-task polling bounds for the playlist mirror (unit 04 frozen
# contract): the MirrorCoordinator (app/media_source/mirror.py) polls
# ``task_get`` every TASK_POLL_INTERVAL_SECONDS up to TASK_POLL_TIMEOUT_SECONDS;
# a FAILED/CANCELLED status or the timeout surfaces as an MAError subclass to
# the coordinator. Status classification sets mirror music-assistant-models
# ``background_task.py`` ``TaskStatus`` (MA serializes the lowercase enum
# value — compare ``str(status).lower()`` against these for casing robustness).
TASK_POLL_INTERVAL_SECONDS = 0.5
TASK_POLL_TIMEOUT_SECONDS = 30.0
TASK_DONE_STATUSES = frozenset({"success", "partial_success"})
TASK_FAILED_STATUSES = frozenset({"failed", "cancelled"})
TASK_IN_FLIGHT_STATUSES = frozenset({"pending", "running", "idle", "unknown"})
