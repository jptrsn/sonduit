"""``playback_history`` reader and writer (multi-user-ui-stats units 01/03, D1-D4).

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
table (invariant 5: raw SQL, no ORM). U1 shipped the write half (``record``);
U3 adds the read half the D3/D4 surfaces sit on (``window_counts`` /
``top_artists`` / ``top_albums`` / ``top_tracks`` / ``recent`` /
``affinity_rows``) and the frozen D4 constants beside them. Nothing here is
exported from ``app/db/__init__.py``: the precedent is
``app/db/file_sync.py``, also table-scoped and also unexported.

``record`` owns no transaction: the caller's frame is what makes a writer's
counter move and its history row commit together (invariant 17), so wrapping
the INSERT here would either open a nested frame or — worse — let a writer
commit one without the other. It does no error handling either: the pipeline
swallows its failures so a history write can never move a counter
(invariants 6/13's sibling pin), and the subsonic writer deliberately does
NOT, because there the row and the counter must roll back together.
"""

import math
from datetime import UTC, datetime, timedelta

from .database import Database, now_utc

# The frozen vocabulary of the two columns the DDL CHECKs. The Python-side
# check in ``record`` is not belt-and-braces for its own sake: it turns an
# unknown kind/source into a ValueError at the call site instead of an
# aiosqlite IntegrityError surfacing through a caller's transaction frame.
KINDS = ("play", "skip")
SOURCES = ("telemetry", "subsonic", "sync")

# D4's frozen affinity table (the human fork). These are the WEIGHTS; the
# terms they weigh are named by intent D4 itself (rating_norm, play_norm,
# recency, recency_added, skip_ratio) — hence the ``"play"``/``"skip"`` keys
# rather than term names, and the Σ over the four additive terms with
# ``AFFINITY_W["skip"]`` weighing the subtracted one:
#   score = W["rating"]·rating_norm + W["play"]·play_norm
#         + W["recency"]·recency + W["recency_added"]·recency_added
#         - W["skip"]·skip_ratio
# Retuning is a one-place edit here and nowhere else (test_stats_api.py pins
# this literal dict so a silent drift cannot ship).
AFFINITY_W = {"rating": 0.45, "play": 0.30, "recency": 0.15, "recency_added": 0.10, "skip": 0.10}
AFFINITY_WINDOW_DAYS = 90
AFFINITY_RECENT_DECAY_DAYS = 30
AFFINITY_ADDED_DECAY_DAYS = 60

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


# ---------------------------------------------------------------- reads (U3)

# The parse direction of invariant 16's stamp format (``now_utc()`` owns the
# write direction). Age math has to read the stored TEXT back, and the only
# honest way to do that is against the exact width it was written with.
_STAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
_SECONDS_PER_DAY = 86400.0


def _moment(stamp: str) -> datetime:
    """An invariant-16 stamp back to an aware UTC datetime."""
    return datetime.strptime(stamp, _STAMP_FORMAT).replace(tzinfo=UTC)


def _cutoff(now: str, days: int) -> str:
    """The inclusive near edge of a ``days``-wide window ending at ``now``.

    A stamp is a window member when ``occurred_at >= cutoff`` — the window is
    closed at BOTH edges, so a row stamped exactly ``days`` before now is IN
    (pinned by test_stats_api.py's boundary arm). Because invariant 16 stores
    fixed-width UTC TEXT, that comparison is the lexicographic one the
    invariant exists to make legal; no SQLite date function is involved, so
    the read needs no ``SQLITE_ENABLE_MATH_FUNCTIONS`` either.
    """
    return (_moment(now) - timedelta(days=days)).strftime(_STAMP_FORMAT)


def _age_days(then: str, now: str) -> float:
    """Age of ``then`` relative to ``now``, in (fractional) days."""
    return (_moment(now) - _moment(then)).total_seconds() / _SECONDS_PER_DAY


