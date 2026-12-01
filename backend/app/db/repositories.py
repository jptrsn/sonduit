"""Repository helpers for the lazy-indexing contract (raw SQL, invariant 5).

These are the primitives later intents build on: nothing here writes tracks
except get_or_insert_track (invariant 2), date_added is stamped exactly once
at creation (invariant 3), one row per (provider, provider_item_id)
(invariant 4), and per-user ratings live in user_ratings, never on tracks
(invariant 6).
"""

import json
from typing import Any

from .database import Database, now_utc

TRACK_FIELDS: tuple[str, ...] = (
    "title",
    "artist",
    "album",
    "duration",
    "artwork_url",
    "mb_track_id",
    "mb_album_id",
    "mb_artist_id",
)

_TRACK_COLUMNS = (
    "id, provider, provider_item_id, title, artist, album, duration, artwork_url, "
    "rating, play_count, skip_count, date_added, last_played, last_skipped, "
    "mb_track_id, mb_album_id, mb_artist_id"
)

_TRACKS_BY_KEY = f"SELECT {_TRACK_COLUMNS} FROM tracks WHERE provider = ? AND provider_item_id = ?"


def _validate_track_fields(provider: str, provider_item_id: str, fields: Any) -> None:
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be a non-empty string")
    if not isinstance(provider_item_id, str) or not provider_item_id.strip():
        raise ValueError("provider_item_id must be a non-empty string")
    if not isinstance(fields, dict):
        raise ValueError("fields must be a dict")
    unknown = set(fields) - set(TRACK_FIELDS)
    if unknown:
        raise ValueError(f"unknown track fields: {sorted(unknown)}")
    if not isinstance(fields.get("title"), str) or not fields["title"].strip():
        raise ValueError("fields['title'] is required")


async def get_or_insert_track(
    db: Database, provider: str, provider_item_id: str, fields: dict
) -> tuple[dict, bool]:
    """The lazy-insertion primitive: insert only if the key is absent.

    Returns (row, created). On a repeat the existing row is returned
    unchanged — metadata is not rewritten and date_added keeps the original
    lazy-insertion stamp (invariant 3).
    """
    _validate_track_fields(provider, provider_item_id, fields)
    async with db.transaction():
        existing = await db.query(_TRACKS_BY_KEY, (provider, provider_item_id))
        if existing:
            return existing[0], False
        await db.execute(
            "INSERT INTO tracks (provider, provider_item_id, title, artist, album,"
            " duration, artwork_url, mb_track_id, mb_album_id, mb_artist_id, date_added)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                provider,
                provider_item_id,
                fields["title"],
                fields.get("artist"),
                fields.get("album"),
                fields.get("duration"),
                fields.get("artwork_url"),
                fields.get("mb_track_id"),
                fields.get("mb_album_id"),
                fields.get("mb_artist_id"),
                now_utc(),
            ),
        )
        created = await db.query(_TRACKS_BY_KEY, (provider, provider_item_id))
        return created[0], True


async def get_track(db: Database, provider: str, provider_item_id: str) -> dict | None:
    """Read-only lookup by the unique (provider, provider_item_id) key.

    Serves the telemetry pipeline's skip path: the play is counted before a
    skip can exist, so the row is expected to exist there. No writes —
    invariant 2's write-path set is untouched.
    """
    rows = await db.query(_TRACKS_BY_KEY, (provider, provider_item_id))
    return rows[0] if rows else None


async def get_track_by_id(db: Database, track_id: int) -> dict | None:
    """Read-only lookup by primary key id (unit-02 criterion 4: the
    ``track_id`` selector pins exactly that indexed row).

    ``get_track`` is keyed by (provider, provider_item_id) and no by-id read
    primitive existed; invariant 5 keeps the SQL here. No writes —
    invariant 2's write-path set is untouched.
    """
    rows = await db.query(f"SELECT {_TRACK_COLUMNS} FROM tracks WHERE id = ?", (track_id,))
    return rows[0] if rows else None


