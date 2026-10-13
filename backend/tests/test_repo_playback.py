"""update_playback_stats: counters and last_* timestamps (unit-02
criterion 6; US-09 metrics pipeline primitive)."""

import pytest

from app.db.repositories import get_or_insert_track, update_playback_stats


async def _stats(db, track_id) -> dict:
    return (
        await db.query(
            "SELECT play_count, skip_count, last_played, last_skipped FROM tracks WHERE id = ?",
            (track_id,),
        )
    )[0]


async def test_played_increments_play_count_and_sets_last_played(db):
    row, _ = await get_or_insert_track(db, "local", "played-1", {"title": "Played"})
    await update_playback_stats(db, row["id"], "played")
    await update_playback_stats(db, row["id"], "played")

    stats = await _stats(db, row["id"])
    assert stats["play_count"] == 2
    assert stats["last_played"] is not None
    assert stats["last_played"].endswith("Z")


async def test_skipped_increments_skip_count_and_sets_last_skipped(db):
    row, _ = await get_or_insert_track(db, "local", "played-2", {"title": "Skipped"})
    await update_playback_stats(db, row["id"], "skipped")

    stats = await _stats(db, row["id"])
    assert stats["skip_count"] == 1
    assert stats["last_skipped"] is not None
    assert stats["last_skipped"].endswith("Z")


async def test_played_does_not_touch_skip_state(db):
    row, _ = await get_or_insert_track(db, "local", "played-3", {"title": "Fresh"})
    await update_playback_stats(db, row["id"], "played")

    stats = await _stats(db, row["id"])
    assert stats["skip_count"] == 0
    assert stats["last_skipped"] is None


async def test_unknown_event_is_rejected(db):
    row, _ = await get_or_insert_track(db, "local", "played-4", {"title": "X"})
    with pytest.raises(ValueError):
        await update_playback_stats(db, row["id"], "paused")


async def test_playback_stats_require_an_existing_track(db):
    with pytest.raises(LookupError):
        await update_playback_stats(db, 4242, "played")
