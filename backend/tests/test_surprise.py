"""``GET /api/library/surprise`` — the weighted without-replacement sampler (U4, D5).

Every test cites the invariant or spec requirement it guards. The route is a
read-only, self-only, MA-silent surface (invariant 7's identity, invariant 37's
shape, NFR-1) whose one non-trivial decision is D5's sampling: candidates are the
requesting user's lazy-indexed ``tracks`` rows minus their own recent ``play`` rows;
the weight is ``max(affinity, SURPRISE_MIN_WEIGHT)`` taken from U3's SINGLE
implementation; the draw is Efraimidis–Spirakis keys ``u ** (1/w)`` over
``random.Random(seed)``, top ``limit`` keys, in draw order.

Three harness rules shape the assertions:

* **Draw order is pinned behaviourally, never by re-running the key math.** An
  assertion that recomputes ``u ** (1/w)`` from the implementation's own loop fails
  only when the implementation disagrees with itself, so a key-DESC→ASC flip, a
  ``u ** w`` slip, or dropping the weight entirely would sail through it. The
  two-candidate corpus (:data:`_PAIR`) states what Efraimidis and Spirakis actually
  prove — the probability of leading the draw is proportional to the weight — and
  that dies on exactly those mutants.
* **The score pin never re-derives the formula.** invariant 37(c) forbids a second
  implementation of D4, and a second one in this file would be the defect it is
  meant to catch. Scores are compared with ``/api/stats/affinity`` — U3's own
  surface — never with a local copy of the math.
* **A negative affinity is in the corpus on purpose.** The wire ``score`` is the raw
  affinity and only the sampling *weight* is floored, so an implementation that
  returns the weight (or drops the floor) is visible without a spy.

Clock: ``history.now_utc`` is frozen (test_stats_api.py's idiom) so the 7-day window
edges are exact rather than a race with the host clock.
"""

import random
import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import app.api.surprise as surprise_module
from app.api.tracks import TrackOut
from app.db import history
from app.db.repositories import get_or_insert_track, set_user_rating
from app.db.users import DEFAULT_USER_ID
from app.main import create_app
from tests.ma_fixtures import MockMA

USER_A = "alice"
USER_B = "bob"
USER_C = "carol"
USER_D = "dave"

SURPRISE = "/api/library/surprise"
AFFINITY = "/api/stats/affinity"

INGRESS = {"X-Ingress-Path": "/api/sonduit"}

# invariant 16's stamp format, from the write side.
STAMP_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")

# The frozen clock. Every fixture stamp is an offset from it and the fixtures pin
# the data layer's clock to the same instant, so "a play exactly 7 days ago" is
# literally exact.
NOW = "2026-12-02T12:00:00.000000Z"
_STAMP = "%Y-%m-%dT%H:%M:%S.%fZ"

# The seed sweep behind every statistical draw-order claim. Fixed seeds ⇒ the counts
# asserted below are facts about the corpus, not a coin flip.
SEEDS = list(range(1, 25))
# On :data:`_PAIR` the heavy arm's weight (0.9632) is ~19x the floored arm's (0.05),
# and Efraimidis–Spirakis gives P(lead) = 0.9632/(0.9632+0.05) ≈ 0.951 — 22.8 of 24
# expected. The floor below sits under that and far above what each mutant reaches:
# a weight-blind draw lands ~12/24, a key-ASC / ``u ** w`` / score-ASC draw ~1/24.
_HEAVY_LEADS_MIN = 19

# The seed sweep for the three-tier weighting claim (48 seeds x 9 slots = 432
# observations, which is what makes the measured counts below reproducible).
_WEIGHT_SEEDS = list(range(1, 49))

