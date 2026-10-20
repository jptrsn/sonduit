"""Static item repositories + lazy-insertion trigger (a): unit-02 criteria
5-10 (+ the D6 membership re-stamp pin).

The (a) trigger routes every payload through get_or_insert_track (invariant
2's single write path, invariant 3's once-stamp) and the whole batch through
one transaction (D5 all-or-nothing). Observed on the real temp-file `db`
fixture; criterion 7's fault injection monkeypatches `db.execute` mid-batch.
"""

import sqlite3

import pytest

from app.db import (
    PlaylistItemNotFound,
    PlaylistKindError,
    add_items,
    create_playlist,
    get_items,
    get_or_insert_track,
    list_playlists,
    move_item,
    remove_item,
    set_user_rating,
)
from app.db.database import now_utc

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


def _item(key: str, title: str | None = None, **extra) -> dict:
    payload = {"provider": "local", "provider_item_id": key, "title": title or f"Track {key}"}
    payload.update(extra)
    return payload


# ---------------------------------------------------------------- criterion 5


async def test_adding_unindexed_item_indexes_it_exactly_once(db):
    """Criterion 5: one `tracks` row, supplied metadata, a fresh UTC stamp, play_count 0."""
    before = now_utc()
    meta = await create_playlist(db, "alice", "PL")
    await add_items(
        db,
        "alice",
        meta["id"],
        [
            _item(
                "n1",
                "Fresh",
                artist="Nova",
                album="Orbit",
                duration=200,
                artwork_url="http://a/1.png",
            )
        ],
    )
    after = now_utc()

    tracks = await db.query("SELECT * FROM tracks")
    assert len(tracks) == 1
    row = tracks[0]
    assert row["title"] == "Fresh"
    assert row["artist"] == "Nova"
    assert row["album"] == "Orbit"
    assert row["duration"] == 200
    assert row["artwork_url"] == "http://a/1.png"
    assert row["play_count"] == 0
    assert before <= row["date_added"] <= after


async def test_adding_already_indexed_item_is_a_noop_for_tracks(db):
    """Criterion 5: no new row; date_added byte-identical; metadata untouched (invariant 3)."""
    row, created = await get_or_insert_track(
        db, "local", "pre", {"title": "Original", "artist": "OrigArtist"}
    )
    assert created
    date_added = row["date_added"]

    meta = await create_playlist(db, "alice", "PL")
    await add_items(db, "alice", meta["id"], [_item("pre", "Renamed", artist="NewArtist")])

    assert await db.scalar("SELECT COUNT(*) FROM tracks") == 1
    stored = await db.query("SELECT * FROM tracks WHERE id = ?", (row["id"],))
    assert stored[0]["date_added"] == date_added  # byte-identical
    assert stored[0]["title"] == "Original"  # metadata not rewritten
    assert stored[0]["artist"] == "OrigArtist"
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 1


# ---------------------------------------------------------------- criterion 6


async def test_items_append_at_dense_positions_in_order(db):
    """Criterion 6: n items land at 0..n-1 in request order."""
    meta = await create_playlist(db, "alice", "PL")
    items = await add_items(db, "alice", meta["id"], [_item(f"k{i}") for i in range(4)])
    assert [item["provider_item_id"] for item in items] == ["k0", "k1", "k2", "k3"]
    assert [item["position"] for item in items] == [0, 1, 2, 3]


async def test_readding_existing_member_is_a_noop(db):
    """Criterion 6: position preserved, membership count unchanged."""
    meta = await create_playlist(db, "alice", "PL", items=[_item("a"), _item("b")])
    await add_items(db, "alice", meta["id"], [_item("b", "Renamed Again"), _item("c")])
    items = await get_items(db, "alice", meta)
    assert [(i["provider_item_id"], i["position"]) for i in items] == [
        ("a", 0),
        ("b", 1),
        ("c", 2),
    ]
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 3


async def test_duplicate_refs_in_one_request_yield_one_row(db):
    """Criterion 6: dedupe within the request, first occurrence wins."""
    meta = await create_playlist(db, "alice", "PL")
    items = await add_items(
        db, "alice", meta["id"], [_item("dup", "First"), _item("dup", "Second"), _item("other")]
    )
    assert [i["provider_item_id"] for i in items] == ["dup", "other"]
    dup_rows = [i for i in items if i["provider_item_id"] == "dup"]
    assert len(dup_rows) == 1
    assert dup_rows[0]["title"] == "First"
    assert await db.scalar("SELECT COUNT(*) FROM tracks WHERE provider_item_id = 'dup'") == 1


# ---------------------------------------------------------------- criterion 7


