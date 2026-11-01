"""Playback plan builder, DB level (unit-02 step 1, criteria 1-3, 5).

Exercises `app.playback.build_plan` directly on the temp-file `db` fixture:
stored-position order, the uri/next_hint composition, the frozen PlanItem
field set, smart membership equality against `get_items` (the frozen
compiler — no rule logic duplicated here), owner scoping, the track_id pin,
and the zero-write invariant (invariant 2) asserted at the DB.
"""

import pytest

from app.db import (
    PlaylistNotFound,
    add_items,
    create_playlist,
    get_items,
    get_or_insert_track,
    set_user_rating,
)
from app.playback import build_plan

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


def _item(key: str, title: str | None = None, **extra) -> dict:
    payload = {"provider": "local", "provider_item_id": key, "title": title or f"Track {key}"}
    payload.update(extra)
    return payload


async def _seed_static(db, user: str = "test-user", name: str = "PL"):
    meta = await create_playlist(db, user, name)
    await add_items(
        db,
        user,
        meta["id"],
        [
            _item(
                "a",
                "Alpha",
                artist="Nova",
                album="Orbit",
                duration=100,
                artwork_url="http://a/1.png",
            ),
            _item("b", "Beta", artist="Kite", duration=200),
            _item("c", "Gamma"),
        ],
    )
    return meta


async def _snapshot(db, table: str) -> list[dict]:
    return await db.query(f"SELECT * FROM {table} ORDER BY rowid")


# ------------------------------------------------------- static playlist path


async def test_static_plan_order_fields_and_chain(db):
    """Criterion 1: stored-position order, §6.3 names, uri, next_hint chain."""
    meta = await _seed_static(db)
    plan = await build_plan(db, "test-user", playlist_id=meta["id"])

    assert plan.selector == "playlist_id"
    assert plan.playlist == {"id": meta["id"], "name": "PL", "is_smart": False}
    assert plan.generated_at  # non-empty stamp from now_utc()
    assert [i["provider_item_id"] for i in plan.items] == ["a", "b", "c"]

    first, second, third = plan.items
    for item in plan.items:
        assert set(item) == PLAN_ITEM_KEYS
        assert item["stream_url"] is None  # D1/D3: always null in plan-only
        assert item["queue_item_id"] is None
        assert item["uri"] == f"local://track/{item['provider_item_id']}"
    assert first["next_hint"] == {
        "provider": "local",
        "provider_item_id": "b",
        "uri": "local://track/b",
    }
    assert second["next_hint"] == {
        "provider": "local",
        "provider_item_id": "c",
        "uri": "local://track/c",
    }
    assert third["next_hint"] is None  # null on the last entry (D3)

    assert (first["title"], first["artist"], first["album"]) == ("Alpha", "Nova", "Orbit")
    assert (first["duration"], first["artwork_url"]) == (100, "http://a/1.png")
    assert (second["duration"], second["artwork_url"]) == (200, None)

    # `track` is the DB row object (the playlist-item row get_items returns).
    rows = await get_items(db, "test-user", meta)
    assert [i["track"] for i in plan.items] == rows


async def test_smart_plan_order_equals_get_items(db):
    """Criterion 2: plan order == the frozen compiler's result (get_items)."""
    rows = {}
    for key, title, plays in [("s1", "Alpha", 5), ("s2", "Beta", 0), ("s3", "Gamma", 2)]:
        row, _ = await get_or_insert_track(db, "local", key, {"title": title, "artist": "Nova"})
        rows[key] = row["id"]
        await db.execute("UPDATE tracks SET play_count = ? WHERE id = ?", (plays, row["id"]))
    await set_user_rating(db, rows["s1"], "test-user", 90)
    await set_user_rating(db, rows["s2"], "test-user", 10)

    meta = await create_playlist(
        db,
        "test-user",
        "Smart",
        is_smart=True,
        rules={
            "logic": "ALL",
            "conditions": [{"field": "rating", "op": ">=", "value": 50}],
            "limit": 2,
            "sort": {"field": "rating", "direction": "desc"},
        },
    )
    plan = await build_plan(db, "test-user", playlist_id=meta["id"])

    # Equality against get_items directly — the compiler is the single source.
    assert [i["provider_item_id"] for i in plan.items] == [
        i["provider_item_id"] for i in await get_items(db, "test-user", meta)
    ]
    assert [i["provider_item_id"] for i in plan.items] == ["s1"]
    assert plan.playlist == {"id": meta["id"], "name": "Smart", "is_smart": True}