# Every table in the file — the same list test_stats_api.py dumps. A byte-compare
# that skipped a table would not be a claim about "no writes anywhere".
_TABLES = (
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


def stamp(*, days: int = 0, seconds: int = 0) -> str:
    """An invariant-16 stamp ``days``+``seconds`` before :data:`NOW`."""
    base = datetime.strptime(NOW, _STAMP).replace(tzinfo=UTC)
    return (base - timedelta(days=days, seconds=seconds)).strftime(_STAMP)


# ------------------------------------------------------------- the corpora

# The nine curated arms (ids 1..9, fixed by insertion order) plus 51 bulk rows.
# The bulk rows earn their place: alice's candidate count (59) must exceed the
# ``limit`` ceiling of 50, so the clamp is observable as a LENGTH rather than by
# trusting a spy on an internal call.
#
#   t1 HEAVY     rated 100, the most-played row, fresh      → weight ≈ 0.96
#   t2 FLOOR     3 skips, no plays, 200 days old            → affinity < 0 ⇒ floored
#   t3 GHOSTED   alice played it 3 days ago                 → EXCLUDED
#   t4 EDGE7     alice played it EXACTLY 7 days ago         → EXCLUDED (closed edge)
#   t5 DAY8      alice played it 8 days ago                 → not excluded
#   t6 SKIPPED   alice skipped it 2 days ago                → not excluded
#   t7 NULLROW   a NULL-user play 1 day ago                 → not excluded (D5's pin)
#   t8 FOREIGN   bob played it 1 day ago                    → not excluded for alice
#   t9 MID       2 plays, unrated, 5 days old               → weight ≈ 0.44
#   b01..b51     plain rows, 1 day old, nobody's history    → weight ≈ 0.098
#
# The played arms sit at 8+ days deliberately: D5's exclusion window (7 days) is much
# narrower than D4's play window (90 days), so a row can be high-affinity AND
# eligible. Scoring the arms with plays inside 7 days would silently exclude the very
# rows every weight claim below rests on.
_CURATED = [
    ("t1", "Heavy Hit", "Ann", "Alpha", 1),
    ("t2", "Skipped Floored", "Bo", "Beta", 200),
    ("t3", "Recently Played", "Cy", "Gamma", 5),
    ("t4", "Exact Edge", "Di", "Delta", 5),
    ("t5", "Day Eight", "Ed", "Epsilon", 5),
    ("t6", "Skipped Recently", "Fi", "Zeta", 5),
    ("t7", "Originless Play", "Ga", "Eta", 5),
    ("t8", "Bob Only", "Ho", "Theta", 5),
    ("t9", "Mid Weight", "Ix", "Iota", 5),
]
_BULK = [(f"b{i:02d}", f"Bulk {i:02d}", "Ju", "Kappa", 1) for i in range(1, 52)]
_TRACKS = _CURATED + _BULK

# (item, user_id|None, kind, source, age_days, age_seconds).
_EVENTS = [
    ("t1", USER_A, "play", "telemetry", 8, 0),
    ("t1", USER_A, "play", "subsonic", 9, 0),
    ("t1", USER_A, "play", "telemetry", 10, 0),
    ("t1", USER_A, "play", "telemetry", 11, 0),
    ("t1", USER_A, "play", "sync", 12, 0),
    ("t2", USER_A, "skip", "telemetry", 1, 0),
    ("t2", USER_A, "skip", "telemetry", 2, 0),
    ("t2", USER_A, "skip", "telemetry", 3, 0),
    ("t3", USER_A, "play", "telemetry", 3, 0),
    ("t4", USER_A, "play", "telemetry", 7, 0),
    ("t5", USER_A, "play", "telemetry", 8, 0),
    ("t6", USER_A, "skip", "telemetry", 2, 0),
    ("t9", USER_A, "play", "telemetry", 8, 0),
    ("t9", USER_A, "play", "telemetry", 9, 0),
    # The honest NULL (invariant 36): a cat's play must not ghost a person's surprise
    # — intent D5's named pin.
    ("t7", None, "play", "telemetry", 1, 0),
    # bob's own rows: present in the same file, irrelevant to alice's candidates.
    ("t8", USER_B, "play", "telemetry", 1, 0),
    ("t1", USER_B, "play", "telemetry", 1, 0),
]

_RATINGS = [("t1", USER_A, 100), ("t1", USER_B, 20)]

HEAVY, FLOOR, GHOSTED, EDGE7, DAY8, SKIPPED, NULLROW, FOREIGN, MID = (r[0] for r in _CURATED)
BULK_ITEMS = [row[0] for row in _BULK]

# dave's whole world: one heavy row, one floored row, nothing else. With exactly two
# candidates P(heavy leads) = w_h/(w_h+w_f) ≈ 0.951 — clean enough to assert as a
# rate — and the candidate count is small enough that "``limit`` beyond the candidate
# count returns every candidate exactly once" is a real arm.
_PAIR = [
    ("p1", "Heavy Pair", "Ann", "Alpha", 1),
    ("p2", "Floored Pair", "Bo", "Beta", 200),
]
_PAIR_EVENTS = [
    ("p1", USER_D, "play", "telemetry", 8, 0),
    ("p1", USER_D, "play", "subsonic", 9, 0),
    ("p1", USER_D, "play", "telemetry", 10, 0),
    ("p2", USER_D, "skip", "telemetry", 1, 0),
    ("p2", USER_D, "skip", "telemetry", 2, 0),
]
_PAIR_RATINGS = [("p1", USER_D, 100)]
PAIR_HEAVY, PAIR_FLOOR = (r[0] for r in _PAIR)


# ------------------------------------------------------------------ seeding


async def _seed_tracks(db, tracks):
    """Insert ``tracks`` through the sanctioned lazy-insert primitive, then move
    ``date_added`` to the fixture age with a direct UPDATE.

    Creation goes through ``get_or_insert_track`` so the row shape is the real one and
    no app write path is widened (invariant 2). The UPDATE is a fixture privilege the
    app does not have: invariant 3 forbids the app from rewriting the stamp, and a
    200-day-old cold-start arm cannot come from a primitive that stamps
    ``now_utc()``.
    """
    ids: dict[str, int] = {}
    for item, title, artist, album, age_days in tracks:
        row, created = await get_or_insert_track(
            db, "local", item, {"title": title, "artist": artist, "album": album}
        )
        assert created is True, f"{item} must be a new row"
        ids[item] = row["id"]
        await db.execute(
            "UPDATE tracks SET date_added = ? WHERE id = ?", (stamp(days=age_days), row["id"])
        )
    return ids


async def _seed_history(db, ids, events):
    for item, user_id, kind, source, days, seconds in events:
        await db.execute(
            "INSERT INTO playback_history (user_id, track_id, kind, source, occurred_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, ids[item], kind, source, stamp(days=days, seconds=seconds)),
        )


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
    """The 60-row corpus on a frozen clock, with ``tracks.rating`` poisoned.

    The poisoned column is invariant 16's dead ``tracks.rating``: the only way to
    prove a read ignores it is to put a value there that no user rating has, so the
    floored arm carries a 100 that alice never gave it. A sampler that consulted the
    column would stop flooring it.
    """
    client, mock = ma_app
    db = client.app.state.db
    ids = await _seed_tracks(db, _TRACKS)
    await _seed_history(db, ids, _EVENTS)
    for item, user, rating in _RATINGS:
        await set_user_rating(db, ids[item], user, rating)
    assert await db.scalar("SELECT rating FROM tracks WHERE id = ?", (ids[FLOOR],)) == 0
    await db.execute("UPDATE tracks SET rating = 100 WHERE id = ?", (ids[FLOOR],))
    monkeypatch.setattr(history, "now_utc", lambda: NOW)
    return client, mock, ids


@pytest.fixture()
async def arms(ma_app, monkeypatch):
    """The nine curated arms and NOTHING else — the corpus for every deterministic
    presence/absence claim.

    Nine candidates is below the ``limit`` ceiling, so ``limit=50`` returns a user's
    ENTIRE candidate set and "this track is missing" can only mean "it was excluded",
    never "the draw happened to skip it". ``seeded`` (60 candidates) is the wrong
    corpus for those claims: drawing 50 of 58 leaves 8 absences that prove nothing.
    """
    client, mock = ma_app
    db = client.app.state.db
    ids = await _seed_tracks(db, _CURATED)
    await _seed_history(db, ids, _EVENTS)
    for item, user, rating in _RATINGS:
        await set_user_rating(db, ids[item], user, rating)
    assert await db.scalar("SELECT rating FROM tracks WHERE id = ?", (ids[FLOOR],)) == 0
    await db.execute("UPDATE tracks SET rating = 100 WHERE id = ?", (ids[FLOOR],))
    monkeypatch.setattr(history, "now_utc", lambda: NOW)
    return client, mock, ids


@pytest.fixture()
async def pair(ma_app, monkeypatch):
    """dave's two-candidate corpus (one heavy arm, one floored arm, nothing else)."""
    client, mock = ma_app
    db = client.app.state.db
    ids = await _seed_tracks(db, _PAIR)
    await _seed_history(db, ids, _PAIR_EVENTS)
    for item, user, rating in _PAIR_RATINGS:
        await set_user_rating(db, ids[item], user, rating)
    monkeypatch.setattr(history, "now_utc", lambda: NOW)
    return client, mock, ids


# ------------------------------------------------------------------ helpers


def _get(client, path, user=None, headers=None, **params):
    sent = dict(headers or {})
    if user is not None:
        sent["X-Remote-User-Id"] = user
    return client.get(path, params=params, headers=sent)


def _ids(body):
    return [item["id"] for item in body["items"]]


def _lead_rate(client, ids, winner, *, user=USER_D, seeds=SEEDS, **params):
    """How often the named arm comes back FIRST across ``seeds``."""
    return sum(
        _ids(_get(client, SURPRISE, user, seed=seed, **params).json())[0] == ids[winner]
        for seed in seeds
    )


async def _dump(client):
    db = client.app.state.db
    return {
        table: await db.query(f"SELECT rowid, * FROM {table} ORDER BY rowid") for table in _TABLES
    }


# ===========================================================================
# The frozen constants and the new reader (D5's two named knobs, invariant 36)
# ===========================================================================


def test_surprise_constants_are_the_frozen_pair():
    """D5's two human-approved numbers live as named module constants so retuning
    stays a one-place edit (``history.AFFINITY_W``'s precedent, pinned the same way
    in test_stats_api.py). They are read from the module, never restated here."""
    assert surprise_module.SURPRISE_EXCLUDE_DAYS == 7
    assert surprise_module.SURPRISE_MIN_WEIGHT == 0.05


def test_history_exports_the_new_reader():
    """``recently_played_set`` joins the module's declared surface the way every
    other read helper did: invariant 36 makes ``app/db/history.py`` the ONE module
    that reads and writes ``playback_history``, so the sampler may not grow its own
    SQL against the table. The literal full list is pinned in test_stats_api.py;
    this is the containment half, so the name cannot be dropped silently."""
    exported = set(history.__all__)
    assert "recently_played_set" in exported
    assert len(history.__all__) == len(exported), "__all__ must not list a name twice"
    assert callable(history.recently_played_set)


async def test_recently_played_set_selects_only_the_users_plays(db):
    """D5's reader in isolation, at the data layer, so no route-level pass can hide
    a reader that counts skips, another user's rows, or (the D5 pin) the honest NULL.
    ``NULL = ?`` is never true (invariant 36), and the window is closed at BOTH edges
    — the same ``>=`` rule every sibling reader documents, whose exactly-at-edge row
    is arm 6.
    """
    for index in range(1, 7):
        await get_or_insert_track(db, "local", f"x{index}", {"title": f"X{index}"})

    async def insert(user_id, track_id, kind, when):
        await db.execute(
            "INSERT INTO playback_history (user_id, track_id, kind, source, occurred_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, track_id, kind, "telemetry", when),
        )

    await insert(USER_A, 1, "play", stamp(days=6))  # in
    await insert(USER_A, 2, "skip", stamp(days=1))  # a skip is not a play ⇒ out
    await insert(USER_A, 3, "play", stamp(days=8))  # outside the window ⇒ out
    await insert(None, 4, "play", stamp(days=1))  # the honest NULL ⇒ out
    await insert(USER_B, 5, "play", stamp(days=1))  # another user ⇒ out
    await insert(USER_A, 6, "play", stamp(days=7))  # exactly at the edge ⇒ IN
    assert await history.recently_played_set(db, USER_A, 7, now=NOW) == {1, 6}
    assert await history.recently_played_set(db, USER_B, 7, now=NOW) == {5}
    assert await history.recently_played_set(db, "nobody", 7, now=NOW) == set()
    # The data layer refuses nonsense bounds instead of answering an
    # accidentally-empty window (the sibling helpers' guard).
    with pytest.raises(ValueError, match="days"):
        await history.recently_played_set(db, USER_A, 0)


# ===========================================================================
# AC1 — the response shape U6's SPA renders through
# ===========================================================================


async def test_response_is_items_plus_seed_in_the_frozen_trackout_shape(arms):
    """``{"items": [...], "seed": ...}``, and each item carries EXACTLY the imported
    ``TrackOut`` fields plus ``score`` — asserted against the model class itself,
    because U6 renders these rows through the existing VirtualTable and
    ``TrackContextMenu`` unchanged, which makes the shape contractual rather than
    hopeful. Field-set EQUALITY (not key presence) is the pin: adding a field here
    breaks the shared renderer as surely as removing one.
    """
    client, _, ids = arms
    response = _get(client, SURPRISE, USER_A, seed=42, limit=50)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"items", "seed"}
    assert body["items"], "the corpus must produce a non-empty draw"
    expected = set(TrackOut.model_fields) | {"score"}
    for item in body["items"]:
        assert set(item) == expected
    # A second, independent pin on the reused surface, so "the response dropped a
    # field" cannot be paired with quietly dropping it from TrackOut too.
    assert set(TrackOut.model_fields) == {
        "id",
        "provider",
        "provider_item_id",
        "title",
        "artist",
        "album",
        "duration",
        "artwork_url",
        "play_count",
        "skip_count",
        "rating",
        "date_added",
        "last_played",
        "last_skipped",
    }
    assert all(isinstance(item["score"], float) for item in body["items"])
    by_id = {item["id"]: item for item in body["items"]}
    assert by_id[ids[HEAVY]]["rating"] == 100, "the joined rating is the RESOLVED user's"
    assert by_id[ids[MID]]["rating"] == 0, "unrated is 0, not absent"
    assert STAMP_SHAPE.match(by_id[ids[HEAVY]]["date_added"]), "invariant 16's stamp shape"
    # The fields are the catalog row's own, not something the route invented.
    assert by_id[ids[HEAVY]]["provider"] == "local"
    assert by_id[ids[HEAVY]]["provider_item_id"] == "t1"
    # The counters are the GLOBAL columns on ``tracks`` (invariant 6), which the
    # fixture never moved — history rows exist, counters do not. So a route that
    # "helpfully" counted the user's history rows into them would be caught here.
    assert by_id[ids[HEAVY]]["play_count"] == 0
    assert by_id[ids[HEAVY]]["skip_count"] == 0
    assert by_id[ids[HEAVY]]["last_played"] is None


