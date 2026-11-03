"""In-memory now-playing ring (subsonic-api unit-03, U3-C5).

The ``scrobble?submission=false`` path feeds this ring and
``getNowPlaying`` renders it: module-level ``collections.deque(maxlen=100)``,
each entry ``(username, stamp, child)`` stamped with ``now_utc()`` at append
time (invariant 16 — the client-supplied scrobble ``time`` is accepted and
ignored by the caller, never consulted here; the recorded spec deviation).

Honest boundary, per the spec: the ring is **never persisted**. No DB import,
no table — a process restart clears the now-playing list. A single event loop
owns the deque (the whole app runs on one asyncio loop), so there are no
locks: appends and reads are loop-serialized by construction. This module
writes nothing anywhere (invariant 2) — the counters move only on the
scrobble submission-true path, which never appends here (mutually exclusive).
"""

from collections import deque
from datetime import datetime
from typing import Any

from app.db.database import now_utc

RING_SIZE = 100

_RING: deque[tuple[str, str, dict[str, Any]]] = deque(maxlen=RING_SIZE)


def append(username: str, child: dict[str, Any]) -> None:
    """Add one now-playing entry stamped ``now_utc()`` at append time."""
    _RING.append((username, now_utc(), child))


def entries(now: datetime) -> list[dict[str, Any]]:
    """Newest-first payload entries: the Child's fields plus ``username``
    and ``minutesAgo`` — the floor of elapsed whole minutes (int). The
    stored stamp is the fixed-width ``...Z`` text (invariant 16);
    ``fromisoformat`` needs an explicit offset and no sibling module owns
    a parser for that shape, so the ``Z``→``+00:00`` swap lives here."""
    result = []
    for username, stamp, child in reversed(_RING):
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        minutes_ago = int((now - moment).total_seconds() // 60)
        result.append({**child, "username": username, "minutesAgo": minutes_ago})
    return result


def clear() -> None:
    """Empty the ring (test helper — the module-level deque is shared
    process-wide, so tests that touch it reset it through here)."""
    _RING.clear()


__all__ = ["RING_SIZE", "append", "clear", "entries"]
