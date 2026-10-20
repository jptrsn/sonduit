"""Playlist CRUD repositories: per-user, canonical rules_json, kind guards.

Guards unit-02 completion criteria 1-4 (and the D5/D6 ownership + canonical-
JSON invariants). Raw SQL on the real temp-file `db` fixture; the rule engine
is unit-01's, already merged.
"""

import json

import pytest
from pydantic import ValidationError

from app.db import (
    PlaylistKindError,
    PlaylistNotFound,
    create_playlist,
    delete_playlist,
    get_or_insert_track,
    get_playlist,
    list_playlists,
    rename_playlist,
    set_user_rating,
    update_rules,
)
from app.db.database import now_utc
from app.playlists import validate_rules

RATING_RULES = {
    "logic": "ALL",
    "conditions": [{"field": "rating", "op": ">=", "value": 50}],
}


async def _track(db, key: str, title: str = "T") -> int:
    row, _ = await get_or_insert_track(db, "local", key, {"title": title})
    return row["id"]


def _item(key: str, title: str = "T") -> dict:
    return {"provider": "local", "provider_item_id": key, "title": title}


# ---------------------------------------------------------------- criterion 1


async def test_create_static_and_smart_stamp_now_utc(db):
    before = now_utc()
    static = await create_playlist(db, "alice", "Static")
    smart = await create_playlist(db, "alice", "Smart", is_smart=True, rules=RATING_RULES)
    after = now_utc()
    for row in (static, smart):
        assert before <= row["created_at"] <= after
        assert row["created_at"] == row["updated_at"]
    assert static["is_smart"] is False
    assert smart["is_smart"] is True


async def test_smart_playlist_stores_canonical_rules_json(db):
    rules = {
        "logic": "ANY",
        "conditions": [
            {"field": "title", "op": "contains", "value": "a"},
            {"logic": "ALL", "conditions": [{"field": "rating", "op": ">=", "value": 5}]},
        ],
        "limit": 10,
        "sort": {"field": "rating", "direction": "desc"},
    }
    meta = await create_playlist(db, "alice", "Smart", is_smart=True, rules=rules)
    stored = await db.scalar("SELECT rules_json FROM playlists WHERE id = ?", (meta["id"],))
    # Re-parsing and re-serializing is byte-identical (D1 canonical JSON).
    reparsed = validate_rules(json.loads(stored))
    assert json.dumps(reparsed.model_dump(), sort_keys=True) == stored
    # The parsed object round-trips to the same semantic tree.
    assert reparsed == validate_rules(rules)


async def test_invalid_rules_rejected_before_any_row(db):
    bad = {"logic": "ALL", "conditions": [{"field": "tempo", "op": "=", "value": 1}]}
    with pytest.raises((ValidationError, ValueError)):
        await create_playlist(db, "alice", "Smart", is_smart=True, rules=bad)
    assert await db.scalar("SELECT COUNT(*) FROM playlists") == 0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"is_smart": False, "rules": RATING_RULES},
        {"is_smart": True},
    ],
    ids=["rules-on-static", "smart-without-rules"],
)
async def test_kind_guards_on_create(db, kwargs):
    if "rules" in kwargs and kwargs["rules"] is not None and not kwargs.get("is_smart"):
        with pytest.raises(PlaylistKindError) as caught:
            await create_playlist(db, "alice", "P", **kwargs)
        assert caught.value.error_type == "static_playlist_no_rules"
    else:
        with pytest.raises(ValueError):
            await create_playlist(db, "alice", "P", **kwargs)
    assert await db.scalar("SELECT COUNT(*) FROM playlists") == 0


async def test_items_on_smart_rejected(db):
    with pytest.raises(PlaylistKindError) as caught:
        await create_playlist(
            db, "alice", "P", is_smart=True, rules=RATING_RULES, items=[_item("1")]
        )
    assert caught.value.error_type == "smart_playlist_readonly"
    assert await db.scalar("SELECT COUNT(*) FROM playlists") == 0


@pytest.mark.parametrize("name", ["", "   ", "x" * 201])
async def test_blank_or_long_name_rejected(db, name):
    with pytest.raises(ValueError):
        await create_playlist(db, "alice", name)
    assert await db.scalar("SELECT COUNT(*) FROM playlists") == 0


async def test_padded_name_stored_stripped(db):
    meta = await create_playlist(db, "alice", "   Padded   ")
    assert meta["name"] == "Padded"
    stored = await db.scalar("SELECT name FROM playlists WHERE id = ?", (meta["id"],))
    assert stored == "Padded"


async def test_create_static_with_items_indexes_them(db):
    meta = await create_playlist(db, "alice", "Static", items=[_item("a"), _item("b")])
    assert meta["track_count"] == 2
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == 2
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 2


# ---------------------------------------------------------------- criterion 2


