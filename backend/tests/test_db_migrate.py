"""migrate() idempotency and schema introspection (unit-02 criteria 2, 3)."""

from app.db.database import Database
from app.db.schema import SCHEMA_VERSION

EXPECTED_TABLES = {"tracks", "playlists", "playlist_items", "user_ratings", "schema_version"}
EXPECTED_INDEXES = {
    "idx_tracks_provider_item",
    "idx_smart_playlist_filter",
    "idx_user_ratings_user",
    "idx_playlists_user",
}


async def _snapshot(database) -> list[dict]:
    return await database.query(
        "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name"
    )


async def test_migrate_is_idempotent(tmp_path):
    database = Database(tmp_path / "test.db")
    await database.open()
    await database.migrate()
    first = await _snapshot(database)

    await database.migrate()
    second = await _snapshot(database)

    assert first == second, "second migrate() changed the schema"
    versions = await database.query("SELECT version FROM schema_version ORDER BY version")
    assert [row["version"] for row in versions] == [4, 5, 6, 7, 8, SCHEMA_VERSION], (
        "migrate() twice must leave exactly one row per applied version, the current one last"
    )
    await database.close()


async def test_all_spec_tables_exist(db):
    rows = await db.query("SELECT name FROM sqlite_master WHERE type = 'table'")
    assert EXPECTED_TABLES <= {row["name"] for row in rows}


async def test_all_spec_indexes_exist(db):
    rows = await db.query("SELECT name FROM sqlite_master WHERE type = 'index'")
    assert EXPECTED_INDEXES <= {row["name"] for row in rows}


async def test_tracks_carry_musicbrainz_anchor_columns(db):
    rows = await db.query("PRAGMA table_info(tracks)")
    columns = {row["name"] for row in rows}
    assert {"mb_track_id", "mb_album_id", "mb_artist_id"} <= columns


async def test_playlists_carry_user_id(db):
    rows = await db.query("PRAGMA table_info(playlists)")
    assert "user_id" in {row["name"] for row in rows}


async def test_playlist_covering_index_shape(db):
    rows = await db.query("PRAGMA index_info(idx_playlists_user)")
    assert [row["name"] for row in rows] == ["user_id", "is_smart", "name"]


# --- subsonic_credentials schema v4 (unit-01-rest-envelope-auth) --------------
# Pins: MIGRATIONS ships the versioned tuples — v4 (here), v5 (below), v6
# (file_sync_meta, unit-04), v7 (sync_scrobble_events, unit-06), v8
# (playback_history, multi-user-ui-stats unit 01) and v9 (ma_credentials,
# app-distribution unit 05) — and nothing else (R7);
# they land on fresh and on
# a pre-existing v3 DB via migrate() only; re-migrate is row-identical.
# (Each schema bump updates the version-list pins in this file — the docstring
# of test_repo_priorities.py records that duty.)

CREDENTIAL_COLUMNS = {
    "user_id",
    "username",
    "password_secret",
    "api_key_hash",
    "created_at",
    "updated_at",
}


async def _versions(database) -> list[int]:
    rows = await database.query("SELECT version FROM schema_version ORDER BY version")
    return [row["version"] for row in rows]


async def _credential_columns(database) -> set[str]:
    rows = await database.query("PRAGMA table_info(subsonic_credentials)")
    return {row["name"] for row in rows}


async def test_migrations_ships_the_v4_through_v9_tuples():
    from app.db.schema import MIGRATIONS

    assert [version for version, _ in MIGRATIONS] == [4, 5, 6, 7, 8, 9]


async def test_versioned_tuples_land_on_fresh_database(db):
    from app.db.schema import SCHEMA_VERSION

    assert SCHEMA_VERSION == 9
    assert await _credential_columns(db) == CREDENTIAL_COLUMNS
    assert await _versions(db) == [4, 5, 6, 7, 8, 9]


async def test_second_migrate_leaves_versioned_rows_identical(tmp_path):
    database = Database(tmp_path / "v4.db")
    await database.open()
    try:
        await database.migrate()
        first_versions = await _versions(database)
        first_snapshot = await _snapshot(database)

        await database.migrate()

        assert await _versions(database) == first_versions == [4, 5, 6, 7, 8, 9]
        assert await _snapshot(database) == first_snapshot
    finally:
        # aiosqlite connections are non-daemon threads; an unclosed one on a
        # red assert hangs the runner at exit.
        await database.close()


async def test_v3_database_upgrades_to_v5(tmp_path):
    from app.db.schema import STATEMENTS

    database = Database(tmp_path / "v3.db")
    await database.open()
    try:
        # Simulate a v3 file: base STATEMENTS (v3's tables) + the v3 version row.
        for statement in STATEMENTS:
            await database.execute(statement)
        await database.execute(
            "INSERT INTO schema_version (version, applied_at) VALUES (3, ?)",
            ("2026-01-01T00:00:00Z",),
        )
        # Base STATEMENTS alone must not carry the v4 table — only MIGRATIONS may.
        assert (
            await database.query(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='subsonic_credentials'"
            )
            == []
        )

        await database.migrate()

        assert await _versions(database) == [3, 4, 5, 6, 7, 8, 9]
        assert await _credential_columns(database) == CREDENTIAL_COLUMNS
        before = await _snapshot(database)
        await database.migrate()
        assert await _snapshot(database) == before
        assert await _versions(database) == [3, 4, 5, 6, 7, 8, 9]
    finally:
        await database.close()


