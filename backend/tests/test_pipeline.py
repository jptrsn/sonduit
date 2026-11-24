"""TelemetryPipeline (unit-03 steps 1-2): ingest, dispatch, transitions ->
DB, and failure handling (per-event error isolation + queue-full
drop-oldest), tested at pipeline level against the repositories (temp DB).

Covers completion criteria 1-7: step 1's data flow (first play incl. the
date_added stamp, date_added exactly once, skip path, dedup, unresolvable)
plus the step's own shape (the missing-row skip case, multi-entity
bootstrap seeding, cancel-safe start()/stop()); step 2's failure handling
(criterion 6: a poison event and a fault-injected DB are isolated —
errors counted, worker continues, good events still apply; criterion 7:
queue full drops the OLDEST queued event, counted in dropped, reader never
blocked). States are raw dicts via tests.ha_ws_mock.make_state — the shape
invariant 21 delivers; the pipeline is fed directly through its callback
contract, not via the mock WS server (that is step 3's app-level surface,
along with the /api/telemetry half of criterion 1).
"""

import asyncio
import logging
import re
import sqlite3
import time
from collections.abc import Callable

from app.db.database import Database
from app.telemetry import TelemetryPipeline
from tests.ha_ws_mock import make_state

ENTITY = "media_player.tv"
OTHER_ENTITY = "media_player.living_room"
TRACK_A = "spotify://track/abc123"
TRACK_B = "spotify://track/def456"
TRACK_C = "spotify://track/ghi789"
TRACK_D = "spotify://track/jkl012"
# A resolvable track URI used as the poison event's content (step 2).
POISON_URI = "spotify://track/p01s0n"
# Not an MA URI at all (intent fact 3: dashboard/non-track content).
RADIO_URI = "http://radio.example.com/live"

# Invariant 16: UTC ISO-8601 TEXT stamped by now_utc().
DATE_ADDED_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")


def track_attrs(
    uri: str,
    *,
    title: str = "Song",
    artist: str = "Artist Name",
    album: str = "Album Name",
    duration: int = 200,
    position: int = 0,
    picture: str = "https://example.com/cover.jpg",
    **extra: object,
) -> dict:
    return {
        "media_content_id": uri,
        "media_content_type": "music",
        "media_title": title,
        "media_artist": artist,
        "media_album_name": album,
        "media_duration": duration,
        "media_position": position,
        "entity_picture": picture,
        **extra,
    }


def playing(uri: str, entity: str = ENTITY, **kwargs: object) -> dict:
    return make_state(entity, "playing", **track_attrs(uri, **kwargs))


async def wait_for(predicate: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + 5.0
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        await asyncio.sleep(0.01)


async def track_rows(db: Database) -> list[dict]:
    return await db.query("SELECT * FROM tracks ORDER BY id")


def row_for(rows: list[dict], item_id: str) -> dict:
    for row in rows:
        if row["provider_item_id"] == item_id:
            return row
    raise AssertionError(f"no track row for {item_id}")


# --- criterion 1: first play of an unindexed track ---------------------------


async def test_bootstrap_play_creates_row_with_metadata_and_date_added(db):
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "first play applied")

        rows = await track_rows(db)
        assert len(rows) == 1
        row = rows[0]
        assert row["provider"] == "spotify"
        assert row["provider_item_id"] == "abc123"
        assert row["title"] == "Song"
        assert row["artist"] == "Artist Name"
        assert row["album"] == "Album Name"
        assert row["duration"] == 200
        assert row["artwork_url"] == "https://example.com/cover.jpg"
        assert row["play_count"] == 1
        assert row["last_played"] is not None
        assert DATE_ADDED_RE.match(row["date_added"])
        assert row["skip_count"] == 0
        assert row["last_skipped"] is None
        assert pipeline.events_received == 1
        assert pipeline.media_player_events == 1
    finally:
        await pipeline.stop()


# --- criterion 2: date_added stamped exactly once ------------------------------


async def test_second_play_after_idle_gap_keeps_date_added_byte_identical(db):
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "first play")
        first = (await track_rows(db))[0]

        mid = make_state(ENTITY, "playing", **track_attrs(TRACK_A, position=50))
        idle = make_state(ENTITY, "idle")
        await pipeline.ingest(ENTITY, mid, idle)
        await wait_for(lambda: pipeline.media_player_events == 2, "idle gap applied")

        await pipeline.ingest(ENTITY, idle, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 2, "second play")

        rows = await track_rows(db)
        assert len(rows) == 1
        row = rows[0]
        assert row["play_count"] == 2
        assert row["date_added"] == first["date_added"]
        assert row["title"] == first["title"]
        assert row["artist"] == first["artist"]
        assert row["album"] == first["album"]
        assert row["duration"] == first["duration"]
        assert row["skip_count"] == 0
    finally:
        await pipeline.stop()


