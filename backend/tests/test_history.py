"""``playback_history`` — schema v8, the ``record`` writer, attribution threading.

Intent 9 unit 01 (TDD): the spec §6.1 table the multi-user model deferred
(D1), the two writers this unit ships (D2: telemetry feed-origin + the
Subsonic scrobble true-set), and the shape U2-U4 read.

Every test cites the invariant/requirement it guards. The frozen DDL is
pinned against PRAGMA output, not against a copy of the string: a reworded
CREATE that keeps the shape passes, a dropped CHECK or a widened FK does not.

Harness idioms are tests/test_pipeline.py's (temp DB, raw state dicts via
tests.ha_ws_mock.make_state, settle observed through the pipeline counters)
and tests/test_subsonic_annotation.py's (seeded credential over TestClient).
"""

import asyncio
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

import app.db.history as history_module
from app.db import history
from app.db.database import Database, now_utc
from app.db.repositories import get_or_insert_track
from app.db.schema import MIGRATIONS, SCHEMA_VERSION, STATEMENTS
from app.db.subsonic_credentials import upsert_bootstrap
from app.main import create_app
from app.subsonic.ids import song_id
from app.telemetry import TelemetryPipeline
from tests.ha_ws_mock import make_state
from tests.ma_fixtures import MockMA

# invariant 16: fixed-width UTC ISO from now_utc() — the trailing Z and the
# exact widths are the pin (a datetime.str() or tz-naive stamp fails this).
STAMP_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")

# The pre-intent-9 columns of ``tracks`` in declaration order (build step 5:
# the invariant-6 pin — per-user state arrives as a table, never as columns).
TRACKS_SHAPE = [
    ("id", "INTEGER", 0, 1),
    ("provider", "TEXT", 1, 0),
    ("provider_item_id", "TEXT", 1, 0),
    ("title", "TEXT", 1, 0),
    ("artist", "TEXT", 0, 0),
    ("album", "TEXT", 0, 0),
    ("duration", "INTEGER", 0, 0),
    ("artwork_url", "TEXT", 0, 0),
    ("rating", "INTEGER", 0, 0),
    ("play_count", "INTEGER", 0, 0),
    ("skip_count", "INTEGER", 0, 0),
    ("date_added", "DATETIME", 1, 0),
    ("last_played", "DATETIME", 0, 0),
    ("last_skipped", "DATETIME", 0, 0),
    ("mb_track_id", "TEXT", 0, 0),
    ("mb_album_id", "TEXT", 0, 0),
    ("mb_artist_id", "TEXT", 0, 0),
]

ENTITY = "media_player.tv"
TRACK_A = "spotify://track/abc123"
TRACK_B = "spotify://track/def456"
PIPELINE_LOGGER = "app.telemetry.pipeline"


# --------------------------------------------------------------------------
# Build step 1: schema v8 lands, idempotently, and only through MIGRATIONS
# (D1 / the R7 pattern; test_db_migrate.py owns the documented bump duty for
# the version-list pins, which this file extends)
# --------------------------------------------------------------------------


async def _versions(database: Database) -> list[int]:
    rows = await database.query("SELECT version FROM schema_version ORDER BY version")
    return [row["version"] for row in rows]


async def _schema_object(database: Database, name: str) -> list[dict]:
    return await database.query("SELECT type, name, sql FROM sqlite_master WHERE name = ?", (name,))


def test_migrations_ship_the_v4_through_v9_tuples():
    """D1 arrives as MIGRATIONS version 8 and SCHEMA_VERSION tracks the list —
    exactly the six tuples (each bump extends these pins and the
    test_db_migrate.py / test_sync_* ones, per that duty)."""
    assert [version for version, _ in MIGRATIONS] == [4, 5, 6, 7, 8, 9]
    assert SCHEMA_VERSION == 9


async def test_playback_history_lands_on_a_fresh_database(db):
    """D1's shape, read off PRAGMA rather than off a copy of the string: six
    columns with the frozen types/nullability/pk, ``user_id`` the only
    nullable text (fact 2's honest NULL), one cascading FK onto tracks(id),
    both CHECKs, and the two indexes with their exact column lists."""
    rows = await db.query("PRAGMA table_info(playback_history)")
    assert [(row["name"], row["type"], row["notnull"], row["pk"]) for row in rows] == [
        ("id", "INTEGER", 0, 1),
        ("user_id", "TEXT", 0, 0),
        ("track_id", "INTEGER", 1, 0),
        ("kind", "TEXT", 1, 0),
        ("source", "TEXT", 1, 0),
        ("occurred_at", "DATETIME", 1, 0),
    ]
    assert await _versions(db) == [4, 5, 6, 7, 8, 9]

    fks = await db.query("PRAGMA foreign_key_list(playback_history)")
    assert len(fks) == 1
    fk = fks[0]
    assert (fk["table"], fk["from"], fk["to"]) == ("tracks", "track_id", "id")
    assert fk["on_delete"] == "CASCADE", "a history row must never outlive its track"

    ddl = (await _schema_object(db, "playback_history"))[0]["sql"]
    assert "CHECK (kind IN ('play','skip'))" in ddl
    assert "CHECK (source IN ('telemetry','subsonic','sync'))" in ddl

    # D2's one-table/three-writers decision: 'sync' is admissible NOW, so
    # U2's writer needs no schema change.
    assert history.KINDS == ("play", "skip")
    assert history.SOURCES == ("telemetry", "subsonic", "sync")

    user_time = await db.query("PRAGMA index_info(idx_playback_history_user_time)")
    assert [r["name"] for r in user_time] == ["user_id", "occurred_at"]
    by_track = await db.query("PRAGMA index_info(idx_playback_history_track)")
    assert [r["name"] for r in by_track] == ["track_id"]