async def test_empty_playlist_plan_is_empty_items_not_error(db):
    meta = await create_playlist(db, "test-user", "Empty")
    plan = await build_plan(db, "test-user", playlist_id=meta["id"])
    assert plan.items == []


# ------------------------------------------------------------ ownership/404s


async def test_missing_or_foreign_playlist_raises_playlist_not_found(db):
    """Criterion 3 (builder half): app.db.PlaylistNotFound for missing/foreign."""
    meta = await create_playlist(db, "alice", "Mine")
    with pytest.raises(PlaylistNotFound):
        await build_plan(db, "bob", playlist_id=meta["id"])
    with pytest.raises(PlaylistNotFound):
        await build_plan(db, "alice", playlist_id=999999)


# -------------------------------------------------------------- track_id pin


async def test_track_id_pin_preserves_provider_and_row(db):
    """Criterion 4 (builder half): pins exactly that row, provider preserved."""
    await _seed_static(db)
    row, _ = await get_or_insert_track(
        db, "spotify", "T9", {"title": "Pinned", "artist": "DJ", "duration": 300}
    )
    plan = await build_plan(db, "test-user", track_id=row["id"])

    assert plan is not None
    assert plan.selector == "track_id"
    assert plan.playlist is None  # non-playlist selectors (D6)
    (item,) = plan.items
    assert item["provider"] == "spotify"  # provider preserved
    assert item["provider_item_id"] == "T9"
    assert item["uri"] == "spotify://track/T9"
    assert item["track"] == row  # the tracks row object
    assert item["next_hint"] is None  # single entry == last entry
    assert set(item) == PLAN_ITEM_KEYS


async def test_track_id_missing_returns_not_found_signal(db):
    """Criterion 4 (builder half): no row -> the signal the router 404s."""
    assert await build_plan(db, "test-user", track_id=999999) is None


# ------------------------------------------------------------ zero-write (2)


async def test_plan_gets_never_write(db):
    """Criterion 5: seeded rows byte-identical before/after both builder paths."""
    meta = await _seed_static(db)
    row, _ = await get_or_insert_track(db, "spotify", "T9", {"title": "Pinned"})
    await set_user_rating(db, row["id"], "test-user", 60)

    before = {
        "tracks": await _snapshot(db, "tracks"),
        "playlist_items": await _snapshot(db, "playlist_items"),
        "user_ratings": await _snapshot(db, "user_ratings"),
    }

    assert (await build_plan(db, "test-user", playlist_id=meta["id"])).items
    assert (await build_plan(db, "test-user", track_id=row["id"])).items
    await build_plan(db, "test-user", track_id=999999)  # not-found path too

    after = {
        "tracks": await _snapshot(db, "tracks"),
        "playlist_items": await _snapshot(db, "playlist_items"),
        "user_ratings": await _snapshot(db, "user_ratings"),
    }
    assert after == before  # invariant 2: plan GETs never touch tracks


async def test_no_selector_raises_value_error(db):
    with pytest.raises(ValueError, match="selector"):
        await build_plan(db, "test-user")


async def test_unindexed_selector_not_implemented_until_step_2(db):
    """S2 replaces this dispatch; no step-1 test touches the MA path."""
    with pytest.raises(NotImplementedError, match="unit-02 step 2"):
        await build_plan(db, "test-user", provider="local", item_id="x")
