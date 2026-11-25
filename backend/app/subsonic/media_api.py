"""Subsonic media methods (subsonic-api unit-05, D8 + facts 7/9).

Redirect-only (invariant 9's literal, fact 7): sonduit never touches bytes,
so this module imports no HTTP client and no ``update_playback_stats``
(media answers are counter-free; U3 pinned the rule, U5 re-pins it over the
redirect). Success is a bare 302 — the only non-envelope response a handler
issues; every failure is a ``SubsonicError`` rendered as the HTTP-200
envelope by the registered handler (invariant 23: call-site mapping, no new
exception handlers).

``stream``/``download`` (Step 3, one shared impl) are the WS-signed-URL
redirect: ``maxBitRate``/``format``/``timeOffset``/``estimateContentLength``
accepted-and-ignored (no transcoding exists). Order is frozen: authenticate,
require+parse ``id`` (malformed/oversized → 70, the ``_song_redirect`` U4
guards), row missing → 70 BEFORE any MA call, ``{provider}://track/
{provider_item_id}`` → MA item (item cache; MA 404 → 70; MA-down mapped at
the call site — the app-wide MA handler renders off-envelope JSON 502s,
   never protocol for ``/rest``), and ``eligible()`` on the item (intent-8
   facts 2/4/7 — the COMPOSED declared-root + ``item_id`` path, never a
   serialized one; there is no top-level ``url``) decides the branch: only a
   composed ``/media/`` path is
   HA-servable →
``media-source://media_source/<rest>`` → listener ``media_source/resolve_media``
(signed cache; U5-C10: HACommandError AND raw send-window exceptions all map
to the not-connected 0 — nothing from HA surfaces as 500; U5-C9: no listener
is the same 0) → 302 with HA's ``Location`` VERBATIM (sonduit adds no query,
   no token). Anything else (scan root unset or outside ``/media``, no
   mapping, a non-local domain, an ``available: false`` mapping, an escaping
   ``item_id``, ``/share/``, ``smb://``, streaming item)
   is the honest error 0 delegating playback to MA. Both caches are bounded,
insertion-ordered, and success-only (a None item is not cached: MA recovery
re-queries — documented judgment); the signed TTL sits well under HA's
CONTENT_AUTH_EXPIRY_TIME (fact 11).

``id`` is a coverArt id (fact 7). ``ca-tr-<n>`` → the tracks row's own
``artwork_url`` under U2's key-present predicate (``is not None`` — an empty
string is a present artwork and still redirects, the ``_cover_of``/``_child``
precedent); ``ca-al-<X>``/``ca-ar-<X>`` resolve through U2's frozen views:
``fetch_albums``/``fetch_artists`` gate existence on the groups' own
``cover_art`` — the any-member and first-album rules are catalog.py's and
are restated nowhere here — and the cover member is the LOWEST ``tracks.id``
member carrying artwork (``album.tracks`` is already id-ordered).
``ArtistGroup.cover_art`` is ``albums[0].cover_art`` (U2-frozen): the
first-album-only asymmetry (orchestrator ruling U5-C4b) means an artist
whose first album lacks artwork answers 70 even when a later album carries
it, and success delegates to ``albums[0]``'s cover-member rule. Lenient
entity ids (``tr-``/``al-``/``ar-`` without the ``ca-`` prefix) answer
exactly what their ``ca-`` twins answer — the documented tolerance for
pre-OS clients sending entity ids (subsonic.org). ``size`` is
accepted-and-ignored: it is never read, so it cannot affect resolution.
"""

import os
import time
from collections.abc import Awaitable, Callable

from fastapi import Request
from starlette.responses import Response

from app.db.repositories import get_track_by_id
from app.ma.client import MAError
from app.subsonic.auth import authenticate
from app.subsonic.catalog import AlbumGroup, fetch_albums, fetch_artists
from app.subsonic.catalog_api import ALBUM_ID_PREFIX, ARTIST_ID_PREFIX, WRONG_ID
from app.subsonic.envelope import Params, SubsonicError, require
from app.subsonic.ids import parse_song_id
from app.sync.eligibility import eligible, ma_local_scan_root