async def test_second_migrate_is_a_noop_with_history_rows(tmp_path):
    """v8 applies once (invariant 17): a second migrate() leaves the schema,
    the data and the version bookkeeping identical, with exactly one
    version-8 row — test_db_migrate.py's pattern."""
    database = Database(tmp_path / "v8.db")
    await database.open()
    try:
        await database.migrate()
        await database.execute(
            "INSERT INTO tracks (provider, provider_item_id, title, date_added)"
            " VALUES ('local', 'keep', 'Kept', ?)",
            (now_utc(),),
        )
        await history.record(database, "ha-user-1", 1, "play", "telemetry")
        first_rows = await database.query("SELECT * FROM playback_history")
        first_schema = await _schema_object(database, "playback_history")
        first_versions = await _versions(database)
        assert len(first_rows) == 1  # two-claim control: there IS data to preserve

        await database.migrate()

        assert await database.query("SELECT * FROM playback_history") == first_rows
        assert await _schema_object(database, "playback_history") == first_schema
        assert await _versions(database) == first_versions == [4, 5, 6, 7, 8, 9]
        eights = await database.scalar("SELECT COUNT(*) FROM schema_version WHERE version = 8")
        assert eights == 1, "a second migrate() must leave exactly one version-8 row"
    finally:
        await database.close()


async def test_base_statements_alone_never_create_playback_history(tmp_path):
    """The R7 pin (v4/v6/v7's precedent): the base STATEMENTS must not carry
    the v8 table — only migrate() may add it."""
    database = Database(tmp_path / "base-only.db")
    await database.open()
    try:
        for statement in STATEMENTS:
            await database.execute(statement)
        assert (
            await database.query(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='playback_history'"
            )
            == []
        ), "base STATEMENTS must not carry the v8 table (R7)"
        assert await _versions(database) == []

        await database.migrate()

        assert await _versions(database) == [4, 5, 6, 7, 8, 9]
        assert await _schema_object(database, "playback_history") != []
    finally:
        await database.close()


async def test_a_pre_v8_database_upgrades_gaining_the_table(tmp_path):
    """The upgrade path: a v7-shaped file (base STATEMENTS + v4-v7's DDL and
    version rows, with a real track in it) gains playback_history and the
    version-8 row on migrate(), and keeps its data."""
    database = Database(tmp_path / "v7-shape.db")
    await database.open()
    try:
        for statement in STATEMENTS:
            await database.execute(statement)
        by_version = dict(MIGRATIONS)
        for version in (4, 5, 6, 7):
            for statement in by_version[version]:
                await database.execute(statement.sql if hasattr(statement, "sql") else statement)
            await database.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                (version, "2026-01-01T00:00:00Z"),
            )
        assert await _versions(database) == [4, 5, 6, 7]
        await database.execute(
            "INSERT INTO tracks (provider, provider_item_id, title, date_added)"
            " VALUES ('local', 'old', 'Pre-existing', ?)",
            (now_utc(),),
        )

        await database.migrate()

        assert await _versions(database) == [4, 5, 6, 7, 8, 9]
        await history.record(database, None, 1, "skip", "subsonic")
        rows = await database.query("SELECT user_id, kind, source FROM playback_history")
        assert rows == [{"user_id": None, "kind": "skip", "source": "subsonic"}]
    finally:
        await database.close()


async def test_tracks_shape_is_untouched(db):
    """Build step 5 — invariant 6: the per-user history arrived as its own
    table, so ``tracks`` carries exactly its pre-intent columns (no per-user
    state leaked onto it; v8 added nothing to any existing table)."""
    rows = await db.query("PRAGMA table_info(tracks)")
    assert [(r["name"], r["type"], r["notnull"], r["pk"]) for r in rows] == TRACKS_SHAPE


# --------------------------------------------------------------------------
# Build step 1: the record() contract (D2 — the unit's whole write surface)
# --------------------------------------------------------------------------


async def _seed_track(db: Database, provider: str = "local", item: str = "t1") -> int:
    row, created = await get_or_insert_track(db, provider, item, {"title": "Song"})
    assert created is True
    return row["id"]


async def test_record_inserts_exactly_one_row_stamped_now_utc(db):
    """One INSERT, all five caller-supplied columns, ``occurred_at`` =
    now_utc() in invariant 16's fixed-width shape. Teeth: the stamp is
    bracketed by now_utc() captures around the call, so a SQL-side
    CURRENT_TIMESTAMP or a tz-naive value fails."""
    track_id = await _seed_track(db)
    before = now_utc()
    await history.record(db, "ha-user-1", track_id, "play", "telemetry")
    after = now_utc()

    rows = await db.query("SELECT * FROM playback_history")
    assert len(rows) == 1
    row = rows[0]
    assert (row["user_id"], row["track_id"], row["kind"], row["source"]) == (
        "ha-user-1",
        track_id,
        "play",
        "telemetry",
    )
    assert STAMP_SHAPE.match(row["occurred_at"]), row["occurred_at"]
    assert before <= row["occurred_at"] <= after, "the stamp is now_utc(), not a DB default"
    assert row["id"] == 1  # the surrogate is the table's own (AUTOINCREMENT)


