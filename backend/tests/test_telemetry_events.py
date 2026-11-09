"""TelemetryPipeline event_sink (ha-media-player-bridge unit 03, step 1).

The pipeline half of the frozen contract: the optional async ``event_sink``
fires exactly once per applied play/skip transition — after the DB stat
write and the counter increment — with ``(transition, entity_id, row)``;
the two no-row paths (title-less dropped play, skip-without-row) fire
nothing; sink failures (raising or wedged past the monkeypatched timeout)
produce one log line each and leave ``plays``/``skips``/``errors`` and the
``tracks`` rows identical to the sink-less control run, with the worker
still ingesting (invariants 6/13). ``event_sink=None`` (every existing
caller) is byte-identical to today's behaviour — ``test_pipeline.py``
stays green unmodified as the regression baseline.

Harness mirrors tests/test_pipeline.py: temp DB, raw states via
tests.ha_ws_mock.make_state, fed through the callback contract, settle
observed through the counters. The fired-frame half (PLAYBACK_EVENT via
listener.call) is step 2's surface, not asserted here.
"""

import asyncio
import logging
import time
from collections.abc import Callable

import app.telemetry.pipeline as pipeline_module
from app.db.database import Database
from app.telemetry import TelemetryPipeline
from tests.ha_ws_mock import make_state

ENTITY = "media_player.tv"
TRACK_A = "spotify://track/abc123"
TRACK_B = "spotify://track/def456"
TRACK_C = "spotify://track/ghi789"
TRACK_D = "spotify://track/jkl012"
RADIO_URI = "http://radio.example.com/live"

PIPELINE_LOGGER = "app.telemetry.pipeline"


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


def recording_sink() -> tuple[list, Callable]:
    calls: list = []

    async def sink(transition, entity_id, row) -> None:
        calls.append((transition, entity_id, row))

    return calls, sink


def project_rows(rows: list[dict]) -> list[tuple]:
    """Stable projection of the tracks rows for cross-run byte comparison.

    Drops the surrogate ``id`` and the per-run stamps (``date_added``,
    ``last_played``, ``last_skipped`` — now_utc() differs between runs by
    construction) but keeps every content/counter column and the presence
    of each stamp, so a sink that moved a counter or a content column —
    or skipped a write — cannot pass.
    """
    return [
        (
            row["provider"],
            row["title"],
            row["artist"],
            row["album"],
            row["duration"],
            row["artwork_url"],
            row["play_count"],
            row["skip_count"],
            row["last_played"] is not None,
            row["last_skipped"] is not None,
        )
        for row in rows
    ]


async def run_scenario(pipeline: TelemetryPipeline, *, first: str, second: str) -> None:
    """One play, an early content change (skip + next play), then idle."""
    await pipeline.ingest(ENTITY, None, playing(first))
    await wait_for(lambda: pipeline.plays == 1, "first play applied")
    old = make_state(ENTITY, "playing", **track_attrs(first, position=10))
    new = playing(second, title="Next")
    await pipeline.ingest(ENTITY, old, new)
    await wait_for(lambda: pipeline.skips == 1 and pipeline.plays == 2, "skip + next play")
    idle = make_state(ENTITY, "idle")
    await pipeline.ingest(ENTITY, new, idle)
    await wait_for(lambda: pipeline.media_player_events == 3, "idle gap applied")


def error_records(caplog) -> list:
    return [
        record
        for record in caplog.records
        if record.name == PIPELINE_LOGGER and record.levelno >= logging.ERROR
    ]


# --- criterion 1 (pipeline half): seeded play fires exactly once, enriched -------


async def test_play_fires_sink_once_with_transition_entity_and_row(db):
    calls, sink = recording_sink()
    pipeline = TelemetryPipeline(db, event_sink=sink)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "first play applied")
        await wait_for(lambda: pipeline.media_player_events == 1, "delivery settled")

        assert len(calls) == 1
        transition, entity_id, row = calls[0]
        assert transition.kind == "play"
        assert transition.provider == "spotify"
        assert transition.item_id == "abc123"
        assert transition.fields is not None
        assert entity_id == ENTITY
        assert row["provider"] == "spotify"
        assert row["provider_item_id"] == "abc123"
        assert row["title"] == "Song"
        assert row["artist"] == "Artist Name"
        assert row["album"] == "Album Name"
    finally:
        await pipeline.stop()


# --- criterion 2 (pipeline half): skip fires once; ticks fire nothing ------------


