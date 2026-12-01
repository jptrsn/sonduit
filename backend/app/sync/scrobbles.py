"""The reconnect telemetry batch (local-file-sync unit-06, intent-8 D6).

FR-3.1's "background scrobble batch reconciliation" / US-10's "push background
playback telemetry upon reconnection": a sync client that played offline posts
its queued events when it reconnects, and this module makes that replay-safe.
The client-generated ``event_id`` is the idempotency key, scoped PER USER —
``sync_scrobble_events``' PRIMARY KEY is ``(user_id, event_id)``, so the same
key under a second credential applies independently (the frozen pin).

One rule decided where the counter is written (invariant 32's philosophy):
the ONLY counter writer this path has is the imported
``app.db.update_playback_stats`` — the same function the telemetry pipeline
calls — never a second UPDATE statement. D6 records why, and an allow-insert
probe in the tests proves the batch writes nothing of its own:

- counters are UPDATEs on rows that already exist (playlist membership's
  (a)-trigger created them — invariant 2). A missing ``tracks`` row is a
  per-item ``track_not_found`` rejection that applies NOTHING and — D6's
  explicit rejection — never a lazy (c)-trigger insert: a replayed batch must
  not be able to mint unvalidated library rows.
- a seen ``(user_id, event_id)`` counts ``duplicated`` and moves NO counter;
  the tests pin this with a full-table byte-compare, not a play_count delta.
- per item, in REQUEST order, ONE transaction: membership check + counter
  update + ``sync_scrobble_events`` insert commit together, so a failure
  cannot leave a half-applied item (an applied event without its record would
  double-count on replay; a record without the counters would lose the
  scrobble). No whole-batch atomicity — D6 rejected it: one bad item must not
  roll back siblings that already applied.
- the duplicate check and the insert live HERE, in this module's SQL: routing
  them through the generic playlist-membership repo would drag
  ``get_or_insert_track``'s (c)-trigger insert onto the reject path, which is
  exactly what D6 forbids.

``applied_at`` is ``now_utc()`` (invariant 16). Counter attribution stays
GLOBAL on ``tracks`` (invariant 6) — per-user history is intent 9, and the
``user_id`` here is the idempotency scope, not an attribution.
"""

from dataclasses import dataclass

from app.db.database import Database, now_utc
from app.db.repositories import update_playback_stats

# D6's per-item rejection for a track_id with no ``tracks`` row. One constant
# so the route and the tests cannot drift on the wire spelling.
ERROR_TRACK_NOT_FOUND = "track_not_found"

# The applied-once record's one writer and reader. Table-scoped SQL lives in
# this module the way ``db/file_sync.py`` scopes its own table.
_SEEN_EVENT = "SELECT 1 FROM sync_scrobble_events WHERE user_id = ? AND event_id = ?"
_INSERT_EVENT = (
    "INSERT INTO sync_scrobble_events (event_id, user_id, track_id, applied_at) VALUES (?, ?, ?, ?)"
)


@dataclass(frozen=True)
class ScrobbleItem:
    """One client-generated event (the frozen wire shape, already validated).

    ``event_id`` is 1..64 chars, ``event`` is "played" or "skipped" — the
    route's pydantic model owns those guarantees (StrictStr/StrictInt/Literal)
    and this module treats the values as opaque keys plus the event keyword
    ``update_playback_stats`` takes.
    """

    event_id: str
    track_id: int
    event: str


@dataclass(frozen=True)
class ScrobbleOutcome:
    """The per-batch result: two counters and the per-item rejections.

    ``rejected`` entries are ``{"event_id": ..., "error": ...}`` dicts in
    request order — the frozen response body embeds them verbatim.
    """

    applied: int
    duplicated: int
    rejected: list[dict]


async def _track_exists(db: Database, track_id: int) -> bool:
    """Membership in ``tracks``, read-only. Deliberately NOT
    ``repositories._require_track`` (which raises) and never an insert."""
    return await db.scalar("SELECT 1 FROM tracks WHERE id = ?", (track_id,)) is not None


async def apply_scrobble_batch(
    db: Database, user_id: str, items: list[ScrobbleItem]
) -> ScrobbleOutcome:
    """Replay one batch for one sync identity; return the frozen result shape.

    Per item, in request order: seen ``(user_id, event_id)`` →
    ``duplicated += 1`` with zero writes; no ``tracks`` row → a
    ``track_not_found`` rejection with zero writes (D6: no insert, ever);
    otherwise ONE transaction runs the imported ``update_playback_stats`` and
    the ``sync_scrobble_events`` insert together. Nothing else in this path
    touches a counter, and nothing in it inserts into ``tracks``.
    """
    applied = 0
    duplicated = 0
    rejected: list[dict] = []
    for item in items:
        if await db.scalar(_SEEN_EVENT, (user_id, item.event_id)) is not None:
            duplicated += 1  # counter NOT moved — the byte-compare pin
            continue
        if not await _track_exists(db, item.track_id):
            rejected.append({"event_id": item.event_id, "error": ERROR_TRACK_NOT_FOUND})
            continue
        async with db.transaction():
            await update_playback_stats(db, item.track_id, item.event)
            await db.execute(_INSERT_EVENT, (item.event_id, user_id, item.track_id, now_utc()))
        applied += 1
    return ScrobbleOutcome(applied=applied, duplicated=duplicated, rejected=rejected)