async def test_record_accepts_the_honest_null_user(db):
    """Facts 1-2: an originless change records NULL — stored as NULL, never
    folded into the default user (D1's rejected alternative (b))."""
    track_id = await _seed_track(db)
    await history.record(db, None, track_id, "skip", "telemetry")
    rows = await db.query("SELECT user_id FROM playback_history")
    assert rows == [{"user_id": None}]


@pytest.mark.parametrize("kind", ["played", "", "PLAY", "stop", None, 1])
async def test_record_rejects_a_bad_kind_without_inserting(db, kind):
    track_id = await _seed_track(db)
    with pytest.raises(ValueError, match="kind"):
        await history.record(db, "u", track_id, kind, "telemetry")
    assert await db.query("SELECT * FROM playback_history") == []


@pytest.mark.parametrize("source", ["telemetry ", "TELEMETRY", "lastfm", "", None, 1])
async def test_record_rejects_a_bad_source_without_inserting(db, source):
    """The fence for the three writers D2 names — and against a fourth: an
    inbound-scrobble source is parked (invariant 13)."""
    track_id = await _seed_track(db)
    with pytest.raises(ValueError, match="source"):
        await history.record(db, "u", track_id, "play", source)
    assert await db.query("SELECT * FROM playback_history") == []


@pytest.mark.parametrize("user_id", [123, True, ["u"], object()])
async def test_record_rejects_a_non_string_user_id_without_inserting(db, user_id):
    """An attribution no read path can match is a writer bug; storing it
    would put a row in the table that surfaces for nobody."""
    track_id = await _seed_track(db)
    with pytest.raises(ValueError, match="user_id"):
        await history.record(db, user_id, track_id, "play", "telemetry")
    assert await db.query("SELECT * FROM playback_history") == []


async def test_record_rejects_a_track_that_does_not_exist(db):
    """A named ValueError rather than an FK IntegrityError: the caller gets
    the cause, and nothing is half-written (the check precedes the INSERT)."""
    with pytest.raises(ValueError, match="not found"):
        await history.record(db, "u", 999_999, "play", "telemetry")
    assert await db.query("SELECT * FROM playback_history") == []


class _Boom(Exception):
    pass


async def test_record_opens_no_transaction_of_its_own(db):
    """Invariant 17: the caller owns the frame. A row ``record`` writes is
    invisible to a second connection until the caller commits (no hidden
    COMMIT), and vanishes when the caller rolls back — which is what lets a
    writer's counter move and its history row commit or roll back together,
    never apart."""
    track_id = await _seed_track(db)
    reader = Database(db.path)
    await reader.open()
    try:
        with pytest.raises(_Boom):
            async with db.transaction():
                await history.record(db, "u", track_id, "play", "telemetry")
                # Visible to the owning frame…
                assert await db.scalar("SELECT COUNT(*) FROM playback_history") == 1
                # …invisible outside it…
                assert await reader.scalar("SELECT COUNT(*) FROM playback_history") == 0
                raise _Boom
        assert await reader.scalar("SELECT COUNT(*) FROM playback_history") == 0, (
            "record committed on its own — the caller's rollback must erase its row"
        )

        async with db.transaction():
            await history.record(db, "u", track_id, "skip", "telemetry")
        assert await reader.scalar("SELECT COUNT(*) FROM playback_history") == 1, (
            "the row must commit with the caller's frame"
        )
    finally:
        await reader.close()


def test_history_exports_the_write_and_read_surface():
    """U1's anti-premature-read guard, retired by U3 as designed (it asserted
    the ABSENCE of exactly the reads U3 ships, so keeping it would make U3
    unbuildable) and replaced by its positive half: the module now exports the
    WRITE surface — invariant 36's one-writer-module fact, which the three
    callers import — alongside the READ surface U3 added. The literal full list
    is pinned once, in ``test_stats_api.py``; asserting containment here keeps
    this file's claim about the writer's surface without a second list to bump.
    """
    exported = set(history.__all__)
    assert {"KINDS", "SOURCES", "record"} <= exported, "the write surface must stay exported"
    assert {
        "window_counts",
        "top_artists",
        "top_albums",
        "top_tracks",
        "recent",
        "affinity_rows",
    } <= exported, "U3's read helpers are part of the module's surface"
    assert len(exported) == len(history.__all__), "__all__ must not list a name twice"


# --------------------------------------------------------------------------
# Build step 2: telemetry attribution (D2, facts 1-2, invariant 21's seed)
# --------------------------------------------------------------------------


def track_attrs(uri: str, **extra: object) -> dict:
    return {
        "media_content_id": uri,
        "media_content_type": "music",
        "media_title": "Song",
        "media_artist": "Artist Name",
        "media_album_name": "Album Name",
        "media_duration": 200,
        "media_position": 0,
        "entity_picture": "https://example.com/cover.jpg",
        **extra,
    }


def playing(uri: str, entity: str = ENTITY, **kwargs: object) -> dict:
    return make_state(entity, "playing", **track_attrs(uri, **kwargs))


class _Absent:
    def __repr__(self) -> str:
        return "<absent>"


_ABSENT = _Absent()


def with_context(state: dict, context: object) -> dict:
    """Attach the ``context`` fact 1 says the delivered state dicts carry
    (``State._as_dict`` includes it beside entity_id/state/attributes);
    ``_ABSENT`` pins the arm where the key is simply not there."""
    state = dict(state)
    if context is not _ABSENT:
        state["context"] = context
    return state