# --- criterion 3: skip path end-to-end -----------------------------------------


async def test_early_content_change_skips_old_row_and_plays_new(db):
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "first play")

        old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, position=10, duration=200))
        new = playing(TRACK_B, title="Next")
        await pipeline.ingest(ENTITY, old, new)
        await wait_for(
            lambda: pipeline.skips == 1 and pipeline.plays == 2, "skip + next play applied"
        )

        rows = await track_rows(db)
        assert len(rows) == 2
        old_row = row_for(rows, "abc123")
        new_row = row_for(rows, "def456")
        assert old_row["play_count"] == 1
        assert old_row["skip_count"] == 1
        assert old_row["last_skipped"] is not None
        assert new_row["play_count"] == 1
        assert new_row["skip_count"] == 0
        assert new_row["last_skipped"] is None
        assert new_row["title"] == "Next"
        assert pipeline.media_player_events == 2
    finally:
        await pipeline.stop()


# --- criterion 4: dedup ----------------------------------------------------------


async def test_attribute_tick_burst_changes_no_counters_and_no_rows(db):
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "first play")

        previous = make_state(ENTITY, "playing", **track_attrs(TRACK_A, position=0))
        steps = [
            ("playing", 5),
            ("playing", 10),
            ("buffering", 15),
            ("playing", 20),
            ("playing", 20),
            ("paused", 20),
            ("playing", 21),
            ("buffering", 35),
            ("playing", 40),
            ("playing", 45),
            ("playing", 50),
        ]
        assert len(steps) >= 10
        for index, (name, position) in enumerate(steps):
            extra = {"volume_level": 0.4} if index == 4 else {}
            current = make_state(ENTITY, name, **track_attrs(TRACK_A, position=position, **extra))
            await pipeline.ingest(ENTITY, previous, current)
            previous = current
        await wait_for(
            lambda: pipeline.media_player_events == 1 + len(steps), "burst fully processed"
        )

        assert pipeline.plays == 1
        assert pipeline.skips == 0
        assert pipeline.unresolvable == 0
        assert pipeline.errors == 0
        rows = await track_rows(db)
        assert len(rows) == 1
        assert rows[0]["play_count"] == 1
        assert rows[0]["skip_count"] == 0
    finally:
        await pipeline.stop()


# --- criterion 5: unresolvable content -------------------------------------------


async def test_active_unresolvable_content_creates_no_row_and_counts(db):
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        radio = make_state(ENTITY, "playing", media_content_id=RADIO_URI, media_title="Live Radio")
        await pipeline.ingest(ENTITY, None, radio)
        await wait_for(lambda: pipeline.unresolvable == 1, "unresolvable counted")

        assert await track_rows(db) == []
        assert pipeline.plays == 0
        assert pipeline.skips == 0
        assert pipeline.errors == 0

        # An attribute tick within the same content run does not re-count.
        tick = make_state(
            ENTITY,
            "playing",
            media_content_id=RADIO_URI,
            media_title="Live Radio",
            media_position=12,
        )
        await pipeline.ingest(ENTITY, radio, tick)
        await wait_for(lambda: pipeline.media_player_events == 2, "tick processed")
        assert pipeline.unresolvable == 1
    finally:
        await pipeline.stop()


# --- the skip path's missing-row case: errors, not an insert ---------------------


async def test_skip_without_row_counts_error_and_inserts_nothing(db):
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        # A play whose state carries no usable media_title is dropped by the
        # pipeline (D5): the tracker counted the session's play, but no row
        # was created — so the early exit's skip finds nothing to update.
        titleless = make_state(ENTITY, "playing", **track_attrs(TRACK_A, title=""))
        await pipeline.ingest(ENTITY, None, titleless)
        await wait_for(lambda: pipeline.media_player_events == 1, "titleless play processed")
        assert pipeline.plays == 0
        assert await track_rows(db) == []

        old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, title="", position=5))
        new = playing(TRACK_B, title="Next")
        await pipeline.ingest(ENTITY, old, new)
        # Wait on the delivery-settle signal, not on ``errors``: feed()
        # emits the skip before the play, so errors += 1 lands mid-dispatch
        # while plays += 1 lands at its end — waiting on errors can observe
        # plays == 0 (CI flake on PR #36 attempt 1). The worker's finally
        # only bumps media_player_events after the whole dispatch, so this
        # settle signal makes the asserts below exact.
        await wait_for(lambda: pipeline.media_player_events == 2, "skip+play settled")

        assert pipeline.errors == 1
        assert pipeline.skips == 0
        assert pipeline.plays == 1
        rows = await track_rows(db)
        assert len(rows) == 1
        assert rows[0]["provider_item_id"] == "def456"
    finally:
        await pipeline.stop()


