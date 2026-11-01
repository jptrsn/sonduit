"""GET /api/playback-plan route tests (unit-02 steps 1-2, criteria 1-5).

Mirror of test_playlists_api.py style (client fixture + X-Remote-User-Id).
Where the MA request log matters the app is built explicitly with a MockMA
whose log is cleared after startup (the lifespan provider-scope reconcile
issues a leading `providers` call) — a plan GET must add **zero** commands
(criterion 1, invariants 2/18/NFR-1).
"""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.ma_fixtures import BASE, PROXY_ALBUM, SPOTIFY, MockMA

PLAN_ITEM_KEYS = {
    "track",
    "provider",
    "provider_item_id",
    "stream_url",
    "duration",
    "artwork_url",
    "next_hint",
    "title",
    "artist",
    "album",
    "uri",
    "queue_item_id",
}


@pytest.fixture()
def ma_client(tmp_path):
    """TestClient (lifespan-run) + MockMA whose log is cleared post-startup."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as client:
        # The startup scope reconcile is not a plan request: clear its
        # leading `providers` call so "log empty" pins only the GETs below.
        mock.requests.clear()
        yield client, mock


def _seed_playlist(client, name="PL", headers=None, n=3):
    items = [
        {
            "provider": "local",
            "provider_item_id": f"k{i}",
            "title": f"Track {i}",
            "duration": 100 + i,
        }
        for i in range(n)
    ]
    response = client.post("/api/playlists", json={"name": name, "items": items}, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


def _track_ids(client, pid):
    return [item["id"] for item in client.get(f"/api/playlists/{pid}/items").json()]


# ------------------------------------------------------------- playlist path


def test_playlist_plan_full_field_set(client):
    """Criterion 1: shapes, selector echo, frozen PlanItem keys, nulls."""
    pid = _seed_playlist(client)
    response = client.get("/api/playback-plan", params={"playlist_id": pid})
    assert response.status_code == 200
    body = response.json()

    assert set(body) == {"selector", "playlist", "generated_at", "items"}
    assert body["selector"] == "playlist_id"
    assert body["playlist"] == {"id": pid, "name": "PL", "is_smart": False}
    assert body["generated_at"]  # non-empty stamp
    assert [i["provider_item_id"] for i in body["items"]] == ["k0", "k1", "k2"]

    for item in body["items"]:
        assert set(item) == PLAN_ITEM_KEYS  # exactly the frozen field set
        assert item["stream_url"] is None
        assert item["queue_item_id"] is None
        assert item["uri"] == f"local://track/{item['provider_item_id']}"
    assert body["items"][0]["next_hint"] == {
        "provider": "local",
        "provider_item_id": "k1",
        "uri": "local://track/k1",
    }
    assert body["items"][-1]["next_hint"] is None
    assert body["items"][0]["track"]["title"] == "Track 0"


def test_track_id_plan_shape(client):
    pid = _seed_playlist(client)
    track_id = _track_ids(client, pid)[1]
    response = client.get("/api/playback-plan", params={"track_id": track_id})
    assert response.status_code == 200
    body = response.json()
    assert body["selector"] == "track_id"
    assert body["playlist"] is None  # non-playlist selector (D6)
    (item,) = body["items"]
    assert item["provider_item_id"] == "k1"
    assert item["next_hint"] is None


def test_empty_playlist_plan_returns_empty_items(client):
    pid = _seed_playlist(client, name="Zero", n=0)
    response = client.get("/api/playback-plan", params={"playlist_id": pid})
    assert response.status_code == 200
    assert response.json()["items"] == []  # not a 404


# ------------------------------------------------------------------ XOR 422s


def test_no_selector_422(client):
    assert client.get("/api/playback-plan").status_code == 422


def test_two_selectors_422(client):
    pid = _seed_playlist(client)
    response = client.get("/api/playback-plan", params={"playlist_id": pid, "track_id": 1})
    assert response.status_code == 422


def test_provider_without_item_id_422(client):
    response = client.get("/api/playback-plan", params={"provider": "local"})
    assert response.status_code == 422


def test_item_id_without_provider_422(client):
    response = client.get("/api/playback-plan", params={"item_id": "k0"})
    assert response.status_code == 422


# ---------------------------------------------------------------------- 404s


def test_missing_playlist_404_structured(client):
    response = client.get("/api/playback-plan", params={"playlist_id": 999999})
    assert response.status_code == 404
    assert response.json() == {
        "error": {"type": "playlist_not_found", "detail": "playlist 999999 not found"}
    }


def test_foreign_playlist_404_owner_scoping(client):
    """Criterion 3: bob's playlist is invisible to the default user (404)."""
    pid = _seed_playlist(client, name="bobs", headers={"X-Remote-User-Id": "bob"})
    response = client.get("/api/playback-plan", params={"playlist_id": pid})
    assert response.status_code == 404
    assert response.json()["error"]["type"] == "playlist_not_found"
    # The owner still gets their plan.
    mine = client.get(
        "/api/playback-plan", params={"playlist_id": pid}, headers={"X-Remote-User-Id": "bob"}
    )
    assert mine.status_code == 200
    assert mine.json()["playlist"]["name"] == "bobs"