def _check_bounds(
    *, days: int | None = None, limit: int | None = None, offset: int | None = None
) -> None:
    """The data layer refuses nonsense bounds rather than silently answering.

    ``LIMIT`` negative is SQLite's "no limit" and ``days <= 0`` is an
    accidentally-empty window — both would turn a caller's arithmetic slip into
    a wrong 200. ``app/api/stats.py`` clamps every request into range first, so
    these raises are unreachable from HTTP (``app/db/repositories.py``'s
    limit/offset guards are the precedent).
    """
    if days is not None and days < 1:
        raise ValueError("days must be >= 1")
    if limit is not None and limit < 1:
        raise ValueError("limit must be >= 1")
    if offset is not None and offset < 0:
        raise ValueError("offset must be >= 0")


async def window_counts(
    db: Database, user_id: str, days: int, *, now: str | None = None
) -> dict[str, int]:
    """The resolved user's ``{"plays", "skips"}`` inside the last ``days``.

    One pass over ``idx_playback_history_user_time``. ``user_id = ?`` matches
    NO row whose ``user_id`` is NULL (invariant 36's honest NULL: ``NULL = ?``
    is never true), so an originless automation event counts for nobody.

    ``now`` is the window's reference instant; each read helper takes it as a
    keyword-only argument so one request can share a single ``now_utc()``
    reading across all four of its windows (``summary_route`` does). Left as
    ``None`` each helper stamps its own, which is fine for a lone call.
    """
    _check_bounds(days=days)
    rows = await db.query(
        "SELECT COALESCE(SUM(kind = 'play'), 0) AS plays,"
        " COALESCE(SUM(kind = 'skip'), 0) AS skips"
        " FROM playback_history WHERE user_id = :user_id AND occurred_at >= :cutoff",
        {"user_id": user_id, "cutoff": _cutoff(now or now_utc(), days)},
    )
    row = rows[0]
    return {"plays": int(row["plays"]), "skips": int(row["skips"])}


# The three top-lists: the user's ``play`` rows (skips never rank) joined
# ``tracks``, counted, ordered by count DESC then the name/id ASC so a tie has
# one answer. NULL artist/album is not a name, so those rows group out of the
# artist/album lists (``top_tracks`` still shows them — its projection carries
# nullable artist/album exactly as D3's ``artist?``/``album?`` allows).
_TOP_ARTISTS = (
    "SELECT t.artist AS name, COUNT(*) AS plays"
    " FROM playback_history AS h JOIN tracks AS t ON t.id = h.track_id"
    " WHERE h.user_id = :user_id AND h.kind = 'play' AND h.occurred_at >= :cutoff"
    " AND t.artist IS NOT NULL"
    " GROUP BY t.artist"
    " ORDER BY COUNT(*) DESC, t.artist ASC"
    " LIMIT :limit"
)
_TOP_ALBUMS = (
    "SELECT t.album AS album, t.artist AS artist, COUNT(*) AS plays"
    " FROM playback_history AS h JOIN tracks AS t ON t.id = h.track_id"
    " WHERE h.user_id = :user_id AND h.kind = 'play' AND h.occurred_at >= :cutoff"
    " AND t.album IS NOT NULL"
    " GROUP BY t.album, t.artist"
    " ORDER BY COUNT(*) DESC, t.album ASC, t.artist ASC"
    " LIMIT :limit"
)
_TOP_TRACKS = (
    "SELECT h.track_id AS track_id, t.title AS title, t.artist AS artist,"
    " t.album AS album, COUNT(*) AS plays"
    " FROM playback_history AS h JOIN tracks AS t ON t.id = h.track_id"
    " WHERE h.user_id = :user_id AND h.kind = 'play' AND h.occurred_at >= :cutoff"
    " GROUP BY h.track_id"
    " ORDER BY COUNT(*) DESC, h.track_id ASC"
    " LIMIT :limit"
)
_RECENT = (
    "SELECT h.track_id AS track_id, t.title AS title, t.artist AS artist,"
    " t.album AS album, h.kind AS kind, h.source AS source, h.occurred_at AS occurred_at"
    " FROM playback_history AS h JOIN tracks AS t ON t.id = h.track_id"
    " WHERE h.user_id = :user_id"
    " ORDER BY h.occurred_at DESC, h.id DESC"
    " LIMIT :limit"
)


