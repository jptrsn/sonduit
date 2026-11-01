"""/api/me/provider-priority routes (playback-plan unit 03, Step 1).

Completion criteria guarded here (unit-03-provider-priority):
2. PUT stores the list, GET orders (priority, provider_id) with updated_at
   UTC-stamped by now_utc() (invariant 16); a second PUT replaces (no merge).
3. Every PUT validation is a 422 with **no DB write** (old list survives
   each failed PUT): duplicate provider_id; unknown provider_id (422
   unknown_provider); priority -1 / 1.5 / "0" / true (StrictInt).
4. Per-user isolation via X-Remote-User-Id; missing header -> default user
   (invariants 6/7).
7. GET/PUT answer identically bare and under X-Ingress-Path (invariant 14).

provider_config rows are seeded directly on the app's database (the
provider_config check source is app/providers/scope.py's list_config).
"""

from datetime import datetime

import pytest

from app.db.database import now_utc

INGRESS = {"X-Ingress-Path": "/api/sonduit"}
ALICE = {"X-Remote-User-Id": "alice"}
BOB = {"X-Remote-User-Id": "bob"}


async def _seed_providers(client, *provider_ids: str) -> None:
    for provider_id in provider_ids:
        await client.app.state.db.execute(
            "INSERT OR IGNORE INTO provider_config (provider_id, enabled, updated_at)"
            " VALUES (?, 1, ?)",
            (provider_id, now_utc()),
        )


def _items(*pairs: tuple[str, int]) -> dict:
    return {"items": [{"provider_id": p, "priority": n} for p, n in pairs]}


# --- criterion 2: store, order, stamp, full replace ---------------------------


async def test_put_stores_and_get_returns_ordered_with_stamps(client):
    await _seed_providers(client, "filesystem--1", "spotify--2")
    put = client.put(
        "/api/me/provider-priority", json=_items(("spotify--2", 1), ("filesystem--1", 0))
    )
    assert put.status_code == 200
    body = put.json()
    assert [(i["provider_id"], i["priority"]) for i in body["items"]] == [
        ("filesystem--1", 0),
        ("spotify--2", 1),
    ]
    get = client.get("/api/me/provider-priority")
    assert get.status_code == 200
    assert get.json() == body
    for item in body["items"]:
        assert item["updated_at"].endswith("Z")
        datetime.strptime(item["updated_at"], "%Y-%m-%dT%H:%M:%S.%fZ")


async def test_second_put_replaces_no_merge(client):
    await _seed_providers(client, "filesystem--1", "spotify--2")
    client.put("/api/me/provider-priority", json=_items(("filesystem--1", 0), ("spotify--2", 1)))
    put = client.put("/api/me/provider-priority", json=_items(("spotify--2", 0)))
    assert put.status_code == 200
    assert [i["provider_id"] for i in put.json()["items"]] == ["spotify--2"]
    get = client.get("/api/me/provider-priority")
    assert [i["provider_id"] for i in get.json()["items"]] == ["spotify--2"], "old row gone"


async def test_empty_items_put_clears_all(client):
    await _seed_providers(client, "filesystem--1")
    client.put("/api/me/provider-priority", json=_items(("filesystem--1", 0)))
    put = client.put("/api/me/provider-priority", json={"items": []})
    assert put.status_code == 200
    assert put.json() == {"items": []}
    assert client.get("/api/me/provider-priority").json() == {"items": []}


# --- criterion 3: each validation is a 422 with no DB write -------------------


async def _seed_old_list(client) -> None:
    await _seed_providers(client, "filesystem--1", "spotify--2")
    client.put("/api/me/provider-priority", json=_items(("filesystem--1", 0), ("spotify--2", 1)))


async def _assert_old_list_intact(client) -> None:
    body = client.get("/api/me/provider-priority").json()
    assert [(i["provider_id"], i["priority"]) for i in body["items"]] == [
        ("filesystem--1", 0),
        ("spotify--2", 1),
    ]


async def test_duplicate_provider_id_422_no_write(client):
    await _seed_old_list(client)
    put = client.put("/api/me/provider-priority", json=_items(("spotify--2", 5), ("spotify--2", 6)))
    assert put.status_code == 422
    await _assert_old_list_intact(client)


async def test_unknown_provider_id_422_no_write(client):
    await _seed_old_list(client)
    put = client.put(
        "/api/me/provider-priority",
        json=_items(("filesystem--1", 0), ("tidal--9", 1)),
    )
    assert put.status_code == 422
    assert put.json()["error"]["type"] == "unknown_provider"
    assert "tidal--9" in put.json()["error"]["detail"]
    await _assert_old_list_intact(client)


@pytest.mark.parametrize("bad_priority", [-1, 1.5, "0", True])
async def test_bad_priority_422_no_write(client, bad_priority):
    """StrictInt rejects 1.5/"0"/true; ge=0 rejects -1 — standard 422s."""
    await _seed_old_list(client)
    put = client.put(
        "/api/me/provider-priority",
        json={"items": [{"provider_id": "spotify--2", "priority": bad_priority}]},
    )
    assert put.status_code == 422
    await _assert_old_list_intact(client)


# --- criterion 4: per-user isolation (invariants 6/7) -------------------------


async def test_users_see_only_their_own_lists(client):
    await _seed_providers(client, "filesystem--1", "spotify--2")
    assert (
        client.put(
            "/api/me/provider-priority", headers=ALICE, json=_items(("filesystem--1", 0))
        ).status_code
        == 200
    )
    assert (
        client.put(
            "/api/me/provider-priority",
            headers=BOB,
            json=_items(("spotify--2", 0), ("filesystem--1", 1)),
        ).status_code
        == 200
    )
    alice = [
        i["provider_id"]
        for i in client.get("/api/me/provider-priority", headers=ALICE).json()["items"]
    ]
    bob = [
        i["provider_id"]
        for i in client.get("/api/me/provider-priority", headers=BOB).json()["items"]
    ]
    assert alice == ["filesystem--1"]
    assert bob == ["spotify--2", "filesystem--1"]
    default = [i["provider_id"] for i in client.get("/api/me/provider-priority").json()["items"]]
    assert default == [], "no header -> default user, isolated from alice/bob"


# --- criterion 7: bare vs X-Ingress-Path duality (invariant 14) ---------------


async def test_routes_answer_identically_bare_and_under_ingress(client):
    await _seed_providers(client, "filesystem--1", "spotify--2")
    body = _items(("filesystem--1", 0), ("spotify--2", 1))
    ingress_put = client.put("/api/sonduit/api/me/provider-priority", headers=INGRESS, json=body)
    assert ingress_put.status_code == 200
    bare_get = client.get("/api/me/provider-priority")
    ingress_get = client.get("/api/sonduit/api/me/provider-priority", headers=INGRESS)
    assert ingress_get.json() == bare_get.json() == ingress_put.json()
    assert (
        client.put(
            "/api/sonduit/api/me/provider-priority", headers=INGRESS, json={"items": []}
        ).status_code
        == 200
    )
    assert client.get("/api/me/provider-priority").json() == {"items": []}