async def test_seed_echoes_the_request_int_or_null(seeded):
    """AC1's second half: an int in, the same int out (which is what makes "send me
    the seed" a reproducible report); no seed in, ``null`` — never the seed the
    server drew with, which the response would advertise while being unable to
    reproduce it (only an explicit seed is replayable, per D5)."""
    client, _, _ = seeded
    assert _get(client, SURPRISE, USER_A, seed=42).json()["seed"] == 42
    assert _get(client, SURPRISE, USER_A, seed=-7).json()["seed"] == -7
    absent = _get(client, SURPRISE, USER_A).json()
    assert absent["seed"] is None
    assert absent["items"], "the absent-seed arm still draws"


async def test_score_is_the_raw_affinity_not_the_floored_weight(arms):
    """The distinction the wire contract turns on: ``score`` is U3's affinity and
    only the sampling weight is floored. The floored arm's affinity is NEGATIVE
    (three skips and nothing else, 200 days old), so returning the weight, clamping
    the score at the floor, or dropping the floor are all visible without a spy.
    """
    client, _, ids = arms
    body = _get(client, SURPRISE, USER_A, seed=42, limit=50).json()
    by_id = {item["id"]: item for item in body["items"]}
    floored = by_id[ids[FLOOR]]["score"]
    assert floored < 0.0, (
        f"the floored arm reports score {floored}: either the response carries the"
        " weight instead of the affinity, or the floor moved into the score"
    )
    assert by_id[ids[HEAVY]]["score"] > 0.5
    assert by_id[ids[MID]]["score"] > floored


