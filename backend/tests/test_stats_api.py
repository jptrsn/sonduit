"""``/api/stats`` — summary, top-lists, history, affinity (unit 03, intent 9 D3/D4).

Every test cites the invariant or spec requirement it guards. The three routes
are self-only reads (invariant 7) that write nothing and never reach MA
(NFR-1), so the corpus is seeded through the sanctioned lazy-insert primitive
plus explicitly stamped rows — the frozen build step 1's "fixed timestamps via
stamped rows (invariant 16 format) so the formula is hand-computable".

The D4 pin is an INDEPENDENT pure-Python re-implementation written from the
spec TEXT (intent.md D4), aggregating the raw seeded rows with its own queries
— NOT from the SQL in ``app/db/history.py``. That is what gives the reviewer's
spec-vs-SQL check teeth: an implementation that misreads D4 (normalization
base, window filter, the subtracted term's weight) fails here while staying
self-consistent.

Harness: the shared ``client`` shape (temp-file SQLite, TestClient, mocked MA)
and ``test_subsonic_annotation.py``'s ``ma_app`` idiom (clear the startup
provider reconcile before asserting zero MA commands).
"""

import math
import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import app.db.history as history_module
from app.db import history
from app.db.database import now_utc as real_now_utc
from app.db.repositories import get_or_insert_track, set_user_rating
from app.db.users import DEFAULT_USER_ID
from app.main import create_app
from tests.ma_fixtures import MockMA

USER_A = "alice"
USER_B = "bob"

SUMMARY = "/api/stats/summary"
HISTORY = "/api/stats/history"
AFFINITY = "/api/stats/affinity"

INGRESS = {"X-Ingress-Path": "/api/sonduit"}

# invariant 16's stamp format, from the write side.
STAMP_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")

# The frozen clock (build step 1). Every fixture stamp is an offset from it and
# the ``seeded`` fixture pins the data layer's ``now_utc()`` to the same
# instant, so "a play exactly at the window edge" is literally exact rather than
# a race with the wall clock (the host's clock is hours away from NOW).
NOW = "2026-12-01T12:00:00.000000Z"
_STAMP = "%Y-%m-%dT%H:%M:%S.%fZ"


def stamp(*, days: int = 0, seconds: int = 0) -> str:
    """An invariant-16 stamp ``days``+``seconds`` before :data:`NOW`."""
    base = datetime.strptime(NOW, _STAMP).replace(tzinfo=UTC)
    return (base - timedelta(days=days, seconds=seconds)).strftime(_STAMP)


# --------------------------------------------------------------- the corpus

# (item, title, artist, album, date_added age in days). Track 6 is the
# NULL-artist/album arm; 7/8 are the affinity tie pair (identical in every
# dimension, so their order IS the track_id tie-break); 11 is bob's alone.
# Insertion order fixes the ids at 1..11, which the expected top-list orders
# below rely on.
_TRACKS = [
    ("t1", "Alpha One", "Ann", "Alpha", 5),
    ("t2", "Alpha Two", "Ann", "Alpha", 5),
    ("t3", "Beta One", "Bo", "Beta", 200),
    ("t4", "Cold Start", "Cy", "Gamma", 200),
    ("t5", "Delta One", "Di", "Delta", 200),
    ("t6", "Edge Case", None, None, 5),
    ("t7", "Tie One", "Zi", "Eta", 5),
    ("t8", "Tie Two", "Zi", "Eta", 5),
    ("t9", "Cy Solo", "Cy", "Gamma", 5),
    ("t10", "Yy Solo", "Yy", "Theta", 5),
    ("t11", "Bob Only", "Bo", "Beta", 200),
    # t12/t13 share an ALBUM NAME across two artists: the arm that proves
    # top_albums groups on the (album, artist) PAIR rather than on the name —
    # two albums called "Same" are two rows, and each keeps its own artist.
    ("t12", "Same A", "Ed", "Same", 5),
    ("t13", "Same B", "Fi", "Same", 5),
]

# (item, user_id|None, kind, source, age_days, age_seconds). The edge arms: t5
# straddles the 90-day affinity edge (exactly 90, and just outside), t6 the
# 30-day summary edge; t1's first two plays share one microsecond AND differ in
# no field but ``source``, so ``recent``'s rowid tie-break is observable rather
# than merely stable (the later write must be the first item).
_EVENTS = [
    ("t1", USER_A, "play", "telemetry", 1, 0),
    ("t1", USER_A, "play", "subsonic", 1, 0),
    ("t1", USER_A, "play", "telemetry", 2, 0),
    ("t1", USER_A, "play", "telemetry", 3, 0),
    ("t1", USER_A, "play", "telemetry", 4, 0),
    ("t1", USER_A, "skip", "telemetry", 2, 0),
    ("t2", USER_A, "play", "telemetry", 3, 0),
    ("t3", USER_A, "play", "telemetry", 5, 0),
    ("t3", USER_A, "play", "sync", 6, 0),
    ("t3", USER_A, "skip", "telemetry", 5, 0),
    ("t3", USER_A, "skip", "telemetry", 6, 0),
    ("t3", USER_A, "skip", "telemetry", 7, 0),
    ("t5", USER_A, "play", "telemetry", 90, 0),
    ("t5", USER_A, "play", "telemetry", 91, 0),
    ("t6", USER_A, "play", "telemetry", 30, 0),
    ("t6", USER_A, "play", "telemetry", 30, 1),
    ("t7", USER_A, "play", "telemetry", 10, 0),
    ("t8", USER_A, "play", "telemetry", 10, 0),
    ("t9", USER_A, "play", "telemetry", 8, 0),
    ("t10", USER_A, "play", "telemetry", 8, 0),
    ("t12", USER_A, "play", "telemetry", 12, 0),
    ("t13", USER_A, "play", "telemetry", 12, 0),
    ("t4", USER_B, "play", "telemetry", 2, 0),
    ("t11", USER_B, "play", "telemetry", 1, 0),
    ("t11", USER_B, "play", "telemetry", 2, 0),
    ("t11", USER_B, "play", "telemetry", 3, 0),
    ("t11", USER_B, "play", "telemetry", 4, 0),
    # The honest NULL (invariant 36): originless events that belong to nobody.
    ("t1", None, "play", "telemetry", 1, 0),
    ("t1", None, "skip", "telemetry", 1, 0),
    ("t4", None, "play", "telemetry", 1, 0),
    ("t11", None, "play", "telemetry", 1, 0),
]

