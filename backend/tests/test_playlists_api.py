"""Playlist CRUD API surface: unit-03 criteria 1-5, 11 (the ingress half).

Uses the shared `client` fixture (temp DB, mocked MA, HA scrubbed) and
asserts through `client.app.state.db` where the behaviour lives below the
HTTP surface. User resolution honours X-Remote-User-Id (invariant 7).
"""

import pytest
from pydantic import ValidationError as PydValidationError

from app.api.telemetry import TelemetryCounters

INGRESS = {"X-Ingress-Path": "/api/sonduit"}


# ---------------------------------------------------------------- criterion 1


async def test_list_only_current_user_ordered_by_name(client):
    client.post("/api/playlists", json={"name": "zzz"})
    client.post("/api/playlists", json={"name": "aaa"})
    client.post("/api/playlists", headers={"X-Remote-User-Id": "bob"}, json={"name": "bob-only"})

    response = client.get("/api/playlists")
    assert response.status_code == 200
    body = response.json()
    assert [p["name"] for p in body] == ["aaa", "zzz"]
    # No existence leak: bob's playlist is absent, not distinguished.
    assert all("user_id" not in p for p in body)


async def test_list_missing_header_resolves_default_user(client):
    client.post("/api/playlists", json={"name": "default-owned"})
    response = client.get("/api/playlists")  # no X-Remote-User-Id
    assert [p["name"] for p in response.json()] == ["default-owned"]


async def test_list_track_count_both_kinds(client):
    client.post(
        "/api/playlists",
        json={
            "name": "static",
            "items": [{"provider": "local", "provider_item_id": "a", "title": "A"}],
        },
    )
    client.post(
        "/api/playlists",
        json={
            "name": "smart",
            "is_smart": True,
            "rules": {
                "logic": "ALL",
                "conditions": [{"field": "title", "op": "contains", "value": "A"}],
            },
        },
    )
    body = {p["name"]: p for p in client.get("/api/playlists").json()}
    assert body["static"]["track_count"] == 1
    assert body["smart"]["track_count"] == 1  # the compiled count
    assert body["smart"]["is_smart"] is True


# ---------------------------------------------------------------- criterion 2


async def test_create_static_and_smart_201(client):
    response = client.post("/api/playlists", json={"name": "My static"})
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "My static"
    assert body["is_smart"] is False
    assert body["track_count"] == 0
    assert "rules" not in body  # list shape has no rules

    response = client.post(
        "/api/playlists",
        json={"name": "My smart", "is_smart": True, "rules": {"logic": "ALL", "conditions": []}},
    )
    assert response.status_code == 201
    assert response.json()["is_smart"] is True


async def test_create_smart_reflected_in_get(client):
    created = client.post(
        "/api/playlists",
        json={
            "name": "Smart",
            "is_smart": True,
            "rules": {
                "logic": "ALL",
                "conditions": [{"field": "artist", "op": "=", "value": "Nova"}],
                "limit": 10,
                "sort": {"field": "title", "direction": "asc"},
            },
        },
    )
    fetched = client.get(f"/api/playlists/{created.json()['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["rules"] == {
        "logic": "ALL",
        "conditions": [{"field": "artist", "op": "=", "value": "Nova"}],
        "limit": 10,
        "sort": {"field": "title", "direction": "asc"},
    }