async def test_scores_match_the_affinity_surface_for_the_same_tracks(arms):
    """ONE-SOURCE pin (invariant 37(c)): every item's score is exactly what
    ``/api/stats/affinity`` reports for the same track on the same corpus — the
    frozen formula's own surface, not a re-derivation. Comparing against U3's route
    is what keeps a second implementation of D4 out of the sampler AND out of this
    file."""
    client, _, _ = arms
    stats = {
        row["track_id"]: row["score"] for row in _get(client, AFFINITY, USER_A, limit=200).json()
    }
    assert stats, "the affinity surface must answer for the same corpus"
    for params in ({"seed": 42, "limit": 50}, {"seed": 7, "limit": 20}):
        for item in _get(client, SURPRISE, USER_A, **params).json()["items"]:
            assert item["score"] == stats[item["id"]], item["id"]


async def test_the_floor_acts_on_the_weight_not_on_the_score(pair, monkeypatch):
    """D5's floor, forced through the ONE source (the affinity terms are patched,
    the formula is not restated) and read off the DRAW ORDER.

    With the floored arm's affinity forced to a large negative, the correct sampler
    still competes at exactly ``SURPRISE_MIN_WEIGHT`` — so the heavy arm still leads
    ~95% of draws. Each alternative fails observably: no floor at all makes the
    weight negative, which flips ``u ** (1/w)`` above every positive-weight key (the
    floored arm would lead ~24/24); flooring at 0.5 instead of 0.05 drops the heavy
    arm to ~16/24; flooring at 0 crashes the draw. And the wire ``score`` stays the
    sentinel, proving the floor never touched it.
    """
    client, _, ids = pair
    sentinel = -3.0
    original = history._affinity_terms

    def patched(row, now):
        components, score = original(row, now)
        if row["title"] == "Floored Pair":
            return components, sentinel
        return components, score

    monkeypatch.setattr(history, "_affinity_terms", patched)
    body = _get(client, SURPRISE, USER_D, seed=42, limit=10).json()
    assert {item["id"]: item for item in body["items"]}[ids[PAIR_FLOOR]]["score"] == sentinel
    heavy = _lead_rate(client, ids, PAIR_HEAVY)
    floored = _lead_rate(client, ids, PAIR_FLOOR)
    assert heavy >= _HEAVY_LEADS_MIN, f"heavy led {heavy}, floored {floored}: the floor is not 0.05"
    assert floored <= 5, f"floored led {floored}/24 — a missing floor lets it win every draw"


# ===========================================================================
# Build step 1 — seed determinism, seed sensitivity, without replacement
# ===========================================================================


async def test_the_same_seed_twice_is_byte_identical(seeded):
    """D5's determinism-under-seed: two byte-identical bodies. This is what makes
    "send me the seed" a reproducible bug report, and it is also the pin that the
    response carries no per-request clock or counter (a body stamped with its own
    ``now``, or keyed on a request id, would differ between the two calls)."""
    client, _, _ = seeded
    first = _get(client, SURPRISE, USER_A, seed=42, limit=20)
    second = _get(client, SURPRISE, USER_A, seed=42, limit=20)
    assert first.status_code == 200
    assert first.json() == second.json()


async def test_the_same_seed_twice_is_byte_identical_on_the_pair_corpus(pair):
    """The same claim on the small corpus, requested on its own because ``pair`` and
    ``seeded`` both build on ``ma_app``: requesting the two in one test would seed one
    shared database and silently enlarge each corpus."""
    client, _, _ = pair
    first = _get(client, SURPRISE, USER_D, seed=42, limit=10)
    second = _get(client, SURPRISE, USER_D, seed=42, limit=10)
    assert first.json() == second.json()


async def test_a_different_seed_on_a_wide_corpus_differs(seeded):
    """The other half of the determinism claim: a different seed on the same corpus
    must give a DIFFERENT list, or "deterministic under seed" would be satisfied by
    a constant sampler. 59 candidates at ``limit=20`` — an accidental collision here
    would be a corpus bug, not a coin flip."""
    client, _, _ = seeded
    wide = {"limit": 20}
    first = _get(client, SURPRISE, USER_A, seed=42, **wide).json()
    second = _get(client, SURPRISE, USER_A, seed=43, **wide).json()
    assert len(_ids(first)) == len(_ids(second)) == 20
    assert _ids(first) != _ids(second)


async def test_no_track_is_drawn_twice(pair):
    """Without replacement, on the two-candidate corpus at a ``limit`` beyond its
    size: a with-replacement sampler repeats here most visibly, and the response must
    still hold exactly the two candidates. (``seeded`` is the second half — it cannot
    be requested beside ``pair``, because both fixtures build on the SAME ``ma_app``
    and would share one database.)
    """
    client, _, ids = pair
    for seed in (1, 2, 3, 4, 5, 42, 43, 99):
        drawn = _ids(_get(client, SURPRISE, USER_D, seed=seed, limit=10).json())
        assert len(drawn) == len(set(drawn)) == 2, (seed, drawn)