async def wait_for(predicate: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + 5.0
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        await asyncio.sleep(0.01)


async def history_rows(db: Database) -> list[dict]:
    return await db.query(
        "SELECT user_id, track_id, kind, source, occurred_at FROM playback_history ORDER BY id"
    )


async def _track_ids(db: Database) -> dict[str, int]:
    return {
        row["provider_item_id"]: row["id"]
        for row in await db.query("SELECT id, provider_item_id FROM tracks")
    }


async def _seed_then_feed(db: Database, pipeline: TelemetryPipeline, fed_new: dict) -> None:
    """Bootstrap a session via the seed marker, end it with idle, then feed
    ``fed_new`` as a real ``state_changed`` (a dict old_state — the feed
    branch, exactly as the WS listener delivers post-bootstrap)."""
    seed = playing(TRACK_A)
    await pipeline.ingest(ENTITY, None, seed)
    await wait_for(lambda: pipeline.plays == 1, "seed play applied")
    idle = make_state(ENTITY, "idle")
    await pipeline.ingest(ENTITY, seed, idle)
    await wait_for(lambda: pipeline.media_player_events == 2, "idle applied")
    await pipeline.ingest(ENTITY, idle, fed_new)
    await wait_for(lambda: pipeline.media_player_events == 3, "fed delivery applied")


async def test_feed_play_lands_one_row_for_the_context_user(db):
    """Facts 1-2 + D2: a feed-origin play whose new_state carries
    ``context.user_id`` records that user verbatim (D1: stored as-is — no
    default-user folding; invariant 7's header is never consulted here) with
    ``source='telemetry'``. Exactly one row: the harness's own seed play
    contributed none."""
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        fed = with_context(playing(TRACK_B, title="Next"), {"id": "02DEF", "user_id": "ha-user-1"})
        await _seed_then_feed(db, pipeline, fed)

        assert pipeline.errors == 0
        rows = await history_rows(db)
        assert len(rows) == 1, "the seed play must contribute no row (seed pin)"
        row = rows[0]
        assert (row["user_id"], row["kind"], row["source"]) == ("ha-user-1", "play", "telemetry")
        assert STAMP_SHAPE.match(row["occurred_at"])
        assert row["track_id"] == (await _track_ids(db))["def456"]
    finally:
        await pipeline.stop()


@pytest.mark.parametrize(
    "context",
    [
        _ABSENT,  # no context key at all (spec arm 1)
        None,  # context present, None
        {"id": "01", "user_id": None},  # fact 2's originless change (spec arm 2)
        "not-a-dict",
        [],
        {"user_id": 7},
    ],
    ids=["absent", "none", "null-user", "non-dict", "list", "int-user"],
)
async def test_feed_lands_an_honest_null_row_for_every_unattributable_arm(db, context):
    """Every unattributable shape lands a row with user_id NULL and raises
    nothing: attribution is best-effort truth (fact 2) — never an invented
    user — and a malformed state must not be able to break the telemetry
    loop (the worker's errors counter stays 0)."""
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        fed = with_context(playing(TRACK_B, title="Next"), context)
        await _seed_then_feed(db, pipeline, fed)

        assert pipeline.errors == 0
        assert pipeline.plays == 2 and pipeline.skips == 0
        rows = await history_rows(db)
        assert [(r["user_id"], r["kind"], r["source"]) for r in rows] == [
            (None, "play", "telemetry")
        ]
    finally:
        await pipeline.stop()


async def test_feed_skip_lands_kind_skip_with_the_same_attribution(db):
    """The skip arm rides the same rules: ``kind='skip'`` on the track that
    was left, attributed to the acting user of the delivery that left it."""
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        first = playing(TRACK_A)
        await pipeline.ingest(ENTITY, None, first)
        await wait_for(lambda: pipeline.plays == 1, "seed play")
        old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, media_position=10))
        new = with_context(playing(TRACK_B, title="Next"), {"user_id": "ha-user-9"})
        await pipeline.ingest(ENTITY, old, new)
        await wait_for(lambda: pipeline.skips == 1 and pipeline.plays == 2, "skip + next play")

        ids = await _track_ids(db)
        rows = await history_rows(db)
        assert [(r["user_id"], r["track_id"], r["kind"], r["source"]) for r in rows] == [
            ("ha-user-9", ids["abc123"], "skip", "telemetry"),
            ("ha-user-9", ids["def456"], "play", "telemetry"),
        ]
    finally:
        await pipeline.stop()


async def test_seed_moves_counters_and_writes_no_history(db):
    """The seed pin (D2; invariant 21's ``old_state is None`` marker — the
    restart/reconnect re-announce exactly as tests/test_pipeline.py drives
    it): plays move exactly as today and playback_history stays at ZERO
    rows — a re-announce is not a play."""
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await pipeline.ingest(
            "media_player.sibling", None, playing(TRACK_B, entity="media_player.sibling")
        )
        await wait_for(lambda: pipeline.plays == 2, "both bootstrap seed plays")

        assert pipeline.skips == 0 and pipeline.errors == 0
        assert await history_rows(db) == [], "a re-announce is not a play"
        # The counters really moved — the empty history table is not an
        # empty-harness artifact (a negative result is a claim about both).
        rows = await db.query("SELECT provider_item_id, play_count FROM tracks ORDER BY id")
        assert rows == [
            {"provider_item_id": "abc123", "play_count": 1},
            {"provider_item_id": "def456", "play_count": 1},
        ]
    finally:
        await pipeline.stop()


