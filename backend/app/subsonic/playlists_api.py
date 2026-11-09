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

Step 2 adds the write trio over the same repo surface (1.14 shapes,
orchestrator rulings U4-P3/P4/P5). ``createPlaylist`` requires ``name``
(missing -> 10), takes repeated ``songId`` song ids (possibly none), and is
validate-first (annotation_api's star idiom): every id parses through
``parse_song_id`` (malformed -> 70) and every row exists via
``get_track_by_id`` (unknown -> 70) BEFORE any write, so a mid-list miss
creates NOTHING; valid rows project to the trigger-(a) payload key set
(``SONG_PAYLOAD_KEYS``, the repo's ``ADD_ITEM_KEYS``) and ride
``create_playlist``'s items path — lazy insertion stamps ``date_added``
exactly once (invariant 3), duplicate songIds dedup first-wins in the repo.
``updatePlaylist`` parses ``playlistId`` (malformed -> 70), owner-checks via
``get_playlist`` (missing/foreign -> one byte-equal 70), and refuses smart
playlists UP FRONT with error 0 carrying ``smart_playlist_readonly`` (the
truth of ``readonly`` — before ANY repo mutation; ``rename_playlist`` is
kind-blind, so the guard lives here). Static writes then run in the pinned
order: ``name`` first (its ``ValueError`` -> 0 aborts before any mutation),
removals next — ALL ``songIndexToRemove`` values resolved against the
ORIGINAL ``get_items`` list (``1&0`` removes original positions 1 and 0, the
pre-removal criterion), each malformed/negative/non-ASCII or out-of-range
index -> 70 before the first ``remove_item`` (a mid-list mix writes
nothing), applied by track id in DESCENDING resolved-index order — then
additions, again validate-first (parse + existence for every
``songIdToAdd`` before any add; a repo re-add of an existing member is the
pinned no-op). ``comment``/``public`` are accepted-and-IGNORED with no repo
call at all. ``deletePlaylist`` parses, deletes, and answers the empty
success (False from the owner-scoped DELETE -> the same 70 as missing).
Repo exceptions are mapped at the call sites (invariant 23), never as
app-level handlers: ``PlaylistNotFound``/``PlaylistItemNotFound`` -> 70,
``PlaylistKindError`` -> 0 with its ``error_type`` in the message,
``ValueError`` -> 0 verbatim. Every write response is the post-state
``{"playlist": {…entry}}`` — the same builder as ``getPlaylist``.

Every handler begins with its own ``authenticate`` gate (invariant 25) and
reads through ``request.app.state.db``; Music Assistant is never touched
(NFR-1) and ``tracks`` never written (invariant 2 — the only sanctioned
``tracks`` writes are the repo's own trigger-(a) lazy insertions through
``get_or_insert_track``, which never rewrite an existing row).
``SubsonicError`` propagates uncaught; the registered handler renders it.
"""

from collections.abc import Awaitable, Callable

from fastapi import Request
from starlette.responses import Response

from app.db import playlists as playlist_repo
from app.db.repositories import get_track_by_id
from app.media_source import request_mirror_sync
from app.playlists.rules import compile_items
from app.subsonic.auth import authenticate
from app.subsonic.catalog import fetch_albums
from app.subsonic.catalog_api import WRONG_ID, _child, _starred, _user_ratings
from app.subsonic.envelope import Params, SubsonicError, ok, require
from app.subsonic.ids import MAX_SQLITE_INT, cover_song_id, parse_song_id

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

# The trigger-(a) payload projection (D5): the repo's ADD_ITEM_KEYS as an
# ordered tuple, so song payloads are built deterministically from a
# get_track_by_id row.
SONG_PAYLOAD_KEYS = (
    "provider",
    "provider_item_id",
    "title",
    "artist",
    "album",
    "duration",
    "artwork_url",
)

# The upfront updatePlaylist refusal for smart targets (U4-P4): the repo's
# PlaylistKindError error_type carried in the message.
SMART_READONLY_MESSAGE = "smart_playlist_readonly: smart playlists are read-only"

# SQLite INTEGER ceiling (ids.py's shared constant, carried (d)): id params
# are bounded BEFORE any bind, so no repo call can OverflowError on an
# oversized (but int()-able) client integer.


def _parse_playlist_id(value: str) -> int:
    """The decimal string this API issues as ``id`` (fact 6). Anything else
    — signed/spaced/non-ASCII digits, the foreign ``tr-``/``al-``/``ar-``
    shapes, >4300 digits (``int()``'s ValueError cap), or >2**63-1 (the
    SQLite INTEGER ceiling) — is code 70 (``parse_song_id``'s discipline: a
    malformed id is what the client sent, i.e. a wrong id, not a malformed
    request). Negative is impossible post-``isdigit``."""
    if value.isascii() and value.isdigit():
        try:
            value_int = int(value)
        except ValueError:
            raise SubsonicError(70, WRONG_ID) from None
        if value_int > MAX_SQLITE_INT:
            raise SubsonicError(70, WRONG_ID)
        return value_int
    raise SubsonicError(70, WRONG_ID)


def _playlist(meta: dict, cred: dict, duration: int | float, cover_art: str | None) -> dict:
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
        # The ONE cast (the OpenSubsonic playlist table types duration as
        # int): member durations can be REALs (MA media_duration floats ride
        # the trigger-(a) insertion untouched), so the computed sums are
        # int-or-float — every path (list, detail, smart) passes through
        # here, which is what keeps list and detail byte-equal by type.
        "duration": int(duration),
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
) -> tuple[int | float, str | None]:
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
    duration = await db.scalar(STATIC_DURATION_SQL, (meta["id"],)) or 0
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


async def _playlist_payload(request: Request, cred: dict, meta: dict, items: list[dict]) -> dict:
    """The getPlaylist detail payload (fact 6 + U4-P2) — the ONE builder the
    read and the write responses share, so a write's ``{"playlist": {…}}``
    is byte-equal to the subsequent ``getPlaylist`` of the same state. The
    Child map is the full tracks row (with its mb_* columns) plus the album
    group behind it — the ``_starred_songs`` precedent: the ``get_items``
    dicts are the shared D7 shape WITHOUT mb_*, and ``_child`` reads
    ``row["mb_track_id"]``, so building Children from them would KeyError."""
    ratings = await _user_ratings(request, cred)
    starred = await _starred(request, cred)
    albums = await fetch_albums(request.app.state.db)
    by_track = {row["id"]: (row, album) for album in albums for row in album.tracks}
    entry: list[dict] = []
    for item in items:
        row, album = by_track[item["id"]]
        child = _child(row, album, ratings, starred)
        child["track"] = item["position"]
        entry.append(child)
    duration = sum(item["duration"] or 0 for item in items)
    return {
        **_playlist(meta, cred, duration, _cover_of(items[0] if items else None)),
        "entry": entry,
    }


async def _detail(request: Request, cred: dict, playlist_id: int) -> Response:
    """Re-read the post-state meta + items and render the write response
    (1.14's create/update return-the-playlist shape)."""
    db = request.app.state.db
    meta = await playlist_repo.get_playlist(db, cred["user_id"], playlist_id)
    items = await playlist_repo.get_items(db, cred["user_id"], meta)
    return ok(request, {"playlist": await _playlist_payload(request, cred, meta, items)})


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
    return ok(request, {"playlist": await _playlist_payload(request, cred, meta, items)})


async def _song_payload_items(db, raw_ids: list[str]) -> list[dict]:
    """Repeated song ids -> trigger-(a) payloads, validate-first (star's
    idiom): every id parses through ``parse_song_id`` (malformed -> 70) and
    every row exists via ``get_track_by_id`` (unknown -> 70, never a lazy
    insert — invariant 2) before ANY of them is returned to a caller that
    writes, so a mid-list miss reaches no repo call at all."""
    items: list[dict] = []
    for raw in raw_ids:
        try:
            track_id = parse_song_id(raw)
        except ValueError:
            # Belt-and-suspenders: the shared parser is self-bounded since
            # carried (d) 2026-11-04 (70 on int()'s ~4300-digit cap and on
            # >MAX_SQLITE_INT); SubsonicError is NOT a ValueError
            # subclass — envelope's own 70s propagate untouched either way.
            raise SubsonicError(70, WRONG_ID) from None
        try:
            row = await get_track_by_id(db, track_id)
        except OverflowError:
            # Belt-and-suspenders for the bind (the parser's ceiling bound
            # makes this unreachable by design; U4 answers 70, never 500).
            raise SubsonicError(70, WRONG_ID) from None
        if row is None:
            raise SubsonicError(70, WRONG_ID)
        items.append({key: row[key] for key in SONG_PAYLOAD_KEYS})
    return items


def _resolve_removals(raw_values: list[str], items: list[dict]) -> list[int]:
    """``songIndexToRemove`` values -> track ids, resolved against the
    ORIGINAL (pre-removal) ``get_items`` list — the spec's own criterion:
    ``songIndexToRemove=1&songIndexToRemove=0`` removes original positions 1
    and 0. Every value is validated before the first removal: non-ASCII
    digit / signed / negative / non-int (``isdigit`` on the ASCII form is
    the ``_parse_playlist_id`` discipline), >4300 digits (``int()``'s
    ValueError cap) and out-of-range are all 70 — the range check is a
    direct pre-check MIRRORING the ``PlaylistItemNotFound`` code mapping's
    code (that mapping exists only for the race path at the repo call).
    The result is
    deduplicated by track (a repeated index removes that track ONCE) and
    ordered DESCENDING by resolved index — belt-and-braces, not the reason
    the semantics hold: every index resolves to a track id BEFORE the first
    ``remove_item``, and ``remove_item`` deletes by track id, so no pending
    resolution can be shifted by a partial rewrite (the order would matter
    only against a position-keyed deleter). The load-bearing property is the
    resolve-against-the-pre-removal-list above."""
    resolved: dict[int, int] = {}
    for raw in raw_values:
        if not (raw.isascii() and raw.isdigit()):
            raise SubsonicError(70, WRONG_ID)
        try:
            index = int(raw)
        except ValueError:
            # >4300 ASCII digits pass the isdigit gate; int() caps there.
            raise SubsonicError(70, WRONG_ID) from None
        if index >= len(items):
            raise SubsonicError(70, WRONG_ID)
        resolved[items[index]["id"]] = index
    return [track for track, _ in sorted(resolved.items(), key=lambda entry: -entry[1])]


async def create_playlist(request, p: Params) -> Response:
    """createPlaylist (U4-P3, 1.14): ``name`` REQUIRED (missing -> 10),
    repeated ``songId`` song ids (may be none — an empty playlist is the
    pinned success). Validate-first (``_song_payload_items``): a malformed
    or unknown id -> 70 with NOTHING created. Valid rows project to the
    trigger-(a) key set and ride ``create_playlist``'s items path —
    ``get_or_insert_track`` stamps ``date_added`` exactly once (invariant 3)
    and duplicate songIds dedup first-wins in the repo (duplicate refs never
    double-insert; each provider's own (provider, provider_item_id) row
    re-uses in place — different providers never share a row, the Twins pin
    in the suite). The repo's
    ``ValueError`` (``_validate_name``) -> 0 verbatim; ``PlaylistKindError``
    -> 0 with its ``error_type`` in the message. Response: the created
    playlist with its entries (1.14's create-returns-playlist)."""
    cred = await authenticate(request, request.app.state.db)
    require(p, "name")
    db = request.app.state.db
    items = await _song_payload_items(db, p.getlist("songId"))
    try:
        meta = await playlist_repo.create_playlist(db, cred["user_id"], p.get("name"), items=items)
    except playlist_repo.PlaylistKindError as exc:
        raise SubsonicError(0, str(exc)) from exc
    except ValueError as exc:
        raise SubsonicError(0, str(exc)) from exc
    request_mirror_sync(request)  # D5 trigger (U4 review r1, Minor 1)
    return await _detail(request, cred, meta["id"])


async def update_playlist(request, p: Params) -> Response:
    """updatePlaylist (U4-P4/P5, U4 ordering): parse ``playlistId``
    (malformed -> 70), owner-check via ``get_playlist`` (missing/foreign ->
    one byte-equal 70), then the UP-FRONT smart refusal — error 0 carrying
    ``smart_playlist_readonly`` before ANY repo mutation (``rename_playlist``
    is kind-blind, so the readonly truth is enforced here). Static writes,
    pinned order: ``name`` FIRST via ``rename_playlist`` (its
    ``ValueError`` -> 0 aborts before any mutation), removals next
    (``_resolve_removals`` validates ALL indices against the pre-removal
    list before the first ``remove_item``, which renumbers dense), additions
    last (``_song_payload_items`` validate-first; a repo re-add of an
    existing member is the pinned no-op). ``comment``/``public`` are
    accepted-and-IGNORED — NO repo call, so a metadata-only request leaves
    the playlists row byte-identical INCLUDING ``updated_at``. Repo
    exceptions map at the call sites (invariant 23):
    ``PlaylistNotFound``/``PlaylistItemNotFound`` -> 70,
    ``PlaylistKindError`` -> 0 with its ``error_type`` in the message,
    ``ValueError`` -> 0 verbatim. Response: the post-state playlist with its
    entries."""
    cred = await authenticate(request, request.app.state.db)
    require(p, "playlistId")
    playlist_id = _parse_playlist_id(p.get("playlistId"))
    db = request.app.state.db
    meta = await playlist_repo.get_playlist(db, cred["user_id"], playlist_id)
    if meta is None:
        raise SubsonicError(70, WRONG_ID)
    if meta["is_smart"]:
        raise SubsonicError(0, SMART_READONLY_MESSAGE)
    mutated = False  # metadata-only (comment/public) requests stay no-op
    name = p.get("name")
    if name is not None:
        try:
            await playlist_repo.rename_playlist(db, cred["user_id"], playlist_id, name)
            mutated = True
        except playlist_repo.PlaylistNotFound as exc:
            raise SubsonicError(70, WRONG_ID) from exc
        except ValueError as exc:
            raise SubsonicError(0, str(exc)) from exc
    original_items = await playlist_repo.get_items(db, cred["user_id"], meta)
    for track_id in _resolve_removals(p.getlist("songIndexToRemove"), original_items):
        try:
            await playlist_repo.remove_item(db, cred["user_id"], playlist_id, track_id)
            mutated = True
        except (playlist_repo.PlaylistNotFound, playlist_repo.PlaylistItemNotFound) as exc:
            raise SubsonicError(70, WRONG_ID) from exc
        except playlist_repo.PlaylistKindError as exc:
            raise SubsonicError(0, str(exc)) from exc
    additions = await _song_payload_items(db, p.getlist("songIdToAdd"))
    if additions:
        try:
            await playlist_repo.add_items(db, cred["user_id"], playlist_id, additions)
            mutated = True
        except playlist_repo.PlaylistNotFound as exc:
            raise SubsonicError(70, WRONG_ID) from exc
        except playlist_repo.PlaylistKindError as exc:
            raise SubsonicError(0, str(exc)) from exc
        except ValueError as exc:
            raise SubsonicError(0, str(exc)) from exc
    if mutated:
        request_mirror_sync(request)  # D5 trigger (U4 review r1, Minor 1)
    return await _detail(request, cred, playlist_id)


async def delete_playlist(request, p: Params) -> Response:
    """deletePlaylist: parse ``playlistId`` (malformed -> 70), then the
    owner-scoped repo DELETE — ``False`` (missing or foreign) is the same
    byte-equal 70 as everything else here (no existence leak), ``True`` the
    empty success (no payload keys). Memberships go with the row through the
    ``playlist_items`` FK's ``ON DELETE CASCADE``; ``tracks`` rows SURVIVE
    untouched (invariant 2 — the repo runs ONE owner-scoped
    ``DELETE FROM playlists`` in its transaction, no track write)."""
    cred = await authenticate(request, request.app.state.db)
    require(p, "playlistId")
    playlist_id = _parse_playlist_id(p.get("playlistId"))
    deleted = await playlist_repo.delete_playlist(
        request.app.state.db, cred["user_id"], playlist_id
    )
    if not deleted:
        raise SubsonicError(70, WRONG_ID)
    request_mirror_sync(request)  # D5 trigger (U4 review r1, Minor 1)
    return ok(request, {})


HANDLERS: dict[str, Handler] = {
    "getPlaylists": get_playlists,
    "getPlaylist": get_playlist,
    "createPlaylist": create_playlist,
    "updatePlaylist": update_playlist,
    "deletePlaylist": delete_playlist,
}
