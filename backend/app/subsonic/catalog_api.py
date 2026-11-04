"""Subsonic ID3 catalog methods (subsonic-api unit-02, Steps 2-3).

Step 3 adds the legacy family (``getIndexes``/``getMusicDirectory`` — thin
aliases over the same rows and the same builders as the ID3 family, so
cross-family ids agree by construction) and the album lists
(``getAlbumList``/``getAlbumList2`` share one engine: ``type`` required ->
10, present-but-unsupported (``starred``/``recent``/``byYear``/``byGenre``
or unknown) -> 0 per D5, ``size``/``offset`` per the frozen ruling).

Twelve read-only endpoints over the ``tracks`` read model (invariants 2/4):
the whole payload is built from ``catalog.py``'s query-time views plus the
credential's own ``user_ratings`` rows — Music Assistant is never touched
(NFR-1), and the legacy ``tracks.rating`` column is never consulted
(invariant 6's owner-join ruling). Columnless Subsonic fields (track, year,
genre, size, suffix, bitRate, discNumber, position) are absent, never
fabricated (D5); NULL-able optionals (``duration``, ``played``) are omitted
when NULL; ``starred`` (U3-C7, R3) appears on Children built with the
credential's starred map loaded (``_starred``, one query per request): the
getStarred family plus every Child-producing handler of the credential's
star state — getAlbum/getSong/getRandomSongs/getMusicDirectory here and the
search3/search2 song partitions + scrobble ring in ``annotation_api`` — and
is then the stored ``starred_at`` stamp. The key stays gated on non-NULL:
unstarred Children are key-identical to U2 (the byte-exact catalog pins
hold; the legacy ``search`` deliberately keeps the U2 shape).

Every handler begins with its own ``authenticate`` gate (A2/D3) and reads
the DB through ``request.app.state.db``. ``SubsonicError`` propagates
uncaught; the registered handler renders it. Payload shapes are the frozen
contract (facts 1/6/8): required keys always present, ``userRating`` a
1-5 half-up mapping of the 0-100 owner rating (``max(1, min(5, int(r/20 +
0.5)))`` — Python's banker's rounding is ruled out: ratings 50/90 land on
3/5, not round()'s 2/4).
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from fastapi import Request
from starlette.responses import Response

from app.db.repositories import starred_tracks
from app.subsonic.auth import authenticate
from app.subsonic.catalog import AlbumGroup, ArtistGroup, fetch_albums, fetch_artists
from app.subsonic.envelope import Params, SubsonicError, ok, require
from app.subsonic.ids import _MAX_SQLITE_INT, cover_song_id, parse_song_id, song_id

# Same shape as router.Handler (the import direction is router -> catalog_api,
# so the alias is mirrored here rather than imported to avoid a cycle).
Handler = Callable[[Request, Params], Awaitable[Response]]

MUSIC_FOLDER = {"id": 1, "name": "Sonduit"}
IGNORED_ARTICLES = "The An A A "
DEFAULT_LIST_SIZE = 10
MAX_LIST_SIZE = 500
WRONG_ID = "Wrong ID sent from the client"
ALBUM_ID_PREFIX = "al-"
ARTIST_ID_PREFIX = "ar-"
STAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
LIST_TYPES = {
    "alphabeticalByName",
    "alphabeticalByArtist",
    "newest",
    "frequent",
    "highest",
    "random",
}


def _stars(rating: int) -> int:
    """0-100 owner rating -> 1-5 stars, half-up (int(x + 0.5), never round)."""
    return max(1, min(5, int(rating / 20 + 0.5)))


async def _user_ratings(request: Request, cred: dict) -> dict[int, int]:
    """The credential's own ratings keyed by track id; zero-ratings dropped.

    ``user_ratings`` joined to ``tracks`` is the only rating source
    (invariant 6); zeros are "unrated" for the payload (userRating appears
    only when the rating is non-zero) and are filtered here so membership in
    the map means "rated".
    """
    rows = await request.app.state.db.query(
        "SELECT ur.track_id AS track_id, ur.rating AS rating"
        " FROM user_ratings AS ur JOIN tracks AS t ON t.id = ur.track_id"
        " WHERE ur.user_id = ?",
        (cred["user_id"],),
    )
    return {row["track_id"]: row["rating"] for row in rows if row["rating"]}


async def _starred(request: Request, cred: dict) -> dict[int, str]:
    """The credential's starred tracks: ``track_id -> starred_at`` stamp,
    in ``starred_tracks``' order (``starred_at DESC, track_id``) — dict
    insertion order carries it to getStarred2's song list (U3-C7). Absence
    means unstarred; callers that pass nothing leave Child key-identical
    to U2 (the U2 key-set pins hold)."""
    rows = await starred_tracks(request.app.state.db, cred["user_id"])
    return {row["track_id"]: row["starred_at"] for row in rows}


def _child(
    row: dict,
    album: AlbumGroup,
    ratings: dict[int, int],
    starred: dict[int, str] | None = None,
) -> dict:
    """One Child per the frozen fact-6 shape, from its raw row.

    ``album``/``artist`` are the row's own stored values (``None`` renders
    as ``""`` — the key is required); ``albumId``/``artistId`` are the
    group's, so they resolve back through the artist/album views;
    ``playCount`` is always present (COALESCE 0); ``coverArt`` appears iff
    the row itself carries ``artwork_url``; ``starred`` (U3) appears iff the
    caller passed a starred map containing the row — its value is the
    stored ``starred_at`` stamp (callers without per-user star state leave
    the key absent, keeping U2's exact key sets).
    """
    child: dict = {
        "id": song_id(row["id"]),
        "parent": album.id,
        "isDir": False,
        "title": row["title"],
        "album": row["album"] or "",
        "artist": row["artist"] or "",
        "playCount": row["play_count"] or 0,
        "created": row["date_added"],
        "albumId": album.id,
        "artistId": album.artist_id,
        "type": "music",
        "mediaType": "song",
    }
    if row["duration"] is not None:
        # The ONE cast for Child.duration (mirrors _playlist's ruling in
        # playlists_api): MA media_duration floats ride the DB untouched
        # (trigger-(a) insertion), and the protocol types duration as
        # integer seconds. Every Child surface — catalog, scrobbles,
        # now-playing, playlist entries — passes through here, so int()
        # here is what keeps them all byte-equal by type. Truncation,
        # same as _playlist (the ratings convention is NOT duration's).
        child["duration"] = int(row["duration"])
    if row["artwork_url"] is not None:
        child["coverArt"] = cover_song_id(row["id"])
    if row["mb_track_id"] is not None:
        child["musicBrainzId"] = row["mb_track_id"]
    if row["id"] in ratings:
        child["userRating"] = _stars(ratings[row["id"]])
    if row["last_played"] is not None:
        child["played"] = row["last_played"]
    if starred is not None and row["id"] in starred:
        child["starred"] = starred[row["id"]]
    return child


def _album_avg_rating(album: AlbumGroup, ratings: dict[int, int]) -> int | None:
    """Per-user album rating: half-up mean of the rounded member stars.

    ``None`` when no member is rated. One computation serves both the
    AlbumID3 ``userRating`` key and ``highest``'s order (frozen fact 8),
    so the listed value and the listed order cannot diverge.
    """
    rated = [_stars(ratings[row["id"]]) for row in album.tracks if row["id"] in ratings]
    if not rated:
        return None
    return int(sum(rated) / len(rated) + 0.5)


def _album(album: AlbumGroup, ratings: dict[int, int]) -> dict:
    """One AlbumID3 per the frozen contract (the required-key set is
    id/name/songCount/duration/created; ``playCount`` is omitted when the
    sum is 0, ``userRating`` when no member is rated)."""
    payload: dict = {
        "id": album.id,
        "name": album.name or "",
        "artist": album.artist or "",
        "artistId": album.artist_id,
        "songCount": album.song_count,
        # The aggregate's ONE cast (AlbumGroup.duration is a sum of member
        # durations — int-or-float depending on what MA sent); same rule as
        # _child's (int() truncation, the _playlist convention).
        "duration": int(album.duration),
        "created": album.created,
    }
    if album.play_count:
        payload["playCount"] = album.play_count
    if album.cover_art is not None:
        payload["coverArt"] = album.cover_art
    avg = _album_avg_rating(album, ratings)
    if avg is not None:
        payload["userRating"] = avg
    if album.mb_album_id is not None:
        payload["musicBrainzId"] = album.mb_album_id
    if album.last_played is not None:
        payload["played"] = album.last_played
    return payload


def _artist(artist: ArtistGroup) -> dict:
    """One ArtistID3 per the frozen contract — no ``starred`` key at all
    (U3 adds it; absent meanwhile)."""
    payload: dict = {
        "id": artist.id,
        "name": artist.name or "",
        "albumCount": artist.album_count,
    }
    if artist.cover_art is not None:
        payload["coverArt"] = artist.cover_art
    if artist.mb_artist_id is not None:
        payload["musicBrainzId"] = artist.mb_artist_id
    return payload


def _index_letter(name: str) -> str:
    """getArtists' index name: first letter uppercased, non-alpha -> "#"."""
    first = name[:1].upper()
    return first if first.isalpha() else "#"


def _int_param(value: str, name: str) -> int:
    """Strict decimal parse: the raw string must be ASCII digits only. The
    protocol calls anything else malformed -> error 10, so Python ``int()``
    leniencies (Arabic-Indic digits, ``_`` separators, whitespace padding,
    ``+``/``-`` signs) are rejected, not normalised. Oversized decimals —
    past ``int()``'s ~4300-digit ValueError cap, and over
    ``_MAX_SQLITE_INT`` (these values ride SQL binds: LIMIT/OFFSET/count)
    — answer the same 10 instead of crashing 500 (carried (d),
    2026-11-04; same shared-parser discipline as ``parse_song_id``)."""
    if not (value.isascii() and value.isdigit()):
        raise SubsonicError(10, f"Invalid {name} parameter")
    try:
        parsed = int(value)
    except ValueError:
        raise SubsonicError(10, f"Invalid {name} parameter") from None
    if parsed > _MAX_SQLITE_INT:
        raise SubsonicError(10, f"Invalid {name} parameter")
    return parsed


def _parse_size(value: str | None) -> int:
    """Random/list ``size``: absent -> 10, clamped to [1, 500] (0 stays 0,
    the caller renders the empty list); non-integer or negative -> error 10."""
    if value is None:
        return DEFAULT_LIST_SIZE
    size = _int_param(value, "size")
    if size < 0:
        raise SubsonicError(10, "Invalid size parameter")
    return min(size, MAX_LIST_SIZE)


def _parse_offset(value: str | None) -> int:
    """List ``offset``: absent -> 0; non-integer or negative -> error 10."""
    if value is None:
        return 0
    offset = _int_param(value, "offset")
    if offset < 0:
        raise SubsonicError(10, "Invalid offset parameter")
    return offset


def _epoch_millis(stamp: str | None) -> int:
    """Fixed-width ISO-8601 Z (invariant 16) -> epoch millis; ``None`` (the
    empty-DB ``MAX``) -> 0."""
    if stamp is None:
        return 0
    parsed = datetime.strptime(stamp, STAMP_FORMAT).replace(tzinfo=UTC)
    return int(parsed.timestamp() * 1000)


def _album_list_entry(album: AlbumGroup, ratings: dict[int, int]) -> dict:
    """One ``getAlbumList`` entry: the AlbumID3 builder's keys plus the
    legacy directory flags — ``isDir`` true, ``title`` the album name;
    ``album``/``path`` never appear (the AlbumID3 builder yields neither)."""
    entry = _album(album, ratings)
    entry["isDir"] = True
    entry["title"] = album.name or ""
    return entry


async def get_music_folders(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    return ok(request, {"musicFolders": {"musicFolder": [dict(MUSIC_FOLDER)]}})


async def get_artists(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    artists = sorted(await fetch_artists(request.app.state.db), key=lambda a: (a.name or "", a.id))
    grouped: dict[str, list[dict]] = {}
    for artist in artists:
        grouped.setdefault(_index_letter(artist.name or ""), []).append(_artist(artist))
    # Letters are sorted (str byte order, so "#" leads); within-letter
    # member order stays the (name, id) sequence built above.
    index = [{"name": letter, "artist": members} for letter, members in sorted(grouped.items())]
    return ok(request, {"artists": {"ignoredArticles": IGNORED_ARTICLES, "index": index}})


async def get_artist(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    require(p, "id")
    ratings = await _user_ratings(request, cred)
    wanted = p.get("id")
    artist = next((a for a in await fetch_artists(request.app.state.db) if a.id == wanted), None)
    if artist is None:
        raise SubsonicError(70, WRONG_ID)
    albums = sorted(artist.albums, key=lambda a: (a.name or "", a.id))
    payload = {**_artist(artist), "album": [_album(a, ratings) for a in albums]}
    return ok(request, {"artist": payload})


async def get_album(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    require(p, "id")
    ratings = await _user_ratings(request, cred)
    wanted = p.get("id")
    album = next((a for a in await fetch_albums(request.app.state.db) if a.id == wanted), None)
    if album is None:
        raise SubsonicError(70, WRONG_ID)
    starred = await _starred(request, cred)
    songs = [_child(row, album, ratings, starred) for row in album.tracks]
    return ok(request, {"album": {**_album(album, ratings), "song": songs}})


async def get_song(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    require(p, "id")
    track_id = parse_song_id(p.get("id"))
    ratings = await _user_ratings(request, cred)
    starred = await _starred(request, cred)
    for album in await fetch_albums(request.app.state.db):
        for row in album.tracks:
            if row["id"] == track_id:
                return ok(request, {"song": _child(row, album, ratings, starred)})
    raise SubsonicError(70, WRONG_ID)


async def get_genres(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    return ok(request, {"genres": {"genre": []}})


async def get_songs_by_genre(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    require(p, "genre")
    return ok(request, {"songsByGenre": {"song": []}})


async def get_random_songs(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    if p.get("genre") or p.get("fromYear") or p.get("toYear"):
        raise SubsonicError(0, "Genre and year filtering are not supported")
    size = _parse_size(p.get("size"))
    ratings = await _user_ratings(request, cred)
    starred = await _starred(request, cred)
    # Draw ids BEFORE reading the views (both autocommit reads, invariant
    # 17): a lazy-insert row landing between the two reads is then simply
    # not eligible (absent from the draw) instead of drawn-but-missing
    # from the lookup and silently dropped (short list). Read-only random
    # draw (no ORDER BY RANDOM() in catalog.py's model).
    picked = await request.app.state.db.query(
        "SELECT id FROM tracks ORDER BY RANDOM() LIMIT ?", (size,)
    )
    albums = await fetch_albums(request.app.state.db)
    by_track = {row["id"]: (row, album) for album in albums for row in album.tracks}
    songs = []
    for row in picked:
        entry = by_track.get(row["id"])
        if entry is not None:
            songs.append(_child(entry[0], entry[1], ratings, starred))
    return ok(request, {"randomSongs": {"song": songs}})


async def get_indexes(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    ratings = await _user_ratings(request, cred)
    albums = sorted(await fetch_albums(request.app.state.db), key=lambda a: (a.name or "", a.id))
    grouped: dict[str, list[dict]] = {}
    for album in albums:
        # Letter from the album group's stored artist (the artists->albums
        # file-tree spirit); entries-within-letter inherit the global
        # (name, id) order, the letters themselves sort like getArtists'.
        grouped.setdefault(_index_letter(album.artist or ""), []).append(_album(album, ratings))
    index = [{"name": letter, "artist": members} for letter, members in sorted(grouped.items())]
    last = await request.app.state.db.query("SELECT MAX(date_added) AS last FROM tracks")
    payload = {
        "lastUpdated": _epoch_millis(last[0]["last"]),
        "ignoredArticles": IGNORED_ARTICLES,
        "index": index,
    }
    return ok(request, {"indexes": payload})


async def get_music_directory(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    require(p, "id")
    wanted = p.get("id")
    ratings = await _user_ratings(request, cred)
    if wanted.startswith(ALBUM_ID_PREFIX):
        album = next((a for a in await fetch_albums(request.app.state.db) if a.id == wanted), None)
        if album is None:
            raise SubsonicError(70, WRONG_ID)
        starred = await _starred(request, cred)
        directory = {
            "id": album.id,
            "name": album.name or "",
            "parent": album.artist_id,
            "child": [_child(row, album, ratings, starred) for row in album.tracks],
        }
    elif wanted.startswith(ARTIST_ID_PREFIX):
        artist = next(
            (a for a in await fetch_artists(request.app.state.db) if a.id == wanted), None
        )
        if artist is None:
            raise SubsonicError(70, WRONG_ID)
        albums = sorted(artist.albums, key=lambda a: (a.name or "", a.id))
        directory = {
            "id": artist.id,
            "name": artist.name or "",
            "child": [
                # ``albumCount`` on an album-under-artist directory entry
                # carries the album's TRACK count — de facto Subsonic
                # convention (Subsonic/Navidrome do this; clients read the
                # key name). Not a typo for songCount; U2 spec (a)
                # adjudicated 2026-11-04, see unit-02 errata note.
                {"id": a.id, "name": a.name or "", "isDir": True, "albumCount": a.song_count}
                for a in albums
            ],
        }
    else:
        raise SubsonicError(70, WRONG_ID)
    return ok(request, {"directory": directory})


def _highest_key(album: AlbumGroup, ratings: dict[int, int]) -> tuple[bool, int, str]:
    """``highest`` sort key: rated first, avg stars DESC, unrated last, id ASC."""
    avg = _album_avg_rating(album, ratings)
    return (avg is None, -(avg or 0), album.id)


def _ordered_albums(
    list_type: str, albums: list[AlbumGroup], ratings: dict[int, int]
) -> list[AlbumGroup]:
    if list_type == "alphabeticalByName":
        return sorted(albums, key=lambda a: (a.name or "", a.id))
    if list_type == "alphabeticalByArtist":
        return sorted(albums, key=lambda a: (a.artist or "", a.name or "", a.id))
    if list_type == "newest":
        # created is fixed-width ISO (invariant 16): lexicographic DESC is
        # chronological DESC; the tuple reverse carries id DESC on ties.
        return sorted(albums, key=lambda a: (a.created, a.id), reverse=True)
    if list_type == "frequent":
        return sorted(albums, key=lambda a: (-a.play_count, a.id))
    return sorted(albums, key=lambda a: _highest_key(a, ratings))


async def _random_albums(request: Request) -> list[AlbumGroup]:
    """Album groups in ``ORDER BY RANDOM()`` member-draw order (first drawn
    member fixes its album's place); callers assert membership/count only.

    Draws ids BEFORE reading the views (both autocommit reads, invariant
    17): a lazy-insert row landing between the two reads is then simply
    not eligible (absent from the draw) instead of drawn-but-missing from
    the lookup and silently dropped (short list)."""
    drawn = await request.app.state.db.query("SELECT id FROM tracks ORDER BY RANDOM()")
    albums = await fetch_albums(request.app.state.db)
    by_track = {row["id"]: album for album in albums for row in album.tracks}
    ordered: list[AlbumGroup] = []
    seen: set[str] = set()
    for row in drawn:
        album = by_track.get(row["id"])
        if album is not None and album.id not in seen:
            seen.add(album.id)
            ordered.append(album)
    return ordered


async def _album_list(
    request: Request,
    p: Params,
    cred: dict,
    envelope_key: str,
    build_entry: Callable[[AlbumGroup, dict[int, int]], dict],
) -> Response:
    require(p, "type")
    list_type = p.get("type")
    if list_type not in LIST_TYPES:
        raise SubsonicError(0, f"Unsupported album list type: {list_type}")
    size = _parse_size(p.get("size"))
    offset = _parse_offset(p.get("offset"))
    ratings = await _user_ratings(request, cred)
    if list_type == "random":
        # _random_albums reads the views itself, AFTER its draw.
        ordered = await _random_albums(request)
    else:
        albums = await fetch_albums(request.app.state.db)
        ordered = _ordered_albums(list_type, albums, ratings)
    page = ordered[offset : offset + size]
    return ok(request, {envelope_key: {"album": [build_entry(a, ratings) for a in page]}})


async def get_album_list2(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    return await _album_list(request, p, cred, "albumList2", _album)


async def get_album_list(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    return await _album_list(request, p, cred, "albumList", _album_list_entry)


HANDLERS: dict[str, Handler] = {
    "getMusicFolders": get_music_folders,
    "getArtists": get_artists,
    "getArtist": get_artist,
    "getAlbum": get_album,
    "getSong": get_song,
    "getGenres": get_genres,
    "getSongsByGenre": get_songs_by_genre,
    "getRandomSongs": get_random_songs,
    "getIndexes": get_indexes,
    "getMusicDirectory": get_music_directory,
    "getAlbumList": get_album_list,
    "getAlbumList2": get_album_list2,
}