# (item, user, rating). t1 is rated by BOTH users — the per-user join is the
# point. t3 carries an EXPLICIT 0 (distinguishable from unrated only by the
# row's existence); t11 is bob's 100 (the top of the scale).
_RATINGS = [("t1", USER_A, 80), ("t3", USER_A, 0), ("t1", USER_B, 55), ("t11", USER_B, 100)]

# The default user's own rows: "header absent ⇒ the default user's rows" is then
# a positive claim beside alice's and bob's present-but-not-returned data.
_DEFAULT_EVENTS = [("t2", "play", 2), ("t9", "skip", 2)]


@pytest.fixture()
def ma_app(tmp_path):
    """App on its own MockMA, with the startup reconcile's commands cleared."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as test_client:
        mock.requests.clear()
        yield test_client, mock


@pytest.fixture()
async def seeded(ma_app, monkeypatch):
    """The corpus above, on a frozen clock, with ``tracks.rating`` poisoned.

    ``date_added`` is moved to the fixture age by a direct UPDATE: invariant 3
    forbids the APP from rewriting it, and a fixture that needs a 200-day-old
    cold-start term cannot get one from ``get_or_insert_track`` (which stamps
    ``now_utc()``). Creation still goes through the sanctioned primitive, so the
    row shape is the real one.

    ``tracks.rating`` is then forced to 100 on track 4, which alice neither
    rates nor plays: D4 says the never-written column is NOT consulted, and the
    only way to prove a read ignores it is to put a value there that no user
    rating has.

    The clock is pinned to :data:`NOW` so every window edge in the corpus is
    exact; a test that needs the real clock restores it explicitly.
    """
    client, mock = ma_app
    db = client.app.state.db
    ids: dict[str, int] = {}
    for index, (item, title, artist, album, age_days) in enumerate(_TRACKS, start=1):
        fields = {"title": title}
        if artist is not None:
            fields["artist"] = artist
            fields["album"] = album
        row, created = await get_or_insert_track(db, "local", item, fields)
        assert created is True and row["id"] == index, "the expected orders below fix the ids"
        ids[item] = row["id"]
        await db.execute(
            "UPDATE tracks SET date_added = ? WHERE id = ?", (stamp(days=age_days), row["id"])
        )
    for item, user_id, kind, source, days, seconds in _EVENTS:
        await db.execute(
            "INSERT INTO playback_history (user_id, track_id, kind, source, occurred_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, ids[item], kind, source, stamp(days=days, seconds=seconds)),
        )
    for item, user, rating in _RATINGS:
        await set_user_rating(db, ids[item], user, rating)
    for item, kind, days in _DEFAULT_EVENTS:
        await db.execute(
            "INSERT INTO playback_history (user_id, track_id, kind, source, occurred_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (DEFAULT_USER_ID, ids[item], kind, "telemetry", stamp(days=days)),
        )
    dead = await db.scalar("SELECT rating FROM tracks WHERE id = ?", (ids["t4"],))
    assert dead == 0, "control: the dead column is unwritten before the poison"
    await db.execute("UPDATE tracks SET rating = 100 WHERE id = ?", (ids["t4"],))
    monkeypatch.setattr(history_module, "now_utc", lambda: NOW)
    return client, mock, ids


def _get(client, path, user=None, headers=None, **params):
    sent = dict(headers or {})
    if user is not None:
        sent["X-Remote-User-Id"] = user
    return client.get(path, params=params, headers=sent)


async def _explode(*args, **kwargs):
    raise ValueError("handler-absence canary")


def _spy_on(monkeypatch, names, seen):
    """Wrap the named ``history`` helpers so a test can see the ARGUMENTS the
    route passed. A clamp is otherwise unobservable: the response for
    ``limit=5000`` is identical to the one for ``limit=200`` either way."""
    for name in names:
        real = getattr(history_module, name)

        def spy(*args, _name=name, _real=real, **kwargs):
            seen[_name] = args
            return _real(*args, **kwargs)

        monkeypatch.setattr(history_module, name, spy)


# ===========================================================================
# The frozen constants (criterion 1: retuning stays a one-place edit)
# ===========================================================================


def test_affinity_constants_are_the_frozen_table():
    """D4's table verbatim — including the KEY NAMES the 2026-12-01 ratification
    settled: ``AFFINITY_W`` keys name the WEIGHTS (``"play"``/``"skip"``), not
    D4's term names. This dict equality is the pin that stops a "clarifying"
    rename to ``play_norm``/``skip_ratio``, which would also silently break the
    frozen ``components`` keys the SPA renders."""
    assert history.AFFINITY_W == {
        "rating": 0.45,
        "play": 0.30,
        "recency": 0.15,
        "recency_added": 0.10,
        "skip": 0.10,
    }
    assert history.AFFINITY_WINDOW_DAYS == 90
    assert history.AFFINITY_RECENT_DECAY_DAYS == 30
    assert history.AFFINITY_ADDED_DECAY_DAYS == 60


def test_history_exports_the_write_and_read_surface():
    """The positive pin that replaces unit-01's anti-premature-read guard
    (which asserted the ABSENCE of exactly the reads this unit ships and was
    written to die with it). The write surface must stay exported too: invariant
    36's one-writer-module fact and U2's ``history.record`` callers rely on it."""
    assert sorted(history.__all__) == [
        "AFFINITY_ADDED_DECAY_DAYS",
        "AFFINITY_RECENT_DECAY_DAYS",
        "AFFINITY_W",
        "AFFINITY_WINDOW_DAYS",
        "KINDS",
        "SOURCES",
        "affinity_rows",
        "recent",
        "record",
        "top_albums",
        "top_artists",
        "top_tracks",
        "window_counts",
    ]
    for name in history.__all__:
        assert hasattr(history_module, name), name


async def test_read_helpers_refuse_out_of_range_bounds(db):
    """The data layer's own guard (``app/db/repositories.py``'s limit/offset
    precedent): a negative ``LIMIT`` is SQLite's "no limit" and ``days <= 0`` an
    accidentally-empty window, so a caller's arithmetic slip must raise rather
    than answer a plausible-looking 200. ``app/api/stats.py`` clamps every
    request into range first, which is what makes these unreachable from HTTP —
    pinned separately by the clamp matrix."""
    with pytest.raises(ValueError, match="days"):
        await history.window_counts(db, "u", 0)
    for helper in (history.top_artists, history.top_albums, history.top_tracks):
        with pytest.raises(ValueError, match="days"):
            await helper(db, "u", 0, 10)
        with pytest.raises(ValueError, match="limit"):
            await helper(db, "u", 30, 0)
    with pytest.raises(ValueError, match="limit"):
        await history.recent(db, "u", 0)
    with pytest.raises(ValueError, match="limit"):
        await history.affinity_rows(db, "u", 0, 0)
    with pytest.raises(ValueError, match="offset"):
        await history.affinity_rows(db, "u", 10, -1)
    assert await db.query("SELECT * FROM playback_history") == []


# ===========================================================================
# Build step 2: summary + the three top-lists
# ===========================================================================


async def test_summary_counts_and_top_lists(seeded):
    """D3's summary object at the defaults, every number derived by hand from the
    corpus: alice has 13 plays and 4 skips in the 30-day window (t6's boundary
    pair contributes its exactly-at-edge row only), and the ties (Bo/Zi at 2,
    Cy/Yy/Ed/Fi at 1) are what give the ``name ASC`` tie-break teeth. The NULL-artist
    track 6 is absent from both name lists yet still ranks in ``top_tracks``,
    which keeps D3's nullable ``artist?``/``album?`` honest. ``track_id ASC`` is
    the second tie-break in ``top_tracks`` (ids 2, 6, 7, 8, 9, 10 all at 1 play).
    """
    client, _, ids = seeded
    body = _get(client, SUMMARY, USER_A).json()
    assert set(body) == {
        "window_days",
        "plays",
        "skips",
        "top_artists",
        "top_albums",
        "top_tracks",
    }
    assert body["window_days"] == 30
    assert body["plays"] == 15
    assert body["skips"] == 4
    assert body["top_artists"] == [
        {"name": "Ann", "plays": 6},
        {"name": "Bo", "plays": 2},
        {"name": "Zi", "plays": 2},
        {"name": "Cy", "plays": 1},
        {"name": "Ed", "plays": 1},
        {"name": "Fi", "plays": 1},
        {"name": "Yy", "plays": 1},
    ]
    assert body["top_albums"] == [
        {"album": "Alpha", "artist": "Ann", "plays": 6},
        {"album": "Beta", "artist": "Bo", "plays": 2},
        {"album": "Eta", "artist": "Zi", "plays": 2},
        {"album": "Gamma", "artist": "Cy", "plays": 1},
        {"album": "Same", "artist": "Ed", "plays": 1},
        {"album": "Same", "artist": "Fi", "plays": 1},
        {"album": "Theta", "artist": "Yy", "plays": 1},
    ]

    def _tt(item, title, artist, album, plays):
        return {
            "track_id": ids[item],
            "title": title,
            "artist": artist,
            "album": album,
            "plays": plays,
        }

    assert body["top_tracks"] == [
        _tt("t1", "Alpha One", "Ann", "Alpha", 5),
        _tt("t3", "Beta One", "Bo", "Beta", 2),
        _tt("t2", "Alpha Two", "Ann", "Alpha", 1),
        _tt("t6", "Edge Case", None, None, 1),
        _tt("t7", "Tie One", "Zi", "Eta", 1),
        _tt("t8", "Tie Two", "Zi", "Eta", 1),
        _tt("t9", "Cy Solo", "Cy", "Gamma", 1),
        _tt("t10", "Yy Solo", "Yy", "Theta", 1),
        _tt("t12", "Same A", "Ed", "Same", 1),
        _tt("t13", "Same B", "Fi", "Same", 1),
    ]


async def test_summary_days_window_edge_is_inclusive(seeded):
    """The documented inclusive rule, pinned from BOTH sides: the window is closed
    at its near edge, so a play stamped exactly ``days`` before now is IN and one
    second older is OUT. Track 6 carries the pair, so the boundary arm reads 1 —
    a ``>`` where ``>=`` belongs reads 0, and an ignored edge reads 2. At 29 days
    both fall out and the counts drop by exactly one.
    """
    client, _, ids = seeded
    body = _get(client, SUMMARY, USER_A, days=30).json()
    assert [t for t in body["top_tracks"] if t["track_id"] == ids["t6"]] == [
        {"track_id": ids["t6"], "title": "Edge Case", "artist": None, "album": None, "plays": 1}
    ]
    assert body["plays"] == 15
    narrow = _get(client, SUMMARY, USER_A, days=29).json()
    assert [t for t in narrow["top_tracks"] if t["track_id"] == ids["t6"]] == []
    assert narrow["plays"] == 14


async def test_summary_wider_window_reaches_the_old_rows(seeded):
    """The window is a window, not a default: at 365 days track 5's two plays (90
    and 91 days back) and t6's second row all enter. This is also the arm that
    separates the request's ``days`` from the 90-day affinity window — they are
    independent constants."""
    client, _, ids = seeded
    body = _get(client, SUMMARY, USER_A, days=365).json()
    assert body["window_days"] == 365
    assert body["plays"] == 18
    assert {"name": "Di", "plays": 2} in body["top_artists"]
    assert next(t for t in body["top_tracks"] if t["track_id"] == ids["t5"])["plays"] == 2


async def test_summary_limit_truncates_the_lists_not_the_counts(seeded):
    """``limit`` is the top-N of all three lists at once; the counts stay the whole
    window (and skips never inflate a ranking: the 3-skip track 3 ranks on its 2
    plays alone)."""
    client, _, ids = seeded
    body = _get(client, SUMMARY, USER_A, limit=2).json()
    assert [a["name"] for a in body["top_artists"]] == ["Ann", "Bo"]
    assert [a["album"] for a in body["top_albums"]] == ["Alpha", "Beta"]
    assert [t["track_id"] for t in body["top_tracks"]] == [ids["t1"], ids["t3"]]
    assert body["plays"] == 15 and body["skips"] == 4


async def test_summary_counts_rows_the_writer_stamped(seeded, monkeypatch):
    """Two-claim control for every stamped-row test above: the read path also sees
    what ``record()`` WRITES. The clock is restored to the real ``now_utc()`` for
    this write, so the row's stamp is genuinely live (not a fixture INSERT) and
    still moves the count and appears in the history list."""
    client, _, ids = seeded
    monkeypatch.setattr(history_module, "now_utc", real_now_utc)
    before = _get(client, SUMMARY, USER_A).json()["plays"]
    await history.record(client.app.state.db, USER_A, ids["t4"], "play", "telemetry")
    assert _get(client, SUMMARY, USER_A).json()["plays"] == before + 1
    items = _get(client, HISTORY, USER_A, limit=200).json()
    fresh = [i for i in items if i["track_id"] == ids["t4"] and i["kind"] == "play"]
    assert len(fresh) == 1, "a row written by record() is invisible to the read path"
    assert fresh[0]["source"] == "telemetry"
    assert fresh[0]["title"] == "Cold Start"
    assert STAMP_SHAPE.match(fresh[0]["occurred_at"]), fresh[0]["occurred_at"]


# ===========================================================================
# Build step 2/4: /history — bare array, most-recent-first, track projection
# ===========================================================================


async def test_history_is_a_bare_array_most_recent_first(seeded):
    """D3's history shape: a BARE JSON array (not an ``{"items": …}`` envelope),
    most-recent-first, each item exactly the seven frozen keys, carrying the track
    projection plus the event's own kind/source. All three writers appear."""
    client, _, ids = seeded
    body = _get(client, HISTORY, USER_A, limit=200).json()
    assert isinstance(body, list)
    assert len(body) == 22, "alice's 22 rows — none of bob's 5 or NULL's 4"
    keys = {"track_id", "title", "artist", "album", "kind", "source", "occurred_at"}
    assert all(set(item) == keys for item in body)
    stamps = [item["occurred_at"] for item in body]
    assert stamps == sorted(stamps, reverse=True), "most-recent-first"
    assert body[0]["track_id"] == ids["t1"]
    assert body[-1]["track_id"] == ids["t5"], "the 91-day play is the oldest row"
    assert {item["source"] for item in body} == {"telemetry", "subsonic", "sync"}