# --------------------------------------------------------------------------
# Build step 3: a history failure never moves a counter (invariants 6/13,
# mirroring the cited _fire_event_sink discipline)
# --------------------------------------------------------------------------


def project(rows: list[dict]) -> list[tuple]:
    """Cross-run projection of the tracks rows: every content/counter column,
    each stamp reduced to its presence (now_utc() differs between runs by
    construction), so a write that moved or skipped something cannot pass."""
    return [
        (
            row["provider"],
            row["provider_item_id"],
            row["title"],
            row["artist"],
            row["album"],
            row["duration"],
            row["artwork_url"],
            row["rating"],
            row["play_count"],
            row["skip_count"],
            row["last_played"] is not None,
            row["last_skipped"] is not None,
        )
        for row in rows
    ]


async def _scenario(db: Database) -> dict[str, int]:
    """One seed play, an early content change (skip + next play), an idle —
    the same event stream for the control and the faulty run."""
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        first = with_context(playing(TRACK_A), {"user_id": "ha-user-1"})
        await pipeline.ingest(ENTITY, None, first)
        await wait_for(lambda: pipeline.plays == 1, "first play")
        old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, media_position=10))
        new = with_context(playing(TRACK_B, title="Next"), {"user_id": "ha-user-1"})
        await pipeline.ingest(ENTITY, old, new)
        await wait_for(lambda: pipeline.skips == 1 and pipeline.plays == 2, "skip + next play")
        await pipeline.ingest(ENTITY, new, make_state(ENTITY, "idle"))
        await wait_for(lambda: pipeline.media_player_events == 3, "idle applied")
        return pipeline.counters
    finally:
        await pipeline.stop()


async def test_history_failure_leaves_counters_and_every_table_identical(
    tmp_path, monkeypatch, caplog
):
    """The counter-integrity pin (US-09; the byte-compare shape of invariants
    6/13, mirroring _fire_event_sink's swallow cited in the frozen
    contract): forcing ``history.record`` to raise leaves all seven pipeline
    counters and every other table byte-identical to the passing run, logs
    one WARNING per failure, keeps ``errors`` at zero, and leaves the worker
    ingesting."""
    control_db = Database(tmp_path / "control.db")
    await control_db.open()
    await control_db.migrate()
    try:
        control_counters = await _scenario(control_db)
        control_tracks = project(await control_db.query("SELECT * FROM tracks ORDER BY id"))
        control_history = await control_db.query("SELECT * FROM playback_history")
    finally:
        await control_db.close()
    # Control first: the comparison is only meaningful if the passing run
    # wrote rows the faulty run must be missing.
    assert control_counters["errors"] == 0
    assert [r["kind"] for r in control_history] == ["skip", "play"]

    boom = {"raised": 0}
    real_record = history_module.record

    async def exploding_record(db, user_id, track_id, kind, source):
        boom["raised"] += 1
        raise RuntimeError("history is down")

    caplog.set_level(logging.WARNING, logger=PIPELINE_LOGGER)
    monkeypatch.setattr(history_module, "record", exploding_record)

    broken_db = Database(tmp_path / "broken.db")
    await broken_db.open()
    await broken_db.migrate()
    try:
        broken_counters = await _scenario(broken_db)
        assert boom["raised"] == 2, "the fault must actually have been reached"
        assert broken_counters == control_counters, "a history failure moved a counter"
        assert project(await broken_db.query("SELECT * FROM tracks ORDER BY id")) == (
            control_tracks
        ), "a history failure wrote to another table"
        assert await broken_db.query("SELECT * FROM playback_history") == []
        assert await broken_db.ping()

        warnings = [
            r for r in caplog.records if r.name == PIPELINE_LOGGER and r.levelno == logging.WARNING
        ]
        assert len(warnings) == 2, [r.getMessage() for r in caplog.records]
        assert all("history" in r.getMessage() for r in warnings)

        # The worker survived: with the fault cleared, good events still
        # apply and their history returns (the swallow wedged nothing).
        monkeypatch.setattr(history_module, "record", real_record)
        pipeline = TelemetryPipeline(broken_db)
        await pipeline.start()
        try:
            await _seed_then_feed(
                broken_db, pipeline, with_context(playing(TRACK_B), {"user_id": "ha-user-2"})
            )
        finally:
            await pipeline.stop()
        rows = await history_rows(broken_db)
        assert [(r["user_id"], r["kind"]) for r in rows] == [("ha-user-2", "play")]
    finally:
        await broken_db.close()


# --------------------------------------------------------------------------
# Build step 3b: the telemetry frame pin (review R1-1). The frozen clause
# "after the counter write inside the same db.transaction() frame" was pinned
# for the Subsonic writer only — hoisting _record_history out of the frame in
# _apply_play/_apply_skip left all 81 telemetry/history tests green (the
# byte-compare uses two independently built DBs, so control and faulty runs
# both get the hoisted behaviour). Two probes close that gap, one structural
# and one behavioural, mirroring the scrobble crash-point pair below.
# --------------------------------------------------------------------------


def _classify(sql: object) -> str | None:
    """Label the statements that decide the pin, nothing else. Frame words are
    matched first so ``BEGIN IMMEDIATE``/``COMMIT``/``ROLLBACK`` are visible
    even though the primitives issue them, not the caller."""
    if not isinstance(sql, str):
        return None
    text = " ".join(sql.split()).upper()
    head = text.split(" ", 1)[0]
    if head in ("BEGIN", "COMMIT", "ROLLBACK"):
        return head
    if text.startswith("UPDATE tracks".upper()):
        return "COUNTER"
    if text.startswith("INSERT INTO playback_history".upper()):
        return "ROW"
    return None