# The static membership probe (local-file-sync unit-05): one row of the user's
# own playlists carrying the track. Both sides are already indexed —
# ``playlist_items`` PRIMARY KEY (playlist_id, track_id) covers the
# ``track_id`` seek through the covering-index scan this join performs, and
# ``idx_playlists_user`` on playlists(user_id, ...) is what makes the owner
# filter the driving side. No new index, no schema edit: the unit's scope
# admits this function and nothing else in app/db.
_MEMBERSHIP_PROBE = (
    "SELECT 1 FROM playlist_items AS pi"
    " JOIN playlists AS p ON p.id = pi.playlist_id"
    " WHERE p.user_id = ? AND pi.track_id = ? LIMIT 1"
)


async def track_in_user_playlists(db: Database, user_id: str, track_id: int) -> bool:
    """Does this user hold ``track_id`` in ANY of their playlists?

    The sync file route's membership gate (sync is playlist-scoped: without
    it, a sync credential could enumerate the whole catalog). Two phases, in
    the unit's frozen order — the cheap indexed static probe first,
    SHORT-CIRCUITED on hit, and only on a miss the user's smart playlists,
    whose membership is a computed view. The smart leg runs each rule through
    the unit-01 compiler and filters its own result by id, so it asks the
    frozen compiler (``compile_items``) rather than re-deriving a rule: the
    answer is byte-for-byte the membership ``get_items`` would return, LIMIT
    and sort included — a rule's ``limit`` genuinely bounds membership, so a
    track outside the top-N is not a member.

    The return is one bit, and it must stay that way: the caller's 403 folds
    "nobody owns it" and "only others own it" into one answer, so any richer
    return value (an owner id, a playlist id, a count) would leak another
    user's membership through the transport. Read-only (invariant 2).
    """
    if await db.scalar(_MEMBERSHIP_PROBE, (user_id, track_id)) is not None:
        return True
    # Deferred: app/playlists/rules.py imports this module for _like_escape, so
    # a top-level import here is a genuine cycle (it fails at import time, not
    # only in this direction of first import).
    from app.playlists.rules import compile_items, validate_rules

    smart = await db.query(
        "SELECT rules_json FROM playlists WHERE user_id = ? AND is_smart = 1",
        (user_id,),
    )
    for row in smart:
        if row["rules_json"] is None:
            continue
        try:
            rules = validate_rules(json.loads(row["rules_json"]))
        except (ValueError, TypeError):
            # A stored rule set that no longer validates is not a source of
            # membership: treat it as empty rather than 500-ing a download.
            continue
        sql, params = compile_items(rules, user_id)
        probe = f"SELECT 1 FROM ({sql}) AS member WHERE member.id = :member_id LIMIT 1"
        if await db.scalar(probe, {**params, "member_id": track_id}) is not None:
            return True
    return False


async def _require_track(db: Database, track_id: int) -> None:
    exists = await db.scalar("SELECT 1 FROM tracks WHERE id = ?", (track_id,))
    if exists is None:
        raise LookupError(f"track {track_id} not found")


async def set_user_rating(db: Database, track_id: int, user_id: str, rating: int) -> None:
    """Upsert a 0-100 rating for (track, user); out-of-range is rejected."""
    if isinstance(rating, bool) or not isinstance(rating, int):
        raise ValueError(f"rating must be an int 0-100, got {rating!r}")
    if not 0 <= rating <= 100:
        raise ValueError(f"rating must be 0-100, got {rating}")
    await _require_track(db, track_id)
    async with db.transaction():
        await db.execute(
            "INSERT INTO user_ratings (track_id, user_id, rating) VALUES (?, ?, ?)"
            " ON CONFLICT (track_id, user_id) DO UPDATE SET rating = excluded.rating",
            (track_id, user_id, rating),
        )


async def set_starred(db: Database, track_id: int, user_id: str, starred: bool) -> None:
    """Stamp or clear the user's ``starred_at`` (subsonic-api unit 03, D6:
    song-level only; the track must exist, else ``LookupError``).

    Star is NOT rating (human Q3): the ON CONFLICT clause updates
    ``starred_at`` alone and never mentions ``rating``, so starring a rated
    track cannot clobber its rating; a fresh (track, user) row needs no
    prior rating row (rating arrives as the 0 default, the invariant-28
    "unrated" value). The stamp is ``now_utc()`` (invariant 16).
    """
    await _require_track(db, track_id)
    async with db.transaction():
        await db.execute(
            "INSERT INTO user_ratings (track_id, user_id, rating, starred_at)"
            " VALUES (?, ?, 0, ?)"
            " ON CONFLICT (track_id, user_id) DO UPDATE SET starred_at = excluded.starred_at",
            (track_id, user_id, now_utc() if starred else None),
        )


