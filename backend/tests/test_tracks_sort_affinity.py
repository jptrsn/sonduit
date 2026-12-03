"""``GET /api/tracks?sort=affinity`` — D4's order on the catalog surface (U6).

Every test cites the invariant or spec requirement it guards. The route gained
ONE optional parameter (the unit spec freezes the ``app/api/tracks.py`` diff to
the sort param alone), so the pins split into two halves:

* **the default arm is byte-identical** — an explicit ``sort=date_added`` and an
  absent one answer the same bytes, through the untouched ``list_tracks`` path.
  ``tests/test_tracks_api.py`` stays UNMODIFIED and passing; these tests are the
  extension, not a replacement.
* **the affinity arm equals ``GET /api/stats/affinity``** — the order is compared
  LIVE against U3's own surface (criterion 2's "live-compare, not fixture"). No
  test here re-implements D4: invariants 37/38 allow exactly one implementation
  (``app/db/history.py``), and a second copy in the suite would be the drift this
  criterion exists to catch. What IS pinned by hand is the expected id ORDER as
  data — derived once from D4's formula in the comment beside the corpus — so an
  implementation that answered the catalog order under ``sort=affinity`` fails
  even while both surfaces agree with each other.

The corpus is deliberately hostile to a copy-paste of the default order: the two
orders differ at the front AND inside each search subset, the t5/t6 pair shares a
``date_added`` so the two arms' opposite tie-breaks (``id DESC`` vs ``id ASC``)
are both observable, and the honest-NULL rows (invariant 36) replay the
default-arm leader so a read that counted them would move it.
"""

import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db import history
from app.db.repositories import get_or_insert_track, set_user_rating
from app.db.users import DEFAULT_USER_ID
from app.main import create_app
from tests.ma_fixtures import MockMA

USER_A = "alice"
USER_B = "bob"

TRACKS = "/api/tracks"
AFFINITY = "/api/stats/affinity"
INGRESS = {"X-Ingress-Path": "/api/sonduit"}

# The frozen clock (test_stats_api.py's idiom): every stamp below is an offset
# from it and the data layer's ``now_utc`` is pinned to the same instant, so the
# 90-day window and both decay terms are exact rather than a race with the host.
NOW = "2026-12-02T12:00:00.000000Z"
_STAMP = "%Y-%m-%dT%H:%M:%S.%fZ"

