"""``file_sync_meta`` repository (local-file-sync unit 04, D4).

The disk-side identity of one track's mapped file — what ``stat`` said and,
once computed, the sha256 of the file's bytes — so the next manifest for the
same unchanged file re-serves the digest instead of reading the file again.
One row per track, keyed by ``track_id``: the track row is per
``(provider, provider_item_id)`` (invariant 4) and the FK to ``tracks(id)``
cascades, so a cached digest can never outlive (or be inherited by a future
owner of) the row it describes.

Raw SQL on the single shared connection (invariant 5); ``put_meta`` runs its
UPSERT and read-back in one explicit ``BEGIN IMMEDIATE`` transaction, taken
NON-reentrantly (``transaction(exclusive=True)``) so this write can never be
silently absorbed into a frame it cannot see (invariant 17 and its CAVEAT);
``updated_at`` is UTC ISO-8601 TEXT stamped via ``now_utc()`` (invariant 16) —
the cache's own stamp, deliberately not MA's ``details`` token, which is a
different (and lagging) source of the same quantity.

Writing is the caller's decision, and ``file_meta`` writes only on a miss or a
change: a warm manifest is reads-only, because committing every member's row
per request to move ``updated_at`` alone costs as much as the stats themselves
on this single writer connection.

This module is the ONLY writer of the table, and the manifest build is the
only caller (unit-04's byte-identity pin: no other table moves during a
manifest request, invariant 2).
"""

from .database import Database, now_utc

_COLUMNS = "track_id, path, size, mtime, sha256, updated_at"


async def get_meta(db: Database, track_id: int) -> dict | None:
    """The cached row for one track, or None when it has never been stat'd."""
    rows = await db.query(f"SELECT {_COLUMNS} FROM file_sync_meta WHERE track_id = ?", (track_id,))
    return rows[0] if rows else None


async def put_meta(
    db: Database,
    track_id: int,
    path: str,
    size: int,
    mtime: int,
    sha256: str | None,
) -> dict:
    """Insert or update one track's cached file meta; return the final row.

    Keyed by the ``track_id`` PRIMARY KEY, so the second write for a track
    updates it in place rather than adding a row. This function writes what it
    is handed — deciding WHETHER a write is needed is the caller's job, and
    ``file_meta`` skips it when the stored row already agrees with the disk.
    ``sha256`` is NULL until the digest has actually been computed — a stat
    can land before a hash — and a later write must not blank a digest that
    is already there: the caller passes the value it wants stored.
    """
    stamp = now_utc()
    async with db.transaction(exclusive=True):
        await db.execute(
            "INSERT INTO file_sync_meta (track_id, path, size, mtime, sha256, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(track_id) DO UPDATE SET"
            " path = excluded.path,"
            " size = excluded.size,"
            " mtime = excluded.mtime,"
            " sha256 = excluded.sha256,"
            " updated_at = excluded.updated_at",
            (track_id, path, size, mtime, sha256, stamp),
        )
        rows = await db.query(
            f"SELECT {_COLUMNS} FROM file_sync_meta WHERE track_id = ?", (track_id,)
        )
    return rows[0]