async def test_mid_batch_failure_leaves_no_partial_state(db, monkeypatch):
    """Criterion 7: a DB-level failure mid-batch rolls back every item,
    including the track rows the same request indexed (D5 all-or-nothing)."""
    meta = await create_playlist(db, "alice", "PL")
    tracks_before = await db.scalar("SELECT COUNT(*) FROM tracks")

    original = db.execute
    calls = {"n": 0}

    async def flaky_execute(sql, params=()):
        calls["n"] += 1
        # After BEGIN + the first item's track insert + membership insert,
        # fail on the second item's track insert — mid-batch.
        if calls["n"] == 4:
            raise sqlite3.OperationalError("simulated mid-batch failure")
        return await original(sql, params)

    monkeypatch.setattr(db, "execute", flaky_execute)
    with pytest.raises(sqlite3.OperationalError):
        await add_items(db, "alice", meta["id"], [_item("f1"), _item("f2"), _item("f3")])

    # No partial membership, no track row from the failed batch.
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 0
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == tracks_before
    # The connection is usable again (the transaction rolled back cleanly).
    items = await add_items(db, "alice", meta["id"], [_item("ok")])
    assert [i["provider_item_id"] for i in items] == ["ok"]
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == tracks_before + 1


# ---------------------------------------------------------------- D5 (intent)


@pytest.mark.parametrize(
    "item",
    [
        {"provider": "local", "provider_item_id": "x"},
        _item("x", title="   "),
        {"provider": "   ", "provider_item_id": "x", "title": "T"},
        {"provider": "local", "provider_item_id": "   ", "title": "T"},
        "not-a-dict",
        _item("x", mb_track_id="mbc-1"),
    ],
    ids=[
        "missing-title",
        "blank-title",
        "blank-provider",
        "blank-provider-item-id",
        "non-dict",
        "unknown-mb-track-id",
    ],
)
async def test_invalid_item_payload_rejected_before_any_row(db, item):
    """D5's payload contract: `title` required, `provider`/`provider_item_id`
    non-empty, `mb_*` and other unknown keys not accepted — ValueError from
    both entry points with zero rows written (the add_items contract's
    "validated before any DB write"). Mirrors
    test_invalid_rules_rejected_before_any_row for item payloads."""
    with pytest.raises(ValueError):
        await create_playlist(db, "alice", "PL", items=[item])
    assert await db.scalar("SELECT COUNT(*) FROM playlists") == 0

    meta = await create_playlist(db, "alice", "PL")
    with pytest.raises(ValueError):
        await add_items(db, "alice", meta["id"], [item])
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == 0
    assert await db.scalar("SELECT COUNT(*) FROM playlist_items") == 0


# ---------------------------------------------------------------- criterion 8


async def test_remove_renumbers_dense(db):
    """Criterion 8: survivors renumber to 0..n-2."""
    meta = await create_playlist(
        db, "alice", "PL", items=[_item("a"), _item("b"), _item("c"), _item("d")]
    )
    tracks = {
        row["provider_item_id"]: row["id"]
        for row in await db.query("SELECT id, provider_item_id FROM tracks")
    }
    await remove_item(db, "alice", meta["id"], tracks["b"])
    items = await get_items(db, "alice", meta)
    assert [(i["provider_item_id"], i["position"]) for i in items] == [
        ("a", 0),
        ("c", 1),
        ("d", 2),
    ]


async def test_remove_non_member_raises(db):
    meta = await create_playlist(db, "alice", "PL", items=[_item("a")])
    stranger, _ = await get_or_insert_track(db, "local", "stranger", {"title": "X"})
    with pytest.raises(PlaylistItemNotFound):
        await remove_item(db, "alice", meta["id"], stranger["id"])
    # Unchanged.
    assert [i["provider_item_id"] for i in await get_items(db, "alice", meta)] == ["a"]


async def test_move_repositions_and_renumbers_dense(db):
    """Criterion 8: FR-1.4 reorder within a static playlist."""
    meta = await create_playlist(db, "alice", "PL", items=[_item("a"), _item("b"), _item("c")])
    tracks = {
        row["provider_item_id"]: row["id"]
        for row in await db.query("SELECT id, provider_item_id FROM tracks")
    }
    moved = await move_item(db, "alice", meta["id"], tracks["c"], 0)
    assert [(i["provider_item_id"], i["position"]) for i in moved] == [
        ("c", 0),
        ("a", 1),
        ("b", 2),
    ]