async def test_no_track_is_drawn_twice_on_the_wide_corpus(seeded):
    """Without replacement at the ceiling: 50 items drawn from 59 candidates, no
    repeats. A ``random.choices``-style sampler (with replacement) repeats at this
    density in nearly every draw."""
    client, _, _ = seeded
    drawn = _ids(_get(client, SURPRISE, USER_A, seed=42, limit=50).json())
    assert len(drawn) == len(set(drawn)) == 50


async def test_limit_beyond_the_candidate_count_returns_every_candidate(pair):
    """``limit`` above the candidate count returns all candidates exactly once, in
    draw order — the without-replacement boundary, and the reason the response cannot
    promise ``limit`` items."""
    client, _, ids = pair
    body = _get(client, SURPRISE, USER_D, seed=42, limit=50).json()
    assert sorted(_ids(body)) == sorted(ids.values())
    assert len(_ids(body)) == len(set(_ids(body))) == 2


async def test_the_heavy_arm_leads_the_draw_by_weight(pair):
    """Draw order = key DESC, pinned BEHAVIOURALLY.

    With exactly two candidates, Efraimidis and Spirakis prove the leader is the
    argmax of ``u ** (1/w)``, so the heavy arm (w ≈ 0.963) leads with probability
    0.963/(0.963+0.05) ≈ 0.951 — 22.8 of the 24 fixed seeds, 23 measured. Each
    mutant that touches the order fails: key ASC / ``sorted(..., reverse=False)``
    inverts it (1/24), ``u ** w`` inverts the weight relation (2/24), and a
    weight-blind ``random.sample`` lands 8/24. Recomputing the keys in the test
    would catch none of those, which is why this asserts a rate instead.
    """
    client, _, ids = pair
    leads = _lead_rate(client, ids, PAIR_HEAVY)
    assert leads >= _HEAVY_LEADS_MIN, (
        f"the heavy arm led {leads}/{len(SEEDS)} draws — a uniform draw lands ~8,"
        " a reversed or u**w draw lands ~1-2"
    )
    # The same claim read off position 2: the floored arm is the trailing item
    # exactly when the heavy arm leads.
    trailing = sum(
        _ids(_get(client, SURPRISE, USER_D, seed=seed, limit=2).json())[-1] == ids[PAIR_FLOOR]
        for seed in SEEDS
    )
    assert trailing == leads


async def test_the_draw_is_not_a_sort_by_score(seeded):
    """A sampler is not a sort. Across a seed sweep the returned order differs from
    ``/api/stats/affinity``'s score-DESC order — the pin that separates the weighted
    draw from a plain ``ORDER BY score DESC`` implementation, which every other
    assertion in this file would otherwise accept."""
    client, _, _ = seeded
    ranked = [row["track_id"] for row in _get(client, AFFINITY, USER_A, limit=50).json()]
    matched = 0
    for seed in (1, 2, 3, 42, 43):
        drawn = _ids(_get(client, SURPRISE, USER_A, seed=seed, limit=50).json())
        if drawn == ranked[: len(drawn)]:
            matched += 1
    assert matched == 0, "the draw answered in affinity order — it is a sort, not a draw"


async def test_the_weights_are_the_raw_scores_with_one_floor(ma_app):
    """D5's weighting, told by three tiers of six rows over 48 seeds.

    The corpus makes each of the three possible mistakes visible in a DIFFERENT
    tier, so a single "the top looks right" assertion cannot pass for all three:

      A  fresh (1 day) + rated 100  → raw score ≈ 0.548 (rating + recency)
      B  fresh (1 day), unrated     → raw score ≈ 0.098 (the ``date_added`` term alone)
      C  stale (400 days), unrated  → raw score ≈ 0.001 ⇒ BELOW the floor

    Measured over the 48 seeds × 9 slots (432 observations):

      implementation            A     B     C
      correct                   266    91    75
      floor applied before the draw (every weight 0.05)   157   126   149
      no floor at all (C drawn at its raw 0.001)          281   139    12

    So ``C`` only appears when the floor exists (>= 40 rules the no-floor mutant
    out) and ``A`` only dominates when the raw scores survive the floor (>= 220
    rules the flat-floor mutant out). Both bounds sit far from their neighbours:
    this is the test that punishes flooring BEFORE drawing, which flattens the
    ``date_added`` term D5's fresh-user promise rests on.
    """
    client, mock = ma_app
    db = client.app.state.db
    fresh = await _seed_tracks(db, [(f"a{i}", f"Loved {i}", "Ann", "Alpha", 1) for i in range(6)])
    unrated = await _seed_tracks(db, [(f"b{i}", f"Fresh {i}", "Bo", "Beta", 1) for i in range(6)])
    stale = await _seed_tracks(db, [(f"c{i}", f"Stale {i}", "Cy", "Gamma", 400) for i in range(6)])
    for item in fresh.values():
        await set_user_rating(db, item, USER_C, 100)
    tiers = {0: set(fresh.values()), 1: set(unrated.values()), 2: set(stale.values())}
    counts = {0: 0, 1: 0, 2: 0}
    for seed in _WEIGHT_SEEDS:
        drawn = _ids(_get(client, SURPRISE, USER_C, seed=seed, limit=9).json())
        assert len(drawn) == len(set(drawn)) == 9, seed
        for tier, members in tiers.items():
            counts[tier] += len(members.intersection(drawn))
    total = sum(counts.values())
    assert total == 9 * len(_WEIGHT_SEEDS), (counts, "every slot must belong to a tier")
    assert counts[2] >= 40, (
        f"the floored tier took {counts[2]}/{total} — C never appears without the floor"
    )
    assert counts[0] >= 220, (
        f"the rated+fresh tier took {counts[0]}/{total}: ~157 means every weight was"
        " floored before drawing, which erases the raw score and the date_added term"
    )


# ===========================================================================
# Build step 2 — the exclusion arms (D5)
#
# Every claim below runs on the ``arms`` corpus (nine candidates, below the
# ceiling), so ``limit=50`` returns the user's whole candidate set and an absence
# can only mean "excluded", never "the draw happened to skip it".
# ===========================================================================


