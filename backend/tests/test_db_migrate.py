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
    assert [row["version"] for row in versions] == [SCHEMA_VERSION], (
        "migrate() twice must leave exactly one row at the current version"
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
# Pins: MIGRATIONS ships exactly the single version-4 tuple (R7); v4 lands on
# fresh and on a pre-existing v3 DB via migrate() only; re-migrate is
# row-identical. MIGRATIONS import fails until Step 2 lands (red, TDD).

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


async def test_migrations_ships_only_the_v4_tuple():
    from app.db.schema import MIGRATIONS

    assert [version for version, _ in MIGRATIONS] == [4]


async def test_v4_lands_on_fresh_database(db):
    from app.db.schema import SCHEMA_VERSION

    assert SCHEMA_VERSION == 4
    assert await _credential_columns(db) == CREDENTIAL_COLUMNS
    assert await _versions(db) == [4]


async def test_second_migrate_leaves_v4_rows_identical(tmp_path):
    database = Database(tmp_path / "v4.db")
    await database.open()
    try:
        await database.migrate()
        first_versions = await _versions(database)
        first_snapshot = await _snapshot(database)

        await database.migrate()

        assert await _versions(database) == first_versions == [4]
        assert await _snapshot(database) == first_snapshot
    finally:
        # aiosqlite connections are non-daemon threads; an unclosed one on a
        # red assert hangs the runner at exit.
        await database.close()


async def test_v3_database_upgrades_to_v4(tmp_path):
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

        assert await _versions(database) == [3, 4]
        assert await _credential_columns(database) == CREDENTIAL_COLUMNS
        before = await _snapshot(database)
        await database.migrate()
        assert await _snapshot(database) == before
        assert await _versions(database) == [3, 4]
    finally:
        await database.close()