async def test_move_clamps_out_of_range_positions(db):
    """Criterion 8: `position` clamps into 0..n-1."""
    meta = await create_playlist(db, "alice", "PL", items=[_item("a"), _item("b"), _item("c")])
    tracks = {
        row["provider_item_id"]: row["id"]
        for row in await db.query("SELECT id, provider_item_id FROM tracks")
    }
    moved = await move_item(db, "alice", meta["id"], tracks["c"], -5)
    assert [(i["provider_item_id"], i["position"]) for i in moved] == [
        ("c", 0),
        ("a", 1),
        ("b", 2),
    ]
    moved = await move_item(db, "alice", meta["id"], tracks["a"], 99)
    # a moves to the last slot; the survivors keep their relative order.
    assert [(i["provider_item_id"], i["position"]) for i in moved] == [
        ("c", 0),
        ("b", 1),
        ("a", 2),
    ]


async def test_move_non_member_raises(db):
    meta = await create_playlist(db, "alice", "PL", items=[_item("a")])
    stranger, _ = await get_or_insert_track(db, "local", "stranger", {"title": "X"})
    with pytest.raises(PlaylistItemNotFound):
        await move_item(db, "alice", meta["id"], stranger["id"], 0)


async def test_item_ops_on_smart_playlist_raise_kind_error(db):
    """Criterion 8: any item operation on a smart playlist -> PlaylistKindError."""
    smart = await create_playlist(
        db, "alice", "Smart", is_smart=True, rules={"logic": "ALL", "conditions": []}
    )
    some_track, _ = await get_or_insert_track(db, "local", "t1", {"title": "X"})
    for op in (
        lambda: add_items(db, "alice", smart["id"], [_item("x")]),
        lambda: remove_item(db, "alice", smart["id"], some_track["id"]),
        lambda: move_item(db, "alice", smart["id"], some_track["id"], 0),
    ):
        with pytest.raises(PlaylistKindError) as caught:
            await op()
        assert caught.value.error_type == "smart_playlist_readonly"


# ---------------------------------------------------------------- D6 (intent)


@pytest.mark.parametrize("op", ["add_items", "remove_item", "move_item"])
async def test_membership_mutation_restamps_updated_at(db, op):
    """Intent D6 ("CRUD surface and ownership"): `updated_at` re-stamped on
    every mutation — membership included — `created_at` byte-identical.
    Mirrors test_rename_restamps_updated_keeps_created for the item ops."""
    old_stamp = "1970-01-01T00:00:00.000000Z"
    meta = await create_playlist(db, "alice", "PL", items=[_item("a"), _item("b"), _item("c")])
    created = meta["created_at"]
    await db.execute("UPDATE playlists SET updated_at = ? WHERE id = ?", (old_stamp, meta["id"]))
    tracks = {
        row["provider_item_id"]: row["id"]
        for row in await db.query("SELECT id, provider_item_id FROM tracks")
    }

    if op == "add_items":
        await add_items(db, "alice", meta["id"], [_item("d")])
    elif op == "remove_item":
        await remove_item(db, "alice", meta["id"], tracks["b"])
    else:
        await move_item(db, "alice", meta["id"], tracks["c"], 0)

    row = (
        await db.query("SELECT created_at, updated_at FROM playlists WHERE id = ?", (meta["id"],))
    )[0]
    assert row["updated_at"] != old_stamp
    assert row["updated_at"] >= created
    assert row["created_at"] == created


# ---------------------------------------------------------------- criterion 9


async def test_get_items_static_shape_and_order(db):
    """Criterion 9: exactly the stored membership, position order, full D7 shape."""
    meta = await create_playlist(db, "alice", "PL", items=[_item("a"), _item("b")])
    items = await get_items(db, "alice", meta)
    assert len(items) == 2
    for item in items:
        assert set(item) == D7_ITEM_KEYS
    assert [item["position"] for item in items] == [0, 1]
    assert [item["provider_item_id"] for item in items] == ["a", "b"]


async def test_get_items_rating_is_the_owners(db):
    """Criterion 9: COALESCE -> 0 when unrated; a second user sees their own rating."""
    meta = await create_playlist(db, "alice", "PL", items=[_item("a")])
    track_id = (await db.query("SELECT id FROM tracks"))[0]["id"]

    unrated = await get_items(db, "alice", meta)
    assert unrated[0]["rating"] == 0

    await set_user_rating(db, track_id, "alice", 77)
    await set_user_rating(db, track_id, "bob", 55)
    alice_view = await get_items(db, "alice", meta)
    bob_view = await get_items(db, "bob", meta)
    # Same membership, per-owner ratings.
    assert alice_view[0]["provider_item_id"] == bob_view[0]["provider_item_id"]
    assert alice_view[0]["rating"] == 77
    assert bob_view[0]["rating"] == 55


# ---------------------------------------------------------------- criterion 10


