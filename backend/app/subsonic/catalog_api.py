"""Subsonic ID3 catalog methods (subsonic-api unit-02, Step 2).

Eight read-only endpoints over the ``tracks`` read model (invariants 2/4):
the whole payload is built from ``catalog.py``'s query-time views plus the
credential's own ``user_ratings`` rows — Music Assistant is never touched
(NFR-1), and the legacy ``tracks.rating`` column is never consulted
(invariant 6's owner-join ruling). Columnless Subsonic fields (track, year,
genre, size, suffix, bitRate, discNumber, position) are absent, never
fabricated (D5); NULL-able optionals (``duration``, ``played``) are omitted
when NULL; ``starred`` is U3's and omitted entirely here.

Every handler begins with its own ``authenticate`` gate (A2/D3) and reads
the DB through ``request.app.state.db``. ``SubsonicError`` propagates
uncaught; the registered handler renders it. Payload shapes are the frozen
contract (facts 1/6/8): required keys always present, ``userRating`` a
1-5 half-up mapping of the 0-100 owner rating (``max(1, min(5, int(r/20 +
0.5)))`` — Python's banker's rounding is ruled out: rating 20 is 1, not 2).
"""

from collections.abc import Awaitable, Callable

from fastapi import Request
from starlette.responses import Response

from app.subsonic.auth import authenticate
from app.subsonic.catalog import AlbumGroup, ArtistGroup, fetch_albums, fetch_artists
from app.subsonic.envelope import Params, SubsonicError, ok, require
from app.subsonic.ids import cover_song_id, parse_song_id, song_id

# Same shape as router.Handler (the import direction is router -> catalog_api,
# so the alias is mirrored here rather than imported to avoid a cycle).
Handler = Callable[[Request, Params], Awaitable[Response]]

MUSIC_FOLDER = {"id": 1, "name": "Sonduit"}
IGNORED_ARTICLES = "The An A A "
DEFAULT_RANDOM_SIZE = 10
MAX_RANDOM_SIZE = 500
WRONG_ID = "Wrong ID sent from the client"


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


def _child(row: dict, album: AlbumGroup, ratings: dict[int, int]) -> dict:
    """One Child per the frozen fact-6 shape, from its raw row.

    ``album``/``artist`` are the row's own stored values (``None`` renders
    as ``""`` — the key is required); ``albumId``/``artistId`` are the
    group's, so they resolve back through the artist/album views;
    ``playCount`` is always present (COALESCE 0); ``coverArt`` appears iff
    the row itself carries ``artwork_url``.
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
        child["duration"] = row["duration"]
    if row["artwork_url"] is not None:
        child["coverArt"] = cover_song_id(row["id"])
    if row["mb_track_id"] is not None:
        child["musicBrainzId"] = row["mb_track_id"]
    if row["id"] in ratings:
        child["userRating"] = _stars(ratings[row["id"]])
    if row["last_played"] is not None:
        child["played"] = row["last_played"]
    return child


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
        "duration": album.duration,
        "created": album.created,
    }
    if album.play_count:
        payload["playCount"] = album.play_count
    if album.cover_art is not None:
        payload["coverArt"] = album.cover_art
    rated = [_stars(ratings[row["id"]]) for row in album.tracks if row["id"] in ratings]
    if rated:
        payload["userRating"] = int(sum(rated) / len(rated) + 0.5)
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


def _parse_size(value: str | None) -> int:
    """Random/list ``size``: absent -> 10, clamped to [1, 500] (0 stays 0,
    the caller renders the empty list); non-integer or negative -> error 10."""
    if value is None:
        return DEFAULT_RANDOM_SIZE
    try:
        size = int(value)
    except ValueError:
        raise SubsonicError(10, "Invalid size parameter") from None
    if size < 0:
        raise SubsonicError(10, "Invalid size parameter")
    return min(size, MAX_RANDOM_SIZE)


async def get_music_folders(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    return ok(request, {"musicFolders": {"musicFolder": [dict(MUSIC_FOLDER)]}})


async def get_artists(request, p: Params) -> Response:
    await authenticate(request, request.app.state.db)
    artists = sorted(await fetch_artists(request.app.state.db), key=lambda a: (a.name or "", a.id))
    grouped: dict[str, list[dict]] = {}
    for artist in artists:
        grouped.setdefault(_index_letter(artist.name or ""), []).append(_artist(artist))
    index = [{"name": letter, "artist": members} for letter, members in grouped.items()]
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
    songs = [_child(row, album, ratings) for row in album.tracks]
    return ok(request, {"album": {**_album(album, ratings), "song": songs}})


async def get_song(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    require(p, "id")
    track_id = parse_song_id(p.get("id"))
    ratings = await _user_ratings(request, cred)
    for album in await fetch_albums(request.app.state.db):
        for row in album.tracks:
            if row["id"] == track_id:
                return ok(request, {"song": _child(row, album, ratings)})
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
    albums = await fetch_albums(request.app.state.db)
    by_track = {row["id"]: (row, album) for album in albums for row in album.tracks}
    # Read-only random draw (no ORDER BY RANDOM() in catalog.py's model).
    picked = await request.app.state.db.query(
        "SELECT id FROM tracks ORDER BY RANDOM() LIMIT ?", (size,)
    )
    songs = []
    for row in picked:
        entry = by_track.get(row["id"])
        if entry is not None:
            songs.append(_child(entry[0], entry[1], ratings))
    return ok(request, {"randomSongs": {"song": songs}})


HANDLERS: dict[str, Handler] = {
    "getMusicFolders": get_music_folders,
    "getArtists": get_artists,
    "getArtist": get_artist,
    "getAlbum": get_album,
    "getSong": get_song,
    "getGenres": get_genres,
    "getSongsByGenre": get_songs_by_genre,
    "getRandomSongs": get_random_songs,
}
