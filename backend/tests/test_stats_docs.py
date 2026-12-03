"""``docs/listening-stats.md`` — every documented sample byte-matches the routes.

Intent 7's docs rule, applied at intent 9's close.

The rule this file enforces: a sample response printed in the user docs is a
**test fixture in disguise**. If the docs and the code disagree, the docs are the
bug — so the docs are compared here against what the real routes actually return
over a corpus this file seeds, byte for byte (``json.dumps(body, indent=2)``, the
pretty-printing the docs use). Editing a response shape without editing the docs
fails; so does editing the docs away from the code (``tests/test_sync_journey.py``'s
docs-pin shape, applied to this surface).

Three halves:

* **the samples** — six surfaces, ten bodies, each re-emitted from the app and
  searched verbatim in the markdown. A drifted sample is a miss, not a formatting
  nit, so the needle is the whole pretty-printed body rather than field
  spot-checks: a reordered list or a score that gained a digit is still wrong even
  though every field "looks right".
* **the corpus table** — the docs explain their numbers with a table (4 plays,
  1 play + 2 skips, rating 80, the two NULL rows). Those numbers are asserted
  against the live bodies, so the explanation cannot be edited independently of the
  evidence printed above it.
* **the constants table** — the docs promise "tune here" with numbers, so the
  numbers must BE the constants. ``tests/test_stats_api.py`` pins the code side;
  this is the docs side, which is the one a retune tends to forget.

The corpus mirrors ``tests/test_surprise.py``'s discipline: a frozen
``history.now_utc`` so both decay terms and the 7-day window are exact rather than
a race with the host clock, ``get_or_insert_track`` for rows, and the honest-NULL
rows seeded beside the real ones (invariant 36) — the reason the documented
``play_count`` reads 0 on a track two NULL rows replayed.
"""

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.surprise import SURPRISE_MIN_WEIGHT
from app.db import history
from app.db.repositories import get_or_insert_track, set_user_rating
from app.main import create_app
from tests.ma_fixtures import MockMA

DOCS = Path(__file__).resolve().parents[2] / "docs" / "listening-stats.md"

# The frozen clock every stamp below offsets from, and invariant 16's format.
NOW = "2026-12-02T12:00:00.000000Z"
_STAMP = "%Y-%m-%dT%H:%M:%S.%fZ"
STAMP_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")

HA_ID = "01kd3n8r2y4f7a1c5e6b9d0f2a4c7e13"
HA_NAME = "Marlene"

# (item, title, artist, album, date_added age in days) — the docs' corpus table.
_TRACKS = [
    ("f-1", "Midnight City", "M83", "Hurry Up, We're Dreaming", 30),
    ("f-2", "Get Lucky", "Daft Punk", "Random Access Memories", 7),
    ("f-3", "No Metadata", None, None, 2),
]

# (item, user_id|None, kind, age_days). ``default`` owns 4 plays on f-1 and 1 play
# plus 2 skips on f-2; the two NULL rows replay f-2. That is the invariant-36 arm
# the docs' attribution section is about, and it is why the documented
# ``play_count`` reads 0 on a track that was demonstrably played twice.
_EVENTS = [
    ("f-1", "default", "play", 1),
    ("f-1", "default", "play", 1),
    ("f-1", "default", "play", 2),
    ("f-1", "default", "play", 3),
    ("f-2", "default", "play", 2),
    ("f-2", "default", "skip", 3),
    ("f-2", "default", "skip", 4),
    ("f-2", None, "play", 1),
    ("f-2", None, "play", 2),
    # The second documented viewer (Marlene): she played ALL THREE tracks today,
    # which is what makes her draw the empty one the docs print — every candidate
    # sits inside the 7-day exclusion window.
    ("f-1", HA_ID, "play", 0),
    ("f-2", HA_ID, "play", 0),
    ("f-3", HA_ID, "play", 0),
]

_RATINGS = [("f-2", "default", 80)]


def stamp(*, days: int = 0) -> str:
    base = datetime.strptime(NOW, _STAMP).replace(tzinfo=UTC)
    return (base - timedelta(days=days)).strftime(_STAMP)


@pytest.fixture()
def ma_app(tmp_path):
    """App on its own MockMA, with the startup reconcile's commands cleared."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as test_client:
        mock.requests.clear()
        yield test_client, mock


@pytest.fixture()
async def corpus(ma_app, monkeypatch):
    """The docs' corpus on a frozen clock."""
    client, mock = ma_app
    db = client.app.state.db
    ids: dict[str, int] = {}
    for item, title, artist, album, age_days in _TRACKS:
        row, created = await get_or_insert_track(
            db, "local--1", item, {"title": title, "artist": artist, "album": album}
        )
        assert created is True, f"{item} must be a new row"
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
    return client, mock