# --- dispatch: multi-entity bootstrap (the reset assumption) ----------------------


async def test_multi_entity_bootstrap_seeds_all_entities(db):
    # Pins the dispatch assumption: a sibling entity's bootstrap seed must
    # not reset the tracker — a per-delivery reset would wipe the first
    # session and re-count its play on the next state change (D4).
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await pipeline.ingest(
            OTHER_ENTITY, None, playing(TRACK_B, entity=OTHER_ENTITY, title="Other")
        )
        await wait_for(lambda: pipeline.plays == 2, "both bootstrap plays")
        assert len(await track_rows(db)) == 2

        tick = make_state(ENTITY, "playing", **track_attrs(TRACK_A, position=30))
        await pipeline.ingest(ENTITY, playing(TRACK_A), tick)
        await wait_for(lambda: pipeline.media_player_events == 3, "tick processed")
        assert pipeline.plays == 2
        assert row_for(await track_rows(db), "abc123")["play_count"] == 1
    finally:
        await pipeline.stop()


# --- start()/stop() cancel-safety --------------------------------------------------


async def test_stop_before_start_and_double_stop_are_safe(db):
    pipeline = TelemetryPipeline(db)
    await pipeline.stop()
    await pipeline.start()
    assert pipeline.running
    await pipeline.ingest(ENTITY, None, playing(TRACK_A))
    await pipeline.stop()
    assert not pipeline.running
    await pipeline.stop()


async def test_start_is_idempotent(db):
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "single play")
        await wait_for(lambda: pipeline.media_player_events == 1, "no double-processing")
        assert row_for(await track_rows(db), "abc123")["play_count"] == 1
    finally:
        await pipeline.stop()


async def test_counters_block_has_all_seven_keys(db):
    pipeline = TelemetryPipeline(db)
    assert pipeline.counters == {
        "events_received": 0,
        "media_player_events": 0,
        "plays": 0,
        "skips": 0,
        "unresolvable": 0,
        "dropped": 0,
        "errors": 0,
    }
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "first play")
        assert pipeline.counters["plays"] == 1
        assert pipeline.counters["events_received"] == 1
        assert pipeline.counters["media_player_events"] == 1
    finally:
        await pipeline.stop()


# --- criterion 6: error isolation (poison event) ---------------------------------


async def test_poison_event_counts_error_and_worker_continues(db, monkeypatch, caplog):
    # A delivery whose handling raises (fault-injected at the tracker
    # boundary) must be caught, logged, and counted in errors — and the
    # worker must keep consuming, with subsequent good events still
    # applied (D6).
    caplog.set_level(logging.ERROR, logger="app.telemetry.pipeline")
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "first play")

        poison = playing(POISON_URI, title="Poison")
        real_feed = pipeline._tracker.feed

        def poison_feed(entity_id, old_state, new_state):
            if new_state is poison:
                raise RuntimeError("poison event")
            return real_feed(entity_id, old_state, new_state)

        monkeypatch.setattr(pipeline._tracker, "feed", poison_feed)

        old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, position=10))
        await pipeline.ingest(ENTITY, old, poison)
        await wait_for(lambda: pipeline.errors == 1, "poison event isolated")

        # Counted and logged, but not applied: the failed content change
        # produced neither a skip nor a play.
        assert pipeline.plays == 1
        assert pipeline.skips == 0
        assert pipeline.media_player_events == 2
        row = row_for(await track_rows(db), "abc123")
        assert row["play_count"] == 1
        assert row["skip_count"] == 0
        assert any(ENTITY in record.getMessage() for record in caplog.records)

        # The worker is alive: with the poison gone, good events apply.
        monkeypatch.setattr(pipeline._tracker, "feed", real_feed)
        gap_old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, position=50))
        idle = make_state(ENTITY, "idle")
        await pipeline.ingest(ENTITY, gap_old, idle)
        await wait_for(lambda: pipeline.media_player_events == 3, "idle gap applied")
        await pipeline.ingest(ENTITY, idle, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 2, "post-poison play applied")

        assert pipeline.errors == 1
        assert row_for(await track_rows(db), "abc123")["play_count"] == 2
    finally:
        await pipeline.stop()


# --- criterion 6: error isolation (fault-injected DB) -----------------------------


