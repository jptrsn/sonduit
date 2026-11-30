"""aiosqlite connection manager.

One shared connection is both the single writer and the reader (invariant 17):
aiosqlite serializes every command on a per-connection queue, and WAL plus a
busy timeout make concurrent read/write safe for a single-container sidecar
(NFR-1). Autocommit is on (isolation_level=None); write paths open explicit
BEGIN IMMEDIATE transactions via Database.transaction.
"""

import os
from collections.abc import Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from . import schema

BUSY_TIMEOUT_MS = 5000
DATA_DIR_ENV = "SONDUIT_DATA_DIR"
DB_FILENAME = "sonduit.db"
HA_DATA_DIR = "/data"


def now_utc() -> str:
    """Current UTC time as fixed-width ISO-8601 TEXT.

    Lexicographic order equals chronological order, which is what ordering
    by date_added relies on; the trailing Z makes the stored value
    timezone-unambiguous (invariant 16).
    """
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def resolve_db_path() -> Path:
    """The database file location.

    $SONDUIT_DATA_DIR wins (the Dockerfile sets it to /data); otherwise /data
    is used when present (the HA Supervisor's persistent mount); otherwise
    data/ relative to the CWD for plain dev-host runs.
    """
    data_dir = os.environ.get(DATA_DIR_ENV)
    if not data_dir:
        data_dir = HA_DATA_DIR if Path(HA_DATA_DIR).is_dir() else "data"
    return Path(data_dir) / DB_FILENAME


class Database:
    """One shared aiosqlite connection over the sonduit database file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._conn: aiosqlite.Connection | None = None

    @property
    def is_open(self) -> bool:
        return self._conn is not None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("database is not open; call open() first")
        return self._conn

    async def open(self) -> None:
        """Open the file and apply the mandatory pragmas (invariant 1)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path, isolation_level=None)
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        self._conn.row_factory = aiosqlite.Row

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def migrate(self) -> None:
        """Idempotently create every schema object and record the version.

        Order matters (A5): the base STATEMENTS run first, every start —
        they create schema_version, which the MIGRATIONS row-check below
        queries, and every IF NOT EXISTS statement makes the rerun a no-op.
        Then each MIGRATIONS (version, statements) tuple whose schema_version
        row is absent is applied exactly once, its DDL and version-row INSERT
        in one transaction so a half-applied version is never recorded
        (invariant 17). A _GuardedColumn statement consults
        ``PRAGMA table_info(<table>)`` inside the runner and skips its ALTER
        when the column already exists (v5's ADD COLUMN is replay-unsafe as
        plain SQL); plain statements execute verbatim. The trailing
        bookkeeping is the pre-MIGRATIONS behaviour fresh v1-v3 files relied
        on: it records the current SCHEMA_VERSION row when nothing above
        inserted it.
        """
        for statement in schema.STATEMENTS:
            await self.execute(statement)
        for version, statements in schema.MIGRATIONS:
            applied = await self.scalar(
                "SELECT 1 FROM schema_version WHERE version = ?", (version,)
            )
            if applied is None:
                async with self.transaction():
                    for statement in statements:
                        if isinstance(statement, schema._GuardedColumn):
                            columns = await self.query(f"PRAGMA table_info({statement.table})")
                            if statement.column in {row["name"] for row in columns}:
                                continue
                            await self.execute(statement.sql)
                        else:
                            await self.execute(statement)
                    await self.execute(
                        "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                        (version, now_utc()),
                    )
        applied = await self.scalar(
            "SELECT 1 FROM schema_version WHERE version = ?", (schema.SCHEMA_VERSION,)
        )
        if applied is None:
            await self.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                (schema.SCHEMA_VERSION, now_utc()),
            )

    @asynccontextmanager
    async def transaction(self, *, exclusive: bool = False):
        """An explicit write transaction; autocommit is otherwise on.

        Reentrant: when a transaction is already open on the connection, the
        call is a no-op passthrough and the outermost frame owns
        BEGIN/COMMIT/ROLLBACK. This is what lets the trigger-(a) batch (D5)
        run ``get_or_insert_track`` — which opens its own transaction — inside
        the batch's single ``BEGIN IMMEDIATE`` and roll the track rows back
        with the batch on failure (unit-02 criterion 7).

        ``exclusive=True`` is the other half of invariant 17 for a write path
        that must own its own write lock: a caller that already holds a
        transaction fails loudly instead of silently joining (and being
        rolled back by) a frame it cannot see — the failure mode invariant 17's
        CAVEAT records.
        """
        if self.conn.in_transaction:
            if exclusive:
                raise RuntimeError(
                    "exclusive transaction() called inside an open transaction; the caller must"
                    " own its write lock — drop exclusive=True to join the outer frame deliberately"
                )
            yield
            return
        await self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            await self.conn.execute("ROLLBACK")
            raise
        await self.conn.execute("COMMIT")

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> Any:
        return await self.conn.execute(sql, params)

    async def query(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> list[dict]:
        cursor = await self.conn.execute(sql, params)
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def scalar(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> Any:
        cursor = await self.conn.execute(sql, params)
        row = await cursor.fetchone()
        return row[0] if row is not None else None

    async def ping(self) -> bool:
        """True when the connection can still execute a trivial statement."""
        try:
            await self.scalar("SELECT 1")
        except Exception:
            return False
        return True