# Same shape as router.Handler (the import direction is router -> media_api,
# so the alias is mirrored here rather than imported to avoid a cycle).
Handler = Callable[[Request, Params], Awaitable[Response]]

COVER_PREFIX = "ca-"
SONG_PREFIX = "tr-"


def _redirect(artwork_url: str) -> Response:
    """The bare 302: ``Location`` verbatim, no body (no bytes through sonduit).

    CR/LF in the stored url would abort the transport mid-send (h11 rejects
    it; headers cannot be split) — a bare abort is not an envelope, so D1's
    completeness says the redirect itself refuses control characters as a
    wrong id (70). Verbatim otherwise: no re-quoting, no sonduit query.
    """
    if "\r" in artwork_url or "\n" in artwork_url:
        raise SubsonicError(70, WRONG_ID)
    return Response(status_code=302, headers={"Location": artwork_url})


def _cover_member(album: AlbumGroup) -> str:
    """``artwork_url`` of the LOWEST-``tracks.id`` member carrying artwork.

    ``album.tracks`` is already ``tracks.id``-ordered (catalog.py), so the
    first artwork-bearing row IS the lowest id — "first member" (which may
    lack artwork) and "any member" (which may be a later one) are exactly
    what this rules out. Callers gate on ``album.cover_art is not None``,
    which U2 makes equivalent to "some member carries artwork"; the None arm
    below is defense, not a reachable branch.
    """
    member = next((row for row in album.tracks if row["artwork_url"] is not None), None)
    if member is None:
        raise SubsonicError(70, WRONG_ID)
    return member["artwork_url"]


async def _song_redirect(db, raw_song_id: str) -> Response:
    """``ca-tr-<n>``/``tr-<n>`` → the row's own ``artwork_url`` (key-present:
    ``""`` redirects too, ``None`` does not exist as an issued coverArt).
    Malformed n, missing row, or NULL artwork → 70 — the never-issued-id
    answer (U2 issues ``ca-tr-`` only for rows carrying artwork)."""
    try:
        track_id = parse_song_id(raw_song_id)
    except ValueError:
        # Belt-and-suspenders: the shared parser is now self-bounded
        # (carried (d), 2026-11-04: 70 on both int()'s digit cap and the
        # SQLite ceiling), so no ValueError escapes by design; the wrap
        # stays so a parser regression can never 500 this surface.
        raise SubsonicError(70, WRONG_ID) from None
    try:
        row = await get_track_by_id(db, track_id)
    except OverflowError:
        # Belt-and-suspenders for the bind, same reasoning as above.
        raise SubsonicError(70, WRONG_ID) from None
    if row is None or row["artwork_url"] is None:
        raise SubsonicError(70, WRONG_ID)
    return _redirect(row["artwork_url"])


async def _album_redirect(request: Request, entity_id: str) -> Response:
    """``ca-al-<X>``/``al-<X>`` → the album's cover member. The missing
    album and the no-artwork album answer one indistinguishable 70; the
    existence rule is ``AlbumGroup.cover_art`` (U2's any-member predicate),
    never re-derived here."""
    albums = await fetch_albums(request.app.state.db)
    album = next((a for a in albums if a.id == entity_id), None)
    if album is None or album.cover_art is None:
        raise SubsonicError(70, WRONG_ID)
    return _redirect(_cover_member(album))


async def _artist_redirect(request: Request, entity_id: str) -> Response:
    """``ca-ar-<X>``/``ar-<X>`` → ``albums[0]``'s cover member. The gate is
    ``ArtistGroup.cover_art`` == ``albums[0].cover_art`` (U2-frozen): the
    first-album-only asymmetry (U5-C4b) — a later album's artwork cannot
    rescue a first album without it; success delegates to the ONE album
    cover-member rule, so artist and album answers cannot diverge."""
    artists = await fetch_artists(request.app.state.db)
    artist = next((a for a in artists if a.id == entity_id), None)
    if artist is None or artist.cover_art is None:
        raise SubsonicError(70, WRONG_ID)
    return _redirect(_cover_member(artist.albums[0]))


