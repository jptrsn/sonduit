"""aiosqlite connection manager.

One shared connection is both the single writer and the reader (invariant 17):
aiosqlite serializes every command on a per-connection queue, and WAL plus a
busy timeout make concurrent read/write safe for a single-container sidecar
(NFR-1). Autocommit is on (isolation_level=None); write paths open explicit
BEGIN IMMEDIATE transactions via Database.transaction.
"""

import asyncio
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

# Sentinel for "no task owns the write frame". Distinct from ``None`` so a
# ``None`` owner token (a coroutine awaited directly, not in a Task — e.g. a
# test portal) still counts as "held"; ``is None`` could not express both.
_FRAME_FREE = object()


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
        # Reentrancy state for transaction(), per event loop: the Task that
        # currently owns the write frame (or _FRAME_FREE) and the lock that
        # serialises frame acquisition. Keyed per loop — not one asyncio.Lock
        # and not one shared owner — because this single shared Database is
        # driven from more than one loop in tests (the TestClient portal loop
        # and the test loop), and a loop-bound Lock/Task identity would not
        # transfer between them. The race this serialises (two tasks issuing
        # BEGIN at once, or one silently absorbing into another's frame) only
        # exists between tasks on ONE loop — invariant 17's single-loop
        # sidecar — which is exactly what a per-loop owner+lock covers.
        self._tx_state: dict[asyncio.AbstractEventLoop, tuple[object, asyncio.Lock]] = {}

    @property
    def is_open(self) -> bool:
        return self._conn is not None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("database is not open; call open() first")
        return self._conn

    def _tx_state_for_current_loop(self) -> tuple[object, asyncio.Lock]:
        """(owner, lock) for the loop now running; created lazily. Owner is
        ``_FRAME_FREE`` until a task holds the frame. Per-loop scoping keeps a
        single shared Database usable across the TestClient portal loop and the
        test loop without a loop-bound Lock/Task raising."""
        loop = asyncio.get_running_loop()
        state = self._tx_state.get(loop)
        if state is None:
            state = (_FRAME_FREE, asyncio.Lock())
            self._tx_state[loop] = state
        return state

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

        Reentrant for the OWNING task: when that task already holds the frame,
        the call is a no-op passthrough and the outermost frame owns
        BEGIN/COMMIT/ROLLBACK. This is what lets the trigger-(a) batch (D5)
        run ``get_or_insert_track`` — which opens its own transaction — inside
        the batch's single ``BEGIN IMMEDIATE`` and roll the track rows back
        with the batch on failure (unit-02 criterion 7).

        A DIFFERENT task does NOT join the open frame — it waits for the owner
        to commit/roll back, then opens its own. This is the owner-token
        remedy invariant 17's CAVEAT pre-authorises ("make ``transaction()``
        owner-token-based before batching writes"). The reentrancy decision is
        a per-task token under a per-loop lock, not the connection's
        ``in_transaction`` flag: that flag is shared by every task on the one
        connection and is read before ``await BEGIN`` returns, so two
        concurrent requests could both see "no transaction" and both issue
        ``BEGIN`` (``OperationalError: cannot start a transaction within a
        transaction`` → a 500), or one could silently absorb into the other's
        frame and have its writes erased by the other's rollback while its own
        caller already saw success. With a single aiosqlite connection there is
        only ever one write frame anyway (invariant 17), so waiting on the lock
        is what already happened at the DB layer — now without the shared-frame
        write loss or the double-``BEGIN``.

        ``exclusive=True`` is the other half of invariant 17 for a write path
        that must own its own write lock: a caller already inside an open
        transaction (same task) fails loudly instead of silently joining (and
        being rolled back by) a frame it cannot see — the failure mode the
        CAVEAT records. A different task simply never joins, so it acquires its
        own frame once the lock frees.
        """
        loop = asyncio.get_running_loop()
        owner = asyncio.current_task()
        current_owner, lock = self._tx_state_for_current_loop()
        if current_owner is owner:
            # Same task, same loop: the reentrant join the D5 batch and
            # unit-02's per-item frame rely on (each primitive re-opens its own
            # transaction inside the batch's single BEGIN IMMEDIATE).
            if exclusive:
                raise RuntimeError(
                    "exclusive transaction() called inside an open transaction; the caller must"
                    " own its write lock — drop exclusive=True to join the outer frame deliberately"
                )
            yield
            return
        async with lock:
            self._tx_state[loop] = (owner, lock)
            try:
                await self.conn.execute("BEGIN IMMEDIATE")
                try:
                    yield
                except BaseException:
                    await self.conn.execute("ROLLBACK")
                    raise
                await self.conn.execute("COMMIT")
            finally:
                self._tx_state[loop] = (_FRAME_FREE, lock)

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
