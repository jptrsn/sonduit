"""Subsonic playlist methods (subsonic-api unit-04, D7 + facts 6/8).

Two read-only endpoints over the ``app/db/playlists`` public surface —
``list_playlists``/``get_playlist``/``get_items`` are the only playlist code
this module touches: zero rule-compiler duplication (smart membership comes
from ``get_items``, which internally runs the frozen unit-01 compiler).
The payload is the fact-6 required set {id, name, songCount, duration,
created, changed} plus ``comment`` (""), ``owner`` (the credential's
username), ``public`` (false — sonduit has no share surface), ``coverArt``
(the FIRST entry's, gated on that track's ``artwork_url``, never searched
deeper), and ``readonly`` — fact 6's OS field carrying the truth of smart
membership (D7). ``id`` is the string of the repo integer.

``getPlaylists`` takes an optional ``username``: absent or own (casefold
compare vs the credential, mirroring getUser's NOCASE-lookup idiom) answers
the owner-scoped ``list_playlists`` (ORDER BY name); any other username is
error 50 (D3: no adminRole, so no cross-user reads exist to allow). The
per-playlist ``duration`` is one read over the member rows — static: the
pinned ``SUM(COALESCE(t.duration, 0))`` scalar join (plus one LIMIT-1 read
for the first entry's artwork); smart: the frozen ``compile_items`` query,
whose produced rows are summed and first-inspected in memory. The ban is
on per-playlist ``get_items`` materialization and on duplicating rule
logic; neither happens here.

``getPlaylist`` answers the playlist plus its ``entry`` list in position
order, entries built from ``get_items`` (static: stored positions; smart:
compiler order). Each entry is the U2 ``_child`` shape (the same builder
the catalog family uses, from the FULL tracks row via the album-view map —
``_ITEM_KEYS`` carries no ``mb_*`` columns, so the item dicts cannot feed
``_child`` without a KeyError), plus the credential's ``starred`` stamp
(the U3 map, ``_starred``, one load per request) and ``track`` — the
entry's 0-based position (orchestrator ruling U4-P2: matches the shared
D7 shape and the SPA). A missing or foreign id is one indistinguishable
70 (``get_playlist`` returns ``None`` for both — no existence leak, D6).

Every handler begins with its own ``authenticate`` gate (invariant 25) and
reads through ``request.app.state.db``; Music Assistant is never touched
(NFR-1) and ``tracks`` never written (invariant 2). ``SubsonicError``
propagates uncaught; the registered handler renders it.
"""

from collections.abc import Awaitable, Callable

from fastapi import Request
from starlette.responses import Response

from app.db import playlists as playlist_repo
from app.playlists.rules import compile_items
from app.subsonic.auth import authenticate
from app.subsonic.catalog import fetch_albums
from app.subsonic.catalog_api import WRONG_ID, _child, _starred, _user_ratings
from app.subsonic.envelope import Params, SubsonicError, ok, require
from app.subsonic.ids import cover_song_id

# Same shape as router.Handler (the import direction is router -> playlists_api,
# so the alias is mirrored here rather than imported to avoid a cycle).
Handler = Callable[[Request, Params], Awaitable[Response]]

# The pinned static-membership SUM (frozen contract): one scalar read per
# playlist instead of a get_items materialization per playlist.
STATIC_DURATION_SQL = (
    "SELECT SUM(COALESCE(t.duration, 0)) FROM playlist_items AS pi"
    " JOIN tracks AS t ON t.id = pi.track_id WHERE pi.playlist_id = ?"
)
# The first stored member (coverArt source: never searched deeper than the
# first entry, and only that track's own artwork_url counts).
STATIC_FIRST_SQL = (
    "SELECT t.id, t.artwork_url FROM playlist_items AS pi"
    " JOIN tracks AS t ON t.id = pi.track_id"
    " WHERE pi.playlist_id = ? ORDER BY pi.position LIMIT 1"
)


def _parse_playlist_id(value: str) -> int:
    """The decimal string this API issues as ``id`` (fact 6). Anything else
    — signed/spaced/non-ASCII digits, the foreign ``tr-``/``al-``/``ar-``
    shapes — is code 70 (``parse_song_id``'s discipline: a malformed id is
    what the client sent, i.e. a wrong id, not a malformed request)."""
    if value.isascii() and value.isdigit():
        return int(value)
    raise SubsonicError(70, WRONG_ID)


