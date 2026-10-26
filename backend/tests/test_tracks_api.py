"""Library catalog + rating API surface: unit-01 criteria 1-8.

Uses the shared `client` fixture (temp DB, mocked MA, HA scrubbed); seeding
and DB assertions go through `client.app.state.db` (where the behaviour
lives below the HTTP surface). Guards: US-03/US-04 (FR-1.2/FR-1.3),
invariant 7 (per-user ratings), invariant 3 (rating write never rewrites
the tracks row), invariant 14 (Ingress duality).
"""

from app.db import get_or_insert_track, set_user_rating

INGRESS = {"X-Ingress-Path": "/api/sonduit"}
D4_ROW_KEYS = {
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


async def _seed(client, n):
    """Insert n tracks (t1..tn) via the lazy-insertion primitive; returns ids."""
    ids = []
    for i in range(1, n + 1):
        row, _ = await get_or_insert_track(
            client.app.state.db, "local", f"t{i}", {"title": f"Track {i}"}
        )
        ids.append(row["id"])
    return ids


# ---------------------------------------------------------------- criterion 1


async def test_get_tracks_empty_db(client):
    response = client.get("/api/tracks")
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0}


async def test_get_tracks_default_page_and_total(client):
    await _seed(client, 250)
    response = client.get("/api/tracks")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 250
    assert len(body["items"]) == 50
    # Repo order: date_added DESC, id DESC — insertion order reversed.
    assert [t["provider_item_id"] for t in body["items"]] == [f"t{i}" for i in range(250, 200, -1)]
    for track in body["items"]:
        assert set(track) == D4_ROW_KEYS  # no mb_*, no position


async def test_get_tracks_paging_to_last_page(client):
    await _seed(client, 250)
    response = client.get("/api/tracks", params={"limit": 200, "offset": 200})
    body = response.json()
    assert response.status_code == 200
    assert body["total"] == 250
    # date_added DESC: the last 50 of the page are the oldest-inserted t50..t1.
    assert [t["provider_item_id"] for t in body["items"]] == [f"t{i}" for i in range(50, 0, -1)]


async def test_get_tracks_bound_rejections_422(client):
    await _seed(client, 3)
    for params in ({"limit": 0}, {"limit": 1001}, {"offset": -1}):
        response = client.get("/api/tracks", params=params)
        assert response.status_code == 422, params
        assert "detail" in response.json()  # standard pydantic 422 body


# ---------------------------------------------------------------- criterion 2


async def test_search_matches_title_artist_album(client):
    db = client.app.state.db
    await get_or_insert_track(db, "local", "s1", {"title": "Echoes of Time"})
    await get_or_insert_track(db, "local", "s2", {"title": "Silent", "artist": "Nova Echos"})
    await get_or_insert_track(db, "local", "s3", {"title": "Hush", "album": "Echo Chamber"})
    await get_or_insert_track(db, "local", "s4", {"title": "Nothing", "artist": "X", "album": "Y"})

    response = client.get("/api/tracks", params={"q": "echo"})
    body = response.json()
    assert response.status_code == 200
    assert body["total"] == 3
    assert {t["provider_item_id"] for t in body["items"]} == {"s1", "s2", "s3"}


async def test_search_like_wildcards_are_literal(client):
    db = client.app.state.db
    await get_or_insert_track(db, "local", "pct", {"title": "100% Pure"})
    await get_or_insert_track(db, "local", "plain", {"title": "Pure"})
    await get_or_insert_track(db, "local", "und", {"title": "Under_core"})
    await get_or_insert_track(db, "local", "noc", {"title": "Undercore"})

    def ids(q):
        body = client.get("/api/tracks", params={"q": q}).json()
        return {t["provider_item_id"] for t in body["items"]}

    # `%` unescaped in a LIKE pattern would match everything; `_` any char.
    assert ids("%") == {"pct"}
    assert ids("_core") == {"und"}


async def test_search_blank_term_is_unfiltered(client):
    await _seed(client, 4)
    for q in ("", "   "):
        body = client.get("/api/tracks", params={"q": q}).json()
        assert body["total"] == 4


# ---------------------------------------------------------------- criterion 3


async def test_list_rating_is_owner_scoped_rows_are_global(client):
    track_id = (await _seed(client, 1))[0]
    await set_user_rating(client.app.state.db, track_id, "user-a", 80)
    await set_user_rating(client.app.state.db, track_id, "user-b", 20)

    as_a = client.get("/api/tracks", headers={"X-Remote-User-Id": "user-a"}).json()
    default = client.get("/api/tracks").json()  # no header -> default user
    assert as_a["total"] == default["total"] == 1  # row set is global
    assert as_a["items"][0]["rating"] == 80
    assert default["items"][0]["rating"] == 0  # unrated for the default user


# ---------------------------------------------------------------- criterion 4