def _record_statements(db: Database, monkeypatch) -> list[str]:
    """Ledger of the statements the shared connection was asked to run, in
    order. Pure observation: every call still reaches the driver, so the
    ledger cannot be an artifact of something the spy withheld."""
    ledger: list[str] = []
    real_execute = db.conn.execute

    async def spy(sql, params=()):
        label = _classify(sql)
        if label is not None:
            ledger.append(label)
        return await real_execute(sql, params)

    monkeypatch.setattr(db.conn, "execute", spy)
    return ledger


async def _one_fed_write(
    db: Database, pipeline: TelemetryPipeline, ledger: list[str], kind: str
) -> None:
    """Drive exactly ONE history-writing delivery and leave its ledger segment
    behind. ``play``: seed a play (no history — the seed pin covers that), end
    the session with idle (a stop is not a skip), feed a fresh track.
    ``skip``: seed a play, then an early content change to unresolvable
    content, which emits the skip alone — so the segment is the one counter
    write and the one row, with nothing else competing for the frame."""
    first = with_context(playing(TRACK_A), {"user_id": "ha-user-1"})
    await pipeline.ingest(ENTITY, None, first)
    await wait_for(lambda: pipeline.plays == 1, "seed play")
    if kind == "play":
        idle = make_state(ENTITY, "idle")
        await pipeline.ingest(ENTITY, first, idle)
        await wait_for(lambda: pipeline.media_player_events == 2, "idle applied")
        ledger.clear()  # the seed/idle frames are not this pin's subject
        await pipeline.ingest(
            ENTITY, idle, with_context(playing(TRACK_B), {"user_id": "ha-user-1"})
        )
        await wait_for(lambda: pipeline.media_player_events == 3, "fed play applied")
    else:
        # The skipped track's own state carries no acting user; the acting user
        # rides the delivery that left it (the frozen contract's new_state).
        left = make_state(ENTITY, "playing", **track_attrs(TRACK_A, media_position=10))
        radio = with_context(
            make_state(ENTITY, "playing", media_title="Live"), {"user_id": "ha-user-1"}
        )
        radio["attributes"]["media_content_id"] = "radio://stream/live"
        ledger.clear()
        await pipeline.ingest(ENTITY, left, radio)
        await wait_for(lambda: pipeline.media_player_events == 2, "fed skip applied")


@pytest.mark.parametrize("kind", ["play", "skip"])
async def test_history_statement_sits_inside_the_counter_frame(db, monkeypatch, kind):
    """The structural half of the frozen clause, pinned for BOTH telemetry arms
    (pipeline.py:257 and its skip twin at :277): the delivery's ``BEGIN``,
    counter UPDATE, history INSERT and ``COMMIT`` are ONE frame — no ``COMMIT``
    between the two writes. The hoisted form the review demonstrated (each
    primitive opening its own frame) reads
    ``BEGIN COUNTER COMMIT ROW`` and fails here."""
    pipeline = TelemetryPipeline(db)
    ledger = _record_statements(db, monkeypatch)
    await pipeline.start()
    try:
        await _one_fed_write(db, pipeline, ledger, kind)
    finally:
        await pipeline.stop()

    assert ledger == ["BEGIN", "COUNTER", "ROW", "COMMIT"], (
        f"the {kind} history INSERT did not sit inside its counter's frame: " + " ".join(ledger)
    )
    rows = await history_rows(db)
    assert [(r["user_id"], r["kind"], r["source"]) for r in rows] == [
        ("ha-user-1", kind, "telemetry")
    ], "the ledger would be vacuous if nothing had been written"


async def _counters(outside: Database, where: str, args: tuple) -> tuple[int, int]:
    """(play_count, skip_count) as an OUTSIDE connection can see them — ``scalar``
    would return only the first column, and the skip arm changes the second."""
    rows = await outside.query(f"SELECT play_count, skip_count FROM tracks WHERE {where}", args)
    if not rows:
        return None  # the row does not exist yet for this observer
    return (rows[0]["play_count"], rows[0]["skip_count"])