def test_missing_track_id_404_structured(client):
    response = client.get("/api/playback-plan", params={"track_id": 999999})
    assert response.status_code == 404
    assert response.json() == {
        "error": {"type": "track_not_found", "detail": "track 999999 not found"}
    }


# ---------------------------------------------------------------- zero MA


def test_plan_gets_issue_zero_ma_commands(ma_client):
    """Criterion 1: the MA mock received zero commands for both plan paths."""
    client, mock = ma_client
    pid = _seed_playlist(client)
    track_id = _track_ids(client, pid)[0]
    assert mock.requests == []  # seeding is DB-side only

    assert client.get("/api/playback-plan", params={"playlist_id": pid}).status_code == 200
    assert client.get("/api/playback-plan", params={"track_id": track_id}).status_code == 200
    assert mock.requests == []  # no MA command was ever sent (invariant 18)


# ------------------------------------------------- un-indexed (provider, item_id)


def _commands(mock):
    """Commands recorded in the mock's request log (criterion 4 call count)."""
    return [body.get("command") for _, body in mock.requests]


def test_unindexed_plan_full_shape_and_single_ma_call(ma_client):
    """Criterion 4: one music/item_by_uri; track/queue/stream nulls."""
    client, mock = ma_client
    response = client.get("/api/playback-plan", params={"provider": SPOTIFY, "item_id": "T1"})
    assert response.status_code == 200
    body = response.json()

    assert set(body) == {"selector", "playlist", "generated_at", "items"}
    assert body["selector"] == "provider_item_id"
    assert body["playlist"] is None  # non-playlist selector (D6)
    assert body["generated_at"]
    (item,) = body["items"]
    assert set(item) == PLAN_ITEM_KEYS  # exactly the frozen field set
    assert item["track"] is None  # un-indexed candidate
    assert item["stream_url"] is None
    assert item["queue_item_id"] is None
    assert item["next_hint"] is None
    assert (item["provider"], item["provider_item_id"]) == (SPOTIFY, "T1")
    assert item["uri"] == f"{SPOTIFY}://track/T1"
    assert item["title"] == "Get Lucky"
    assert item["artist"] == "Daft Punk"
    assert item["album"] == "Random Access Memories"
    assert item["duration"] == 369
    assert item["artwork_url"] == f"{BASE}/imageproxy/{PROXY_ALBUM}"
    assert _commands(mock) == ["music/item_by_uri"]  # exactly one, nothing else


def test_unindexed_plan_unknown_item_404_candidate_not_found(ma_client):
    """Criterion 4: MA 404 -> structured 404 candidate_not_found (D6)."""
    client, mock = ma_client
    response = client.get("/api/playback-plan", params={"provider": SPOTIFY, "item_id": "NOPE"})
    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "type": "candidate_not_found",
            "detail": "no MA item for spotify--s://track/NOPE",
        }
    }
    assert _commands(mock) == ["music/item_by_uri"]


def test_unindexed_plan_writes_nothing(tmp_path):
    """Criterion 5: un-indexed selector leaves zero new rows (invariant 2).

    Reads the temp DB over a side sqlite3 connection (WAL readers do not
    block the app's writer) so the before/after compare observes the same
    file the route wrote through.
    """
    db_path = tmp_path / "sonduit.db"
    mock = MockMA()
    app = create_app(db_path=db_path, ma_client=mock.client())

    def dump(table):
        con = sqlite3.connect(db_path)
        try:
            return con.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
        finally:
            con.close()

    def track_count():
        con = sqlite3.connect(db_path)
        try:
            return con.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]
        finally:
            con.close()

    tables = ("tracks", "playlist_items", "user_ratings")
    with TestClient(app) as client:
        _seed_playlist(client)  # seeds indexed rows the GET must not touch
        before = {table: dump(table) for table in tables}
        count_before = track_count()

        response = client.get("/api/playback-plan", params={"provider": SPOTIFY, "item_id": "T1"})
        assert response.status_code == 200  # SPOTIFY/T1 is absent from tracks
        assert response.json()["items"][0]["track"] is None

        assert {table: dump(table) for table in tables} == before
        assert track_count() == count_before


def test_unindexed_plan_ma_error_passes_through_502(ma_client):
    """Fact 12: MA errors ride the existing ma_error handler — no new one."""
    client, mock = ma_client
    _seed_playlist(client)  # seed first: the failure must not mask setup
    mock.fail = "http500"
    response = client.get("/api/playback-plan", params={"provider": SPOTIFY, "item_id": "T1"})
    assert response.status_code == 502
    assert response.json()["error"]["type"] == "ma_error"
