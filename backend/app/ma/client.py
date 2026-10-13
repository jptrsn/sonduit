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
from typing import Any

import httpx

from . import normalize
from .config import MAConfig
from .models import BrowseItem, ProviderInfo, SearchResult, StreamUrl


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