async def test_history_same_stamp_order_is_stable(seeded):
    """Two rows share one microsecond (the paired t1 plays), so ordering needs a
    second key: the later write first, and byte-identical output across calls — a
    page that reshuffles between requests cannot be paged at all."""
    client, _, _ = seeded
    first = _get(client, HISTORY, USER_A, limit=200).json()
    assert first == _get(client, HISTORY, USER_A, limit=200).json()
    tied = [i for i, item in enumerate(first) if item["occurred_at"] == stamp(days=1)]
    assert tied == [0, 1], "the corpus really contains a same-stamp pair, at the top"
    assert first[0]["source"] == "subsonic", "the later-written row is not the first item"
    assert first[1]["source"] == "telemetry"
    assert first[0]["track_id"] == first[1]["track_id"]
    ids_written = [
        row["id"]
        for row in await client.app.state.db.query(
            # ``id`` is the table's INTEGER PRIMARY KEY, i.e. its rowid: the
            # write order the read's tie-break must mirror.
            "SELECT id FROM playback_history WHERE user_id = ? AND occurred_at = ? ORDER BY id",
            (USER_A, stamp(days=1)),
        )
    ]
    assert len(ids_written) == 2 and ids_written[1] > ids_written[0]


async def test_history_limit_is_the_newest_n(seeded):
    """``limit`` severs the tail, not an arbitrary slice."""
    client, _, _ = seeded
    full = _get(client, HISTORY, USER_A, limit=200).json()
    assert _get(client, HISTORY, USER_A, limit=3).json() == full[:3]