@pytest.mark.parametrize("kind", ["play", "skip"])
async def test_history_row_is_written_before_the_counter_is_durable(db, monkeypatch, kind):
    """The behavioural half, and the crash-point probe the review asked for, on
    BOTH arms: at the instant the history row is written, an outside connection
    must still see the counter as it was BEFORE this delivery — the two become
    durable together, at the frame's COMMIT. Hoisting the call out of the frame
    commits the counter in its own ``BEGIN IMMEDIATE`` first, so the outside
    connection already sees the increment while the row is still being written
    (the exact state the invariant-36 WHY calls failure mode (c)) and this
    fails. The same second-connection idiom
    ``test_record_opens_no_transaction_of_its_own`` uses for the primitive, now
    covering the writer."""
    outside = Database(db.path)
    await outside.open()
    try:
        seen: dict[str, object] = {}
        real_record = history_module.record

        async def probe_record(database, user_id, track_id, transition_kind, source):
            await real_record(database, user_id, track_id, transition_kind, source)
            # Outside the owning frame: what has the rest of the world been able
            # to see at the moment the row was written?
            seen["counter"] = await _counters(outside, "id = ?", (track_id,))
            seen["rows"] = await outside.scalar("SELECT COUNT(*) FROM playback_history")

        async def snapshot(item: str) -> object:
            return await _counters(outside, "provider_item_id = ?", (item,))

        monkeypatch.setattr(history_module, "record", probe_record)
        pipeline = TelemetryPipeline(db)
        await pipeline.start()
        try:
            first = with_context(playing(TRACK_A), {"user_id": "ha-user-1"})
            await pipeline.ingest(ENTITY, None, first)
            await wait_for(lambda: pipeline.plays == 1, "seed play")
            seen.clear()  # a seed writes no history (the seed pin); ignore its frame
            if kind == "play":
                idle = make_state(ENTITY, "idle")
                await pipeline.ingest(ENTITY, first, idle)
                await wait_for(lambda: pipeline.media_player_events == 2, "idle applied")
                seen.clear()
                before = await snapshot("def456")  # not yet a row: the play creates it
                await pipeline.ingest(
                    ENTITY, idle, with_context(playing(TRACK_B), {"user_id": "ha-user-1"})
                )
                await wait_for(lambda: pipeline.media_player_events == 3, "fed play applied")
                committed, expected = (1, 0), [("play", "telemetry")]
            else:
                left = make_state(ENTITY, "playing", **track_attrs(TRACK_A, media_position=10))
                radio = with_context(
                    make_state(ENTITY, "playing", media_title="Live"), {"user_id": "ha-user-1"}
                )
                radio["attributes"]["media_content_id"] = "radio://stream/live"
                seen.clear()
                before = await snapshot("abc123")  # the seed's play_count is already durable
                await pipeline.ingest(ENTITY, left, radio)
                await wait_for(lambda: pipeline.media_player_events == 2, "fed skip applied")
                committed, expected = (1, 1), [("skip", "telemetry")]
        finally:
            await pipeline.stop()

        assert seen, "the probe never reached the row write"
        assert seen["counter"] == before and seen["rows"] == 0, (
            "the counter move was already durable while the history row was still being "
            f"written (saw {seen}, expected the pre-delivery state {before}) — the two "
            "writes are no longer one commit"
        )
        # And the pair does land together afterwards: no counter-without-row and
        # no row-without-counter survived the frame.
        assert pipeline.errors == 0
        assert (
            await _counters(
                outside, "provider_item_id = ?", ("def456" if kind == "play" else "abc123",)
            )
            == committed
        ), f"the {kind} counter did not commit with its row"
        assert [(r["kind"], r["source"]) for r in await history_rows(db)] == expected
    finally:
        await outside.close()


# --------------------------------------------------------------------------
# Build step 4: the Subsonic scrobble writer (the (c)-true-set fence)
# --------------------------------------------------------------------------

USERNAME = "alice"
PASSWORD = "sesame"
USER_ID = "cred-user-7"


@pytest.fixture()
def subsonic_client(tmp_path):
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=MockMA().client())
    with TestClient(app) as test_client:
        yield test_client


async def _seed(client: TestClient) -> None:
    await upsert_bootstrap(client.app.state.db, USER_ID, USERNAME, PASSWORD, ["k" * 40])


def _query(**auth):
    merged = {"v": "1.16.1", "c": "test", "u": USERNAME, "p": PASSWORD}
    merged.update(auth)
    return {k: v for k, v in merged.items() if v is not None}


async def _ok(client: TestClient, path: str, **auth):
    await _seed(client)
    response = client.get(path, params=_query(**auth))
    assert response.status_code == 200, response.status_code
    body = response.json()["subsonic-response"]
    assert body["status"] == "ok", body
    return body


async def _track(client: TestClient, item: str, title: str) -> dict:
    row, created = await get_or_insert_track(
        client.app.state.db, "local", item, {"title": title, "artist": "Ann", "album": "Alpha"}
    )
    assert created is True
    return row


async def _stats(client: TestClient, track_id: int) -> dict:
    rows = await client.app.state.db.query(
        "SELECT play_count, last_played FROM tracks WHERE id = ?", (track_id,)
    )
    return rows[0]


async def test_scrobble_true_set_writes_one_cred_user_row_per_id(subsonic_client):
    """D2's second writer: the scrobble true-set writes the CREDENTIAL's
    user id (the credential row is the identity on this surface — invariant
    25's generalisation; no header is consulted) with ``source='subsonic'``,
    one row per repeated id, beside each counter move."""
    a = await _track(subsonic_client, "h1", "Scrobble One")
    b = await _track(subsonic_client, "h2", "Scrobble Two")
    await _ok(subsonic_client, "/rest/scrobble", id=[song_id(a["id"]), song_id(b["id"])])

    rows = await history_rows(subsonic_client.app.state.db)
    assert [(r["user_id"], r["track_id"], r["kind"], r["source"]) for r in rows] == [
        (USER_ID, a["id"], "play", "subsonic"),
        (USER_ID, b["id"], "play", "subsonic"),
    ]
    for row in rows:
        assert STAMP_SHAPE.match(row["occurred_at"]), row
    for track in (a, b):
        stats = await _stats(subsonic_client, track["id"])
        assert stats["play_count"] == 1 and stats["last_played"] is not None


@pytest.mark.parametrize("submission", [None, "true", "TRUE", "1"], ids=lambda v: str(v))
async def test_scrobble_true_arms_write_a_history_row(subsonic_client, submission):
    """The true-set exactly as the existing pins classify it — absent
    defaults true (fact 8) and DOES write — so the fence cannot be silently
    narrowed to 'only an explicit true'."""
    row = await _track(subsonic_client, "h-t", "True Arm")
    params: dict = {"id": song_id(row["id"])}
    if submission is not None:
        params["submission"] = submission
    await _ok(subsonic_client, "/rest/scrobble", **params)
    rows = await history_rows(subsonic_client.app.state.db)
    assert [(r["user_id"], r["kind"], r["source"]) for r in rows] == [(USER_ID, "play", "subsonic")]


