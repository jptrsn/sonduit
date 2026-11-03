"""Subsonic media methods (subsonic-api unit-05, D8 + facts 7/9).

Step 1 is ``getCoverArt`` only — ``stream``/``download`` (the WS-signed-URL
redirect) land in Steps 2-3. Redirect-only (invariant 9's literal, fact 7):
sonduit never touches bytes, so this module imports no HTTP client and no
``update_playback_stats`` (media answers are counter-free; U3 pinned the
rule, U5 re-pins it over the redirect). Success is a bare 302 — the only
non-envelope response a handler issues; every failure is a ``SubsonicError``
rendered as the HTTP-200 envelope by the registered handler (invariant 23:
call-site mapping, no new exception handlers).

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

from collections.abc import Awaitable, Callable

from fastapi import Request
from starlette.responses import Response

from app.db.repositories import get_track_by_id
from app.subsonic.auth import authenticate
from app.subsonic.catalog import AlbumGroup, fetch_albums, fetch_artists
from app.subsonic.catalog_api import ALBUM_ID_PREFIX, ARTIST_ID_PREFIX, WRONG_ID
from app.subsonic.envelope import Params, SubsonicError, require
from app.subsonic.ids import parse_song_id

# Same shape as router.Handler (the import direction is router -> media_api,
# so the alias is mirrored here rather than imported to avoid a cycle).
Handler = Callable[[Request, Params], Awaitable[Response]]

COVER_PREFIX = "ca-"
SONG_PREFIX = "tr-"


def _redirect(artwork_url: str) -> Response:
    """The bare 302: ``Location`` verbatim, no body (no bytes through sonduit)."""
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
        # The shared parser's int() caps past ~4300 digits (SubsonicError is
        # not a ValueError — the shape-70s propagate untouched);
        # playlists_api._song_payload_items precedent.
        raise SubsonicError(70, WRONG_ID) from None
    try:
        row = await get_track_by_id(db, track_id)
    except OverflowError:
        # Huge-but-parsable ids must not OverflowError the bind (70, 500).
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


HANDLERS: dict[str, Handler] = {
    "getCoverArt": get_cover_art,
}