# ===========================================================================
# Build step 3: affinity — the frozen formula vs an independent implementation
# ===========================================================================


def _reference_affinity(rows, ratings, tracks, user, window_days, now):
    """D4 re-implemented from the spec TEXT, aggregating the raw rows in Python.

    Deliberately not derived from ``app/db/history.py``'s SQL: the window filter,
    the per-user ``max_plays`` normalization, the exclusion of the never-written
    ``tracks.rating``, and the subtracted skip term each come from intent D4's own
    wording, so the assertion compares two readings of the spec rather than the
    code against itself.
    """
    base = datetime.strptime(now, _STAMP).replace(tzinfo=UTC)
    cutoff_s = (base - timedelta(days=window_days)).strftime(_STAMP)

    def age_days(value):
        moment = datetime.strptime(value, _STAMP).replace(tzinfo=UTC)
        return (base - moment).total_seconds() / 86400.0

    plays: dict[int, list[str]] = {}
    skips: dict[int, int] = {}
    for row in rows:
        if row["user_id"] != user or row["occurred_at"] < cutoff_s:
            continue  # NULL never equals a user; the window is closed at the near edge
        if row["kind"] == "play":
            plays.setdefault(row["track_id"], []).append(row["occurred_at"])
        elif row["kind"] == "skip":
            skips[row["track_id"]] = skips.get(row["track_id"], 0) + 1

    max_plays = max((len(seen) for seen in plays.values()), default=0)
    out: dict[int, tuple[dict[str, float], float]] = {}
    for track_id, track in tracks.items():
        seen = plays.get(track_id, [])
        count = len(seen)
        own = ratings.get((track_id, user))
        components = {
            "rating": (own or 0) / 100.0,
            "play": (math.log1p(count) / math.log1p(max_plays)) if max_plays else 0.0,
            "recency": 0.0 if not seen else math.exp(-age_days(max(seen)) / 30),
            "recency_added": math.exp(-age_days(track["date_added"]) / 60),
            "skip_ratio": skips.get(track_id, 0) / (1 + count),
        }
        score = (
            0.45 * components["rating"]
            + 0.30 * components["play"]
            + 0.15 * components["recency"]
            + 0.10 * components["recency_added"]
            - 0.10 * components["skip_ratio"]
        )
        out[track_id] = (components, score)
    return out