# The documented samples as data: (docs label, path, headers). A new documented
# sample is one line here plus one block in the docs, so a sample that silently
# stops being pinned cannot happen by accident.
_SAMPLES: list[tuple[str, str, dict[str, str]]] = [
    ("whoami, absent headers", "/api/whoami", {}),
    ("whoami, id header", "/api/whoami", {"X-Remote-User-Id": HA_ID}),
    (
        "whoami, id + display name",
        "/api/whoami",
        {"X-Remote-User-Id": HA_ID, "X-Remote-User-Display-Name": HA_NAME},
    ),
    ("tracks, default sort", "/api/tracks?limit=10", {}),
    ("tracks, sort=affinity", "/api/tracks?limit=10&sort=affinity", {}),
    ("summary", "/api/stats/summary?days=30", {}),
    ("history", "/api/stats/history?limit=5", {}),
    ("affinity", "/api/stats/affinity?limit=10", {}),
    ("surprise, seeded", "/api/library/surprise?limit=10&seed=13", {}),
    (
        "surprise, unseeded and fully excluded (a viewer who played everything today)",
        "/api/library/surprise?limit=10",
        {"X-Remote-User-Id": HA_ID},
    ),
    (
        "surprise, cold-start viewer",
        "/api/library/surprise?limit=10&seed=7",
        {"X-Remote-User-Id": "nobody"},
    ),
]


def _body(client: TestClient, path: str, headers: dict[str, str] | None = None) -> str:
    """The response body, pretty-printed the way the docs print it."""
    response = client.get(path, headers=headers or {})
    assert response.status_code == 200, f"{path} -> {response.status_code}: {response.text}"
    return json.dumps(json.loads(response.content), indent=2, ensure_ascii=False)


def _json(client: TestClient, path: str, headers: dict[str, str] | None = None):
    return json.loads(_body(client, path, headers))


@pytest.fixture(scope="module")
def doc_text() -> str:
    assert DOCS.exists(), f"{DOCS} is missing — the docs are part of this unit's contract"
    return DOCS.read_text(encoding="utf-8")


# ------------------------------------------------------------------ the samples


async def test_every_documented_sample_response_is_byte_exact(corpus, doc_text):
    """Step 4: each documented body appears VERBATIM in the docs.

    Whole-body needles on purpose. A response whose rows reordered, whose
    ``score`` gained a digit, or whose ``total`` changed is a docs bug even though
    every individual field still looks plausible. The failure names WHICH sample
    drifted, so the fix is a docs edit rather than a hunt.
    """
    client, _ = corpus
    drifted = [
        f"{label} ({path})"
        for label, path, headers in _SAMPLES
        if _body(client, path, headers) not in doc_text
    ]
    assert not drifted, "documented sample(s) no longer match the routes: " + "; ".join(drifted)


async def test_every_sampled_route_has_a_copy_pasteable_request_line(corpus, doc_text):
    """The samples are only samples if a reader can reproduce them: each sampled
    route is printed with its request line, and each sampled body is a JSON
    document. Without this, a body could be satisfied by a stray mention of one
    field somewhere in the page. (``_SAMPLES`` collapses to 8 distinct request
    lines because whoami's three arms share one path.)"""
    client, _ = corpus
    seen: set[str] = set()
    for _label, path, _headers in _SAMPLES:
        if path in seen:
            continue
        seen.add(path)
        assert f"GET {path} HTTP/1.1" in doc_text, path
        assert _body(client, path).startswith(("[", "{")), path
    assert len(seen) == 9


# ------------------------------------------------------- the corpus behind them


async def test_the_corpus_table_the_docs_print_is_what_the_routes_say(corpus):
    """The docs print a table explaining the samples; the table is checked against
    the live bodies so the explanation cannot drift from its own evidence."""
    client, _ = corpus
    summary = _json(client, "/api/stats/summary?days=30")
    assert (summary["window_days"], summary["plays"], summary["skips"]) == (30, 5, 2)

    tracks = _json(client, "/api/tracks?limit=10")
    by_id = {row["id"]: row for row in tracks["items"]}
    assert tracks["total"] == 3
    # Invariant 36's honest NULL, visible in a documented field: two NULL-user
    # plays on track 2 count for NOBODY, so the catalog projection stays 0. A read
    # that folded them into ``default`` would make the docs print a 2 here.
    assert by_id[2]["play_count"] == 0
    assert by_id[1]["play_count"] == 0
    assert by_id[2]["rating"] == 80  # the table's "own rating 80" row
    assert by_id[3]["artist"] is None and by_id[3]["album"] is None  # No Metadata
    # invariant 16: the stamped format the docs print is the repo's own.
    assert STAMP_SHAPE.match(by_id[1]["date_added"])

    affinity = _json(client, "/api/stats/affinity?limit=10")
    assert [row["track_id"] for row in affinity] == [2, 1, 3]
    assert list(affinity[0]["components"]) == [
        "rating",
        "play",
        "recency",
        "recency_added",
        "skip_ratio",
    ]

    # The two sort arms: same three rows, same total, different order — exactly
    # what the docs claim about the envelope being indistinguishable.
    default_rows = _json(client, "/api/tracks?limit=10")
    affinity_rows = _json(client, "/api/tracks?limit=10&sort=affinity")
    default_order = [row["id"] for row in default_rows["items"]]
    affinity_order = [row["id"] for row in affinity_rows["items"]]
    assert sorted(default_order) == sorted(affinity_order) == [1, 2, 3]
    assert default_rows["total"] == affinity_rows["total"] == 3
    assert default_order != affinity_order