async def get_cover_art(request, p: Params) -> Response:
    """getCoverArt (fact 7): authenticate FIRST (invariant 25), ``id``
    required (missing/blank → 10), ``size`` accepted-and-ignored (never
    read). Zero MA calls (NFR-1), zero counter writes (fact 7)."""
    await authenticate(request, request.app.state.db)
    require(p, "id")
    cover_id = p.get("id")
    if cover_id.startswith(COVER_PREFIX + SONG_PREFIX):
        return await _song_redirect(request.app.state.db, cover_id[len(COVER_PREFIX) :])
    if cover_id.startswith(SONG_PREFIX):
        return await _song_redirect(request.app.state.db, cover_id)
    if cover_id.startswith(COVER_PREFIX + ALBUM_ID_PREFIX):
        return await _album_redirect(request, cover_id[len(COVER_PREFIX) :])
    if cover_id.startswith(ALBUM_ID_PREFIX):
        return await _album_redirect(request, cover_id)
    if cover_id.startswith(COVER_PREFIX + ARTIST_ID_PREFIX):
        return await _artist_redirect(request, cover_id[len(COVER_PREFIX) :])
    if cover_id.startswith(ARTIST_ID_PREFIX):
        return await _artist_redirect(request, cover_id)
    raise SubsonicError(70, WRONG_ID)


_REPO_URL = "https://github.com/jptrsn/sonduit"
_NOT_SERVED = (
    "this file is not served by Home Assistant — playback of this item is "
    "delegated to Music Assistant"
)
_NOT_CONNECTED = "Home Assistant is not connected — file playback requires it"
_MA_UNAVAILABLE = "Music Assistant is not available"

_MEDIA_URL_PREFIX = "/media/"
_MEDIA_SOURCE_PREFIX = "media-source://media_source/"
_RESOLVE_MEDIA_TYPE = "media_source/resolve_media"

# Module caches (U5-C3): plain dicts are insertion-ordered, so eviction is
# always the FIRST-inserted entry. Success-only — a None item (MA 404) is
# never cached: an MA recovery must re-query (documented judgment). The
# signed TTL sits well under HA's CONTENT_AUTH_EXPIRY_TIME of 24h (fact 11);
# tests read/patch the module-level names.
_ITEM_CACHE: dict[str, dict] = {}
_SIGNED_CACHE: dict[str, tuple[str, float]] = {}
_CACHE_MAX_ENTRIES = 256
_SIGNED_URL_TTL_SECONDS = 3600.0


def _cache_put(cache: dict, key: str, value: object) -> None:
    """Bounded insertion-ordered put: over capacity, evict the FIRST-
    inserted entry (``pop(next(iter(cache)))`` — plain dicts are
    insertion-ordered; ``OrderedDict.popitem(last=False)`` is NOT the
    plain-dict API and raises TypeError). Re-putting an EXISTING key
    keeps its original position (plain-dict semantics) — fine for a
    count bound, which is all the cache promises."""
    cache[key] = value
    while len(cache) > _CACHE_MAX_ENTRIES:
        cache.pop(next(iter(cache)))


def _media_content_id(url: str) -> str:
    """The exact derivation (the path is the ``eligible()`` COMPOSED url —
    declared scan root + ``provider_mappings[*].item_id``, intent-8 facts
    2/4/7; a mapping's serialized path field is never read):
    ``/media/<rest>`` → ``media-source://media_source/<rest>`` (MockHA's
    recorded frame asserts this byte-equal)."""
    return f"{_MEDIA_SOURCE_PREFIX}{url[len(_MEDIA_URL_PREFIX) :]}"


