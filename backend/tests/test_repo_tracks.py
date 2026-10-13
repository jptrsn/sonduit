"""get_or_insert_track: the lazy-insertion primitive (unit-02 criterion 4).

Guards invariants 2 (only write path into tracks), 3 (date_added stamped
once, UTC, at creation) and 4 (one row per provider item).
"""

import sqlite3

import pytest

from app.db.database import now_utc
from app.db.repositories import get_or_insert_track


async def test_new_track_is_inserted_with_utc_date_added(db):
    before = now_utc()
    row, created = await get_or_insert_track(
        db,
        "local",
        "item-1",
        {
            "title": "Song",
            "artist": "Band",
            "album": "LP",
            "duration": 210,
            "artwork_url": "http://ma.local/image/art",
            "mb_track_id": "mb-track",
        },
    )
    after = now_utc()

    assert created is True
    assert row["provider"] == "local"
    assert row["provider_item_id"] == "item-1"
    assert row["title"] == "Song"
    assert row["artist"] == "Band"
    assert row["album"] == "LP"
    assert row["duration"] == 210
    assert row["artwork_url"] == "http://ma.local/image/art"
    assert row["mb_track_id"] == "mb-track"
    assert row["play_count"] == 0
    assert row["skip_count"] == 0
    assert row["last_played"] is None
    assert row["last_skipped"] is None
    assert before <= row["date_added"] <= after, "date_added must be stamped now, in UTC"
    assert row["date_added"].endswith("Z")


async def test_repeat_returns_existing_row_without_rewriting(db):
    first, created = await get_or_insert_track(db, "local", "item-1", {"title": "Song"})
    assert created is True

    second, created = await get_or_insert_track(
        db, "local", "item-1", {"title": "Changed", "artist": "Other"}
    )

    assert created is False
    assert second["id"] == first["id"]
    assert second["title"] == "Song", "repeat must not rewrite metadata"
    assert second["date_added"] == first["date_added"], "date_added must keep the creation stamp"
    count = await db.scalar(
        "SELECT COUNT(*) FROM tracks WHERE provider = ? AND provider_item_id = ?",
        ("local", "item-1"),
    )
    assert count == 1


async def test_same_item_id_from_another_provider_is_a_distinct_row(db):
    local, c1 = await get_or_insert_track(db, "local", "item-1", {"title": "Local copy"})
    spotify, c2 = await get_or_insert_track(db, "spotify", "item-1", {"title": "Spotify copy"})

    assert c1 is True and c2 is True
    assert local["id"] != spotify["id"]


async def test_provider_track_uniqueness_is_enforced_at_the_database(db):
    # Invariant 4: even bypassing the repository, uq_provider_track rejects
    # a same-provider duplicate. The get_or_insert call is the known-present
    # row that proves the harness can see the table.
    await get_or_insert_track(db, "local", "dup-1", {"title": "First"})
    with pytest.raises(sqlite3.IntegrityError):
        await db.execute(
            "INSERT INTO tracks (provider, provider_item_id, title, date_added)"
            " VALUES ('local', 'dup-1', 'Second', '2026-01-01T00:00:00.000000Z')"
        )


async def test_insert_requires_a_title(db):
    with pytest.raises(ValueError):
        await get_or_insert_track(db, "local", "item-1", {"artist": "No title"})


async def test_insert_rejects_unknown_fields(db):
    with pytest.raises(ValueError):
        await get_or_insert_track(db, "local", "item-1", {"title": "X", "bogus": 1})


async def test_insert_rejects_empty_provider(db):
    with pytest.raises(ValueError):
        await get_or_insert_track(db, "", "item-1", {"title": "X"})