# invariant 16's stamp format, and the frozen TrackOut key set (the row shape is
# the contract: the affinity arm must not smuggle a ``score`` in).
STAMP_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")
TRACK_OUT_KEYS = {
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


def stamp(*, days: int = 0) -> str:
    """An invariant-16 stamp ``days`` before :data:`NOW`."""
    base = datetime.strptime(NOW, _STAMP).replace(tzinfo=UTC)
    return (base - timedelta(days=days)).strftime(_STAMP)


# (item, title, artist, album, date_added age in days). Insertion order fixes the
# ids at 1..6 (``get_or_insert_track`` against an empty file).
#
# Titles carry one of exactly two searchable tokens — "Probe" (t1/t2/t4) and
# "Solo" (t3/t5/t6) — and no artist or album contains either substring (or a "p"
# / "solo" that would widen a LIKE), so ``q`` composes with either sort arm
# against a known membership instead of an accidental one.
#
# t5 and t6 share a date_added on purpose: the default arm breaks that tie on
# ``id DESC`` (6 before 5) and the affinity arm on ``id ASC`` (5 before 6), so one
# corpus observes both tie-breaks and a route that ignored ``sort`` cannot satisfy
# both arms.
_TRACKS = [
    ("t1", "Aa Probe", "Ann Alpha", "First Album", 200),
    ("t2", "Bb Probe", "Bo Beta", "Second Album", 5),
    ("t3", "Cc Solo", "Cy Gamma", "Third Album", 100),
    ("t4", "Dd Probe", "Di Delta", "Fourth Album", 50),
    ("t5", "Ee Solo", "Ed Epsilon", "Fifth Album", 1),
    ("t6", "Ff Solo", "Fa Zeta", "Sixth Album", 1),
]

# (item, user_id|None, kind, age_days). alice: t1 is her heavy play, t2 one play,
# t4 one play plus three skips (the subtracted term), t3 rated 100 and never
# played (the rating + cold-start arms). bob: t6 is his heavy play and nothing
# else — so HIS order is t6-first while alice's is t3-first, the per-user claim
# (invariant 7) with no shared rows between them.
#
# The NULL rows (invariant 36's honest NULL) replay t5, which the DEFAULT arm puts
# at the front of the list: if any read counted them, t5 would jump in both
# users' affinity orders too.
_EVENTS = [
    ("t1", USER_A, "play", 1),
    ("t1", USER_A, "play", 1),
    ("t1", USER_A, "play", 2),
    ("t1", USER_A, "play", 3),
    ("t2", USER_A, "play", 2),
    ("t4", USER_A, "play", 3),
    ("t4", USER_A, "skip", 3),
    ("t4", USER_A, "skip", 3),
    ("t4", USER_A, "skip", 4),
    ("t6", USER_B, "play", 1),
    ("t6", USER_B, "play", 1),
    ("t6", USER_B, "play", 2),
    ("t6", USER_B, "play", 3),
    ("t5", None, "play", 1),
    ("t5", None, "play", 1),
    ("t5", None, "play", 2),
    ("t5", None, "skip", 2),
]

# (item, user, rating). t3 is alice's 100 (the rating term carries it to the top
# of her order with zero plays); t2 is an EXPLICIT 0 — distinguishable from
# unrated only by the row's existence, and worth keeping on this arm too.
_RATINGS = [("t3", USER_A, 100), ("t2", USER_A, 0)]

# The orders, written ONCE against the corpus above from intent D4's formula
# (weights 0.45/0.30/0.15/0.10/0.10, decays 30/60, window 90) and then
# cross-checked LIVE against /api/stats/affinity below. Hand-derived for alice:
#   t3  0.45·1.00 + 0.10·exp(-100/60)                                     ≈ 0.4689
#   t1  0.30·1.00 + 0.15·exp(-1/30)  + 0.10·exp(-200/60)                  ≈ 0.4486
#   t2  0.30·(log2/log5) + 0.15·exp(-2/30) + 0.10·exp(-5/60)              ≈ 0.3615
#   t4  0.30·(log2/log5) + 0.15·exp(-3/30) + 0.10·exp(-50/60) − 0.10·1.5  ≈ 0.1584
#   t5  0.10·exp(-1/60)                                                    ≈ 0.09835
#   t6  0.10·exp(-1/60)              (exactly equal to t5 ⇒ track_id ASC)
_ALICE_ORDER = [3, 1, 2, 4, 5, 6]
# bob: t6 leads on his own four plays (0.30 + 0.15·exp(-1/30) + 0.10·exp(-1/60)
# ≈ 0.5434); everything else is a cold start ordered by the recency_added term.
_BOB_ORDER = [6, 5, 2, 4, 3, 1]
# The default arm on the same corpus: ``date_added DESC, id DESC`` — the t5/t6
# pair reversed against the affinity arm, and the front half reversed against
# alice's order.
_DEFAULT_ORDER = [6, 5, 2, 4, 3, 1]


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
    """The corpus above on a frozen clock.

    ``date_added`` is moved by a direct UPDATE (invariant 3 forbids the APP
    rewriting it, and a fixture needing a 200-day-old cold-start term cannot get
    one from the sanctioned primitive); creation still goes through
    ``get_or_insert_track``, so the row shape is the real one.
    """
    client, mock = ma_app
    db = client.app.state.db
    ids: dict[str, int] = {}
    for index, (item, title, artist, album, age_days) in enumerate(_TRACKS, start=1):
        row, created = await get_or_insert_track(
            db, "local", item, {"title": title, "artist": artist, "album": album}
        )
        assert created is True and row["id"] == index, "the orders above fix the ids"
        ids[item] = row["id"]
        await db.execute(
            "UPDATE tracks SET date_added = ? WHERE id = ?", (stamp(days=age_days), row["id"])
        )
    for item, user_id, kind, days in _EVENTS:
        await db.execute(
            "INSERT INTO playback_history (user_id, track_id, kind, source, occurred_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (user_id, ids[item], kind, "telemetry", stamp(days=days)),
        )
    for item, user, rating in _RATINGS:
        await set_user_rating(db, ids[item], user, rating)
    monkeypatch.setattr(history, "now_utc", lambda: NOW)
    return client, mock, ids


def _get(client, user=None, headers=None, **params):
    sent = dict(headers or {})
    if user is not None:
        sent["X-Remote-User-Id"] = user
    return client.get(TRACKS, params=params, headers=sent)


def _ids(body):
    return [item["id"] for item in body["items"]]


def _affinity_ids(client, user, **params):
    """The LIVE stats surface — criterion 2's compare target, never a fixture."""
    headers = {"X-Remote-User-Id": user} if user is not None else {}
    response = client.get(AFFINITY, params=params, headers=headers)
    assert response.status_code == 200
    return [row["track_id"] for row in response.json()]


# ============================================================ the two orders


async def test_sort_affinity_answers_the_hand_derived_affinity_order(seeded):
    """The positive claim, against data rather than against the implementation: the
    six ids come back in D4's order, which is NOT the catalog order. A route that
    ignored ``sort`` (or fell through to ``list_tracks``) answers the default order
    here and fails."""
    client, _, _ = seeded
    assert _ids(_get(client, USER_A, sort="affinity", limit=100).json()) == _ALICE_ORDER
    # Control: the same corpus on the default arm is a different order.
    assert _ids(_get(client, USER_A, limit=100).json()) == _DEFAULT_ORDER


async def test_sort_affinity_order_equals_the_stats_affinity_endpoint(seeded):
    """Criterion 2's live compare (invariant 29's drift rule): the catalog's
    affinity order IS ``GET /api/stats/affinity``'s order over the same corpus, for
    BOTH users. Comparing the two surfaces rather than re-deriving D4 is what makes
    a divergence between this route and U3's single implementation a failure."""
    client, _, _ = seeded
    for user, expected in ((USER_A, _ALICE_ORDER), (USER_B, _BOB_ORDER)):
        catalog = _ids(_get(client, user, sort="affinity", limit=100).json())
        stats = _affinity_ids(client, user, limit=200)
        assert catalog == expected, user
        assert catalog == stats, user


async def test_the_affinity_order_is_per_user(seeded):
    """Invariant 7 on the new arm: the order is the REQUESTER's affinity. alice's
    heavy track is t1, bob's is t6, and neither sees the other's ordering."""
    client, _, _ = seeded
    assert _ids(_get(client, USER_A, sort="affinity", limit=100).json()) == _ALICE_ORDER
    assert _ids(_get(client, USER_B, sort="affinity", limit=100).json()) == _BOB_ORDER


async def test_the_tie_pair_is_ordered_oppositely_by_the_two_arms(seeded):
    """The tie-break claim made directly: t5 and t6 share a ``date_added``, so the
    default arm's ``id DESC`` and D4's ``track_id ASC`` must disagree. This is the
    arm a "sort=affinity just reuses the default query" implementation passes every
    other test on and fails on this one."""
    client, _, _ = seeded
    default = _ids(_get(client, USER_A, sort="date_added", limit=100).json())
    affinity = _ids(_get(client, USER_A, sort="affinity", limit=100).json())
    assert default.index(6) < default.index(5)
    assert affinity.index(5) < affinity.index(6)


async def test_null_user_history_moves_nobody_order(seeded):
    """Invariant 36's honest NULL on the new arm. The four NULL rows replay t5
    (three plays and a skip): if any read counted them for a real user, t5 scores
    ≈0.497 and would jump to FIRST for alice, and the headerless default user's
    order would stop being the pure cold-start order. Both are asserted, and the
    control is the same corpus with the NULL rows present but attributed to nobody.
    """
    client, _, _ = seeded
    # t5 is the NULL rows' subject: 0.0984 (last-but-one, tied with t6) for alice,
    # not the 0.497 the NULL plays would give it.
    assert _ids(_get(client, USER_A, sort="affinity", limit=100).json()) == _ALICE_ORDER
    assert _ids(_get(client, USER_B, sort="affinity", limit=100).json()) == _BOB_ORDER
    # The default user has no rows of their own: every track is a cold start, so the
    # order is the recency_added term alone with the id-ASC tie-break. NULL history
    # counts for nobody — including the user nobody is.
    assert _ids(_get(client, DEFAULT_USER_ID, sort="affinity", limit=100).json()) == [
        5,
        6,
        2,
        4,
        3,
        1,
    ]


async def test_the_rating_join_is_the_requesters_on_the_affinity_arm(seeded):
    """Invariant 6 on the new arm: the rows are global, the joined ``rating`` is the
    resolved user's. t3 is alice's 100 and unrated for bob; t2 is alice's EXPLICIT
    0 and absent for bob — both must read 0 for bob, never alice's value."""
    client, _, _ = seeded
    alice = {
        row["id"]: row["rating"]
        for row in _get(client, USER_A, sort="affinity", limit=100).json()["items"]
    }
    bob = {
        row["id"]: row["rating"]
        for row in _get(client, USER_B, sort="affinity", limit=100).json()["items"]
    }
    assert (alice[3], bob[3]) == (100, 0)
    assert (alice[2], bob[2]) == (0, 0)


async def test_the_rows_are_the_frozen_track_out_shape(seeded):
    """The frozen list shape: ``{items, total}`` unchanged and every item exactly
    the ``TrackOut`` key set — no ``score``/``components`` smuggled in (U3's
    affinity route is the score surface), with the real invariant-16 projections."""
    client, _, _ = seeded
    body = _get(client, USER_A, sort="affinity", limit=100).json()
    assert set(body) == {"items", "total"}
    assert body["total"] == len(_TRACKS)
    for item in body["items"]:
        assert set(item) == TRACK_OUT_KEYS
    assert STAMP_SHAPE.match(body["items"][0]["date_added"])


# ================================================== the default arm is frozen


async def test_an_explicit_sort_date_added_is_byte_identical_to_omitting_it(seeded):
    """The "default behavior byte-identical" half of the contract: the parameter is
    additive, and naming the default is the same request as not naming it."""
    client, _, _ = seeded
    omitted = _get(client, USER_A, limit=100)
    explicit = _get(client, USER_A, limit=100, sort="date_added")
    assert omitted.status_code == 200
    assert explicit.status_code == 200
    assert omitted.content == explicit.content


async def test_total_is_the_catalog_count_regardless_of_sort(seeded):
    """The frozen envelope claim: ``total`` = the catalog row count on BOTH arms,
    and a page is exactly the slice of the same total order (``affinity_rows``' own
    paging property, now observable on this surface)."""
    client, _, _ = seeded
    for user in (USER_A, USER_B):
        for sort in ("date_added", "affinity"):
            whole = _get(client, user, limit=100, sort=sort).json()
            assert whole["total"] == len(_TRACKS), (user, sort)
            for offset in range(len(_TRACKS)):
                page = _get(client, user, limit=2, offset=offset, sort=sort).json()
                assert page["items"] == whole["items"][offset : offset + 2], (user, sort, offset)
                assert page["total"] == len(_TRACKS)


async def test_an_unknown_sort_is_fasts_422(seeded):
    """The sort values are the Literal's two arms (the route's existing bound arms
    are the precedent): an unknown value is the client's error, never a silent
    fall-through to the default order — a client that mistyped ``affinity`` must
    not be shown the catalog order and believe it is affinity."""
    client, _, _ = seeded
    for sort in ("bogus", "Score", "Date_Added", "", "1"):
        response = _get(client, USER_A, sort=sort)
        assert response.status_code == 422, sort
        assert "detail" in response.json()


# ------------------------------------------------------- reads only, both arms


async def test_both_sort_arms_write_nothing_and_call_no_ma(seeded):
    """NFR-1 / invariant 2 on the new arm: ranking is pure SQL over history +
    ratings + tracks. The MA command log stays empty (the startup reconcile
    cleared) and both tables are byte-identical across every arm, including a
    paged affinity sweep and the ``q`` combination."""
    client, mock, _ = seeded
    db = client.app.state.db
    before_tracks = [dict(row) for row in await db.query("SELECT * FROM tracks ORDER BY id")]
    before_history = [
        dict(row) for row in await db.query("SELECT * FROM playback_history ORDER BY id")
    ]
    for user in (USER_A, USER_B, DEFAULT_USER_ID):
        for sort in ("date_added", "affinity"):
            assert _get(client, user, sort=sort, limit=3, offset=3).status_code == 200
            assert _get(client, user, sort=sort, q="Probe").status_code == 200
    assert mock.requests == []
    after_tracks = [dict(row) for row in await db.query("SELECT * FROM tracks ORDER BY id")]
    after_history = [
        dict(row) for row in await db.query("SELECT * FROM playback_history ORDER BY id")
    ]
    assert after_tracks == before_tracks
    assert after_history == before_history


# --------------------------------------------------------------- q composes


async def test_q_and_sort_affinity_compose(seeded):
    """The toolbar carries a search field AND a sort control, so the two must
    compose: the filter comes from ``list_tracks``, the order from D4. "Probe"
    matches t1/t2/t4, whose relative affinity order is t1 ≻ t2 ≻ t4 — NOT their
    catalog order (t2 ≻ t4 ≻ t1); "Solo" matches t3/t5/t6 → t3 ≻ t5 ≻ t6 against
    the catalog's t6 ≻ t5 ≻ t3. ``total`` is the filtered count on both arms."""
    client, _, _ = seeded
    probe = _get(client, USER_A, sort="affinity", q="Probe").json()
    assert _ids(probe) == [1, 2, 4]
    assert probe["total"] == 3
    assert _ids(_get(client, USER_A, q="Probe").json()) == [2, 4, 1]

    solo = _get(client, USER_A, sort="affinity", q="Solo").json()
    assert _ids(solo) == [3, 5, 6]
    assert solo["total"] == 3
    assert _ids(_get(client, USER_A, q="Solo").json()) == [6, 5, 3]


async def test_a_filtered_page_is_the_slice_of_the_filtered_order(seeded):
    """Paging over a filtered affinity list: the window is a slice of the SAME
    order, so the toolbar's virtualized paging cannot reshuffle between requests."""
    client, _, _ = seeded
    whole = _ids(_get(client, USER_A, sort="affinity", q="Solo", limit=100).json())
    for offset in range(len(whole)):
        page = _ids(_get(client, USER_A, sort="affinity", q="Solo", limit=2, offset=offset).json())
        assert page == whole[offset : offset + 2], offset


async def test_the_affinity_arm_is_served_under_the_ingress_prefix_too(seeded):
    """Invariants 10/14: the toolbar's sort control lives in the panel, so the
    prefixed request must answer the same bytes as the bare one."""
    client, _, _ = seeded
    bare = _get(client, USER_A, sort="affinity", limit=100)
    prefixed = client.get(
        "/api/sonduit/api/tracks",
        params={"sort": "affinity", "limit": 100},
        headers={"X-Remote-User-Id": USER_A, **INGRESS},
    )
    assert prefixed.status_code == 200
    assert prefixed.content == bare.content
