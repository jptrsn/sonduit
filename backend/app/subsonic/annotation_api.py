"""Subsonic search + star/rating + scrobble family (subsonic-api unit-03, Steps 1-3).

Step 2 adds the annotation pair over the same read model plus
``user_ratings``: ``star``/``unstar`` (song ids only — any albumId/artistId
value is the error-0 refusal, D6; the id list is all-or-nothing: every id
parses and every track exists before the first write), the
``getStarred2``/``getStarred`` pair (exactly the credential's starred rows
in ``starred_tracks``' ``starred_at DESC, track_id`` order, Children
carrying their ``starred`` stamp), and ``setRating`` (0-5 stars ->
``rating * 20`` through the SPA-parity repository primitive, invariant 28;
non-int/out-of-range -> error 0 with the row untouched, unknown id -> 70
without an insert). Writes land only in ``user_ratings``: ``tracks`` stays
byte-identical (invariant 2) and Music Assistant is never touched (NFR-1).

Step 3 adds the play-event pair: ``scrobble`` (song ids only — the same
refusal discipline as star, but ``id`` is REQUIRED (10) — no empty-id
no-op; all-or-nothing existence before ANY effect;
``submission`` default true → ``update_playback_stats(db, id, "played")``
per id, invariant 2's sanctioned (c)-trigger and the documented boundary
against parked invariant 13's inbound-scrobble ingestion, and anything
that is not an explicit true/1 — "false"/"0" and unrecognized spellings
alike → append the Child to the in-memory now-playing ring with counters
frozen, ambiguity never triggering the (c)-trigger;
``time`` accepted-and-ignored, the stamp is always ``now_utc()``,
invariant 16, the recorded deviation) and ``getNowPlaying`` (auth-gated
render of ``nowplaying``'s ring, newest-first, ``minutesAgo`` floored).
Ring Children ride with the credential's ``starred`` stamp too (R3: the
``_starred`` map loads once per submission=false request).

Three search endpoints over the ``tracks`` read model (invariants 2/4):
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
the ID3 family, so payloads are byte-equal to ``getAlbum``/``getArtist``
— song Children incl. the credential's ``starred`` stamp, the same map
the ID3 routes load (R3). The deprecated ``search`` keeps the U2 key set:
it was outside the R3 mandate, so its thread leaves the map out.
Partitions keep the read model's deterministic orders (albums/artists:
first_seen-``tracks.id`` order — no clock, no randomness). Ids are read
BEFORE the views (both autocommit reads, invariant 17, the
``getRandomSongs`` precedent): a lazily-inserted row is then simply
absent from the hit-set instead of hit-but-missing from the lookup.

Every handler begins with its own ``authenticate`` gate (A2/D3 — the
credential row is the identity, invariant 25's generalisation; the
credential's own ``user_ratings`` are the only rating source, invariant
6), never touches Music Assistant (NFR-1), and never writes ``tracks``
(invariant 2: browsing/searching must not bloat the catalog) — the one
sanctioned exception being ``scrobble``'s (c)-trigger counter update via
``update_playback_stats``, which moves only ``play_count``/``last_played``
and inserts nothing.
``SubsonicError`` propagates uncaught; the registered handler renders it.
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import Request
from starlette.responses import Response

from app.db import history
from app.db.repositories import (
    _like_escape,
    get_track_by_id,
    set_starred,
    set_user_rating,
    update_playback_stats,
)
from app.subsonic import nowplaying
from app.subsonic.auth import authenticate
from app.subsonic.catalog import AlbumGroup, build_artist_groups, fetch_albums
from app.subsonic.catalog_api import (
    WRONG_ID,
    _album,
    _artist,
    _child,
    _int_param,
    _starred,
    _user_ratings,
)
from app.subsonic.envelope import Params, SubsonicError, ok, require
from app.subsonic.ids import parse_song_id

# Same shape as router.Handler (the import direction is router -> annotation_api,
# so the alias is mirrored here rather than imported to avoid a cycle).
Handler = Callable[[Request, Params], Awaitable[Response]]

DEFAULT_PARTITION_SIZE = 20
ANY_COLUMNS = ("title", "artist", "album")
STAR_UNSUPPORTED = "starring albums and artists is not supported"
RATING_UNSUPPORTED = "rating albums and artists is not supported"
SCROBBLE_UNSUPPORTED = "scrobbling albums and artists is not supported"
INVALID_RATING = "Invalid rating parameter"
MAX_STARS = 5
NON_SONG_ID_PREFIXES = ("al-", "ar-")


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
    request: Request,
    hit_ids: list[int],
    offset: int,
    count: int,
    ratings: dict[int, int],
    starred: dict[int, str] | None = None,
) -> tuple[list[dict[str, Any]], list[AlbumGroup]]:
    """The page's Child payloads (hit order = ``tracks.id`` ASC) plus the
    album groups behind them — the partition engine reuses the groups for
    its album/artist side, the legacy ``search`` discards them. ``starred``
    is the caller's one-per-request star map (R3: the search3/search2 song
    partitions carry the stamp); left unset, Children stay U2-key-identical
    (the legacy ``search`` shape)."""
    albums = await fetch_albums(request.app.state.db)
    by_track = {row["id"]: (row, album) for album in albums for row in album.tracks}
    songs = []
    for track_id in hit_ids[offset : offset + count]:
        row, album = by_track[track_id]
        songs.append(_child(row, album, ratings, starred))
    return songs, albums


async def _search_partitions(request: Request, p: Params, envelope_key: str) -> Response:
    cred = await authenticate(request, request.app.state.db)
    require(p, "query")
    if not p.get("query").strip():
        # require passes any non-blank string, but a whitespace-only query
        # strips to the "" -> "%%" match-everything filter: the same 10 as
        # query="" (review R1-3, no surprising ok-vs-10 asymmetry).
        raise SubsonicError(10, "Required query parameter not specified")
    song_count = _parse_count(p.get("songCount"), "songCount")
    song_offset = _parse_offset(p.get("songOffset"), "songOffset")
    album_count = _parse_count(p.get("albumCount"), "albumCount")
    album_offset = _parse_offset(p.get("albumOffset"), "albumOffset")
    artist_count = _parse_count(p.get("artistCount"), "artistCount")
    artist_offset = _parse_offset(p.get("artistOffset"), "artistOffset")
    ratings = await _user_ratings(request, cred)
    starred = await _starred(request, cred)  # one map per request for the whole song page (R3)
    hit_ids = await _hit_ids(request, [(column, p.get("query") or "") for column in ANY_COLUMNS])
    hits = set(hit_ids)
    songs, albums = await _paged_children(
        request, hit_ids, song_offset, song_count, ratings, starred
    )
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


async def _star(request: Request, p: Params, value: bool) -> Response:
    """star/unstar (fact 8, D6): repeated ``id`` song ids act; ANY
    albumId/artistId value present (even one) — or any al-/ar-shaped id —
    is the error-0 refusal (repo-level star is song-only; the spec fixes
    the refusal for album/artist IDS). All-or-nothing (pinned): every id
    parses through ``parse_song_id`` (other malformed/foreign -> 70) and
    every track exists (missing -> 70) BEFORE the first write, so a
    mid-list miss leaves nothing written, and the writes share ONE
    reentrant ``db.transaction()`` (review R1-4) so even a failure
    BETWEEN writes rolls the whole batch back; an empty id list is the
    pinned success no-op, and it opens NO transaction at all (review R2:
    the write lock is for statements, not for zero of them). The response
    is the empty success payload — no extra envelope keys."""
    cred = await authenticate(request, request.app.state.db)
    if p.getlist("albumId") or p.getlist("artistId"):
        raise SubsonicError(0, STAR_UNSUPPORTED)
    db = request.app.state.db
    raw_ids = p.getlist("id")
    # Frozen spec line 40: album/artist IDS are the error-0 refusal too,
    # not the 70 for malformed ids — an al-/ar-shaped id is what the caller
    # tried to star, and the refusal message is the honest answer.
    if any(raw.startswith(NON_SONG_ID_PREFIXES) for raw in raw_ids):
        raise SubsonicError(0, STAR_UNSUPPORTED)
    track_ids = [parse_song_id(raw) for raw in raw_ids]
    for track_id in track_ids:
        if await get_track_by_id(db, track_id) is None:
            raise SubsonicError(70, WRONG_ID)
    # One transaction for the whole batch (review R1-4): Database.transaction
    # is reentrant, so each set_starred's inner transaction joins this one —
    # a mid-list failure rolls every earlier write back (the batch is
    # atomic, not just all-or-nothing on the up-front existence check).
    # Guarded on a non-empty list (review R2): the pinned empty-id no-op
    # must not enter the frame at all — BEGIN IMMEDIATE would take and
    # release the WAL write lock for zero statements.
    if track_ids:
        async with db.transaction():
            for track_id in track_ids:
                try:
                    await set_starred(db, track_id, cred["user_id"], value)
                except LookupError as exc:  # deleted between the check and the write
                    raise SubsonicError(70, WRONG_ID) from exc
    return ok(request, {})


async def star(request, p: Params) -> Response:
    return await _star(request, p, True)


async def unstar(request, p: Params) -> Response:
    return await _star(request, p, False)


async def _starred_songs(request: Request, cred: dict, envelope_key: str) -> Response:
    """The getStarred2/getStarred engine (fact 8): exactly the credential's
    starred rows — per-user isolation, invariant 6 — in ``starred_tracks``'
    SQL order (``starred_at DESC, track_id``), each Child carrying its
    ``starred`` stamp; the album/artist arrays are empty (D6: nothing else
    can be starred)."""
    ratings = await _user_ratings(request, cred)
    starred = await _starred(request, cred)
    albums = await fetch_albums(request.app.state.db)
    by_track = {row["id"]: (row, album) for album in albums for row in album.tracks}
    songs = []
    for track_id in starred:  # dict insertion order = the SQL's order
        entry = by_track.get(track_id)
        if entry is not None:
            row, album = entry
            songs.append(_child(row, album, ratings, starred))
    return ok(request, {envelope_key: {"song": songs, "album": [], "artist": []}})


async def get_starred2(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    return await _starred_songs(request, cred, "starred2")


async def get_starred(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    return await _starred_songs(request, cred, "starred")


def _parse_rating(value: str) -> int:
    """setRating's ``rating`` (fact 8): ASCII-decimal int through U2's
    ``_int_param`` strictness, 0-5 inclusive. Non-int, signed, or
    out-of-range is the error-0 refusal — never a ValueError crash (the
    pins: rating=abc and rating=6 answer the 0-envelope with the row
    untouched)."""
    try:
        rating = _int_param(value, "rating")
    except SubsonicError:
        raise SubsonicError(0, INVALID_RATING) from None
    if not 0 <= rating <= MAX_STARS:
        raise SubsonicError(0, INVALID_RATING)
    return rating


async def set_rating(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    require(p, "id", "rating")
    value = p.get("id")
    if value.startswith(NON_SONG_ID_PREFIXES):
        raise SubsonicError(0, RATING_UNSUPPORTED)
    track_id = parse_song_id(value)  # any other non-tr shape -> 70
    rating = _parse_rating(p.get("rating"))
    try:
        await set_user_rating(request.app.state.db, track_id, cred["user_id"], rating * 20)
    except LookupError as exc:  # _require_track: unknown id -> 70, no insert
        raise SubsonicError(70, WRONG_ID) from exc
    return ok(request, {})


async def scrobble(request, p: Params) -> Response:
    """scrobble (fact 8, D6, U3-C4): ``id`` is REQUIRED (subsonic.org,
    ``require`` -> error 10 — no empty-id success no-op, unlike star);
    repeated ``id`` song ids act; an
    al-/ar-shaped id is the error-0 refusal (song-only, star's discipline
    mirrored), any other non-tr shape -> 70 through ``parse_song_id``. The
    list is all-or-nothing (star's idiom): every track exists (via
    ``get_track_by_id``) BEFORE any effect, so a mixed valid+invalid list
    writes nothing — the valid row's counters stay put and the foreign id
    inserts no tracks row (invariant 2: the 70 is not a lazy insert) —
    and the counter writes share one reentrant ``db.transaction()``
    (review R1-4), making the batch atomic even against a mid-batch
    failure.
    ``submission`` is classified explicitly (review R1-2): absent/empty ->
    true (the mandated default), "true"/"1" (case-insensitive) ->
    ``update_playback_stats(db, id, "played")`` per id — invariant 2's
    sanctioned (c)-trigger, the documented boundary against parked
    invariant 13's inbound-scrobble ingestion (own-client events, no
    external pull) — and the ring is NOT touched; "false"/"0" -> counters
    frozen (fact 7) and each Child appended to the now-playing ring under
    the credential's username; ANY OTHER spelling -> the ring too,
    because ambiguity must not trigger the irreversible (c)-trigger write
    (the old anything-but-"false" rule incremented on e.g.
    ``submission=0`` — the fail-toward-NON-writing ruling). The counter
    path and ring are mutually exclusive. ``time`` is accepted and
    IGNORED: last_played is always ``now_utc()`` (invariant 16, the
    recorded spec deviation — a client-supplied stamp never lands). The
    response is the empty success payload (fact 8) — no extra envelope
    keys."""
    cred = await authenticate(request, request.app.state.db)
    require(p, "id")  # subsonic.org declares id required (setRating's idiom);
    # there is NO empty-id success no-op here — star/unstar's pinned no-op
    # does not extend to scrobble (review R1-1).
    db = request.app.state.db
    raw_ids = p.getlist("id")
    if any(raw.startswith(NON_SONG_ID_PREFIXES) for raw in raw_ids):
        raise SubsonicError(0, SCROBBLE_UNSUPPORTED)
    track_ids = [parse_song_id(raw) for raw in raw_ids]
    for track_id in track_ids:
        if await get_track_by_id(db, track_id) is None:
            raise SubsonicError(70, WRONG_ID)
    submission = (p.get("submission") or "").strip().lower()
    if submission in {"", "true", "1"}:
        # One transaction for the whole batch (review R1-4): reentrant, so
        # update_playback_stats's inner transaction joins this frame — a
        # mid-batch failure rolls every earlier (c)-trigger increment back.
        # The history row (multi-user-ui-stats unit 01, D2) rides the SAME
        # frame and is NOT failure-swallowed, unlike the telemetry writer:
        # here a row without its counter move (or a counter without its row)
        # must be impossible, so a raise rolls the batch — pinned by the
        # crash-point probe.
        async with db.transaction():
            for track_id in track_ids:
                try:
                    await update_playback_stats(db, track_id, "played")
                except LookupError as exc:  # deleted between the check and the write
                    raise SubsonicError(70, WRONG_ID) from exc
                # The credential's user id is the attribution (invariant 25's
                # generalisation: the credential row is the identity here),
                # stored as-is — no header is consulted on this surface.
                await history.record(db, cred["user_id"], track_id, "play", "subsonic")
    else:  # "false"/"0" and every unrecognized spelling: ring, counters frozen
        ratings = await _user_ratings(request, cred)
        starred = await _starred(request, cred)  # one map per request for the whole id list (R3)
        albums = await fetch_albums(db)
        by_track = {row["id"]: (row, album) for album in albums for row in album.tracks}
        for track_id in track_ids:
            row, album = by_track[track_id]
            nowplaying.append(cred["username"], _child(row, album, ratings, starred))
    return ok(request, {})


async def get_now_playing(request, p: Params) -> Response:
    """getNowPlaying (U3-C5): ``nowplaying``'s ring rendered newest-first
    under the credential gate — ``{"nowPlaying": {"entry": [...]}}``, each
    entry the Child's fields plus ``username`` and ``minutesAgo`` (floored
    whole minutes since the append stamp). Strictly read-only: no counter
    moves, no write of any kind (invariant 2); an empty ring is the empty
    list, never an omitted key (fact 6's empty-value rule)."""
    await authenticate(request, request.app.state.db)
    return ok(request, {"nowPlaying": {"entry": nowplaying.entries(datetime.now(UTC))}})


HANDLERS: dict[str, Handler] = {
    "search": search,
    "search2": search2,
    "search3": search3,
    "star": star,
    "unstar": unstar,
    "getStarred": get_starred,
    "getStarred2": get_starred2,
    "setRating": set_rating,
    "scrobble": scrobble,
    "getNowPlaying": get_now_playing,
}