async def _seed_smart_fixture(db) -> None:
    """Five tracks; play_count via SQL (the telemetry write path); per-owner ratings."""
    specs = [
        ("s1", "Alpha", 5),
        ("s2", "Beta", 0),
        ("s3", "Gamma", 2),
        ("s4", "Delta", 0),
        ("s5", "Epsilon", 1),
    ]
    rows = {}
    for key, title, plays in specs:
        row, _ = await get_or_insert_track(db, "local", key, {"title": title, "artist": "Nova"})
        rows[key] = row["id"]
        await db.execute("UPDATE tracks SET play_count = ? WHERE id = ?", (plays, row["id"]))
    for key, user, rating in [
        ("s1", "alice", 90),
        ("s2", "alice", 10),
        ("s3", "alice", 55),
        ("s4", "bob", 95),
        ("s1", "bob", 5),
    ]:
        await set_user_rating(db, rows[key], user, rating)
    return rows


async def test_smart_items_exactly_the_compilers_result(db):
    """Criterion 10: exact set, sort order, limit applied, D7 shape, ordinal positions."""
    await _seed_smart_fixture(db)
    meta = await create_playlist(
        db,
        "alice",
        "Smart",
        is_smart=True,
        rules={
            "logic": "ALL",
            "conditions": [{"field": "rating", "op": ">=", "value": 50}],
            "limit": 2,
            "sort": {"field": "rating", "direction": "desc"},
        },
    )
    items = await get_items(db, "alice", meta)
    assert [i["provider_item_id"] for i in items] == ["s1", "s3"]
    assert [i["position"] for i in items] == [0, 1]
    assert [i["rating"] for i in items] == [90, 55]
    for item in items:
        assert set(item) == D7_ITEM_KEYS
    # Same rule, no limit: the full set in sort order.
    meta_all = await create_playlist(
        db,
        "alice",
        "SmartAll",
        is_smart=True,
        rules={
            "logic": "ALL",
            "conditions": [{"field": "rating", "op": ">=", "value": 50}],
            "sort": {"field": "rating", "direction": "desc"},
        },
    )
    items_all = await get_items(db, "alice", meta_all)
    assert [i["provider_item_id"] for i in items_all] == ["s1", "s3"]


async def test_smart_vacuous_rules_are_the_everything_playlist(db):
    """Criterion 10: the compiler's vacuous semantics reach get_items."""
    await _seed_smart_fixture(db)
    meta = await create_playlist(
        db, "alice", "All", is_smart=True, rules={"logic": "ALL", "conditions": []}
    )
    items = await get_items(db, "alice", meta)
    assert len(items) == 5
    assert [i["position"] for i in items] == [0, 1, 2, 3, 4]


async def test_smart_track_count_agrees_with_membership(db):
    """Criterion 10: list_playlists' track_count = full membership (limit-agnostic)."""
    await _seed_smart_fixture(db)
    meta = await create_playlist(
        db,
        "alice",
        "Smart",
        is_smart=True,
        rules={
            "logic": "ALL",
            "conditions": [{"field": "play_count", "op": ">=", "value": 1}],
            "limit": 1,
            "sort": {"field": "title", "direction": "asc"},
        },
    )
    listed = (await list_playlists(db, "alice"))[0]
    assert listed["track_count"] == 3  # s1 (5), s3 (2), s5 (1)
    items = await get_items(db, "alice", meta)
    assert [i["provider_item_id"] for i in items] == ["s1"]  # limit 1, title asc


async def test_smart_evaluation_is_owner_scoped_both_ways(db):
    """Criterion 10: A's rating-based rule never sees B's ratings, and vice versa."""
    await _seed_smart_fixture(db)
    rule_95 = {"logic": "ALL", "conditions": [{"field": "rating", "op": "=", "value": 95}]}
    rule_ge50 = {"logic": "ALL", "conditions": [{"field": "rating", "op": ">=", "value": 50}]}

    meta = await create_playlist(db, "alice", "Smart", is_smart=True, rules=rule_ge50)
    alice_items = await get_items(db, "alice", meta)
    bob_items = await get_items(db, "bob", meta)
    assert [i["provider_item_id"] for i in alice_items] == ["s1", "s3"]
    assert [i["provider_item_id"] for i in bob_items] == ["s4"]
    # The rating column is each owner's view.
    assert {i["provider_item_id"]: i["rating"] for i in alice_items} == {"s1": 90, "s3": 55}
    assert {i["provider_item_id"]: i["rating"] for i in bob_items} == {"s4": 95}

    meta95 = await create_playlist(db, "alice", "Smart95", is_smart=True, rules=rule_95)
    assert [i["provider_item_id"] for i in await get_items(db, "alice", meta95)] == []
    assert [i["provider_item_id"] for i in await get_items(db, "bob", meta95)] == ["s4"]