async def starred_tracks(db: Database, user_id: str) -> list[dict]:
    """The user's starred (track_id, starred_at) rows, newest stamp first —
    the getStarred2/getStarred order (spec: ``starred_at DESC, id``).
    Fixed-width ISO stamps (invariant 16) make the lexicographic DESC a
    chronological DESC; ``track_id`` breaks stamp ties. Read-only
    (invariant 2)."""
    return await db.query(
        "SELECT track_id, starred_at FROM user_ratings"
        " WHERE user_id = ? AND starred_at IS NOT NULL"
        " ORDER BY starred_at DESC, track_id",
        (user_id,),
    )


async def get_user_rating(db: Database, track_id: int, user_id: str) -> int | None:
    """The user's rating for a track, or None when unrated."""
    value = await db.scalar(
        "SELECT rating FROM user_ratings WHERE track_id = ? AND user_id = ?", (track_id, user_id)
    )
    return None if value is None else int(value)


async def update_playback_stats(db: Database, track_id: int, event: str) -> None:
    """Increment play_count/skip_count and stamp last_played/last_skipped (US-09).

    Counters are global on tracks in v1 (invariant 6); callers lazy-insert
    the track first when the event may reference a not-yet-indexed track
    (invariant 2c).
    """
    if event not in ("played", "skipped"):
        raise ValueError(f"event must be 'played' or 'skipped', got {event!r}")
    await _require_track(db, track_id)
    if event == "played":
        update = "UPDATE tracks SET play_count = play_count + 1, last_played = ? WHERE id = ?"
    else:
        update = "UPDATE tracks SET skip_count = skip_count + 1, last_skipped = ? WHERE id = ?"
    async with db.transaction():
        await db.execute(update, (now_utc(), track_id))


def _like_escape(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_SEARCH_FILTER = (
    "WHERE (:pattern IS NULL"
    " OR t.title LIKE :pattern ESCAPE '\\'"
    " OR t.artist LIKE :pattern ESCAPE '\\'"
    " OR t.album LIKE :pattern ESCAPE '\\')"
)


async def list_tracks(
    db: Database,
    user_id: str,
    *,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict], int]:
    """Tracks with search across title/artist/album, pagination, and the
    current user's rating joined in (invariant 6). Returns (rows, total).

    SQLite LIKE is case-insensitive for ASCII, which is the ILIKE behaviour
    the unit asks for.
    """
    if limit < 1:
        raise ValueError("limit must be >= 1")
    if offset < 0:
        raise ValueError("offset must be >= 0")
    pattern: str | None = None
    term = (search or "").strip()
    if term:
        pattern = f"%{_like_escape(term)}%"
    rows = await db.query(
        f"""
        SELECT t.id, t.provider, t.provider_item_id, t.title, t.artist, t.album,
               t.duration, t.artwork_url, t.play_count, t.skip_count, t.date_added,
               t.last_played, t.last_skipped, t.mb_track_id, t.mb_album_id,
               t.mb_artist_id, COALESCE(ur.rating, 0) AS rating
        FROM tracks AS t
        LEFT JOIN user_ratings AS ur ON ur.track_id = t.id AND ur.user_id = :user_id
        {_SEARCH_FILTER}
        ORDER BY t.date_added DESC, t.id DESC
        LIMIT :limit OFFSET :offset
        """,
        {"pattern": pattern, "user_id": user_id, "limit": limit, "offset": offset},
    )
    total = await db.scalar(
        f"SELECT COUNT(*) FROM tracks AS t {_SEARCH_FILTER}", {"pattern": pattern}
    )
    return rows, int(total)


__all__ = [
    "TRACK_FIELDS",
    "get_or_insert_track",
    "get_track",
    "get_track_by_id",
    "get_user_rating",
    "list_tracks",
    "set_starred",
    "set_user_rating",
    "starred_tracks",
    "update_playback_stats",
]
