"""Pragmas applied on open (unit-02 criterion 1; invariant 1)."""


async def test_journal_mode_is_wal(db):
    assert await db.scalar("PRAGMA journal_mode") == "wal"


async def test_foreign_keys_are_enabled(db):
    assert await db.scalar("PRAGMA foreign_keys") == 1


async def test_busy_timeout_is_set(db):
    timeout = await db.scalar("PRAGMA busy_timeout")
    assert timeout is not None and timeout > 0