async def test_the_users_own_recent_play_ghosts_the_track(arms):
    """D5's exclusion, and the control that makes it a claim: alice's ``play`` of t3
    three days ago removes it from her draw at every limit and on both the seeded and
    the unseeded path, while carol — who never played it — gets it back in hers. A
    reader that excluded nothing fails the first half; a reader that excluded
    everybody's plays fails the second."""
    client, _, ids = arms
    full = sorted(set(range(1, 10)) - {ids[GHOSTED], ids[EDGE7]})
    for params in ({"seed": 42, "limit": 50}, {"seed": 1, "limit": 50}, {"limit": 50}, {}):
        drawn = _ids(_get(client, SURPRISE, USER_A, **params).json())
        assert ids[GHOSTED] not in drawn, params
        assert ids[EDGE7] not in drawn, params
    assert sorted(_ids(_get(client, SURPRISE, USER_A, seed=42, limit=50).json())) == full
    carol = _ids(_get(client, SURPRISE, USER_C, seed=42, limit=50).json())
    assert ids[GHOSTED] in carol and ids[EDGE7] in carol


async def test_the_window_edge_is_closed_at_exactly_seven_days(arms):
    """The boundary arm the exclusion cannot be trusted without: t4's play is
    stamped EXACTLY ``SURPRISE_EXCLUDE_DAYS`` before now, so it is inside the window
    (``>=``, the closed-edge rule ``history._cutoff`` documents and test_stats_api.py
    pins for the sibling readers), while t5's play at 8 days is outside and stays.
    A flip to ``>`` keeps t4 and drops only that one row; the day-8 neighbour is the
    control that stops the opposite flip from being "fixed" by widening the window."""
    client, _, ids = arms
    drawn = _ids(_get(client, SURPRISE, USER_A, seed=42, limit=50).json())
    assert ids[EDGE7] not in drawn, "a play exactly 7 days ago must exclude (closed edge)"
    assert ids[DAY8] in drawn, "a play at 8 days must not exclude"


async def test_a_recent_skip_does_not_ghost_the_track(arms):
    """Skips are not plays (D5). t6 carries alice's skip from 2 days ago and stays
    eligible while t3 — a play from 3 days ago — does not. The PAIR is the point: a
    reader that ignored ``kind`` altogether would drop both, and a corpus with only
    one arm would not notice the difference."""
    client, _, ids = arms
    for seed in (1, 42, 43):
        drawn = _ids(_get(client, SURPRISE, USER_A, seed=seed, limit=50).json())
        assert ids[SKIPPED] in drawn, seed
        assert ids[GHOSTED] not in drawn, seed


async def test_a_null_user_play_never_ghosts_anyone(arms):
    """The D5 pin, read from the other side of invariant 36's honest NULL: t7's only
    history row belongs to nobody, so NO user's draw may lose it — not the default
    user's, not alice's, not bob's, not carol's. A reader that matched NULL against
    ``DEFAULT_USER_ID`` (or treated it as a wildcard) silently turns every
    originless automation event into a ghost over a person's surprises."""
    client, _, ids = arms
    for user in (None, DEFAULT_USER_ID, USER_A, USER_B, USER_C, "  "):
        drawn = _ids(_get(client, SURPRISE, user, seed=42, limit=50).json())
        assert ids[NULLROW] in drawn, user


async def test_one_users_plays_never_exclude_anothers(arms):
    """Invariant 7 on the surface where identity decides WHICH rows are excluded.
    Both users' rows live in the same file, so every claim here is a cross-check and
    not an absence: bob's own plays (t8 and t1) ghost those for bob alone and stay in
    alice's draw, and alice's play of t3 ghosts it for alice alone."""
    client, _, ids = arms
    alice = _ids(_get(client, SURPRISE, USER_A, seed=42, limit=50).json())
    bob = _ids(_get(client, SURPRISE, USER_B, seed=42, limit=50).json())
    assert ids[FOREIGN] in alice and ids[FOREIGN] not in bob
    assert ids[HEAVY] in alice and ids[HEAVY] not in bob, "bob played t1 yesterday"
    assert ids[GHOSTED] not in alice and ids[GHOSTED] in bob
    # The joined rating is per-user too: t1 is 100 for alice and 20 for bob, so a
    # route that resolved the join with a fixed user would agree with neither.
    alice_items = _get(client, SURPRISE, USER_A, seed=1, limit=50).json()["items"]
    alice_scores = {item["id"]: item["rating"] for item in alice_items}
    assert alice_scores[ids[HEAVY]] == 100
    assert alice_scores[ids[FOREIGN]] == 0, "bob's rating must not leak into alice's row"


async def test_identity_cannot_be_set_by_a_query_parameter(arms):
    """The probe invariant 37(b) demands, because every isolation test above passes
    even if the route reads identity from a parameter: both users' rows are already in
    the fixture. Injecting ``user``/``user_id``/``username`` while the header names
    bob must still answer BOB's exclusions. This is the shape invariants 33 and 37
    forbid on /api/sync and /api/stats, and it is the only arm that sees it."""
    client, _, ids = arms
    for probe in ("user", "user_id", "username", "x_remote_user_id"):
        response = client.get(
            SURPRISE,
            params={"seed": 42, "limit": 50, probe: USER_A},
            headers={"X-Remote-User-Id": USER_B},
        )
        assert response.status_code == 200, probe
        drawn = _ids(response.json())
        assert ids[FOREIGN] not in drawn, f"{probe}= rewrote the resolved user"
        assert ids[GHOSTED] in drawn, f"{probe}= rewrote the resolved user"


# ===========================================================================
# Build step 3 — the clamp, the refusals, the cold start
# ===========================================================================


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, 10),  # the frozen default
        ({"limit": 1}, 1),
        ({"limit": 10}, 10),
        ({"limit": 50}, 50),
        ({"limit": 0}, 1),  # below the floor ⇒ clamped up, not refused
        ({"limit": -99}, 1),
        ({"limit": 51}, 50),  # above the ceiling ⇒ clamped down
        ({"limit": 100000}, 50),
    ],
)
async def test_the_limit_clamp_arms(seeded, params, expected):
    """The clamp contract, read where it cannot be faked. ``seeded`` holds 59
    candidates, so the answer is the CLAMPED LENGTH — a route that ignored ``limit``
    and always drew ten would fail the 1/50 arms, and one that never clamped would
    return 0 or 51+ items. D5 clamps rather than refusing, matching the stats
    surface (D3); the clamp is not silent because the count changes."""
    client, _, _ = seeded
    response = _get(client, SURPRISE, USER_A, seed=42, **params)
    assert response.status_code == 200, (params, response.text)
    body = response.json()
    assert len(body["items"]) == expected, params
    assert len(set(_ids(body))) == expected, "the clamp must not introduce duplicates"