@pytest.mark.parametrize("submission", ["false", "FALSE", "0", "yes", "banana", "true1"])
async def test_scrobble_non_true_arms_write_no_history(subsonic_client, submission):
    """``submission=false`` and every unrecognized spelling (the
    fail-toward-NON-writing rule of the U3-of-intent-6 ambiguity pin):
    counters frozen, ring fed, ZERO history rows — a now-playing entry is
    not a play either."""
    row = await _track(subsonic_client, "h-f", "False Arm")
    await _ok(subsonic_client, "/rest/scrobble", id=song_id(row["id"]), submission=submission)
    assert await history_rows(subsonic_client.app.state.db) == []
    assert await _stats(subsonic_client, row["id"]) == {"play_count": 0, "last_played": None}


async def test_scrobble_unknown_id_writes_no_history(subsonic_client):
    """The existing 70 pins hold across the new writer: all-or-nothing
    existence before ANY effect, so a mixed list leaves the valid row's
    counters AND history untouched and mints no tracks row (invariant 2)."""
    good = await _track(subsonic_client, "h-g", "Good")
    baseline = await _stats(subsonic_client, good["id"])
    await _seed(subsonic_client)
    response = subsonic_client.get(
        "/rest/scrobble", params=_query(id=[song_id(good["id"]), "tr-999999"])
    )
    assert response.status_code == 200
    assert response.json()["subsonic-response"]["error"]["code"] == 70
    assert await history_rows(subsonic_client.app.state.db) == []
    assert await _stats(subsonic_client, good["id"]) == baseline
    unknown = await subsonic_client.app.state.db.scalar(
        "SELECT COUNT(*) FROM tracks WHERE id = 999999"
    )
    assert unknown == 0


async def test_scrobble_history_and_counter_share_one_transaction(subsonic_client, monkeypatch):
    """The crash-point probe the acceptance criterion asks for: forcing
    ``history.record`` to raise on the SECOND id rolls the whole batch back —
    a history row without its counter move, and a counter move without its
    row, are both unreachable. Same shared frame the review R1-4
    batch-atomicity pin relies on, now covering the history row."""
    a = await _track(subsonic_client, "h-a", "Atomic One")
    b = await _track(subsonic_client, "h-b", "Atomic Two")
    calls: list[int] = []
    real_record = history_module.record

    async def explode_on_second(db, user_id, track_id, kind, source):
        calls.append(track_id)
        if len(calls) == 2:
            raise RuntimeError("history crash point")
        return await real_record(db, user_id, track_id, kind, source)

    monkeypatch.setattr(history_module, "record", explode_on_second)
    await _seed(subsonic_client)
    with pytest.raises(RuntimeError, match="history crash point"):
        subsonic_client.get(
            "/rest/scrobble", params=_query(id=[song_id(a["id"]), song_id(b["id"])])
        )
    assert calls == [a["id"], b["id"]]  # the second write really was attempted
    baseline = {"play_count": 0, "last_played": None}
    assert await _stats(subsonic_client, a["id"]) == baseline, "counter survived the rollback"
    assert await _stats(subsonic_client, b["id"]) == baseline
    assert await history_rows(subsonic_client.app.state.db) == []


async def test_scrobble_rolls_back_history_with_the_batch(subsonic_client, monkeypatch):
    """The converse arm of the fence: the row written for the FIRST id
    vanishes when the batch dies afterwards — no history for a scrobble that
    did not apply."""
    a = await _track(subsonic_client, "h-r", "Rollback One")
    b = await _track(subsonic_client, "h-r2", "Rollback Two")
    real_record = history_module.record
    calls: list[int] = []

    async def then_explode(db, user_id, track_id, kind, source):
        calls.append(track_id)
        await real_record(db, user_id, track_id, kind, source)
        if len(calls) == 1:
            raise RuntimeError("after the first row")

    monkeypatch.setattr(history_module, "record", then_explode)
    await _seed(subsonic_client)
    with pytest.raises(RuntimeError, match="after the first row"):
        subsonic_client.get(
            "/rest/scrobble", params=_query(id=[song_id(a["id"]), song_id(b["id"])])
        )
    assert await history_rows(subsonic_client.app.state.db) == []
    assert await _stats(subsonic_client, a["id"]) == {"play_count": 0, "last_played": None}
    assert await _stats(subsonic_client, b["id"]) == {"play_count": 0, "last_played": None}


async def test_scrobble_time_never_lands_in_the_history_row(subsonic_client):
    """The scrobble deviation (fact 8, invariant 16) extends to the new row:
    the client-supplied ``time`` lands in NEITHER the counter nor the
    history stamp — both carry now_utc()."""
    row = await _track(subsonic_client, "h-tz", "Timed History")
    await _ok(
        subsonic_client, "/rest/scrobble", id=song_id(row["id"]), time="100000", submission="1"
    )
    rows = await history_rows(subsonic_client.app.state.db)
    assert len(rows) == 1
    assert not rows[0]["occurred_at"].startswith("1970"), rows[0]["occurred_at"]
    moment = datetime.fromisoformat(rows[0]["occurred_at"].replace("Z", "+00:00"))
    assert abs((datetime.now(UTC) - moment).total_seconds()) < 60
