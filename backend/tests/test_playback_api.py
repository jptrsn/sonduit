"""GET /api/playback-plan route tests (unit-02 step 1, criteria 1-3, 5).

Mirror of test_playlists_api.py style (client fixture + X-Remote-User-Id).
Where the MA request log matters the app is built explicitly with a MockMA
whose log is cleared after startup (the lifespan provider-scope reconcile
issues a leading `providers` call) — a plan GET must add **zero** commands
(criterion 1, invariants 2/18/NFR-1).
"""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.ma_fixtures import MockMA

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