async def top_artists(
    db: Database, user_id: str, days: int, limit: int, *, now: str | None = None
) -> list[dict]:
    """``[{"name", "plays"}]`` — the user's most-played artists in the window."""
    _check_bounds(days=days, limit=limit)
    return await db.query(
        _TOP_ARTISTS,
        {"user_id": user_id, "cutoff": _cutoff(now or now_utc(), days), "limit": limit},
    )


async def top_albums(
    db: Database, user_id: str, days: int, limit: int, *, now: str | None = None
) -> list[dict]:
    """``[{"album", "artist", "plays"}]`` — grouped by ``(album, artist)``.

    The artist travels with the album because albums are not a unique key across
    artists (invariant 4: one row per provider item, no storage-level dedup);
    grouping on the pair keeps two artists' same-titled albums apart.
    """
    _check_bounds(days=days, limit=limit)
    return await db.query(
        _TOP_ALBUMS,
        {"user_id": user_id, "cutoff": _cutoff(now or now_utc(), days), "limit": limit},
    )


async def top_tracks(
    db: Database, user_id: str, days: int, limit: int, *, now: str | None = None
) -> list[dict]:
    """``[{"track_id", "title", "artist", "album", "plays"}]``.

    Grouped on ``h.track_id``, never on a projected name: ``title`` comes from
    ``media_title`` and is not unique across provider items, so two distinct
    tracks can share one (invariant 4). ``test_stats_api.py`` pins the clause and
    seeds a same-title pair so a ``GROUP BY t.title`` slip is caught.
    """
    _check_bounds(days=days, limit=limit)
    return await db.query(
        _TOP_TRACKS,
        {"user_id": user_id, "cutoff": _cutoff(now or now_utc(), days), "limit": limit},
    )


# D5's exclusion set: the resolved user's own ``play`` rows inside the window, as
# ids. ``DISTINCT`` because a heavily-played track has one row per play and the
# caller wants a set. ``kind = 'play'`` is the whole of the "skips are not plays"
# rule, and ``user_id = :user_id`` matches no NULL row (invariant 36's honest NULL)
# — which is D5's pin that an originless automation event ghosts nobody's surprises.
_RECENTLY_PLAYED = (
    "SELECT DISTINCT track_id FROM playback_history"
    " WHERE user_id = :user_id AND kind = 'play' AND occurred_at >= :cutoff"
)


async def recently_played_set(
    db: Database, user_id: str, days: int, *, now: str | None = None
) -> set[int]:
    """The ids the user has ``play`` rows for inside the last ``days``.

    Same closed-window rule as every sibling reader (``occurred_at >= cutoff``, so a
    row stamped exactly ``days`` before ``now`` IS in); ``test_surprise.py`` keeps
    the exactly-at-edge row. Returns a set because the caller subtracts it from the
    candidate list, and a set makes the exclusion one hash lookup per track instead
    of a scan per candidate.
    """
    _check_bounds(days=days)
    rows = await db.query(
        _RECENTLY_PLAYED, {"user_id": user_id, "cutoff": _cutoff(now or now_utc(), days)}
    )
    return {int(row["track_id"]) for row in rows}


async def recent(db: Database, user_id: str, limit: int) -> list[dict]:
    """Most-recent-first history with the track projection.

    ``occurred_at DESC`` then rowid DESC, so two rows stamped in the same
    microsecond still have one order (the newest write first) and a page never
    reshuffles between requests.
    """
    _check_bounds(limit=limit)
    return await db.query(_RECENT, {"user_id": user_id, "limit": limit})