async def _raw(client):
    db = client.app.state.db
    rows = await db.query("SELECT user_id, track_id, kind, occurred_at FROM playback_history")
    rating_rows = await db.query("SELECT track_id, user_id, rating FROM user_ratings")
    # NOTE: no tracks.rating selected — the reference must not be ABLE to read it.
    tracks = {
        row["id"]: row
        for row in await db.query("SELECT id, title, artist, album, date_added FROM tracks")
    }
    ratings = {(r["track_id"], r["user_id"]): r["rating"] for r in rating_rows}
    return rows, ratings, tracks


@pytest.mark.parametrize("user", [USER_A, USER_B])
async def test_affinity_matches_the_independent_reimplementation(seeded, user):
    """The formula pin: every seeded track, for both users, to 1e-9 on all five
    components AND the score. Exercises the arms the corpus was built for —
    rated 80/55/100, explicitly-zero-rated, unrated; never-played; skip-heavy;
    the 90-day edge; the poisoned ``tracks.rating``; each user's own
    ``max_plays``; and the NULL-user rows (the reference sees them in ``rows``
    and must still exclude them, or every play term drifts)."""
    client, _, _ = seeded
    rows, ratings, tracks = await _raw(client)
    expected = _reference_affinity(rows, ratings, tracks, user, history.AFFINITY_WINDOW_DAYS, NOW)
    body = _get(client, AFFINITY, user, limit=200).json()
    assert len(body) == len(_TRACKS), "every tracks row is a candidate (D4's cold-start domain)"
    for item in body:
        components, score = expected[item["track_id"]]
        assert set(item["components"]) == {
            "rating",
            "play",
            "recency",
            "recency_added",
            "skip_ratio",
        }
        assert item["score"] == pytest.approx(score, abs=1e-9), item
        for key, value in components.items():
            got = item["components"][key]
            assert got == pytest.approx(value, abs=1e-9), (item["track_id"], key)


async def test_affinity_cold_start_term_is_hand_computable(seeded):
    """A literal-arithmetic pin for the simplest case, so the re-implementation
    above is not the only thing the formula is measured against: track 4 is
    unrated and never played by alice, so its score is exactly
    ``0.10 * exp(-200/60)`` — the cold-start float D4 promises a new row. The
    poisoned ``tracks.rating = 100`` on this very track contributes nothing."""
    client, _, ids = seeded
    body = _get(client, AFFINITY, USER_A, limit=200).json()
    cold = next(item for item in body if item["track_id"] == ids["t4"])
    assert cold["title"] == "Cold Start"
    assert cold["components"]["rating"] == 0.0, "tracks.rating was consulted"
    assert cold["components"]["play"] == 0.0
    assert cold["components"]["recency"] == 0.0
    assert cold["components"]["skip_ratio"] == 0.0
    assert cold["score"] == pytest.approx(0.10 * math.exp(-200.0 / 60.0), abs=1e-12)


async def test_affinity_uses_the_users_own_rating_and_own_max_plays(seeded):
    """Per-user twice over. The rating join: track 1 is rated 80 by alice and 55
    by bob, so the SAME track carries 0.8 and 0.55 — never the other user's
    number and never an average. The normalization: track 1 is alice's
    max-played track (5 plays ⇒ exactly 1.0) while bob's own maximum is his 4
    plays of track 11, and bob has no plays of track 1 at all."""
    client, _, ids = seeded
    alice = {i["track_id"]: i for i in _get(client, AFFINITY, USER_A, limit=200).json()}
    bob = {i["track_id"]: i for i in _get(client, AFFINITY, USER_B, limit=200).json()}
    assert alice[ids["t1"]]["components"]["rating"] == pytest.approx(0.8)
    assert bob[ids["t1"]]["components"]["rating"] == pytest.approx(0.55)
    assert alice[ids["t1"]]["components"]["play"] == pytest.approx(1.0)
    assert bob[ids["t1"]]["components"]["play"] == pytest.approx(0.0)
    assert bob[ids["t11"]]["components"]["play"] == pytest.approx(1.0)
    assert bob[ids["t11"]]["components"]["rating"] == pytest.approx(1.0)
    assert alice[ids["t11"]]["components"]["rating"] == 0.0