# --- user_ratings.starred_at schema v5 (unit-03-rest-annotation Step 2) -------
# Pins: v5's PRAGMA-guarded ALTER lands on fresh and on a v4-shaped file while
# KEEPING existing user_ratings rows (rating untouched, starred_at NULL), the
# guard skips a replayed ALTER whose column already exists (no duplicate-column
# crash), and a second migrate() is a full no-op — one version-5 row, data and
# schema intact.


async def _seed_track(database, provider: str, item: str) -> int:
    await database.execute(
        "INSERT INTO tracks (provider, provider_item_id, title, date_added) VALUES (?, ?, ?, ?)",
        (provider, item, "Seeded", "2026-01-01T00:00:00.000000Z"),
    )
    return await database.scalar(
        "SELECT id FROM tracks WHERE provider = ? AND provider_item_id = ?", (provider, item)
    )


async def _user_rating_rows(database) -> list[dict]:
    return await database.query(
        "SELECT track_id, user_id, rating, starred_at FROM user_ratings ORDER BY track_id, user_id"
    )


async def test_starred_at_column_lands_on_fresh_database(db):
    rows = await db.query("PRAGMA table_info(user_ratings)")
    assert {row["name"] for row in rows} == {"track_id", "user_id", "rating", "starred_at"}
    assert await _versions(db) == [4, 5, 6, 7, 8, 9]


async def test_second_migrate_after_v5_is_a_noop_with_data(tmp_path):
    database = Database(tmp_path / "v5.db")
    await database.open()
    try:
        await database.migrate()
        track_id = await _seed_track(database, "local", "keep")
        await database.execute(
            "INSERT INTO user_ratings (track_id, user_id, rating, starred_at) VALUES (?, ?, ?, ?)",
            (track_id, "alice", 80, "2026-02-01T00:00:00.000000Z"),
        )
        first_versions = await _versions(database)
        first_snapshot = await _snapshot(database)
        first_rows = await _user_rating_rows(database)

        await database.migrate()

        assert await _versions(database) == first_versions == [4, 5, 6, 7, 8, 9]
        v5_rows = await database.scalar("SELECT COUNT(*) FROM schema_version WHERE version = 5")
        assert v5_rows == 1, "a second migrate() must leave exactly one version-5 row"
        assert await _snapshot(database) == first_snapshot
        assert await _user_rating_rows(database) == first_rows  # existing data intact
    finally:
        await database.close()


async def test_v5_guard_skips_when_column_already_exists(tmp_path):
    """The belt-and-braces PRAGMA check: column present, version-5 row absent.
    Without the runner's ``PRAGMA table_info`` guard the replayed ALTER dies
    on duplicate-column; with it, migrate() skips the DDL and only records
    the version row."""
    from app.db.schema import STATEMENTS

    database = Database(tmp_path / "guard.db")
    await database.open()
    try:
        for statement in STATEMENTS:
            await database.execute(statement)
        await database.execute("ALTER TABLE user_ratings ADD COLUMN starred_at DATETIME")
        assert await _versions(database) == []

        await database.migrate()

        assert await _versions(database) == [4, 5, 6, 7, 8, 9]
        rows = await database.query("PRAGMA table_info(user_ratings)")
        assert "starred_at" in {row["name"] for row in rows}
    finally:
        await database.close()


async def test_v4_shaped_database_upgrades_to_v5_keeping_ratings(tmp_path):
    from app.db.schema import MIGRATIONS, STATEMENTS

    database = Database(tmp_path / "v4-shape.db")
    await database.open()
    try:
        # Simulate a v4 file: base STATEMENTS + v4's MIGRATIONS DDL + the
        # [3, 4] version rows; user_ratings keeps its pre-v5 (no-starred_at)
        # shape with real data in it.
        for statement in STATEMENTS:
            await database.execute(statement)
        for statement in dict(MIGRATIONS)[4]:
            await database.execute(statement)
        for version in (3, 4):
            await database.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                (version, "2026-01-01T00:00:00Z"),
            )
        track_id = await _seed_track(database, "local", "keep")
        await database.execute(
            "INSERT INTO user_ratings (track_id, user_id, rating) VALUES (?, ?, ?)",
            (track_id, "alice", 60),
        )
        columns = await database.query("PRAGMA table_info(user_ratings)")
        assert "starred_at" not in {row["name"] for row in columns}  # v4's shape
        before = await database.query(
            "SELECT track_id, user_id, rating FROM user_ratings ORDER BY track_id, user_id"
        )

        await database.migrate()

        assert await _versions(database) == [3, 4, 5, 6, 7, 8, 9]
        after = await _user_rating_rows(database)
        assert [(r["track_id"], r["user_id"], r["rating"]) for r in after] == [
            (r["track_id"], r["user_id"], r["rating"]) for r in before
        ], "the v5 upgrade must keep existing ratings untouched"
        assert after[0]["starred_at"] is None  # upgraded rows arrive unstarred
        second = await _snapshot(database)
        await database.migrate()
        assert await _snapshot(database) == second
        assert await _versions(database) == [3, 4, 5, 6, 7, 8, 9]
    finally:
        await database.close()