async def test_skip_fires_once_with_kind_skip_and_ticks_fire_nothing(db):
    calls, sink = recording_sink()
    pipeline = TelemetryPipeline(db, event_sink=sink)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "first play applied")

        old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, position=10))
        new = playing(TRACK_B, title="Next")
        await pipeline.ingest(ENTITY, old, new)
        await wait_for(lambda: pipeline.skips == 1 and pipeline.plays == 2, "skip + next play")
        await wait_for(lambda: pipeline.media_player_events == 2, "both deliveries settled")

        assert [transition.kind for transition, _, _ in calls] == ["play", "skip", "play"]
        play_call, skip_call, next_play_call = calls
        assert skip_call[1] == ENTITY == play_call[1] == next_play_call[1]
        # Same identity as the play of the skipped content (criterion 2).
        assert skip_call[0].provider == play_call[0].provider == "spotify"
        assert skip_call[0].item_id == play_call[0].item_id == "abc123"
        assert skip_call[0].fields is None  # skip is identity-only (sessions.py)
        assert skip_call[2]["provider_item_id"] == "abc123"
        assert skip_call[2]["title"] == "Song"
        assert skip_call[2]["artist"] == "Artist Name"
        assert skip_call[2]["album"] == "Album Name"

        # Attribute ticks within the run (position/volume churn): zero sink
        # calls — the counter-parity observation (criterion 2).
        previous = new
        for index, position in enumerate((5, 10, 15, 20, 25)):
            extra = {"volume_level": 0.4} if index == 2 else {}
            tick = make_state(
                ENTITY,
                "playing",
                **track_attrs(TRACK_B, title="Next", position=position, **extra),
            )
            await pipeline.ingest(ENTITY, previous, tick)
            previous = tick
        await wait_for(lambda: pipeline.media_player_events == 7, "tick burst settled")

        assert len(calls) == 3
        assert pipeline.plays == 2
        assert pipeline.skips == 1
        assert pipeline.errors == 0
    finally:
        await pipeline.stop()


# --- criterion 3: the two no-row paths fire nothing, logs/counters preserved -----


async def test_no_row_paths_fire_nothing_and_keep_log_and_counter_behaviour(db, caplog):
    caplog.set_level(logging.WARNING, logger=PIPELINE_LOGGER)
    calls, sink = recording_sink()
    pipeline = TelemetryPipeline(db, event_sink=sink)
    await pipeline.start()
    try:
        # Title-less play: dropped with the D5 log line, no row, no event.
        titleless = make_state(ENTITY, "playing", **track_attrs(TRACK_A, title=""))
        await pipeline.ingest(ENTITY, None, titleless)
        await wait_for(lambda: pipeline.media_player_events == 1, "title-less play processed")
        assert pipeline.plays == 0
        assert await track_rows(db) == []
        assert calls == []
        assert any("no usable media_title" in r.getMessage() for r in caplog.records)

        # Skip whose play was dropped: errors case with its log line, no
        # insert, no event. The paired next-play transition of the same
        # delivery carries no title either, so the sink stays silent.
        old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, title="", position=5))
        next_titleless = make_state(ENTITY, "playing", **track_attrs(TRACK_B, title=""))
        await pipeline.ingest(ENTITY, old, next_titleless)
        await wait_for(lambda: pipeline.errors == 1, "missing-row skip counted")

        assert pipeline.plays == 0
        assert pipeline.skips == 0
        assert await track_rows(db) == []
        assert calls == []
        assert any("no track row" in r.getMessage() for r in caplog.records)
        assert pipeline.counters == {
            "events_received": 2,
            "media_player_events": 2,
            "plays": 0,
            "skips": 0,
            "unresolvable": 0,
            "dropped": 0,
            "errors": 1,
        }
    finally:
        await pipeline.stop()


# --- criterion 4: sink raising — one log line, control-identical, worker alive ----


async def test_sink_raising_logs_once_and_leaves_counters_and_rows_untouched(db, caplog):
    # Control run first, on the same DB over its own content: a pipeline
    # built exactly as today (no event_sink kwarg).
    control = TelemetryPipeline(db)
    await control.start()
    await run_scenario(control, first=TRACK_A, second=TRACK_B)
    await control.stop()
    control_counters = control.counters
    control_rows = project_rows(await track_rows(db))
    assert len(control_rows) == 2

    caplog.set_level(logging.ERROR, logger=PIPELINE_LOGGER)
    boom_calls: list = []

    async def boom(transition, entity_id, row) -> None:
        boom_calls.append((transition, entity_id, row))
        raise RuntimeError("sink exploded")

    # The same scenario over disjoint content, every sink call raising.
    pipeline = TelemetryPipeline(db, event_sink=boom)
    await pipeline.start()
    try:
        await run_scenario(pipeline, first=TRACK_C, second=TRACK_D)

        assert pipeline.counters == control_counters
        assert project_rows(await track_rows(db))[2:] == control_rows
        assert len(boom_calls) == 3
        # ONE log line per raising sink call, swallowed (invariants 6/13).
        assert len(error_records(caplog)) == 3

        # The worker is alive: a further event still applies post-failure.
        # The counter moves before the sink is awaited, so the settle
        # signal for the post-failure delivery is its own log line.
        await pipeline.ingest(ENTITY, None, playing(TRACK_C))
        await wait_for(lambda: pipeline.plays == 3, "post-failure play applied")
        await wait_for(lambda: len(error_records(caplog)) == 4, "fourth failure logged")
        assert pipeline.errors == control_counters["errors"]
        assert len(boom_calls) == 4
    finally:
        await pipeline.stop()


# --- criterion 4: sink wedged past the (monkeypatched) timeout --------------------