async def test_affinity_window_edge_and_skip_penalty(seeded):
    """The 90-day window is inclusive at its near edge (track 5's play stamped
    exactly 90 days back counts, the 91-day one does not ⇒ 1 window play, not 0
    and not 2), and skips bite at full weight: track 3 is 2 plays / 3 skips ⇒
    ``skip_ratio`` 1.0 ⇒ the whole −0.10 term."""
    client, _, ids = seeded
    body = {i["track_id"]: i for i in _get(client, AFFINITY, USER_A, limit=200).json()}
    assert body[ids["t3"]]["components"]["skip_ratio"] == pytest.approx(1.0)
    assert body[ids["t5"]]["components"]["skip_ratio"] == 0.0
    assert body[ids["t5"]]["components"]["play"] == pytest.approx(math.log1p(1) / math.log1p(5))
    assert body[ids["t3"]]["components"]["play"] == pytest.approx(math.log1p(2) / math.log1p(5))


async def test_affinity_null_user_rows_shift_nobody(seeded):
    """D3's NULL pin in its strongest form: MORE honest-NULL plays and skips
    change no user's summary, history, or affinity components — not even
    ``max_plays``, which would move every play term at once. Then the control:
    the identical INSERT with a real user DOES change them, so the comparison
    above is not vacuous."""
    client, _, ids = seeded
    db = client.app.state.db

    def snapshot():
        return {
            user: {
                "summary": _get(client, SUMMARY, user).json(),
                "history": _get(client, HISTORY, user, limit=200).json(),
                "affinity": _get(client, AFFINITY, user, limit=200).json(),
            }
            for user in (USER_A, USER_B, DEFAULT_USER_ID)
        }

    before = snapshot()
    for item, kind in (("t1", "play"), ("t1", "skip"), ("t11", "play"), ("t9", "skip")):
        await db.execute(
            "INSERT INTO playback_history (user_id, track_id, kind, source, occurred_at)"
            " VALUES (NULL, ?, ?, 'telemetry', ?)",
            (ids[item], kind, stamp(days=1)),
        )
    assert snapshot() == before, "NULL-user rows became visible to a real user"
    await db.execute(
        "INSERT INTO playback_history (user_id, track_id, kind, source, occurred_at)"
        " VALUES (?, ?, 'play', 'telemetry', ?)",
        (USER_A, ids["t9"], stamp(days=1)),
    )
    assert snapshot() != before, "the harness cannot see a non-NULL row either"


async def test_affinity_order_is_total_and_pages_are_slices(seeded):
    """score DESC then ``track_id`` ASC is a TOTAL order (ids are unique), so an
    offset page is exactly the slice of that order and two requests cannot
    disagree about position N. Tracks 7/8 are the tie pair — identical scores, so
    their order IS the track_id tie-break."""
    client, _, ids = seeded
    full = _get(client, AFFINITY, USER_A, limit=200).json()
    scores = [i["score"] for i in full]
    assert scores == sorted(scores, reverse=True)
    assert len({i["track_id"] for i in full}) == len(full)
    tie = [i for i in full if i["track_id"] in (ids["t7"], ids["t8"])]
    assert len(tie) == 2 and tie[0]["score"] == pytest.approx(tie[1]["score"], abs=1e-15)
    assert [i["track_id"] for i in tie] == [ids["t7"], ids["t8"]], "tie-break is track_id ASC"
    assert _get(client, AFFINITY, USER_A, limit=3, offset=0).json() == full[0:3]
    assert _get(client, AFFINITY, USER_A, limit=3, offset=3).json() == full[3:6]
    assert _get(client, AFFINITY, USER_A, limit=4, offset=1).json() == full[1:5]
    assert _get(client, AFFINITY, USER_A, limit=200, offset=9).json() == full[9:]
    assert _get(client, AFFINITY, USER_A, limit=5, offset=len(full)).json() == []


async def test_affinity_projection_and_item_shape(seeded):
    """The frozen item shape: exactly these six keys with the components dict
    nested inside, and the projection from ``tracks`` (nullable artist/album
    travel as nulls, exactly as D3's ``artist?``/``album?`` allows)."""
    client, _, ids = seeded
    body = _get(client, AFFINITY, USER_A, limit=200).json()
    assert all(
        set(item) == {"track_id", "title", "artist", "album", "score", "components"}
        for item in body
    )
    edge = next(i for i in body if i["track_id"] == ids["t6"])
    assert edge["title"] == "Edge Case" and edge["artist"] is None and edge["album"] is None


# ===========================================================================
# Build step 4: isolation + identity (invariant 7)
# ===========================================================================


