"""set_user_rating: 0-100 per (track, user), out-of-range rejected
(unit-02 criterion 5; invariant 6)."""

import pytest

from app.db.repositories import get_or_insert_track, get_user_rating, set_user_rating


async def _track(db) -> int:
    row, _ = await get_or_insert_track(db, "local", "rated-1", {"title": "Rated"})
    return row["id"]


async def test_rating_upserts_per_track_and_user(db):
    track_id = await _track(db)
    await set_user_rating(db, track_id, "alice", 42)
    await set_user_rating(db, track_id, "alice", 87)
    await set_user_rating(db, track_id, "bob", 13)

    rows = await db.query(
        "SELECT user_id, rating FROM user_ratings WHERE track_id = ? ORDER BY user_id",
        (track_id,),
    )
    assert rows == [{"user_id": "alice", "rating": 87}, {"user_id": "bob", "rating": 13}]


@pytest.mark.parametrize("rating", [0, 10, 50, 100])
async def test_rating_boundary_values_are_persisted(db, rating):
    track_id = await _track(db)
    await set_user_rating(db, track_id, "alice", rating)
    assert await get_user_rating(db, track_id, "alice") == rating


@pytest.mark.parametrize("rating", [-1, 101, 1000])
async def test_rating_out_of_range_is_rejected(db, rating):
    track_id = await _track(db)
    with pytest.raises(ValueError):
        await set_user_rating(db, track_id, "alice", rating)
    assert await db.scalar("SELECT COUNT(*) FROM user_ratings") == 0


async def test_rating_requires_an_existing_track(db):
    with pytest.raises(LookupError):
        await set_user_rating(db, 999, "alice", 50)


async def test_get_user_rating_none_when_unrated(db):
    track_id = await _track(db)
    assert await get_user_rating(db, track_id, "alice") is None