async def test_sink_timeout_logs_once_and_leaves_counters_and_rows_untouched(
    db, monkeypatch, caplog
):
    monkeypatch.setattr(pipeline_module, "_EVENT_SINK_TIMEOUT_SECONDS", 0.05)

    control = TelemetryPipeline(db)
    await control.start()
    await run_scenario(control, first=TRACK_A, second=TRACK_B)
    await control.stop()
    control_counters = control.counters
    control_rows = project_rows(await track_rows(db))

    caplog.set_level(logging.ERROR, logger=PIPELINE_LOGGER)
    hang_calls: list = []

    async def hang(transition, entity_id, row) -> None:
        hang_calls.append((transition, entity_id, row))
        await asyncio.sleep(10)  # wedged HA connection: never returns

    pipeline = TelemetryPipeline(db, event_sink=hang)
    await pipeline.start()
    try:
        await run_scenario(pipeline, first=TRACK_C, second=TRACK_D)

        # Every wedged call ended in a timeout log line, not a stall: the
        # scenario completed in roughly the monkeypatched budget, not 30s.
        assert hang_calls and len(hang_calls) == 3
        assert len(error_records(caplog)) == 3
        assert pipeline.counters == control_counters
        assert project_rows(await track_rows(db))[2:] == control_rows

        # The worker keeps ingesting after the timeouts. The counter moves
        # before the bounded sink wait, so the settle signal for the
        # post-timeout delivery is its own timeout log line.
        await pipeline.ingest(ENTITY, None, playing(TRACK_C))
        await wait_for(lambda: pipeline.plays == 3, "post-timeout play applied")
        await wait_for(lambda: len(error_records(caplog)) == 4, "fourth timeout logged")
        assert len(hang_calls) == 4
    finally:
        await pipeline.stop()


# --- criterion 6 addition: sink absent = a never-called sink, byte-identical ------


async def test_sink_absent_behaves_identically_to_a_never_called_sink(db):
    # A stream with zero applied transitions (unresolvable radio, a tick,
    # an idle stop, a title-less drop, a skip whose play was dropped): the
    # sink must never be reached on any of these paths.
    async def feed_stream(pipeline: TelemetryPipeline) -> None:
        await pipeline.start()
        try:
            radio = make_state(
                ENTITY, "playing", media_content_id=RADIO_URI, media_title="Live Radio"
            )
            await pipeline.ingest(ENTITY, None, radio)
            tick = make_state(
                ENTITY,
                "playing",
                media_content_id=RADIO_URI,
                media_title="Live Radio",
                media_position=12,
            )
            await pipeline.ingest(ENTITY, radio, tick)
            idle = make_state(ENTITY, "idle")
            await pipeline.ingest(ENTITY, tick, idle)
            titleless = make_state(ENTITY, "playing", **track_attrs(TRACK_A, title=""))
            await pipeline.ingest(ENTITY, None, titleless)
            old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, title="", position=5))
            next_titleless = make_state(ENTITY, "playing", **track_attrs(TRACK_B, title=""))
            await pipeline.ingest(ENTITY, old, next_titleless)
            await wait_for(lambda: pipeline.media_player_events == 5, "stream settled")
        finally:
            await pipeline.stop()

    without_sink = TelemetryPipeline(db)
    await feed_stream(without_sink)
    rows_without = await track_rows(db)

    calls, sink = recording_sink()
    with_recorder = TelemetryPipeline(db, event_sink=sink)
    await feed_stream(with_recorder)
    rows_with = await track_rows(db)

    assert calls == []  # the recorder was never called on any no-row path
    assert with_recorder.counters == without_sink.counters
    assert rows_with == rows_without == []


# --- frozen contract: the sink runs AFTER the DB stat write -----------------------


async def test_sink_observes_stat_write_already_applied(db):
    # The row dict handed to the sink is the read from before the stat
    # write, so ordering is pinned by a fresh read inside the sink: it must
    # observe the increment the worker just committed.
    observed: list[tuple] = []

    async def peek(transition, entity_id, row) -> None:
        fresh = await db.query(
            "SELECT play_count, skip_count FROM tracks WHERE id = ?", (row["id"],)
        )
        observed.append((transition.kind, fresh[0]["play_count"], fresh[0]["skip_count"]))

    pipeline = TelemetryPipeline(db, event_sink=peek)
    await pipeline.start()
    try:
        await pipeline.ingest(ENTITY, None, playing(TRACK_A))
        await wait_for(lambda: pipeline.plays == 1, "first play applied")
        old = make_state(ENTITY, "playing", **track_attrs(TRACK_A, position=10))
        new = playing(TRACK_B, title="Next")
        await pipeline.ingest(ENTITY, old, new)
        await wait_for(lambda: pipeline.skips == 1 and pipeline.plays == 2, "skip + next play")
        await wait_for(lambda: pipeline.media_player_events == 2, "deliveries settled")

        # play A: play_count already incremented, skip untouched.
        # skip A: skip_count already incremented (the "after the DB write"
        # half of the frozen contract).
        # play B: fresh row, played once.
        assert observed == [("play", 1, 0), ("skip", 1, 1), ("play", 1, 0)]
    finally:
        await pipeline.stop()