async def _signed_url(request: Request, uri: str, media_content_id: str) -> str:
    """The signed leg: no listener (U5-C9) or any listener failure —
    HACommandError AND the raw ws send-window exceptions (U5-C10) — is the
    not-connected 0 (nothing from HA surfaces as 500); a malformed SUCCESS
    result is an HA-side contract break, so the same 0 (documented). A fresh
    signed-cache entry answers without touching the listener."""
    listener = request.app.state.ha_listener
    if listener is None:
        raise SubsonicError(0, _NOT_CONNECTED, help_url=_REPO_URL)
    cached = _SIGNED_CACHE.get(uri)
    if cached is not None:
        signed_url, expires_at = cached
        if time.monotonic() < expires_at:
            return signed_url
    try:
        result = await listener.call(
            {"type": _RESOLVE_MEDIA_TYPE, "media_content_id": media_content_id}
        )
    except Exception as exc:
        raise SubsonicError(0, _NOT_CONNECTED, help_url=_REPO_URL) from exc
    signed_url = result.get("url") if isinstance(result, dict) else None
    if (
        not isinstance(signed_url, str)
        or not signed_url
        or "\r" in signed_url
        or "\n" in signed_url
    ):
        # Malformed SUCCESS is an HA-side contract break — same 0 as a
        # failure (documented); control chars included: they would abort
        # the transport mid-send (no header split possible, but a bare
        # abort is not an envelope).
        raise SubsonicError(0, _NOT_CONNECTED, help_url=_REPO_URL)
    _cache_put(_SIGNED_CACHE, uri, (signed_url, time.monotonic() + _SIGNED_URL_TTL_SECONDS))
    return signed_url


async def _stream_or_download(request: Request, p: Params) -> Response:
    """One shared impl for stream/download (they differ in nothing sonduit
    can observe — no transcoding exists, so the four transcoding params are
    accepted-and-ignored by never being read). Frozen order: authenticate
    FIRST (invariant 25), require+parse ``id`` (U4's ValueError/OverflowError
    guards → 70), missing row → 70 BEFORE any MA call, then the item cache /
    MA lookup (MA 404 → None → 70; MA-down → the call-site-mapped 0 — the
    dispatcher maps only SubsonicError, and the app-wide MA handler would
    render an off-envelope JSON 502, never protocol for ``/rest``; ruling-
    extension, unit-05 report). Then ``eligible()`` alone decides (intent-8
    facts 2/4/7, B3 amendment: the path is the COMPOSED declared-root +
    ``provider_mappings[*].item_id`` — MA never sets a track mapping's own
    path field and the old flat ``item.get("url")`` was fixture drift,
    blocker B3): only a composed ``/media/`` path is HA-servable; everything
    else — scan root unset or outside ``/media``, no mapping, a non-local
    domain, an ``available: false`` mapping, an escaping ``item_id``, a
    streaming item — is the honest error 0 delegating playback to Music
    Assistant. Success is
    the 302 with HA's Location VERBATIM — sonduit composes no query and
    carries no token. Counter-free on every branch (fact 7): no import, no
    call."""
    await authenticate(request, request.app.state.db)
    require(p, "id")
    try:
        track_id = parse_song_id(p.get("id"))
    except ValueError:
        raise SubsonicError(70, WRONG_ID) from None
    try:
        row = await get_track_by_id(request.app.state.db, track_id)
    except OverflowError:
        raise SubsonicError(70, WRONG_ID) from None
    if row is None:
        raise SubsonicError(70, WRONG_ID)
    uri = f"{row['provider']}://track/{row['provider_item_id']}"
    item = _ITEM_CACHE.get(uri)
    if item is None:
        try:
            item = await request.app.state.ma.get_item_by_uri(uri)
        except MAError as exc:
            raise SubsonicError(0, _MA_UNAVAILABLE, help_url=_REPO_URL) from exc
        if item is None:
            raise SubsonicError(70, WRONG_ID)
        _cache_put(_ITEM_CACHE, uri, item)
    mapping = eligible(item, scan_root=ma_local_scan_root(os.environ))
    if mapping is None:
        raise SubsonicError(0, _NOT_SERVED, help_url=_REPO_URL)
    signed_url = await _signed_url(request, uri, _media_content_id(mapping.url))
    return Response(status_code=302, headers={"Location": signed_url})


async def stream(request: Request, p: Params) -> Response:
    """stream: the signed-URL redirect (accepted-and-ignored transcoding
    params; zero counter writes — fact 7)."""
    return await _stream_or_download(request, p)


async def download(request: Request, p: Params) -> Response:
    """download: byte-identical to stream (one shared impl, U5 contract)."""
    return await _stream_or_download(request, p)


HANDLERS: dict[str, Handler] = {
    "getCoverArt": get_cover_art,
    "stream": stream,
    "download": download,
}
