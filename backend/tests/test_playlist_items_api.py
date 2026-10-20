"""Playlist item API surface: unit-03 criteria 6-9, 11 (the items ingress half).

The (a) trigger is observed end-to-end over HTTP with DB assertions through
`client.app.state.db` (where the behaviour lives below the HTTP surface).
"""

from app.db import get_or_insert_track, set_user_rating

INGRESS = {"X-Ingress-Path": "/api/sonduit"}
D7_ITEM_KEYS = {
    "position",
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


async def _index(client, key, **fields):
    row, _ = await get_or_insert_track(
        client.app.state.db, "local", key, fields or {"title": f"Track {key}"}
    )
    return row["id"]


# ---------------------------------------------------------------- criterion 6


async def test_get_items_static_shape_order_rating(client):
    created = client.post(
        "/api/playlists",
        json={
            "name": "PL",
            "items": [
                {"provider": "local", "provider_item_id": "a", "title": "A"},
                {"provider": "local", "provider_item_id": "b", "title": "B"},
            ],
        },
    )
    track_id = (
        await client.app.state.db.query("SELECT id FROM tracks WHERE provider_item_id = 'a'")
    )[0]["id"]
    await set_user_rating(client.app.state.db, track_id, "default", 42)

    response = client.get(f"/api/playlists/{created.json()['id']}/items")
    assert response.status_code == 200
    items = response.json()
    assert [i["provider_item_id"] for i in items] == ["a", "b"]
    assert [i["position"] for i in items] == [0, 1]
    for item in items:
        assert set(item) == D7_ITEM_KEYS
    assert items[0]["rating"] == 42  # the owner's rating
    assert items[1]["rating"] == 0  # COALESCE for the unrated


# ---------------------------------------------------------------- criterion 7


async def test_get_items_smart_exact_set_sort_limit(client):
    db = client.app.state.db
    for key, title in [("s1", "Alpha"), ("s2", "Beta"), ("s3", "Gamma")]:
        await _index(client, key, title=title, artist="Nova")
    await set_user_rating(db, await _id_of(db, "s1"), "default", 90)
    await set_user_rating(db, await _id_of(db, "s3"), "default", 55)

    created = client.post(
        "/api/playlists",
        json={
            "name": "Smart",
            "is_smart": True,
            "rules": {
                "logic": "ALL",
                "conditions": [{"field": "rating", "op": ">=", "value": 50}],
                "limit": 1,
                "sort": {"field": "rating", "direction": "desc"},
            },
        },
    )
    items = client.get(f"/api/playlists/{created.json()['id']}/items").json()
    assert [i["provider_item_id"] for i in items] == ["s1"]  # exact set, sorted, limit 1
    assert items[0]["rating"] == 90


async def _id_of(db, provider_item_id):
    return (
        await db.query("SELECT id FROM tracks WHERE provider_item_id = ?", (provider_item_id,))
    )[0]["id"]


# ---------------------------------------------------------------- criterion 8


async def test_post_items_trigger_a_end_to_end(client):
    """An unindexed item is indexed (UTC stamp, supplied metadata) and the
    200 body is the updated membership."""
    created = client.post("/api/playlists", json={"name": "PL"})
    pid = created.json()["id"]
    db = client.app.state.db

    response = client.post(
        f"/api/playlists/{pid}/items",
        json={
            "items": [
                {
                    "provider": "local",
                    "provider_item_id": "n1",
                    "title": "Fresh",
                    "artist": "Nova",
                    "duration": 200,
                }
            ]
        },
    )
    assert response.status_code == 200
    items = response.json()
    assert [i["provider_item_id"] for i in items] == ["n1"]
    assert items[0]["title"] == "Fresh"
    assert items[0]["artist"] == "Nova"

    rows = await db.query("SELECT * FROM tracks")
    assert len(rows) == 1
    assert rows[0]["play_count"] == 0
    assert rows[0]["date_added"].endswith("Z")  # the once-stamp, UTC ISO-8601
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 1


async def test_post_items_readd_noop_date_added_unchanged(client):
    created = client.post(
        "/api/playlists",
        json={
            "name": "PL",
            "items": [{"provider": "local", "provider_item_id": "a", "title": "A"}],
        },
    )
    pid = created.json()["id"]
    db = client.app.state.db
    date_added = (await db.query("SELECT date_added FROM tracks"))[0]["date_added"]

    response = client.post(
        f"/api/playlists/{pid}/items",
        json={"items": [{"provider": "local", "provider_item_id": "a", "title": "Renamed"}]},
    )
    assert response.status_code == 200
    assert [i["provider_item_id"] for i in response.json()] == ["a"]
    assert (await db.query("SELECT date_added FROM tracks"))[0][
        "date_added"
    ] == date_added  # byte-identical
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == 1
    assert (await db.query("SELECT title FROM tracks"))[0]["title"] == "A"  # metadata untouched


async def test_post_items_on_smart_400(client):
    created = client.post(
        "/api/playlists",
        json={"name": "S", "is_smart": True, "rules": {"logic": "ALL", "conditions": []}},
    )
    response = client.post(
        f"/api/playlists/{created.json()['id']}/items",
        json={"items": [{"provider": "local", "provider_item_id": "a", "title": "A"}]},
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": {"type": "smart_playlist_readonly", "detail": "smart playlists are read-only"}
    }


async def test_post_item_missing_title_422_no_writes(client):
    created = client.post("/api/playlists", json={"name": "PL"})
    pid = created.json()["id"]
    db = client.app.state.db
    response = client.post(
        f"/api/playlists/{pid}/items",
        json={"items": [{"provider": "local", "provider_item_id": "n"}]},
    )
    assert response.status_code == 422
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == 0
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 0


# ---------------------------------------------------------------- criterion 9


async def test_delete_item_204_renumbers_dense(client):
    created = client.post(
        "/api/playlists",
        json={
            "name": "PL",
            "items": [
                {"provider": "local", "provider_item_id": "a", "title": "A"},
                {"provider": "local", "provider_item_id": "b", "title": "B"},
                {"provider": "local", "provider_item_id": "c", "title": "C"},
            ],
        },
    )
    pid = created.json()["id"]
    track_id = (
        await client.app.state.db.query("SELECT id FROM tracks WHERE provider_item_id = 'b'")
    )[0]["id"]

    response = client.delete(f"/api/playlists/{pid}/items/{track_id}")
    assert response.status_code == 204
    items = client.get(f"/api/playlists/{pid}/items").json()
    assert [(i["provider_item_id"], i["position"]) for i in items] == [("a", 0), ("c", 1)]


async def test_move_item_200_renumbers_clamped(client):
    created = client.post(
        "/api/playlists",
        json={
            "name": "PL",
            "items": [
                {"provider": "local", "provider_item_id": "a", "title": "A"},
                {"provider": "local", "provider_item_id": "b", "title": "B"},
                {"provider": "local", "provider_item_id": "c", "title": "C"},
            ],
        },
    )
    pid = created.json()["id"]
    c_id = (await client.app.state.db.query("SELECT id FROM tracks WHERE provider_item_id = 'c'"))[
        0
    ]["id"]

    response = client.patch(f"/api/playlists/{pid}/items", json={"track_id": c_id, "position": -5})
    assert response.status_code == 200  # clamped to 0
    assert [(i["provider_item_id"], i["position"]) for i in response.json()] == [
        ("c", 0),
        ("a", 1),
        ("b", 2),
    ]


async def test_item_ops_non_member_404(client):
    created = client.post(
        "/api/playlists",
        json={
            "name": "PL",
            "items": [{"provider": "local", "provider_item_id": "a", "title": "A"}],
        },
    )
    pid = created.json()["id"]
    stranger = await _index(client, "stranger")

    delete = client.delete(f"/api/playlists/{pid}/items/{stranger}")
    assert delete.status_code == 404
    assert delete.json() == {
        "error": {
            "type": "playlist_item_not_found",
            "detail": f"track {stranger} is not in playlist {pid}",
        }
    }

    move = client.patch(f"/api/playlists/{pid}/items", json={"track_id": stranger, "position": 0})
    assert move.status_code == 404
    assert move.json()["error"]["type"] == "playlist_item_not_found"


async def test_item_ops_foreign_playlist_404(client):
    created = client.post("/api/playlists", json={"name": "PL"})
    pid = created.json()["id"]
    bob = {"X-Remote-User-Id": "bob"}
    assert client.get(f"/api/playlists/{pid}/items", headers=bob).status_code == 404
    assert (
        client.post(f"/api/playlists/{pid}/items", headers=bob, json={"items": []}).status_code
        == 404
    )


# ------------------------------------------------------- criterion 11 (ingress)


async def test_post_items_under_ingress_prefix(client):
    created = client.post("/api/playlists", json={"name": "PL"})
    pid = created.json()["id"]
    item = {"provider": "local", "provider_item_id": "n", "title": "N"}
    bare = client.post(f"/api/playlists/{pid}/items", json={"items": [item]}).json()
    prefixed = client.post(
        f"/api/sonduit/api/playlists/{pid}/items", json={"items": [item]}, headers=INGRESS
    ).json()
    assert bare == prefixed
    assert [i["provider_item_id"] for i in prefixed] == ["n"]


# ---------------------------------------------------------------- criterion 10


def test_rule_fields_is_the_unit_01_catalog_verbatim(client):
    from app.playlists.rules import rule_fields_catalog

    response = client.get("/api/playlists/rule-fields")
    assert response.status_code == 200
    assert response.json() == rule_fields_catalog()
    # Not shadowed by /playlists/{playlist_id}, and non-trivial.
    assert rule_fields_catalog()["fields"]


async def test_rule_fields_under_ingress_prefix(client):
    from app.playlists.rules import rule_fields_catalog

    response = client.get("/api/sonduit/api/playlists/rule-fields", headers=INGRESS)
    assert response.json() == rule_fields_catalog()


# --------------------------------------------------- criterion 12 (journeys)


async def test_journey_context_menu_instant_create(client):
    """One POST creates the playlist, the memberships, and the tracks rows."""
    response = client.post(
        "/api/playlists",
        json={
            "name": "Now playing",
            "items": [
                {"provider": "local", "provider_item_id": "m1", "title": "One", "artist": "A"},
                {"provider": "local", "provider_item_id": "m2", "title": "Two", "artist": "B"},
            ],
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["track_count"] == 2

    db = client.app.state.db
    assert await db.scalar("SELECT COUNT(*) FROM playlists") == 1
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 2
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == 2
    items = client.get(f"/api/playlists/{body['id']}/items").json()
    assert [i["provider_item_id"] for i in items] == ["m1", "m2"]


async def test_journey_rule_editor_rating_driven_membership(client):
    """A rating change moves a track in/out of the smart playlist's membership."""
    db = client.app.state.db
    for key, title in [("s1", "Alpha"), ("s2", "Beta")]:
        await _index(client, key, title=title)
    s1 = await _id_of(db, "s1")
    s2 = await _id_of(db, "s2")
    await set_user_rating(db, s1, "default", 90)

    created = client.post(
        "/api/playlists",
        json={
            "name": "Great",
            "is_smart": True,
            "rules": {
                "logic": "ALL",
                "conditions": [{"field": "rating", "op": ">=", "value": 50}],
                "sort": {"field": "rating", "direction": "desc"},
            },
        },
    )
    pid = created.json()["id"]
    assert [i["provider_item_id"] for i in client.get(f"/api/playlists/{pid}/items").json()] == [
        "s1"
    ]

    # A new rating pulls s2 into the membership, above s1's 90.
    await set_user_rating(db, s2, "default", 95)
    items = client.get(f"/api/playlists/{pid}/items").json()
    assert [i["provider_item_id"] for i in items] == ["s2", "s1"]

    # And a rating below the threshold drops it again.
    await set_user_rating(db, s2, "default", 10)
    assert [i["provider_item_id"] for i in client.get(f"/api/playlists/{pid}/items").json()] == [
        "s1"
    ]