async def _rating_rows(db, track_id):
    return await db.query(
        "SELECT user_id, rating FROM user_ratings WHERE track_id = ?", (track_id,)
    )


async def test_put_rating_writes_row_and_echoes(client):
    track_id = (await _seed(client, 1))[0]
    response = client.put(f"/api/tracks/{track_id}/rating", json={"rating": 80})
    assert response.status_code == 200
    assert response.json() == {"track_id": track_id, "rating": 80}
    assert await _rating_rows(client.app.state.db, track_id) == [
        {"user_id": "default", "rating": 80}
    ]


async def test_put_rating_reput_updates_same_row(client):
    track_id = (await _seed(client, 1))[0]
    client.put(f"/api/tracks/{track_id}/rating", json={"rating": 80})
    response = client.put(f"/api/tracks/{track_id}/rating", json={"rating": 60})
    assert response.status_code == 200
    assert await _rating_rows(client.app.state.db, track_id) == [
        {"user_id": "default", "rating": 60}
    ]


async def test_put_rating_boundaries_accepted(client):
    track_id = (await _seed(client, 1))[0]
    for rating in (0, 100):
        response = client.put(f"/api/tracks/{track_id}/rating", json={"rating": rating})
        assert response.status_code == 200, rating
    assert await _rating_rows(client.app.state.db, track_id) == [
        {"user_id": "default", "rating": 100}
    ]


async def test_put_rating_invalid_values_422_no_db_write(client):
    track_id = (await _seed(client, 1))[0]
    db = client.app.state.db
    for value in (101, -1, 12.0, "80", True):
        response = client.put(f"/api/tracks/{track_id}/rating", json={"rating": value})
        assert response.status_code == 422, value
        assert "detail" in response.json()
    assert await _rating_rows(db, track_id) == []  # not even one row was created
    client.put(f"/api/tracks/{track_id}/rating", json={"rating": 42})
    for value in (101, -1, 12.0, "80", True):
        response = client.put(f"/api/tracks/{track_id}/rating", json={"rating": value})
        assert response.status_code == 422
    assert await _rating_rows(db, track_id) == [{"user_id": "default", "rating": 42}]


# ---------------------------------------------------------------- criterion 5


async def test_put_rating_is_per_user(client):
    track_id = (await _seed(client, 1))[0]
    response = client.put(
        f"/api/tracks/{track_id}/rating",
        headers={"X-Remote-User-Id": "user-a"},
        json={"rating": 80},
    )
    assert response.status_code == 200
    assert await _rating_rows(client.app.state.db, track_id) == [
        {"user_id": "user-a", "rating": 80}
    ]

    as_b = client.get("/api/tracks", headers={"X-Remote-User-Id": "user-b"}).json()
    as_a = client.get("/api/tracks", headers={"X-Remote-User-Id": "user-a"}).json()
    assert as_b["items"][0]["rating"] == 0  # A's write is invisible to B
    assert as_a["items"][0]["rating"] == 80


# ---------------------------------------------------------------- criterion 6


async def test_put_rating_missing_track_404(client):
    response = client.put("/api/tracks/999999/rating", json={"rating": 50})
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["type"] == "track_not_found"
    assert isinstance(body["error"]["detail"], str) and body["error"]["detail"]
    assert set(body) == {"error"} and set(body["error"]) == {"type", "detail"}
    # The list route is unaffected by the handler registration.
    assert client.get("/api/tracks").json() == {"items": [], "total": 0}


# ---------------------------------------------------------------- criterion 7


async def test_put_rating_touches_only_user_ratings(client):
    track_id = (await _seed(client, 1))[0]
    db = client.app.state.db
    before = (await db.query("SELECT * FROM tracks WHERE id = ?", (track_id,)))[0]
    client.put(f"/api/tracks/{track_id}/rating", json={"rating": 75})
    after = (await db.query("SELECT * FROM tracks WHERE id = ?", (track_id,)))[0]
    assert after == before  # no date_added rewrite, no metadata change (invariant 3)


# ---------------------------------------------------------------- criterion 8


async def test_tracks_routes_under_ingress_prefix(client):
    track_id = (await _seed(client, 2))[0]

    bare = client.get("/api/tracks")
    prefixed = client.get("/api/sonduit/api/tracks", headers=INGRESS)
    assert prefixed.status_code == bare.status_code == 200
    assert prefixed.json() == bare.json()

    bare_put = client.put(f"/api/tracks/{track_id}/rating", json={"rating": 65})
    prefixed_put = client.put(
        f"/api/sonduit/api/tracks/{track_id + 1}/rating", json={"rating": 65}, headers=INGRESS
    )
    assert prefixed_put.status_code == bare_put.status_code == 200
    assert prefixed_put.json() == {"track_id": track_id + 1, "rating": 65}

    # The prefixed PUT really wrote the resolved (default) user's row.
    assert client.get("/api/tracks", headers=INGRESS).json()["items"][0]["rating"] == 65