async def test_users_cannot_see_each_other_on_any_endpoint(seeded):
    """Invariant 7's self-only rule across all three routes: each user sees only
    their own rows. Affinity lists EVERY track (D4's cold-start domain), so
    isolation there is about VALUES — a foreign track is 0-weight for you, never
    credited with the other user's plays or rating."""
    client, _, ids = seeded
    alice = _get(client, SUMMARY, USER_A).json()
    bob = _get(client, SUMMARY, USER_B).json()
    assert (alice["plays"], alice["skips"]) == (15, 4)
    assert (bob["plays"], bob["skips"]) == (5, 0)
    assert [a["name"] for a in bob["top_artists"]] == ["Bo", "Cy"]
    assert all(a["name"] != "Yy" for a in bob["top_artists"]), "alice's artist leaked to bob"
    assert [a["album"] for a in bob["top_albums"]] == ["Beta", "Gamma"]
    assert {t["track_id"] for t in bob["top_tracks"]} == {ids["t4"], ids["t11"]}
    alice_history = {i["track_id"] for i in _get(client, HISTORY, USER_A, limit=200).json()}
    assert ids["t11"] not in alice_history, "bob's track leaked into alice's history"
    assert {i["track_id"] for i in _get(client, HISTORY, USER_B, limit=200).json()} == {
        ids["t4"],
        ids["t11"],
    }
    bob_aff = {i["track_id"]: i for i in _get(client, AFFINITY, USER_B, limit=200).json()}
    alice_aff = {i["track_id"]: i for i in _get(client, AFFINITY, USER_A, limit=200).json()}
    assert bob_aff[ids["t1"]]["components"]["play"] == 0.0, "alice's plays credited to bob"
    assert bob_aff[ids["t10"]]["components"]["rating"] == 0.0
    assert alice_aff[ids["t11"]]["components"]["play"] == 0.0
    assert bob_aff[ids["t11"]]["components"]["play"] == pytest.approx(1.0)


@pytest.mark.parametrize("path", [SUMMARY, HISTORY, AFFINITY])
async def test_a_query_parameter_cannot_claim_identity(seeded, path):
    """Invariant 7's resolution is the ONLY identity source: a ``user`` query
    param naming somebody else changes nothing, and is not even a 422 (it is
    simply not a parameter of these routes). Without this pin, reading identity
    from a query param — the shape ``app/sync`` explicitly forbids for its own
    surface (invariant 33) — would survive the whole suite."""
    client, _, _ = seeded
    own = _get(client, path, USER_A, limit=50).json()
    response = client.get(
        path,
        params={"limit": 50, "user": USER_B, "user_id": USER_B, "username": USER_B},
        headers={"X-Remote-User-Id": USER_A},
    )
    assert response.status_code == 200
    assert response.json() == own, "a query parameter moved the resolved identity"


async def test_missing_header_resolves_to_the_default_user(seeded):
    """Invariant 7's degradation arm: no identity header ⇒ the default user's
    rows — and specifically NOT alice's, bob's, or the NULL rows'. A blank header
    resolves the same way (``resolve_user_id``'s documented arm)."""
    client, _, ids = seeded
    summary = _get(client, SUMMARY).json()
    assert summary["window_days"] == 30
    assert (summary["plays"], summary["skips"]) == (1, 1)
    assert [a["name"] for a in summary["top_artists"]] == ["Ann"]
    assert [(i["track_id"], i["kind"]) for i in _get(client, HISTORY, limit=200).json()] == [
        (ids["t9"], "skip"),
        (ids["t2"], "play"),
    ]
    blank = _get(client, SUMMARY, headers={"X-Remote-User-Id": "   "}).json()
    assert blank == summary, "a blank header must resolve to the default user too"


# ===========================================================================
# Build step 5: zero MA, byte-identity, duality, invariant 23, clamp matrix
# ===========================================================================


async def test_all_three_endpoints_are_ma_silent(seeded):
    """NFR-1: the whole stats surface is reads over the local DB. The control (the
    same client CAN call MA and the recorder sees it) is what makes the empty list
    a claim rather than a broken recorder."""
    client, mock, _ = seeded
    for path in (SUMMARY, HISTORY, AFFINITY):
        assert _get(client, path, USER_A).status_code == 200
    assert mock.requests == [], [body for _, body in mock.requests]
    await client.app.state.ma.list_providers()
    assert mock.requests, "control: the recorder does record MA commands"


async def test_all_three_endpoints_write_nothing(seeded):
    """Criterion: stats READS write nothing — a full-DB dump before and after all
    three routes, for two users, is byte-identical (invariant 2's byte-compare
    shape, over every table in the file)."""
    client, _, _ = seeded
    tables = (
        "tracks",
        "user_ratings",
        "playlists",
        "playlist_items",
        "provider_config",
        "user_provider_priority",
        "subsonic_credentials",
        "file_sync_meta",
        "sync_scrobble_events",
        "playback_history",
        "schema_version",
    )

    async def dump():
        return {
            table: await client.app.state.db.query(f"SELECT rowid, * FROM {table} ORDER BY rowid")
            for table in tables
        }

    before = await dump()
    assert sum(len(rows) for rows in before.values()) > 40, "the dump must not be vacuous"
    for path in (SUMMARY, HISTORY, AFFINITY):
        assert _get(client, path, USER_A, limit=50).status_code == 200
        assert _get(client, path, USER_B, limit=50).status_code == 200
    assert await dump() == before


async def test_every_endpoint_serves_bare_and_under_ingress_prefix(seeded):
    """Invariants 10/14 duality: each route answers at the bare path AND under an
    ``X-Ingress-Path`` prefix, byte-identically (the middleware strips before
    routing, so there is no per-route prefix logic to drift)."""
    client, _, _ = seeded
    for path in (SUMMARY, HISTORY, AFFINITY):
        for params in ({}, {"limit": 3}, {"days": 90, "limit": 7, "offset": 2}):
            bare = _get(client, path, USER_A, **params)
            prefixed = _get(client, f"/api/sonduit{path}", USER_A, headers=INGRESS, **params)
            assert bare.status_code == prefixed.status_code == 200, (path, params)
            assert bare.json() == prefixed.json(), (path, params)