async def test_db_failure_mid_worker_does_not_stop_stream(db, monkeypatch):
    # A DB failure mid-worker is isolated (errors + log); once the failure
    # is cleared, subsequent good events still apply — visible in both the
    # counters and the DB rows (D6).
    pipeline = TelemetryPipeline(db)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "first play")

        # Fault the DB's write path for a window: every Database.execute
        # raises a sqlite error until cleared. Reads and BEGIN/COMMIT go
        # through the raw connection and stay healthy, so the in-flight
        # transaction rolls back cleanly and the DB is left consistent.
        fault = {"active": False}
        real_execute = db.execute

        async def flaky_execute(sql, params=()):
            if fault["active"]:
                raise sqlite3.OperationalError("injected DB failure")
            return await real_execute(sql, params)

        monkeypatch.setattr(db, "execute", flaky_execute)

        mid = make_state(ENTITY, "playing", **track_attrs(TRACK_A, position=50))
        idle = make_state(ENTITY, "idle")
        await pipeline.ingest(ENTITY, mid, idle)
        await wait_for(lambda: pipeline.media_player_events == 2, "idle gap applied")

        fault["active"] = True
        await pipeline.ingest(ENTITY, idle, playing(TRACK_A))
        await wait_for(lambda: pipeline.errors == 1, "DB failure isolated")
        # The failed play was neither applied nor counted in plays.
        assert pipeline.plays == 1
        assert row_for(await track_rows(db), "abc123")["play_count"] == 1

        # Failure cleared: the stream keeps applying good events.
        fault["active"] = False
        gap_old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, position=50))
        await pipeline.ingest(ENTITY, gap_old, idle)
        await pipeline.ingest(ENTITY, idle, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 2, "post-failure play applied")

        assert pipeline.errors == 1
        row = row_for(await track_rows(db), "abc123")
        assert row["play_count"] == 2
        assert pipeline.media_player_events == 5
    finally:
        await pipeline.stop()


# --- criterion 7: queue drop policy (drop-oldest, counted in dropped) --------------


async def test_queue_full_drops_oldest_and_counts(db):
    # Filling the queue beyond maxsize (here: 2, via the constructor seam)
    # drops the OLDEST queued event and counts it in dropped; the caller is
    # never blocked — with no worker running, a blocking put would hang the
    # ingest call forever (D6).
    pipeline = TelemetryPipeline(db, maxsize=2)
    try:
        assert not pipeline.running
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await pipeline.ingest(ENTITY, None, playing(TRACK_B))
        await asyncio.wait_for(pipeline.ingest(ENTITY, None, playing(TRACK_C)), timeout=5)

        assert pipeline.dropped == 1
        assert pipeline.events_received == 3
        assert pipeline.media_player_events == 0

        await pipeline.start()
        await wait_for(lambda: pipeline.media_player_events == 2, "survivors processed")
        rows = await track_rows(db)
        # The oldest event (TRACK_A) is the one that was dropped.
        assert [row["provider_item_id"] for row in rows] == ["def456", "ghi789"]
        assert pipeline.plays == 2
        assert pipeline.errors == 0
    finally:
        await pipeline.stop()


async def test_queue_full_drops_oldest_while_worker_lags(db, monkeypatch):
    # With the worker stuck (gated dispatch), the reader keeps enqueuing
    # without blocking; when the queue is full the OLDEST QUEUED event is
    # dropped and counted — the event the worker already holds is not
    # (D6).
    pipeline = TelemetryPipeline(db, maxsize=2)
    release = asyncio.Event()
    real_dispatch = pipeline._dispatch

    async def gated_dispatch(entity_id, old_state, new_state):
        await release.wait()
        await real_dispatch(entity_id, old_state, new_state)

    monkeypatch.setattr(pipeline, "_dispatch", gated_dispatch)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await asyncio.sleep(0)  # let the worker take A and park on the gate
        assert pipeline.media_player_events == 0

        await pipeline.ingest(ENTITY, None, playing(TRACK_B))
        await pipeline.ingest(ENTITY, None, playing(TRACK_C))
        # Queue full (B, C); the next event drops the oldest queued one (B).
        await asyncio.wait_for(pipeline.ingest(ENTITY, None, playing(TRACK_D)), timeout=5)

        assert pipeline.dropped == 1
        assert pipeline.events_received == 4
        assert pipeline.media_player_events == 0

        release.set()
        await wait_for(lambda: pipeline.media_player_events == 3, "A, C, D processed")
        rows = await track_rows(db)
        # B was dropped; A (already in the worker's hands) plus C and D apply.
        assert sorted(row["provider_item_id"] for row in rows) == [
            "abc123",
            "ghi789",
            "jkl012",
        ]
        assert pipeline.plays == 3
        assert pipeline.errors == 0
    finally:
        release.set()
        await pipeline.stop()