# D4's one pass: the two windowed aggregates, the user's OWN rating joined
# (tracks.rating is never consulted — invariant 16's dead column), and the
# per-user max plays that normalizes the play term. The candidate domain is
# every ``tracks`` row, LEFT JOINed: D4's cold-start term is the point of
# listing unplayed, unrated tracks at all.
_AFFINITY_AGGREGATES = """
WITH user_plays AS (
    SELECT track_id, COUNT(*) AS plays, MAX(occurred_at) AS last_play
    FROM playback_history
    WHERE user_id = :user_id AND kind = 'play' AND occurred_at >= :cutoff
    GROUP BY track_id
),
user_skips AS (
    SELECT track_id, COUNT(*) AS skips
    FROM playback_history
    WHERE user_id = :user_id AND kind = 'skip' AND occurred_at >= :cutoff
    GROUP BY track_id
)
SELECT t.id AS track_id, t.title AS title, t.artist AS artist, t.album AS album,
       t.date_added AS date_added,
       COALESCE(p.plays, 0) AS plays,
       COALESCE(s.skips, 0) AS skips,
       p.last_play AS last_play,
       COALESCE(r.rating, 0) AS rating,
       (SELECT COALESCE(MAX(plays), 0) FROM user_plays) AS max_plays
FROM tracks AS t
LEFT JOIN user_plays AS p ON p.track_id = t.id
LEFT JOIN user_skips AS s ON s.track_id = t.id
LEFT JOIN user_ratings AS r ON r.track_id = t.id AND r.user_id = :user_id
ORDER BY t.id ASC
"""


def _affinity_terms(row: dict, now: str) -> tuple[dict[str, float], float]:
    """The five D4 terms and the frozen score for one aggregated row.

    The transcendental half of D4 (``log1p``/``exp``) is Python's, not SQL's:
    SQLite's math functions are a build option
    (``SQLITE_ENABLE_MATH_FUNCTIONS``) the app image must not silently depend
    on, and the aggregation is still exactly one SQL pass per request — which
    is what D4's "one SQL pass" buys (no stored score, no cache, fresh per
    request, per-user history bounded).
    """
    weight = AFFINITY_W
    plays = int(row["plays"])
    skips = int(row["skips"])
    max_plays = int(row["max_plays"])
    last_play = row["last_play"]
    components = {
        # unrated ⇒ 0, and never tracks.rating (invariant 16's dead column).
        "rating": int(row["rating"]) / 100.0,
        # per-user normalization keeps a light listener's taste visible; zero
        # plays for the whole user ⇒ the term is 0-weight, not a 0/0.
        "play": math.log1p(plays) / math.log1p(max_plays) if max_plays > 0 else 0.0,
        # never played (inside the window) ⇒ 0.
        "recency": (
            0.0
            if last_play is None
            else math.exp(-_age_days(last_play, now) / AFFINITY_RECENT_DECAY_DAYS)
        ),
        "recency_added": math.exp(-_age_days(row["date_added"], now) / AFFINITY_ADDED_DECAY_DAYS),
        "skip_ratio": skips / (1 + plays),
    }
    score = (
        weight["rating"] * components["rating"]
        + weight["play"] * components["play"]
        + weight["recency"] * components["recency"]
        + weight["recency_added"] * components["recency_added"]
        - weight["skip"] * components["skip_ratio"]
    )
    return components, score


async def affinity_rows(db: Database, user_id: str, limit: int, offset: int) -> list[dict]:
    """D4's affinity list: ``[{track_id, title, artist, album, score, components}]``.

    Ordered score DESC then ``track_id`` ASC — a total order (track ids are
    unique), so a page at any offset is exactly the slice of the same order and
    two requests over the same data cannot disagree. The order is decided here,
    not left to the caller, because paging determinism is a data-layer property.
    """
    _check_bounds(limit=limit, offset=offset)
    now = now_utc()
    rows = await db.query(
        _AFFINITY_AGGREGATES, {"user_id": user_id, "cutoff": _cutoff(now, AFFINITY_WINDOW_DAYS)}
    )
    scored: list[dict] = []
    for row in rows:
        components, score = _affinity_terms(row, now)
        scored.append(
            {
                "track_id": row["track_id"],
                "title": row["title"],
                "artist": row["artist"],
                "album": row["album"],
                "score": score,
                "components": components,
            }
        )
    scored.sort(key=lambda item: (-item["score"], item["track_id"]))
    return scored[offset : offset + limit]


__all__ = [
    "AFFINITY_ADDED_DECAY_DAYS",
    "AFFINITY_RECENT_DECAY_DAYS",
    "AFFINITY_W",
    "AFFINITY_WINDOW_DAYS",
    "KINDS",
    "SOURCES",
    "affinity_rows",
    "recent",
    "recently_played_set",
    "record",
    "top_albums",
    "top_artists",
    "top_tracks",
    "window_counts",
]