async def test_the_documented_sort_order_equals_the_stats_endpoint_order(corpus):
    """The docs state that the Library's sort control and the stats endpoint cannot
    drift. That sentence is only honest while it is true, so it is asserted on the
    two surfaces' own outputs rather than against a restated formula (invariants
    29/37/38: one implementation, and no second copy even in a test)."""
    client, _ = corpus
    listed = [row["id"] for row in _json(client, "/api/tracks?limit=10&sort=affinity")["items"]]
    scored = [row["track_id"] for row in _json(client, "/api/stats/affinity?limit=10")]
    assert listed == scored == [2, 1, 3]


async def test_the_documented_surprise_is_seeded_and_writes_nothing(corpus):
    """Three claims the docs make about the draw, checked together: the seeded arm
    echoes the caller's seed and is re-askable byte-identically (which is what
    makes "send me the seed" a reproducible report), the unseeded arm answers
    ``seed: null`` (so nobody promises to replay the server's entropy), and neither
    writes a row nor touches MA (NFR-1 — a surprise is not a play)."""
    client, mock = corpus
    db = client.app.state.db
    tables = (
        "tracks",
        "user_ratings",
        "playback_history",
        "playlists",
        "playlist_items",
        "file_sync_meta",
        "sync_scrobble_events",
    )

    async def _dump() -> dict:
        return {
            table: [dict(row) for row in await db.query(f"SELECT * FROM {table} ORDER BY rowid")]
            for table in tables
        }

    before = await _dump()
    seeded = _body(client, "/api/library/surprise?limit=10&seed=13")
    assert json.loads(seeded)["seed"] == 13
    assert _body(client, "/api/library/surprise?limit=10&seed=13") == seeded, (
        "a documented seed is not deterministic, so the sample is not reproducible"
    )
    assert _json(client, "/api/library/surprise?limit=10")["seed"] is None

    assert mock.requests == []
    assert await _dump() == before


# ------------------------------------------------------------- the docs' tables


def test_the_constants_table_matches_the_constants(doc_text):
    """The docs' "tune here" table documents the frozen constants, so its numbers
    must BE the constants. ``tests/test_stats_api.py`` pins the code against the
    ratified table; this pins the docs against the code, which is the direction a
    retune forgets."""
    for key, value in history.AFFINITY_W.items():
        needle = f'`AFFINITY_W["{key}"]` | `{value}`'
        assert needle in doc_text, needle
    for name in (
        "AFFINITY_WINDOW_DAYS",
        "AFFINITY_RECENT_DECAY_DAYS",
        "AFFINITY_ADDED_DECAY_DAYS",
    ):
        needle = f"`{name}` | `{getattr(history, name)}`"
        assert needle in doc_text, needle
    assert f"`SURPRISE_MIN_WEIGHT` | `{SURPRISE_MIN_WEIGHT}`" in doc_text


def test_the_docs_name_every_surface_and_attribution_arm_they_promise(doc_text):
    """An absence pin for the reader's entry points and the content the unit spec
    makes mandatory: each documented endpoint has a heading, and the attribution
    arms (fact 2's NULL story, the restart/seed rule, the untouched HA user
    registry) plus the surprise semantics are present. Drop one and this fails —
    the alternative is a support question answered by a page nobody re-reads."""
    for heading in (
        "## `GET /api/whoami`",
        "## `GET /api/stats/summary?days=`",
        "## `GET /api/stats/history?limit=`",
        "## `GET /api/stats/affinity?limit=`",
        "## `GET /api/tracks?sort=affinity`",
        "## `GET /api/library/surprise`",
        "## The constants table",
        "## The attribution reality",
        "## NOT-VERIFIED checklist",
    ):
        assert heading in doc_text, heading

    for phrase in (
        "context.user_id",  # the acting-user arm
        "user_id = NULL",  # the originless arm
        "automation",  # what produces it
        "re-announce is not a",  # the restart / seed rule
        "config/auth/list",  # the HA registry is never consulted
        "SURPRISE_MIN_WEIGHT = 0.05",  # the floor, in prose as well as the table
        "7-day exclusion",
        "?seed=",  # the documented passthrough
    ):
        assert phrase in doc_text, phrase
