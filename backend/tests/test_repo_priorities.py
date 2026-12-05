"""user_provider_priority repo layer + schema (playback-plan unit 03, Step 1).

Completion criteria guarded here (unit-03-provider-priority):
1. Fresh DB lands the priority table+index and records the CURRENT schema
   version exactly once; re-running migrate() is idempotent. (The v3-era
   hardcode of version 3 became SCHEMA_VERSION-relative when subsonic-api
   v4 added the MIGRATIONS mechanism — the version-list pin lives in
   test_db_migrate.py, which each schema bump updates; what this file
   owns is the priority objects and once-only bookkeeping.)
2. replace_priority stores, orders (priority, provider_id), stamps
   updated_at UTC (invariant 16), and REPLACES (no merge); per-user
   isolation (invariant 6).

find_sibling_tracks behaviour cases are Step 2's; this file only pins the
empty-table shape.
"""

from datetime import datetime

import pytest

from app.db import DURATION_BUCKET_SECONDS, find_sibling_tracks, list_priority, replace_priority
from app.db.database import Database
from app.db.schema import SCHEMA_VERSION

# --- criterion 1: schema migration bookkeeping --------------------------------


async def test_fresh_db_migrates_to_current_version_with_table_and_index(db):
    versions = [
        row["version"]
        for row in await db.query("SELECT version FROM schema_version ORDER BY version")
    ]
    assert versions.count(SCHEMA_VERSION) == 1, (
        "the current schema version must be recorded exactly once"
    )
    tables = {
        row["name"] for row in await db.query("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert "user_provider_priority" in tables
    indexes = {
        row["name"] for row in await db.query("SELECT name FROM sqlite_master WHERE type = 'index'")
    }
    assert "idx_user_provider_priority_user" in indexes


async def test_migrate_rerun_on_rewound_file_records_current_version_once(tmp_path):
    """Mirror test_db_migrate.py: an existing file that lacks the priority
    objects (the state a pre-v3 file is in) gains them on migrate(), and
    the version bookkeeping stays row-identical across re-runs (once)."""
    database = Database(tmp_path / "v2.db")
    await database.open()
    await database.migrate()
    before = await database.query("SELECT version, applied_at FROM schema_version ORDER BY version")
    # Rewind the priority objects (index goes with the table).
    await database.execute("DROP TABLE user_provider_priority")

    await database.migrate()
    await database.migrate()
    after = await database.query("SELECT version, applied_at FROM schema_version ORDER BY version")
    assert [row["version"] for row in after] == [4, 5, 6, 7, 8, SCHEMA_VERSION], (
        "migrate() over a rewound file must record each applied version exactly once"
    )
    assert after == before, "re-migrating a rewound file must not re-stamp version rows"
    tables = {
        row["name"]
        for row in await database.query("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    indexes = {
        row["name"]
        for row in await database.query("SELECT name FROM sqlite_master WHERE type = 'index'")
    }
    assert "user_provider_priority" in tables
    assert "idx_user_provider_priority_user" in indexes
    await database.close()


# --- criterion 2 (repo half): store, order, replace, stamp --------------------


async def test_list_priority_empty(db):
    assert await list_priority(db, "alice") == []


async def test_replace_priority_stores_and_orders(db):
    rows = await replace_priority(
        db,
        "alice",
        [
            {"provider_id": "spotify--2", "priority": 1},
            {"provider_id": "filesystem--1", "priority": 0},
            {"provider_id": "qobuz--3", "priority": 1},
        ],
    )
    assert [(r["provider_id"], r["priority"]) for r in rows] == [
        ("filesystem--1", 0),
        ("qobuz--3", 1),
        ("spotify--2", 1),
    ], "ordered (priority, provider_id), ties by provider_id asc"
    assert await list_priority(db, "alice") == rows


async def test_replace_priority_replaces_old_ids(db):
    """Criterion 2 repo half: a second PUT-style replace leaves no old rows."""
    await replace_priority(db, "alice", [{"provider_id": "spotify--2", "priority": 0}])
    rows = await replace_priority(db, "alice", [{"provider_id": "filesystem--1", "priority": 0}])
    assert [r["provider_id"] for r in rows] == ["filesystem--1"], "no merge with the old list"
    assert await list_priority(db, "alice") == rows


async def test_replace_priority_empty_list_clears(db):
    await replace_priority(db, "alice", [{"provider_id": "spotify--2", "priority": 0}])
    assert await replace_priority(db, "alice", []) == []
    assert await list_priority(db, "alice") == []


async def test_replace_priority_stamps_updated_at_utc(db):
    """Invariant 16: fixed-width ISO-8601 UTC TEXT from now_utc()."""
    rows = await replace_priority(db, "alice", [{"provider_id": "spotify--2", "priority": 0}])
    stamp = rows[0]["updated_at"]
    assert stamp.endswith("Z")
    datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S.%fZ")


async def test_replace_priority_bad_row_leaves_old_rows_intact(db):
    """Single transaction: a ValueError after the DELETE rolls it all back."""
    await replace_priority(
        db,
        "alice",
        [{"provider_id": "spotify--2", "priority": 3}, {"provider_id": "qobuz--3", "priority": 4}],
    )
    before = await list_priority(db, "alice")
    with pytest.raises(ValueError):
        await replace_priority(
            db,
            "alice",
            [
                {"provider_id": "filesystem--1", "priority": 0},
                {"provider_id": "bad", "priority": "1"},
            ],
        )
    assert await list_priority(db, "alice") == before


async def test_replace_priority_is_per_user(db):
    """Invariant 6: A's replace never touches B's rows."""
    await replace_priority(db, "alice", [{"provider_id": "spotify--2", "priority": 0}])
    await replace_priority(
        db,
        "bob",
        [
            {"provider_id": "filesystem--1", "priority": 0},
            {"provider_id": "qobuz--3", "priority": 1},
        ],
    )
    assert [r["provider_id"] for r in await list_priority(db, "alice")] == ["spotify--2"]
    assert [r["provider_id"] for r in await list_priority(db, "bob")] == [
        "filesystem--1",
        "qobuz--3",
    ]
    await replace_priority(db, "alice", [])
    assert [r["provider_id"] for r in await list_priority(db, "bob")] == [
        "filesystem--1",
        "qobuz--3",
    ]


# --- find_sibling_tracks: empty-table shape (behaviour cases are Step 2's) ----


async def test_find_sibling_tracks_empty_table_returns_empty(db):
    assert DURATION_BUCKET_SECONDS == 5
    candidate = {
        "title": "Midnight",
        "artist": "Echo",
        "album": "Night",
        "duration": 210,
        "mb_track_id": None,
    }
    assert await find_sibling_tracks(db, candidate) == []