async def test_list_shows_only_owner_ordered_by_name(db):
    await create_playlist(db, "alice", "Zeta")
    await create_playlist(db, "alice", "Alpha")
    await create_playlist(db, "bob", "BobList")

    alice = await list_playlists(db, "alice")
    assert [p["name"] for p in alice] == ["Alpha", "Zeta"]
    assert all(p["user_id"] == "alice" for p in alice)

    bob = await list_playlists(db, "bob")
    assert [p["name"] for p in bob] == ["BobList"]


async def test_foreign_playlist_is_invisible(db):
    mine = await create_playlist(db, "alice", "Mine")
    assert await get_playlist(db, "bob", mine["id"]) is None
    bob_list = await list_playlists(db, "bob")
    assert all(p["id"] != mine["id"] for p in bob_list)


async def test_missing_playlist_is_none(db):
    assert await get_playlist(db, "alice", 9999) is None


async def test_track_count_static(db):
    meta = await create_playlist(db, "alice", "Static", items=[_item("a"), _item("b"), _item("c")])
    assert meta["track_count"] == 3
    listed = await list_playlists(db, "alice")
    assert listed[0]["track_count"] == 3


async def test_track_count_smart(db):
    for i in range(4):
        await _track(db, f"t{i}")
    # Two tracks will be rated >= 50 by alice.
    await create_playlist(db, "alice", "Smart", is_smart=True, rules=RATING_RULES)
    rows = await db.query("SELECT id FROM tracks ORDER BY id")
    await set_user_rating(db, rows[0]["id"], "alice", 80)
    await set_user_rating(db, rows[1]["id"], "alice", 55)
    meta = (await list_playlists(db, "alice"))[0]
    assert meta["track_count"] == 2


# ---------------------------------------------------------------- criterion 3


async def test_rename_restamps_updated_keeps_created(db):
    meta = await create_playlist(db, "alice", "Old")
    created = meta["created_at"]
    # Force a distinct updated_at.
    await db.execute(
        "UPDATE playlists SET updated_at = '1970-01-01T00:00:00.000000Z' WHERE id = ?",
        (meta["id"],),
    )
    renamed = await rename_playlist(db, "alice", meta["id"], "New Name")
    assert renamed["name"] == "New Name"
    assert renamed["created_at"] == created
    assert renamed["updated_at"] != "1970-01-01T00:00:00.000000Z"
    assert renamed["updated_at"] >= created


async def test_rename_foreign_raises_not_found(db):
    meta = await create_playlist(db, "alice", "Mine")
    with pytest.raises(PlaylistNotFound):
        await rename_playlist(db, "bob", meta["id"], "Stolen")


async def test_rename_validates_name(db):
    meta = await create_playlist(db, "alice", "Mine")
    with pytest.raises(ValueError):
        await rename_playlist(db, "alice", meta["id"], "")


async def test_update_rules_smart_only(db):
    smart = await create_playlist(db, "alice", "Smart", is_smart=True, rules=RATING_RULES)
    updated = await update_rules(
        db,
        "alice",
        smart["id"],
        {"logic": "ALL", "conditions": [{"field": "rating", "op": ">=", "value": 90}]},
    )
    assert updated["rules"] == validate_rules(
        {"logic": "ALL", "conditions": [{"field": "rating", "op": ">=", "value": 90}]}
    )

    static = await create_playlist(db, "alice", "Static")
    with pytest.raises(PlaylistKindError) as caught:
        await update_rules(db, "alice", static["id"], RATING_RULES)
    assert caught.value.error_type == "static_playlist_no_rules"


async def test_update_rules_foreign_raises_not_found(db):
    smart = await create_playlist(db, "alice", "Smart", is_smart=True, rules=RATING_RULES)
    with pytest.raises(PlaylistNotFound):
        await update_rules(db, "bob", smart["id"], RATING_RULES)


# ---------------------------------------------------------------- criterion 4


async def test_delete_removes_row_and_memberships_keeps_tracks(db):
    meta = await create_playlist(db, "alice", "Static", items=[_item("a"), _item("b")])
    tracks_before = await db.scalar("SELECT COUNT(*) FROM tracks")
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 2

    assert await delete_playlist(db, "alice", meta["id"]) is True
    assert await db.scalar("SELECT COUNT(*) FROM playlists WHERE id = ?", (meta["id"],)) == 0
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 0  # FK cascade
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == tracks_before  # tracks survive


async def test_delete_second_time_false(db):
    meta = await create_playlist(db, "alice", "Static")
    assert await delete_playlist(db, "alice", meta["id"]) is True
    assert await delete_playlist(db, "alice", meta["id"]) is False


async def test_delete_foreign_returns_false(db):
    meta = await create_playlist(db, "alice", "Mine")
    assert await delete_playlist(db, "bob", meta["id"]) is False
    # Still intact for the owner.
    assert await get_playlist(db, "alice", meta["id"]) is not None