@pytest.mark.parametrize(
    "params",
    [
        {"limit": "abc"},
        {"limit": "true"},
        {"limit": "1e3"},
        {"limit": "3.5"},
        {"limit": ""},
        {"seed": "abc"},
        {"seed": "true"},
        {"seed": "1.5"},
        {"seed": "1e3"},
        {"seed": ""},
    ],
)
async def test_a_non_integer_limit_or_seed_is_the_clients_422(seeded, params):
    """``limit``/``seed`` are ``StrictInt``: a value that is not an integer at all is
    the client's error and stays FastAPI's own 422 body — the repo's StrictInt
    precedent (``api/tracks.py``'s rating, ``sync/api.py``'s playlist_id) — not a
    coerced number and not the ``{"error": …}`` shape, because this surface registers
    no handler (invariant 23)."""
    client, _, _ = seeded
    response = _get(client, SURPRISE, USER_A, **params)
    assert response.status_code == 422, (params, response.text)
    assert "detail" in response.json()
    assert "error" not in response.json()


async def test_the_query_string_the_contract_names_answers_200(seeded):
    """The frozen wire shape: ``?limit=10&seed=<int>``, either order, integers as
    decimal text. This is the arm that would 422 if ``seed`` were typed as a
    strict-only union — a query value is ALWAYS text, so ``StrictInt`` needs pydantic's
    int-string parsing to satisfy the documented request at all. Leading zeros and a
    sign are integers too, and a seed beyond 2**31 stays an int end to end."""
    client, _, _ = seeded
    for query in ("?limit=10&seed=42", "?seed=42&limit=10", "?limit=010&seed=%2B42"):
        response = client.get(f"{SURPRISE}{query}", headers={"X-Remote-User-Id": USER_A})
        assert response.status_code == 200, (query, response.text)
        body = response.json()
        assert len(body["items"]) == 10 and body["seed"] == 42, query
    big = client.get(f"{SURPRISE}?limit=3&seed={2**62}", headers={"X-Remote-User-Id": USER_A})
    assert big.status_code == 200 and big.json()["seed"] == 2**62, big.text


async def test_a_brand_new_user_still_gets_a_surprise(ma_app):
    """D5's cold-start promise: zero history rows and zero ratings for the resolved
    user still answers a full draw — the floor plus the ``date_added`` recency term is
    the whole budget, and it must not be empty. No header, so this is also invariant
    7's header-absent half resolving to the default user."""
    client, mock = ma_app
    db = client.app.state.db
    ids = await _seed_tracks(db, _TRACKS)
    assert await db.scalar("SELECT COUNT(*) FROM playback_history") == 0
    assert await db.scalar("SELECT COUNT(*) FROM user_ratings") == 0
    body = _get(client, SURPRISE).json()
    assert body["seed"] is None
    assert len(body["items"]) == 10, "the frozen default limit"
    assert len(set(_ids(body))) == 10
    assert set(_ids(body)) <= set(ids.values())
    assert all(item["score"] > 0 for item in body["items"]), "recency alone must score"
    assert all(item["rating"] == 0 for item in body["items"])


async def test_the_empty_catalog_answers_an_empty_draw(ma_app):
    """The arm a byte-compare over a busy corpus cannot miss: with no ``tracks`` rows
    at all the route answers ``{"items": [], "seed": …}`` with a 200 — no 500 on an
    empty population (``max()``/indexing an empty key list is the classic slip) and no
    write trying to populate one."""
    client, mock = ma_app
    assert await client.app.state.db.scalar("SELECT COUNT(*) FROM tracks") == 0
    before = await _dump(client)
    response = _get(client, SURPRISE, USER_A, seed=42)
    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "seed": 42}
    assert await _dump(client) == before


async def test_a_fully_excluded_user_answers_an_empty_draw(ma_app, monkeypatch):
    """The other empty path: every candidate sits inside the exclusion window, so the
    draw is empty even though the catalog is not. Still a 200, still ``seed`` echoed,
    still zero writes.

    The fixture clock is frozen here too: the seeded corpus stamps from ``NOW``, and
    the route reads the exclusion window against the real ``now_utc()``. Without the
    freeze the test passes only while wall-clock time is within ``SURPRISE_EXCLUDE_DAYS``
    of ``NOW`` — after that the seeded "recent" plays age out of the window and the
    draw stops being empty (observed 2026-12-09, ten days after ``NOW``)."""
    client, mock = ma_app
    monkeypatch.setattr(history, "now_utc", lambda: NOW)
    ids = await _seed_tracks(client.app.state.db, _CURATED)
    await _seed_history(
        client.app.state.db,
        ids,
        [(item, USER_C, "play", "telemetry", 1, 0) for item, *_ in _CURATED],
    )
    before = await _dump(client)
    response = _get(client, SURPRISE, USER_C, seed=42, limit=50)
    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "seed": 42}
    assert await _dump(client) == before


# ===========================================================================
# Build step 4 — the unseeded path, MA silence
# ===========================================================================


