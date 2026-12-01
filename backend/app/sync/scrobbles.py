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
GLOBAL on ``tracks`` (invariant 6); the per-user half is
``app.db.history.record``, called on the APPLIED arm only, inside the same
per-item transaction (intent 9 D2 — ``source='sync'``, attributed to the
credential row's ``user_id``, never a header). So the ``user_id`` here is
both the idempotency scope and the history attribution, and history is the
counter's sibling, never a second counter path (invariant 36).
"""

from dataclasses import dataclass

from app.db import history
from app.db.database import Database, now_utc
from app.db.repositories import update_playback_stats

# D6's per-item rejection for a track_id with no ``tracks`` row. One constant
# so the route and the tests cannot drift on the wire spelling.
ERROR_TRACK_NOT_FOUND = "track_not_found"

# The applied-once record's one writer and reader. Table-scoped SQL lives in
# this module the way ``db/file_sync.py`` scopes its own table.
_SEEN_EVENT = "SELECT 1 FROM sync_scrobble_events WHERE user_id = ? AND event_id = ?"
# Conflict-safe on the ``(user_id, event_id)`` PRIMARY KEY: a duplicate key is
# a NO-OP that reports ``rowcount == 0`` rather than an ``IntegrityError``. That
# is deliberate, not a style choice — see ``apply_scrobble_batch`` for why an
# escaping exception here would let a concurrent request's ROLLBACK eat writes
# whose caller already saw a 200 (invariant 17's CAVEAT).
_INSERT_EVENT_IF_ABSENT = (
    "INSERT INTO sync_scrobble_events (event_id, user_id, track_id, applied_at)"
    " VALUES (?, ?, ?, ?)"
    " ON CONFLICT (user_id, event_id) DO NOTHING"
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
    otherwise ONE transaction takes the ``sync_scrobble_events`` insert first
    and, only if it wins, runs the imported ``update_playback_stats`` and then
    ``history.record`` (intent 9 D2: the per-user row, ``source='sync'``,
    attributed to the credential row's ``user_id``). Nothing else in this path
    touches a counter, and nothing in it inserts into ``tracks`` — the history
    INSERT is the counter write's sibling inside the same frame, so an applied
    item is counter + ledger row + history row or nothing (invariant 36's sync
    arm: this writer does NOT swallow the failure, unlike telemetry's).

    The ``track_id`` reaching here is already bounded to ``[0, MAX_SQLITE_INT]``
    by ``api.ScrobbleItemIn``, so it always binds (no OverflowError 500); an id
    in range with no row is the per-item ``track_not_found`` below. That bound
    is the reason every refusal can be decided BEFORE the transaction — half of
    why rollback is unreachable (the other half is the conflict-safe insert).

    Two ordering facts are load-bearing, both from invariant 17's CAVEAT:
    ``transaction()`` is a connection-state reentrancy, so a frame that
    straddles awaits absorbs any *other* request's writes opened inside it and
    a rollback there erases writes whose callers already saw success. The
    CAVEAT prescribes the remedy for a new mid-batch failure source — make
    rollback unreachable. So (1) every refusal (missing row) is decided BEFORE
    the transaction, and the counter update's only failure mode (a vanished row)
    was just checked, leaving nothing to raise; and (2) the ledger insert is
    conflict-safe and FIRST: the one event that could once abort a frame — two
    overlapping copies of the same ``event_id`` (a crash-before-ack resend,
    which ``docs/offline-sync.md`` explicitly allows) — is now a ``rowcount ==
    0`` loss, not an ``IntegrityError``. Losing is reported as ``duplicated``
    (the honest answer for an already-applied key), which also keeps a 500 off a
    route whose whole contract is a structured per-item answer.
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
            cursor = await db.execute(
                _INSERT_EVENT_IF_ABSENT, (item.event_id, user_id, item.track_id, now_utc())
            )
            if cursor.rowcount == 0:
                duplicated += 1  # a concurrent request applied this key first
                continue
            await update_playback_stats(db, item.track_id, item.event)
            # Intent 9 D2: the per-user sibling of the global counter move, in
            # the SAME frame — an applied item is counter + ledger row + history
            # row or nothing. ``record`` owns no transaction and swallows no
            # error (invariant 36); the kind is the event keyword's mapping.
            await history.record(
                db,
                user_id,
                item.track_id,
                "play" if item.event == "played" else "skip",
                "sync",
            )
        applied += 1
    return ScrobbleOutcome(applied=applied, duplicated=duplicated, rejected=rejected)
