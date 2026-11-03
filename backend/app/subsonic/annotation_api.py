"""Subsonic search family (subsonic-api unit-03, Step 1).

Three read-only endpoints over the ``tracks`` read model (invariants 2/4):
``search3`` and its thin alias ``search2`` (identical payload under a
different wrapper key — fact 8's documented legacy alias) partition a
single LIKE hit-set into artist/album/song lists, each paging with its
own count/offset (defaults 20/0, the same ASCII-decimal strictness as
U2's ``_int_param`` — imported, not forked; negative or malformed → 10).
``search`` is the deprecated song-list-only shape: ``artist``/``album``
are present but always ``[]`` (deprecated-client compat), its specified
columns are LIKE-searched OR-ed across the spec, ``any`` supersedes the
column params, and no column specified falls back to all three with the
empty term — the ``any`` mirror, pinned by the test suite.

LIKE semantics mirror ``app.db.repositories.list_tracks`` verbatim (fact
8, unit ruling): the shared ``_like_escape`` plus ``ESCAPE '\'``, so
``%`` and ``_`` inside the query match LITERALLY, and SQLite's
ASCII-case-insensitive LIKE is the ILIKE behaviour. The hit-set is one
SELECT ordered ``tracks.id`` ASC (the pinned song order); the album and
artist partitions are the DISTINCT ``catalog.py`` groups with >=1
matching member row, rendered by the SAME ``catalog_api`` builders as
the ID3 family, so payloads are byte-equal to ``getAlbum``/``getArtist``.
Partitions keep the read model's deterministic orders (albums/artists:
first_seen-``tracks.id`` order — no clock, no randomness). Ids are read
BEFORE the views (both autocommit reads, invariant 17, the
``getRandomSongs`` precedent): a lazily-inserted row is then simply
absent from the hit-set instead of hit-but-missing from the lookup.

Every handler begins with its own ``authenticate`` gate (A2/D3 — the
credential row is the identity, invariant 25's generalisation; the
credential's own ``user_ratings`` are the only rating source, invariant
6), never touches Music Assistant (NFR-1), and never writes ``tracks``
(invariant 2: browsing/searching must not bloat the catalog).
``SubsonicError`` propagates uncaught; the registered handler renders it.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request
from starlette.responses import Response

from app.db.repositories import _like_escape
from app.subsonic.auth import authenticate
from app.subsonic.catalog import AlbumGroup, build_artist_groups, fetch_albums
from app.subsonic.catalog_api import (
    _album,
    _artist,
    _child,
    _int_param,
    _user_ratings,
)
from app.subsonic.envelope import Params, ok, require

# Same shape as router.Handler (the import direction is router -> annotation_api,
# so the alias is mirrored here rather than imported to avoid a cycle).
Handler = Callable[[Request, Params], Awaitable[Response]]

DEFAULT_PARTITION_SIZE = 20
ANY_COLUMNS = ("title", "artist", "album")


def _parse_count(value: str | None, name: str) -> int:
    """Search count param: absent -> 20 (fact 8's search default); anything
    but ASCII digits -> error 10 via U2's ``_int_param`` — Python ``int()``
    leniencies (signs, spaces, ``_`` separators, non-ASCII digits) are
    rejected, and with them negatives."""
    if value is None:
        return DEFAULT_PARTITION_SIZE
    return _int_param(value, name)


def _parse_offset(value: str | None, name: str) -> int:
    """Search offset param: absent -> 0; strict ASCII digits else 10 (same
    ``_int_param`` reuse as the counts)."""
    if value is None:
        return 0
    return _int_param(value, name)


async def _hit_ids(request: Request, terms: list[tuple[str, str]]) -> list[int]:
    """``tracks.id`` ASC of every row matching ANY of the (column, term)
    pairs — one SELECT whose OR-ed ``LIKE ... ESCAPE '\\'`` filter mirrors
    ``list_tracks``' ``_SEARCH_FILTER`` verbatim (the shared
    ``_like_escape``, so wildcard chars match literally; a stripped-empty
    term is the ``%%`` match-everything filter list_tracks uses for no
    search)."""
    patterns = [(column, f"%{_like_escape(term.strip())}%") for column, term in terms]
    clause = " OR ".join(f"{column} LIKE ? ESCAPE '\\'" for column, _ in patterns)
    rows = await request.app.state.db.query(
        f"SELECT id FROM tracks WHERE {clause} ORDER BY id",
        tuple(pattern for _, pattern in patterns),
    )
    return [row["id"] for row in rows]


async def _paged_children(
    request: Request, hit_ids: list[int], offset: int, count: int, ratings: dict[int, int]
) -> tuple[list[dict[str, Any]], list[AlbumGroup]]:
    """The page's Child payloads (hit order = ``tracks.id`` ASC) plus the
    album groups behind them — the partition engine reuses the groups for
    its album/artist side, the legacy ``search`` discards them."""
    albums = await fetch_albums(request.app.state.db)
    by_track = {row["id"]: (row, album) for album in albums for row in album.tracks}
    songs = []
    for track_id in hit_ids[offset : offset + count]:
        row, album = by_track[track_id]
        songs.append(_child(row, album, ratings))
    return songs, albums


async def _search_partitions(request: Request, p: Params, envelope_key: str) -> Response:
    cred = await authenticate(request, request.app.state.db)
    require(p, "query")
    song_count = _parse_count(p.get("songCount"), "songCount")
    song_offset = _parse_offset(p.get("songOffset"), "songOffset")
    album_count = _parse_count(p.get("albumCount"), "albumCount")
    album_offset = _parse_offset(p.get("albumOffset"), "albumOffset")
    artist_count = _parse_count(p.get("artistCount"), "artistCount")
    artist_offset = _parse_offset(p.get("artistOffset"), "artistOffset")
    ratings = await _user_ratings(request, cred)
    hit_ids = await _hit_ids(request, [(column, p.get("query") or "") for column in ANY_COLUMNS])
    hits = set(hit_ids)
    songs, albums = await _paged_children(request, hit_ids, song_offset, song_count, ratings)
    # Each partition pages independently over its own ordered list; the
    # group payloads are full (every member contributes), matching rows
    # only decide membership.
    matched = [album for album in albums if any(row["id"] in hits for row in album.tracks)]
    matched_artist_ids = {album.artist_id for album in matched}
    matched_artists = [a for a in build_artist_groups(albums) if a.id in matched_artist_ids]
    artist_page = matched_artists[artist_offset : artist_offset + artist_count]
    album_page = matched[album_offset : album_offset + album_count]
    payload = {
        "artist": [_artist(a) for a in artist_page],
        "album": [_album(a, ratings) for a in album_page],
        "song": songs,
    }
    return ok(request, {envelope_key: payload})


async def search3(request, p: Params) -> Response:
    return await _search_partitions(request, p, "searchResult3")


async def search2(request, p: Params) -> Response:
    return await _search_partitions(request, p, "searchResult2")


def _legacy_terms(p: Params) -> list[tuple[str, str]]:
    """``search``'s (column, term) pairs: the SPECIFIED columns OR-ed, each
    with its own term; a blank value counts as unspecified. ``any`` (when
    non-blank) supersedes the column params over all three columns.
    Nothing specified -> all three columns with the empty term, mirroring
    ``any``/list_tracks' match-everything filter (pinned choice, reported
    by the unit — ``search`` with no params returns every song)."""
    any_term = (p.get("any") or "").strip()
    if any_term:
        return [(column, any_term) for column in ANY_COLUMNS]
    terms = [(column, value) for column in ANY_COLUMNS if (value := (p.get(column) or "").strip())]
    return terms or [(column, "") for column in ANY_COLUMNS]


async def search(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    count = _parse_count(p.get("count"), "count")
    offset = _parse_offset(p.get("offset"), "offset")
    ratings = await _user_ratings(request, cred)
    hit_ids = await _hit_ids(request, _legacy_terms(p))
    songs, _ = await _paged_children(request, hit_ids, offset, count, ratings)
    # Song-list-only shape (deprecated-client compat): the artist/album
    # arrays are present but always empty.
    return ok(request, {"searchResult": {"artist": [], "album": [], "song": songs}})


HANDLERS: dict[str, Handler] = {
    "search": search,
    "search2": search2,
    "search3": search3,
}
