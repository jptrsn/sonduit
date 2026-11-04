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
from typing import Any, Literal

import httpx

from . import normalize
from .config import MAConfig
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

    def __init__(self, config: MAConfig, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._config = config
        headers: dict[str, str] = {}
        if config.has_token:
            headers["Authorization"] = f"Bearer {config.access_token}"
        self._http = httpx.AsyncClient(
            base_url=config.base_url,
            headers=headers,
            timeout=config.timeout,
            transport=transport,
        )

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
            raise MAAuthenticationError(response.status_code, response.text, command)
        if response.status_code >= 400:
            raise MAAPIError(response.status_code, response.text, command)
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