def test_segment_aware_prefix_does_not_shadow_the_routes(client):
    """The known-absent arm (AGENTS.md's negative-result rule; the duality test
    above is the known-present half): a prefix that merely shares a stem must not
    resolve, and the same request without the header is a plain 404 too."""
    assert client.get("/api/sonduit-extra/api/stats/summary", headers=INGRESS).status_code == 404
    assert client.get("/api/sonduit/api/stats/summary", headers=INGRESS).status_code == 200


def test_unknown_stats_route_is_a_404(client):
    assert client.get("/api/stats/nope").status_code == 404


@pytest.mark.parametrize("path", [SUMMARY, HISTORY, AFFINITY])
async def test_unhandled_fault_in_a_route_still_500s(seeded, monkeypatch, path):
    """Invariant 23's canary, this time as an ABSENCE pin: the stats surface
    registers NO exception handler, so a ``ValueError`` raised inside a route is
    still a 500 rather than a rewritten 4xx. Add an app-level
    ``ValueError``/``ValidationError`` handler for convenience and this fails —
    which is the point (playlist-engine F1). Control first: unpatched, the same
    route answers 200."""
    client, _, _ = seeded
    assert _get(client, path, USER_A).status_code == 200
    monkeypatch.setattr(history_module, "recent", _explode)
    monkeypatch.setattr(history_module, "window_counts", _explode)
    monkeypatch.setattr(history_module, "affinity_rows", _explode)
    client._transport.raise_server_exceptions = False
    assert _get(client, path, USER_A).status_code == 500


@pytest.mark.parametrize(
    ("path", "params", "expected"),
    [
        (SUMMARY, {"days": 0, "limit": 0}, {"days": 1, "limit": 1}),
        (SUMMARY, {"days": 366, "limit": 51}, {"days": 365, "limit": 50}),
        (SUMMARY, {"days": -10, "limit": -3}, {"days": 1, "limit": 1}),
        (HISTORY, {"limit": 0}, {"limit": 1}),
        (HISTORY, {"limit": 5000}, {"limit": 200}),
        (AFFINITY, {"limit": 0}, {"limit": 1}),
        (AFFINITY, {"limit": 9999}, {"limit": 200}),
    ],
)
async def test_out_of_range_params_are_clamped_not_refused(
    seeded, monkeypatch, path, params, expected
):
    """The contract says CLAMP, so out-of-range answers 200 with the clamped
    window. The assertion captures what the DATA LAYER was asked for, the only
    way to see a clamp happen; the helpers are wrapped, not replaced, so the
    request still runs end to end."""
    client, _, _ = seeded
    seen: dict[str, tuple] = {}
    _spy_on(monkeypatch, ("window_counts", "top_artists", "top_albums", "top_tracks"), seen)
    _spy_on(monkeypatch, ("recent", "affinity_rows"), seen)
    response = _get(client, path, USER_A, **params)
    assert response.status_code == 200, response.text
    if "days" in expected:
        assert seen["window_counts"][2] == expected["days"]
        for name in ("top_artists", "top_albums", "top_tracks"):
            assert seen[name][2] == expected["days"], name
            assert seen[name][3] == expected["limit"], name
    else:
        key = "recent" if path == HISTORY else "affinity_rows"
        assert seen[key][2] == expected["limit"], key


@pytest.mark.parametrize(
    ("path", "params"),
    [
        (SUMMARY, {"days": "abc"}),
        (SUMMARY, {"days": "30.5"}),
        (SUMMARY, {"days": "true"}),
        (SUMMARY, {"limit": "abc"}),
        (SUMMARY, {"limit": "1e3"}),
        (HISTORY, {"limit": "abc"}),
        (AFFINITY, {"limit": "abc"}),
        (AFFINITY, {"offset": "abc"}),
        (AFFINITY, {"offset": -1}),
        (AFFINITY, {"offset": -999}),
    ],
)
async def test_malformed_and_negative_params_answer_the_standard_422(seeded, path, params):
    """The other half of the standard model: a value that is not an integer at all
    is the client's error, and a negative page has no honest clamped reading — so
    both stay FastAPI's own 422 body, NOT the ``{"error": …}`` shape (there is no
    app-level handler to produce one, per invariant 23)."""
    client, _, _ = seeded
    response = _get(client, path, USER_A, **params)
    assert response.status_code == 422, (path, params, response.text)
    assert "detail" in response.json()
    assert "error" not in response.json()


async def test_defaults_are_the_frozen_ones(seeded, monkeypatch):
    """The documented defaults — ``days=30``, summary ``limit=10``, the two list
    ``limit``s 50, ``offset`` 0 — captured at the data layer, so a changed default
    is loud rather than a silently different panel."""
    client, _, _ = seeded
    seen: dict[str, tuple] = {}
    _spy_on(monkeypatch, ("window_counts", "top_tracks", "recent", "affinity_rows"), seen)
    assert _get(client, SUMMARY, USER_A).status_code == 200
    assert _get(client, HISTORY, USER_A).status_code == 200
    assert _get(client, AFFINITY, USER_A).status_code == 200
    assert seen["window_counts"][2] == 30
    assert seen["top_tracks"][2] == 30 and seen["top_tracks"][3] == 10
    assert seen["recent"][2] == 50
    assert seen["affinity_rows"][2] == 50 and seen["affinity_rows"][3] == 0


async def test_summary_reports_the_clamped_window_it_used(seeded):
    """``window_days`` is the window the counts actually used, so a client that
    asked for 366 days can see it got 365 (the clamp is observable, not silent)."""
    client, _, _ = seeded
    assert _get(client, SUMMARY, USER_A, days=366).json()["window_days"] == 365
    assert _get(client, SUMMARY, USER_A, days=0).json()["window_days"] == 1
