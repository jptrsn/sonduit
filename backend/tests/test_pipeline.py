"""TelemetryPipeline data flow (unit-03 step 1): ingest, dispatch,
transitions -> DB, tested at pipeline level against the repositories (temp
DB).

Covers completion criteria 1-5 (first play incl. the date_added stamp,
date_added exactly once, skip path, dedup, unresolvable) plus the step's
own shape: the missing-row skip case (an errors case, not an insert),
multi-entity bootstrap seeding (the dispatch reset assumption), and
cancel-safe start()/stop(). States are raw dicts via
tests.ha_ws_mock.make_state — the shape invariant 21 delivers; the pipeline
is fed directly through its callback contract, not via the mock WS server
(that is step 3's app-level surface, along with the /api/telemetry half of
criterion 1).
"""

import asyncio
import re
import time
from collections.abc import Callable

from app.db.database import Database
from app.telemetry import TelemetryPipeline
from tests.ha_ws_mock import make_state

ENTITY = "media_player.tv"
OTHER_ENTITY = "media_player.living_room"
TRACK_A = "spotify://track/abc123"
TRACK_B = "spotify://track/def456"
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
        await wait_for(lambda: pipeline.errors == 1, "missing-row skip counted")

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
