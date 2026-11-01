"""Per-user provider priority + the frozen dedup key (playback-plan unit 03).

``user_provider_priority`` (schema v3, intent D4) holds one row per
(user, provider): **lower number = preferred**, ties broken by
``provider_id`` ascending; users with no rows are unaffected. Raw SQL
(invariant 5); the full-replace write is a single ``Database.transaction``
(BEGIN IMMEDIATE, invariant 17); ``updated_at`` is stamped by ``now_utc()``
(invariant 16).

``find_sibling_tracks`` implements invariant 4's query-time dedup key,
frozen by the unit spec: two ``tracks`` rows are siblings when
``mb_track_id`` is non-NULL and equal on both, **else** when
``lower(trim(title/artist/album))`` match per column (NULL matches only
NULL) and the durations are within ``DURATION_BUCKET_SECONDS`` (NULL
duration matches only NULL).
"""

from typing import Any

from .database import Database, now_utc

DURATION_BUCKET_SECONDS = 5

_TRACK_COLUMNS = (
    "id, provider, provider_item_id, title, artist, album, duration, artwork_url, "
    "rating, play_count, skip_count, date_added, last_played, last_skipped, "
    "mb_track_id, mb_album_id, mb_artist_id"
)


async def list_priority(db: Database, user_id: str) -> list[dict]:
    """The user's priority rows, ordered ``(priority, provider_id)``."""
    return await db.query(
        "SELECT provider_id, priority, updated_at FROM user_provider_priority"
        " WHERE user_id = ? ORDER BY priority, provider_id",
        (user_id,),
    )


async def replace_priority(db: Database, user_id: str, rows: list[dict]) -> list[dict]:
    """Full replace of the user's priority list; returns the fresh state.

    One transaction (unit spec): DELETE all the user's rows, then INSERT the
    given ``[{provider_id, priority}]`` with ``updated_at`` stamped now
    (invariant 16). An empty list still clears (DELETE runs). A bad row
    raises ``ValueError`` after the DELETE has executed, so the single
    transaction's rollback is what keeps the old list intact.

    Shape validation is belt-and-suspenders: the API layer 422s first.
    """
    async with db.transaction():
        await db.execute("DELETE FROM user_provider_priority WHERE user_id = ?", (user_id,))
        for row in rows:
            priority = row.get("priority")
            if isinstance(priority, bool) or not isinstance(priority, int):
                raise ValueError(f"priority must be an int, got {priority!r}")
            provider_id = row.get("provider_id")
            if not isinstance(provider_id, str) or not provider_id:
                raise ValueError(f"provider_id must be a non-empty string, got {provider_id!r}")
            await db.execute(
                "INSERT INTO user_provider_priority (user_id, provider_id, priority, updated_at)"
                " VALUES (?, ?, ?, ?)",
                (user_id, provider_id, priority, now_utc()),
            )
    return await list_priority(db, user_id)


def _sibling_params(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "mb": row.get("mb_track_id"),
        "title": row.get("title"),
        "artist": row.get("artist"),
        "album": row.get("album"),
        "duration": row.get("duration"),
        "bucket": DURATION_BUCKET_SECONDS,
    }


async def find_sibling_tracks(db: Database, row: dict) -> list[dict]:
    """Other ``tracks`` rows that are siblings of ``row`` under the frozen
    dedup key (module docstring), ordered ``(provider, provider_item_id)``.

    ``row`` may be a real tracks row (its ``id`` is excluded from the
    result) or a candidate pseudo-row without ``id`` (nothing excluded).
    One statement: the mb-branch OR the metadata-branch share one WHERE;
    ``IS`` gives the NULL-safe per-column equality the key requires
    (NULL matches only NULL).

    Note on the frozen key: ``lower(trim(...))`` inherits SQLite's
    ASCII-only ``lower()`` — non-ASCII case variants (e.g. accented
    titles) never match the fallback branch (observed ``lower('ÉCHO')``
    → ``'Écho'``). This is inherent to the frozen key: do NOT "improve"
    the SQL off-spec (e.g. a Python-side casefold), which would deviate
    from the unit spec's frozen text.
    """
    params = _sibling_params(row)
    exclude = "t.id != :exclude AND " if "id" in row else ""
    params["exclude"] = row.get("id")
    return await db.query(
        f"SELECT {_TRACK_COLUMNS} FROM tracks AS t"
        f" WHERE {exclude}"
        " (("
        "t.mb_track_id IS NOT NULL AND :mb IS NOT NULL AND t.mb_track_id = :mb"
        ") OR ("
        "lower(trim(t.title)) IS lower(trim(:title))"
        " AND lower(trim(t.artist)) IS lower(trim(:artist))"
        " AND lower(trim(t.album)) IS lower(trim(:album))"
        " AND (t.duration IS :duration OR abs(t.duration - :duration) <= :bucket)"
        "))"
        " ORDER BY t.provider, t.provider_item_id",
        params,
    )


__all__ = [
    "DURATION_BUCKET_SECONDS",
    "find_sibling_tracks",
    "list_priority",
    "replace_priority",
]
