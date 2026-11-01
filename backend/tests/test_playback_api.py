"""Playback plan API route tests (unit-02: GET plan, POST play, queue GET).

Steps 1-2 (criteria 1-5) cover GET /playback-plan; step 3 adds
POST /playback-plan/play (criterion 6: exactly one `player_queues/play_media`
with ordered URIs and option "replace"; enriched `queue_item_id`s +
next_hint ids) and GET /api/players/{id}/queue (criterion 3's never-played
IDLE/null shape), the `player_not_found` pre-check 404s, the > 500 readback
cap (fact 11), and MA 502 pass-through (fact 12).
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
from tests.ma_fixtures import BASE, KITCHEN, PROXY_ALBUM, SPOTIFY, MockMA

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


# ------------------------------------------------------- POST /playback-plan/play


def _args_for(mock, command):
    """Args of every recorded request with that command (payload contracts)."""
    return [body["args"] for _, body in mock.requests if body.get("command") == command]


def test_play_playlist_single_play_media_call_and_enriched_readback(ma_client):
    """Criterion 6: one play_media (ordered URIs, option "replace") and the
    queue-bound enrichment (D3/D6): sequential queue_item_ids, next_hint
    ids, last next_hint null, queue snapshot playing/0."""
    client, mock = ma_client
    pid = _seed_playlist(client)
    response = client.post(
        "/api/playback-plan/play", json={"player_id": KITCHEN, "playlist_id": pid}
    )
    assert response.status_code == 200
    body = response.json()

    assert _args_for(mock, "player_queues/play_media") == [
        {
            "queue_id": KITCHEN,
            "media": ["local://track/k0", "local://track/k1", "local://track/k2"],
            "option": "replace",
        }
    ]  # EXACTLY one, args verbatim (D6)
    assert set(body) == {"selector", "playlist", "generated_at", "items", "queue"}
    assert body["selector"] == "playlist_id"
    assert body["playlist"] == {"id": pid, "name": "PL", "is_smart": False}
    items = body["items"]
    assert [i["queue_item_id"] for i in items] == ["qi-1", "qi-2", "qi-3"]
    assert items[0]["next_hint"]["queue_item_id"] == "qi-2"
    assert items[1]["next_hint"]["queue_item_id"] == "qi-3"
    assert items[2]["next_hint"] is None  # last entry (D3)
    assert body["queue"] == {"queue_id": KITCHEN, "state": "playing", "current_index": 0}


def test_play_body_selector_xor_422s(ma_client):
    """D6: the play body carries the same selector XOR (422 before any MA call)."""
    client, mock = ma_client
    base = {"player_id": KITCHEN}
    assert client.post("/api/playback-plan/play", json=base).status_code == 422
    two = {**base, "playlist_id": 1, "track_id": 2}
    assert client.post("/api/playback-plan/play", json=two).status_code == 422
    half = {**base, "provider": "local"}
    assert client.post("/api/playback-plan/play", json=half).status_code == 422
    assert mock.requests == []


def test_play_unknown_player_404_player_not_found(ma_client):
    """D6 pre-check: existence only (no availability 422), before play_media."""
    client, mock = ma_client
    pid = _seed_playlist(client)
    response = client.post(
        "/api/playback-plan/play", json={"player_id": "ghost-speaker", "playlist_id": pid}
    )
    assert response.status_code == 404
    assert response.json() == {
        "error": {"type": "player_not_found", "detail": "player ghost-speaker not found"}
    }
    assert _args_for(mock, "player_queues/play_media") == []


def test_play_unknown_track_404_with_zero_play_media(ma_client):
    """Pre-check ordering: the plan is built before the queue command."""
    client, mock = ma_client
    response = client.post(
        "/api/playback-plan/play", json={"player_id": KITCHEN, "track_id": 999999}
    )
    assert response.status_code == 404
    assert response.json() == {
        "error": {"type": "track_not_found", "detail": "track 999999 not found"}
    }
    assert _args_for(mock, "player_queues/play_media") == []


# ------------------------------------------------- GET /players/{id}/queue


def test_queue_get_never_played_then_after_play(ma_client):
    """Criterion 3: never-played is the IDLE/null shape; after play the
    snapshot points at item 1 (D6 field subsets: 5 / 3 fields)."""
    client, _mock = ma_client
    never = client.get(f"/api/players/{KITCHEN}/queue")
    assert never.status_code == 200
    body = never.json()
    assert set(body) == {
        "queue_id",
        "state",
        "current_index",
        "current_item",
        "next_item",
        "elapsed_time",
    }
    assert body["queue_id"] == KITCHEN
    assert body["state"] == "idle"
    assert body["current_index"] is None
    assert body["current_item"] is None
    assert body["next_item"] is None

    pid = _seed_playlist(client)
    played = client.post("/api/playback-plan/play", json={"player_id": KITCHEN, "playlist_id": pid})
    assert played.status_code == 200
    after = client.get(f"/api/players/{KITCHEN}/queue").json()
    assert after["state"] == "playing"
    assert after["current_item"]["queue_item_id"] == "qi-1"
    assert after["current_item"]["uri"] == "local://track/k0"
    assert set(after["current_item"]) == {
        "queue_item_id",
        "uri",
        "title",
        "artist",
        "artwork_url",
    }
    assert set(after["next_item"]) == {"queue_item_id", "uri", "title"}
    assert after["next_item"]["queue_item_id"] == "qi-2"


def test_queue_get_unknown_player_404_player_not_found(ma_client):
    """The mock answers JSON null for an unregistered player — the
    pre-check must answer 404 instead (D6)."""
    client, _mock = ma_client
    response = client.get("/api/players/ghost-speaker/queue")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"type": "player_not_found", "detail": "player ghost-speaker not found"}
    }


def test_queue_get_ma_500_answers_502_ma_error(ma_client):
    """Fact 12: MA errors keep riding the existing 502/503 handlers."""
    client, mock = ma_client
    mock.fail = "http500"
    response = client.get(f"/api/players/{KITCHEN}/queue")
    assert response.status_code == 502
    assert response.json()["error"]["type"] == "ma_error"


# ------------------------------------------------------- readback edge cases


def test_play_501_items_readback_clamped_at_500(ma_client):
    """Fact 11: queue_items limit clamps at 500 — the overflow item keeps a
    null queue_item_id while the plan itself stays complete (501 items)."""
    client, mock = ma_client
    created = client.post("/api/playlists", json={"name": "Big"})
    assert created.status_code == 201
    pid = created.json()["id"]
    batch = [
        {"provider": "local", "provider_item_id": f"b{i}", "title": f"Track {i}"}
        for i in range(501)
    ]
    assert client.post(f"/api/playlists/{pid}/items", json={"items": batch}).status_code == 200
    mock.requests.clear()

    response = client.post(
        "/api/playback-plan/play", json={"player_id": KITCHEN, "playlist_id": pid}
    )
    assert response.status_code == 200
    items_args = _args_for(mock, "player_queues/items")
    assert items_args and all(a["limit"] == 500 for a in items_args)
    play_args = _args_for(mock, "player_queues/play_media")
    assert len(play_args) == 1 and len(play_args[0]["media"]) == 501

    body = response.json()
    assert len(body["items"]) == 501
    assert [i["queue_item_id"] for i in body["items"][:500]] == [f"qi-{n}" for n in range(1, 501)]
    assert body["items"][500]["queue_item_id"] is None


def test_play_empty_playlist_200_empty_items(ma_client):
    """Zero-item plan plays without exception (the mock's null-result path):
    200, items [], no ids to enrich."""
    client, mock = ma_client
    pid = _seed_playlist(client, name="Zero", n=0)
    response = client.post(
        "/api/playback-plan/play", json={"player_id": KITCHEN, "playlist_id": pid}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["items"] == []
    assert body["queue"] == {"queue_id": KITCHEN, "state": "playing", "current_index": 0}
    assert _args_for(mock, "player_queues/play_media") == [
        {"queue_id": KITCHEN, "media": [], "option": "replace"}
    ]