async def test_the_unseeded_path_is_the_seeded_path_under_entropy(pair, monkeypatch):
    """The production path (no ``seed``) must run the SAME key math as the seeded one,
    not a second implementation no test ever reaches — and it must actually consult
    ``random.SystemRandom()`` for its entropy rather than a constant.

    The entropy source is replaced with a recorder that hands out chosen seeds, so the
    claim is checked where it is falsifiable without re-deriving any formula:

    * the recorder is called exactly once per request, at the module's own bit width;
    * one entropy value, two requests ⇒ two byte-identical bodies (so the draw is a
      pure function of the entropy, not a shuffle or a clock);
    * and the body equals the one ``?seed=<the entropy it consumed>`` answers — the
      equivalence that proves both arms share one sampler. A route that special-cased
      the absent seed (``random.sample``, a shuffle, an ignored entropy) breaks the
      equality; a route that drew its own entropy internally breaks the recorder.
    """
    client, _, _ = pair
    handed_out = []
    bits_seen = []

    class FakeSystemRandom(random.Random):
        def __init__(self, *args, **kwargs):
            super().__init__(0)

        def getrandbits(self, bits):
            bits_seen.append(bits)
            seed = handed_out.pop(0)
            return seed

    monkeypatch.setattr(surprise_module.random, "SystemRandom", FakeSystemRandom)

    handed_out += [12345, 12345]
    first = _get(client, SURPRISE, USER_D, limit=2).json()
    second = _get(client, SURPRISE, USER_D, limit=2).json()
    assert first["seed"] is None and second["seed"] is None
    assert bits_seen == [surprise_module._ENTROPY_BITS] * 2, (
        "SystemRandom is not consulted once per request at the declared width"
    )
    assert first == second, "one entropy value answered two different draws"
    assert first["items"] == _get(client, SURPRISE, USER_D, seed=12345, limit=2).json()["items"], (
        "the unseeded draw is not what ?seed=<the entropy it consumed> answers — the"
        " two arms are not the same sampler"
    )
    handed_out.append(987)
    assert _ids(_get(client, SURPRISE, USER_D, limit=2).json()) == _ids(
        _get(client, SURPRISE, USER_D, seed=987, limit=2).json()
    )


async def test_the_unseeded_path_is_not_a_constant_order(seeded):
    """Without a monkeypatch, bare calls must draw DIFFERENT sets — the control for
    the test above, and the proof the ``seed`` parameter is not merely cosmetic. On
    59 candidates at ``limit=10`` a fixed order would repeat; two draws in a row that
    differ settle it. (The pair corpus is the wrong place for this claim: at a 0.95
    lead probability thirty draws can legitimately all come back in one order.)"""
    client, _, _ = seeded
    draws = {frozenset(_ids(_get(client, SURPRISE, USER_A, limit=10).json())) for _ in range(5)}
    assert len(draws) > 1, "the unseeded path returned one fixed draw five times"


async def test_the_surface_is_ma_silent(seeded):
    """NFR-1: the route is reads over the local DB. The control (the same client CAN
    reach MA and the recorder sees it) is what makes the empty list a claim rather
    than a broken recorder."""
    client, mock, _ = seeded
    assert _get(client, SURPRISE, USER_A, seed=42, limit=50).status_code == 200
    assert mock.requests == [], [url for url, _ in mock.requests]
    await client.app.state.ma.list_providers()
    assert mock.requests, "control: the recorder does record MA commands"


# ===========================================================================
# Build step 5 — zero writes, duality, handler absence
# ===========================================================================


async def test_the_call_writes_nothing_anywhere(seeded):
    """D5's central promise, as invariant 2's byte-compare: a surprise is NOT a play.
    A full dump of every table before and after draws for three users (seeded,
    unseeded, default) is identical — no history row, no ``tracks`` mutation, no
    ``user_ratings`` write, no temp playlist. The controls (the dump is non-empty and
    ``playback_history`` has rows BEFORE the call) stop a vacuous pass."""
    client, _, _ = seeded
    before = await _dump(client)
    assert sum(len(rows) for rows in before.values()) > 60, "the dump must not be vacuous"
    assert before["playback_history"], "control: history rows exist before the call"
    for user in (USER_A, USER_B, None):
        for params in ({"seed": 42, "limit": 50}, {"limit": 10}, {}):
            assert _get(client, SURPRISE, user, **params).status_code == 200
    assert await _dump(client) == before


async def test_the_route_serves_bare_and_under_an_ingress_prefix(seeded):
    """Invariants 10/14 duality: the route answers at the bare path AND under an
    ``X-Ingress-Path`` prefix, byte-identically for the same seed. The middleware
    strips the prefix before routing, so this holds by construction for a router that
    declares its own ``/api/library`` — which is the declaration worth pinning, since
    the alternative (passing a second prefix at include time) would double it."""
    client, _, _ = seeded
    for params in ({"seed": 42}, {"limit": 50, "seed": 7}, {"limit": 1, "seed": 3}):
        bare = _get(client, SURPRISE, USER_A, **params)
        prefixed = _get(client, f"/api/sonduit{SURPRISE}", USER_A, headers=INGRESS, **params)
        assert bare.status_code == prefixed.status_code == 200, (params, prefixed.text)
        assert bare.json() == prefixed.json(), params
    # The unseeded arm answers in both forms. It cannot be byte-compared — fresh
    # entropy per request is the whole point of that path — so the claim is only
    # that the prefixed path routes at all.
    assert _get(client, SURPRISE, USER_A).status_code == 200
    assert _get(client, f"/api/sonduit{SURPRISE}", USER_A, headers=INGRESS).status_code == 200


def test_a_prefix_that_only_shares_a_stem_does_not_resolve(client):
    """The known-absent arm of the duality claim (AGENTS.md's negative-result rule):
    ``/api/sonduit-extra`` must not be stripped, so the request is a plain 404 rather
    than a route the middleware invented."""
    assert client.get(f"/api/sonduit-extra{SURPRISE}", headers=INGRESS).status_code == 404
    assert client.get(f"/api/sonduit{SURPRISE}", headers=INGRESS).status_code == 200


async def test_an_unhandled_fault_inside_the_route_still_500s(arms, monkeypatch):
    """Invariant 23's absence pin for this surface: the router registers NO exception
    handler, so a ``ValueError`` raised inside the route is still a 500 rather than a
    rewritten 4xx. Control first — unpatched, the same request answers 200. (The
    playlist-engine F1 lesson: a convenience handler here would change error
    semantics for every other route in the app.)"""
    client, _, _ = arms
    assert _get(client, SURPRISE, USER_A, seed=42).status_code == 200

    async def explode(*args, **kwargs):
        raise ValueError("handler-absence canary")

    monkeypatch.setattr(history, "recently_played_set", explode)
    client._transport.raise_server_exceptions = False
    assert _get(client, SURPRISE, USER_A, seed=42).status_code == 500


def test_the_route_is_added_by_exactly_one_include(client):
    """The surface is one route, not a namespace: a sibling path under the same
    prefix must not resolve, and the frozen path must."""
    assert client.get(SURPRISE).status_code == 200
    assert client.get("/api/library/nope").status_code == 404
    assert client.get("/api/library").status_code == 404
    assert client.get("/api/surprise").status_code == 404