async def test_create_invalid_rules_422_naming_condition(client):
    response = client.post(
        "/api/playlists",
        json={
            "name": "Bad",
            "is_smart": True,
            "rules": {
                "logic": "ALL",
                "conditions": [{"field": "title", "op": "badop", "value": "x"}],
            },
        },
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    # A standard pydantic 422 whose entry carries the failing condition.
    failing = [
        err for err in detail if err.get("input") == {"field": "title", "op": "badop", "value": "x"}
    ]
    assert failing, detail
    assert "badop" in failing[0]["msg"]
    assert client.get("/api/playlists").json() == []  # nothing persisted


async def test_create_rules_on_static_400(client):
    response = client.post(
        "/api/playlists",
        json={"name": "Nope", "is_smart": False, "rules": {"logic": "ALL", "conditions": []}},
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": {"type": "static_playlist_no_rules", "detail": "static playlists carry no rules"}
    }


async def test_create_items_on_smart_400(client):
    response = client.post(
        "/api/playlists",
        json={
            "name": "Nope",
            "is_smart": True,
            "rules": {"logic": "ALL", "conditions": []},
            "items": [{"provider": "local", "provider_item_id": "a", "title": "A"}],
        },
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": {"type": "smart_playlist_readonly", "detail": "smart playlists are read-only"}
    }


async def test_create_blank_or_overlong_name_422(client):
    assert client.post("/api/playlists", json={"name": "   "}).status_code == 422
    assert client.post("/api/playlists", json={"name": "x" * 201}).status_code == 422
    assert client.get("/api/playlists").json() == []


async def test_create_smart_without_rules_422_nothing_persisted(client):
    # D7 error mapping: "smart without rules" is a 422 (the repository
    # ValueError), with nothing persisted.
    response = client.post("/api/playlists", json={"name": "No rules", "is_smart": True})
    assert response.status_code == 422
    # `loc` is the JSON wire form of the ("body",) path.
    assert response.json()["detail"] == [
        {"loc": ["body"], "msg": "a smart playlist requires rules", "type": "value_error"}
    ]
    assert client.get("/api/playlists").json() == []


# ---------------------------------------------------------------- criterion 3


async def test_get_meta_rules_and_track_count(client):
    created = client.post(
        "/api/playlists",
        json={
            "name": "Smart",
            "is_smart": True,
            "rules": {
                "logic": "ALL",
                "conditions": [{"field": "title", "op": "contains", "value": "A"}],
            },
        },
    )
    pid = created.json()["id"]
    static = client.post(
        "/api/playlists",
        json={
            "name": "static",
            "items": [{"provider": "local", "provider_item_id": "a", "title": "A"}],
        },
    )

    response = client.get(f"/api/playlists/{pid}")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Smart"
    assert body["is_smart"] is True
    assert body["track_count"] == 1
    assert body["rules"]["conditions"][0]["op"] == "contains"

    # D7: `rules` is smart-only — the static detail omits the key entirely
    # (not `"rules": null`).
    static_body = client.get(f"/api/playlists/{static.json()['id']}").json()
    assert static_body["is_smart"] is False
    assert "rules" not in static_body


async def test_get_foreign_playlist_404_no_leak(client):
    mine = client.post("/api/playlists", json={"name": "mine"})
    foreign_id = mine.json()["id"]
    response = client.get(f"/api/playlists/{foreign_id}", headers={"X-Remote-User-Id": "bob"})
    assert response.status_code == 404
    assert response.json() == {
        "error": {"type": "playlist_not_found", "detail": f"playlist {foreign_id} not found"}
    }
    # Non-existent ids answer identically (no existence leak).
    assert (
        client.get("/api/playlists/999999", headers={"X-Remote-User-Id": "bob"}).status_code == 404
    )


# ---------------------------------------------------------------- criterion 4


async def test_patch_rename_both_kinds_restamps_updated(client):
    created = client.post("/api/playlists", json={"name": "old"})
    pid = created.json()["id"]
    created_at = created.json()["created_at"]

    response = client.patch(f"/api/playlists/{pid}", json={"name": "new"})
    assert response.status_code == 200
    assert response.json()["name"] == "new"
    assert "rules" not in response.json()  # D7: rules is smart-only
    row = (
        await client.app.state.db.query(
            "SELECT created_at, updated_at FROM playlists WHERE id = ?", (pid,)
        )
    )[0]
    assert row["created_at"] == created_at  # byte-identical
    assert row["updated_at"] != created_at


async def test_patch_rules_smart_only(client):
    smart = client.post(
        "/api/playlists",
        json={"name": "S", "is_smart": True, "rules": {"logic": "ALL", "conditions": []}},
    )
    pid = smart.json()["id"]
    response = client.patch(
        f"/api/playlists/{pid}",
        json={
            "rules": {
                "logic": "ALL",
                "conditions": [{"field": "title", "op": "contains", "value": "A"}],
            }
        },
    )
    assert response.status_code == 200
    assert response.json()["rules"]["conditions"][0]["field"] == "title"

    static = client.post("/api/playlists", json={"name": "X"})
    response = client.patch(
        f"/api/playlists/{static.json()['id']}", json={"rules": {"logic": "ALL", "conditions": []}}
    )
    assert response.status_code == 400
    assert response.json()["error"]["type"] == "static_playlist_no_rules"


async def test_patch_empty_body_422(client):
    created = client.post("/api/playlists", json={"name": "x"})
    assert client.patch(f"/api/playlists/{created.json()['id']}", json={}).status_code == 422


async def test_patch_blank_name_422_no_mutation(client):
    # D7 error mapping: a bad name is a 422, with no mutation.
    created = client.post("/api/playlists", json={"name": "old"})
    pid = created.json()["id"]
    updated_at = created.json()["updated_at"]

    response = client.patch(f"/api/playlists/{pid}", json={"name": "   "})
    assert response.status_code == 422

    row = (
        await client.app.state.db.query(
            "SELECT name, updated_at FROM playlists WHERE id = ?", (pid,)
        )
    )[0]
    assert row["name"] == "old"
    assert row["updated_at"] == updated_at


async def test_patch_rules_and_blank_name_422_no_rules_persisted(client):
    # Review round 1, F2: with both operands in one PATCH, the name must be
    # validated before the first write — the 422 must not commit the rules.
    smart = client.post(
        "/api/playlists",
        json={"name": "S", "is_smart": True, "rules": {"logic": "ALL", "conditions": []}},
    )
    pid = smart.json()["id"]
    rules_before = client.get(f"/api/playlists/{pid}").json()["rules"]
    updated_at = (
        await client.app.state.db.query("SELECT updated_at FROM playlists WHERE id = ?", (pid,))
    )[0]["updated_at"]

    response = client.patch(
        f"/api/playlists/{pid}",
        json={
            "rules": {
                "logic": "ALL",
                "conditions": [{"field": "title", "op": "contains", "value": "A"}],
            },
            "name": "   ",
        },
    )
    assert response.status_code == 422

    fetched = client.get(f"/api/playlists/{pid}").json()
    assert fetched["rules"] == rules_before  # the new rules are NOT persisted
    rows = await client.app.state.db.query("SELECT updated_at FROM playlists WHERE id = ?", (pid,))
    assert rows[0]["updated_at"] == updated_at  # no re-stamp


async def test_patch_foreign_404(client):
    created = client.post("/api/playlists", json={"name": "x"})
    response = client.patch(
        f"/api/playlists/{created.json()['id']}",
        json={"name": "y"},
        headers={"X-Remote-User-Id": "bob"},
    )
    assert response.status_code == 404
    assert response.json()["error"]["type"] == "playlist_not_found"


# ---------------------------------------------------------------- criterion 5


async def test_delete_204_cascades_memberships_keeps_tracks(client):
    created = client.post(
        "/api/playlists",
        json={"name": "d", "items": [{"provider": "local", "provider_item_id": "a", "title": "A"}]},
    )
    pid = created.json()["id"]
    db = client.app.state.db
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == 1

    response = client.delete(f"/api/playlists/{pid}")
    assert response.status_code == 204
    assert await db.scalar("SELECT COUNT(*) FROM playlists") == 0
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 0
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == 1  # tracks survive

    assert client.delete(f"/api/playlists/{pid}").status_code == 404


# ------------------------------------------------------- criterion 11 (ingress)


async def test_get_playlists_under_ingress_prefix(client):
    client.post("/api/playlists", json={"name": "ing"})
    bare = client.get("/api/playlists").json()
    prefixed = client.get("/api/sonduit/api/playlists", headers=INGRESS).json()
    assert bare == prefixed
    assert [p["name"] for p in prefixed] == ["ing"]


# ------------------------------------------------------- error-handler scope


async def test_telemetry_counter_corruption_still_500s(client):
    # Review round 1, F1: the playlist surface must not register app-level
    # ValidationError/ValueError handlers — Starlette dispatches by MRO, so
    # such handlers rewrite error semantics for every non-playlist route.
    # Pre-PR-11, a pydantic ValidationError raised inside the telemetry
    # route (corrupt counters) answers 500, as the canary comment at
    # app/api/telemetry.py documents.
    class _CorruptPipeline:
        counters = {"events_received": 1}  # six of the seven D10 keys missing

    class _DownListener:
        connected = False

    # Harness canary: the corrupt shape really fails model_validate.
    with pytest.raises(PydValidationError):
        TelemetryCounters.model_validate(_CorruptPipeline.counters)

    client.app.state.telemetry = _CorruptPipeline()
    client.app.state.ha_listener = _DownListener()
    # The transport keeps its own copy of the flag: an unhandled exception
    # otherwise re-raises into the test instead of surfacing as a 500.
    client._transport.raise_server_exceptions = False
    response = client.get("/api/telemetry")
    assert response.status_code == 500
