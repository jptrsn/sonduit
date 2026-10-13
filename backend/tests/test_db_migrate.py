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