def _playlist(meta: dict, cred: dict, duration: int, cover_art: str | None) -> dict:
    """One playlist payload per the frozen fact-6/D7 shape (``readonly`` is
    fact 6's OS field carrying smart membership; ``coverArt`` appears iff
    the first entry's own track carries ``artwork_url``)."""
    payload: dict = {
        "id": str(meta["id"]),
        "name": meta["name"],
        "comment": "",
        "owner": cred["username"],
        "public": False,
        "created": meta["created_at"],
        "changed": meta["updated_at"],
        "songCount": meta["track_count"],
        "duration": duration,
    }
    if cover_art is not None:
        payload["coverArt"] = cover_art
    payload["readonly"] = bool(meta["is_smart"])
    return payload


def _cover_of(row: dict | None) -> str | None:
    """The first-member row's ``ca-tr-<id>``, or absent (None) — the
    first entry's artwork only, never a deeper search."""
    if row is not None and row["artwork_url"] is not None:
        return cover_song_id(row["id"])
    return None


async def _list_duration_and_cover(
    request: Request, cred: dict, meta: dict
) -> tuple[int, str | None]:
    """(duration, coverArt) for one ``list_playlists`` row.

    Static: the pinned SUM scalar plus the LIMIT-1 first-member read (both
    reads over member rows — never a per-playlist ``get_items``). Smart:
    one frozen ``compile_items`` query serves both, its produced rows
    summed and first-inspected in memory — the rule logic is the
    compiler's, imported, never restated here.
    """
    db = request.app.state.db
    if meta["is_smart"]:
        sql, params = compile_items(meta["rules"], cred["user_id"])
        rows = await db.query(sql, params)
        return sum(row["duration"] or 0 for row in rows), _cover_of(rows[0] if rows else None)
    duration = int(await db.scalar(STATIC_DURATION_SQL, (meta["id"],)) or 0)
    first = await db.query(STATIC_FIRST_SQL, (meta["id"],))
    return duration, _cover_of(first[0] if first else None)


async def get_playlists(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    # Casefold mirrors the NOCASE credential lookup (system.getUser's
    # idiom): a differently-cased own-username is "own", not foreign.
    wanted = p.get("username")
    if wanted is not None and wanted.casefold() != cred["username"].casefold():
        raise SubsonicError(50, "Requested user does not exist")
    metas = await playlist_repo.list_playlists(request.app.state.db, cred["user_id"])
    playlist: list[dict] = []
    for meta in metas:
        duration, cover_art = await _list_duration_and_cover(request, cred, meta)
        playlist.append(_playlist(meta, cred, duration, cover_art))
    return ok(request, {"playlists": {"playlist": playlist}})


async def get_playlist(request, p: Params) -> Response:
    cred = await authenticate(request, request.app.state.db)
    require(p, "id")
    playlist_id = _parse_playlist_id(p.get("id"))
    db = request.app.state.db
    meta = await playlist_repo.get_playlist(db, cred["user_id"], playlist_id)
    if meta is None:
        # Missing and foreign are byte-identical here (no existence leak).
        raise SubsonicError(70, WRONG_ID)
    items = await playlist_repo.get_items(db, cred["user_id"], meta)
    ratings = await _user_ratings(request, cred)
    starred = await _starred(request, cred)
    # The Child map is the full tracks row (with its mb_* columns) plus the
    # album group behind it — the _starred_songs precedent. The get_items
    # dicts are the shared D7 shape WITHOUT mb_*, and _child reads
    # row["mb_track_id"]: building Children from them would KeyError.
    albums = await fetch_albums(db)
    by_track = {row["id"]: (row, album) for album in albums for row in album.tracks}
    entry: list[dict] = []
    for item in items:
        row, album = by_track[item["id"]]
        child = _child(row, album, ratings, starred)
        child["track"] = item["position"]
        entry.append(child)
    duration = sum(item["duration"] or 0 for item in items)
    payload = {
        **_playlist(meta, cred, duration, _cover_of(items[0] if items else None)),
        "entry": entry,
    }
    return ok(request, {"playlist": payload})


HANDLERS: dict[str, Handler] = {
    "getPlaylists": get_playlists,
    "getPlaylist": get_playlist,
}
