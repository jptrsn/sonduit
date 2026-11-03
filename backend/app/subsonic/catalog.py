"""Query-time album/artist read model over ``tracks`` (subsonic-api unit-02).

Invariants 2/4: strictly read-only — one ``SELECT ... ORDER BY id``, rows
grouped in memory, never merged in storage; reads need no transaction
(invariant 17's WAL reader). The binding grouping ruling lives here: a row
joins an album group when its ``mb_album_id`` equals the group's, or when
``normalize(album)`` and ``normalize(artist or "")`` both match; two groups
whose members carry different non-null ``mb_album_id`` never merge. Artist
groups form over album-groups under the analogous rule on
``mb_artist_id``/``normalize(artist)``. ``first_seen`` = the lowest
``tracks.id`` member; NULL artist normalizes as ``""``.

Deterministic by construction: no clock, no randomness — ids.py's sha1 is
the only derivation. Not an HTTP layer: Step 2 maps these views to
Subsonic payload dicts.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.db.database import Database
from app.subsonic.ids import album_id, artist_id, cover_album_id, normalize

Row = dict[str, Any]

_COLUMNS = (
    "id, title, artist, album, duration, artwork_url, play_count, date_added,"
    " last_played, mb_track_id, mb_album_id, mb_artist_id"
)


@dataclass
class AlbumGroup:
    """One album as the views see it: member rows plus their aggregates.

    ``name``/``artist`` are the first_seen (lowest-``tracks.id``) member's
    stored values verbatim (``None`` stays ``None`` — Step 2 decides the
    payload); ``tracks`` are the member rows in ``tracks.id`` order.
    """

    id: str
    name: str | None
    artist: str | None
    artist_id: str
    tracks: tuple[Row, ...]
    song_count: int
    duration: int
    created: str
    play_count: int
    last_played: str | None
    mb_album_id: str | None
    mb_artist_id: str | None
    cover_art: str | None


@dataclass(frozen=True)
class ArtistGroup:
    """One artist as the views see it: its album-groups, first_seen first."""

    id: str
    name: str | None
    albums: tuple[AlbumGroup, ...]
    mb_artist_id: str | None
    cover_art: str | None

    @property
    def album_count(self) -> int:
        return len(self.albums)


async def load_rows(db: Database) -> list[Row]:
    """The read model's single query: every track row, ``tracks.id`` order.

    No transaction (reads; invariant 17), no writes (invariant 2), rows
    untouched in storage (invariant 4).
    """
    return await db.query(f"SELECT {_COLUMNS} FROM tracks ORDER BY id")


def _norm(value: str | None) -> str:
    """The binding ruling: NULL collapses to ``""``, else ids.normalize."""
    return normalize(value) if value else ""


def _album_group(rows: list[Row], mb_album: str | None) -> AlbumGroup:
    first = rows[0]
    name, artist = first["album"], first["artist"]
    mb_artist = next((r["mb_artist_id"] for r in rows if r["mb_artist_id"] is not None), None)
    aid = album_id(name or "", artist or "", mb_album)
    played = [r["last_played"] for r in rows if r["last_played"] is not None]
    has_artwork = any(r["artwork_url"] is not None for r in rows)
    return AlbumGroup(
        id=aid,
        name=name,
        artist=artist,
        artist_id=artist_id(artist or "", mb_artist),
        tracks=tuple(rows),
        song_count=len(rows),
        duration=sum(r["duration"] or 0 for r in rows),
        created=min(r["date_added"] for r in rows),
        play_count=sum(r["play_count"] or 0 for r in rows),
        last_played=max(played) if played else None,
        mb_album_id=mb_album,
        mb_artist_id=mb_artist,
        cover_art=cover_album_id(aid) if has_artwork else None,
    )


def build_album_groups(rows: Sequence[Mapping[str, Any]]) -> list[AlbumGroup]:
    """Group rows in memory by the binding ruling; pure in the rows given.

    Rows are re-sorted by ``tracks.id`` defensively: first_seen and
    "first non-null wins" are id-ordered semantics regardless of input
    order. ``first_seen``'s (album, artist) key is fixed when the group is
    created — a later member never re-keys it.
    """
    buckets: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda r: r["id"]):
        mb = row["mb_album_id"]
        key = (_norm(row["album"]), _norm(row["artist"]))
        target = next((b for b in buckets if mb is not None and b["mb"] == mb), None)
        if target is None:
            target = next(
                (
                    b
                    for b in buckets
                    if b["key"] == key
                    and not (mb is not None and b["mb"] is not None and b["mb"] != mb)
                ),
                None,
            )
        if target is None:
            target = {"rows": [], "mb": None, "key": key}
            buckets.append(target)
        target["rows"].append(row)
        if target["mb"] is None:
            target["mb"] = mb
    return [_album_group(b["rows"], b["mb"]) for b in buckets]


def _bucket_mb(albums: Sequence[AlbumGroup]) -> str | None:
    """First non-null ``mb_artist_id`` over all member rows, id order."""
    rows = sorted((r for a in albums for r in a.tracks), key=lambda r: r["id"])
    return next((r["mb_artist_id"] for r in rows if r["mb_artist_id"] is not None), None)


def build_artist_groups(album_groups: Sequence[AlbumGroup]) -> list[ArtistGroup]:
    """Group album-groups by the analogous ruling; back-fills ``artist_id``.

    An album group's ``artist_id`` is set to its artist group's id so the
    ``artistId`` an album or Child carries always resolves back through the
    artist views — a standalone derivation could diverge when a sibling
    album group contributes the artist's ``mb_artist_id``.
    """
    buckets: list[dict[str, Any]] = []
    for album in album_groups:
        mb = album.mb_artist_id
        key = _norm(album.artist)
        # "mb" caches _bucket_mb(b["albums"]) incrementally (an album group's
        # mb_artist_id is its own first non-null row value, and buckets fill
        # in tracks.id order), so the scans are linear per candidate.
        target = next((b for b in buckets if mb is not None and b["mb"] == mb), None)
        if target is None:
            target = next(
                (
                    b
                    for b in buckets
                    if b["key"] == key
                    and not (mb is not None and b["mb"] is not None and b["mb"] != mb)
                ),
                None,
            )
        if target is None:
            target = {"albums": [], "key": key, "mb": None}
            buckets.append(target)
        target["albums"].append(album)
        if target["mb"] is None:
            target["mb"] = mb
    groups: list[ArtistGroup] = []
    for b in buckets:
        albums = tuple(b["albums"])
        name = albums[0].artist
        mb_artist = _bucket_mb(albums)
        aid = artist_id(name or "", mb_artist)
        for album in albums:
            album.artist_id = aid
        groups.append(
            ArtistGroup(
                id=aid,
                name=name,
                albums=albums,
                mb_artist_id=mb_artist,
                cover_art=albums[0].cover_art,
            )
        )
    return groups


async def fetch_albums(db: Database) -> list[AlbumGroup]:
    """Album groups for the whole library, first_seen id ascending.

    Builds the artist model too (one query, in memory) so every
    ``artist_id`` agrees with the artist views.
    """
    albums = build_album_groups(await load_rows(db))
    build_artist_groups(albums)
    return albums


async def fetch_artists(db: Database) -> list[ArtistGroup]:
    """Artist groups for the whole library, creation (first_seen id) order.

    Step 2 applies presentation ordering (getArtists' ``(name, id)``) on
    top; the read model stays deterministic, not sorted-for-display.
    """
    return build_artist_groups(build_album_groups(await load_rows(db)))


__all__ = [
    "AlbumGroup",
    "ArtistGroup",
    "build_album_groups",
    "build_artist_groups",
    "fetch_albums",
    "fetch_artists",
    "load_rows",
]
