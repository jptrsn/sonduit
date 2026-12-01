"""``playback_history`` writer (multi-user-ui-stats unit 01, D1/D2).

The spec §6.1 per-user event history the multi-user model deferred: one row
per play/skip, attributed to the HA user when HA names one and to honest
``NULL`` when it does not (facts 1–2 — inventing a user, or folding the
originless changes into the default user, is the failure mode fact 2 forbids).

D2's shape is one table and three writers: ``telemetry`` (the pipeline's
feed-origin transitions), ``subsonic`` (the ``scrobble`` true-set) and
``sync`` (intent 8's batch — that writer arrives with this intent's U2, which
is why ``sync`` is already in ``SOURCES`` and the CHECK constraint). Nothing
here decides WHETHER an event is worth recording: each writer calls
:func:`record` at its own frozen position, and the fence (seed writes nothing,
``submission=false`` writes nothing) lives in the caller.

The table-scoped SQL lives here the way ``db/file_sync.py`` scopes its own
table (invariant 5: raw SQL, no ORM). ``record`` is the unit's whole surface —
the read helpers (recent / window counts / top-*) arrive with U3 — and it is
deliberately NOT exported from ``app/db/__init__.py``: the precedent is
``app/db/file_sync.py``, also table-scoped and also unexported.

``record`` owns no transaction: the caller's frame is what makes a writer's
counter move and its history row commit together (invariant 17), so wrapping
the INSERT here would either open a nested frame or — worse — let a writer
commit one without the other. It does no error handling either: the pipeline
swallows its failures so a history write can never move a counter
(invariants 6/13's sibling pin), and the subsonic writer deliberately does
NOT, because there the row and the counter must roll back together.
"""

from .database import Database, now_utc

# The frozen vocabulary of the two columns the DDL CHECKs. The Python-side
# check in ``record`` is not belt-and-braces for its own sake: it turns an
# unknown kind/source into a ValueError at the call site instead of an
# aiosqlite IntegrityError surfacing through a caller's transaction frame.
KINDS = ("play", "skip")
SOURCES = ("telemetry", "subsonic", "sync")

_INSERT = (
    "INSERT INTO playback_history (user_id, track_id, kind, source, occurred_at)"
    " VALUES (?, ?, ?, ?, ?)"
)
_TRACK_EXISTS = "SELECT 1 FROM tracks WHERE id = ?"


async def record(db: Database, user_id: str | None, track_id: int, kind: str, source: str) -> None:
    """Append one history row, stamped ``now_utc()`` (invariant 16).

    One INSERT, no transaction management (the caller owns the frame), no
    error swallowing (see the module docstring for who swallows what).

    Raises ``ValueError`` — before touching the DB, so nothing is half-written
    — on a ``kind`` outside :data:`KINDS`, a ``source`` outside
    :data:`SOURCES`, a ``user_id`` that is neither ``None`` nor a string
    (failing that check would silently store an attribution no read path can
    match), or a ``track_id`` with no ``tracks`` row. The missing-track arm is
    a ``ValueError`` and not an FK violation because a history row for a track
    that was never indexed is a writer bug worth naming: the FK would reject
    it too, but as an ``IntegrityError`` whose cause the caller would have to
    guess.
    """
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}, got {kind!r}")
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}, got {source!r}")
    if user_id is not None and not isinstance(user_id, str):
        raise ValueError(f"user_id must be a str or None, got {user_id!r}")
    if await db.scalar(_TRACK_EXISTS, (track_id,)) is None:
        raise ValueError(f"track {track_id} not found")
    await db.execute(_INSERT, (user_id, track_id, kind, source, now_utc()))


__all__ = ["KINDS", "SOURCES", "record"]
