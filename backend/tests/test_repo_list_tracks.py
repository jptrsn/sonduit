"""list_tracks: search across title/artist/album, pagination, and the
user-filtered rating join (unit-02 criterion 7; US-03 library view)."""

from app.db.repositories import get_or_insert_track, list_tracks, set_user_rating


async def _seed(db, count: int) -> None:
    for i in range(count):
        await get_or_insert_track(
            db,
            "local",
            f"list-{i:02d}",
            {"title": f"Track {i:02d}", "artist": f"Artist {i % 5}", "album": f"Album {i % 3}"},
        )


async def test_search_matches_title_artist_and_album(db):
    await get_or_insert_track(
        db, "local", "s-1", {"title": "Midnight Blue", "artist": "Nova", "album": "Nocturne"}
    )
    await get_or_insert_track(
        db, "local", "s-2", {"title": "Daylight", "artist": "Nova Nine", "album": "Orbit"}
    )
    await get_or_insert_track(
        db, "local", "s-3", {"title": "Static", "artist": "Drift", "album": "Orbital"}
    )

    by_title, _ = await list_tracks(db, "default", search="midnight")
    assert [row["title"] for row in by_title] == ["Midnight Blue"]

    by_artist, _ = await list_tracks(db, "default", search="nova")
    assert {row["provider_item_id"] for row in by_artist} == {"s-1", "s-2"}

    # Case-insensitive, as LIKE on ASCII is (the unit's ILIKE).
    by_album, _ = await list_tracks(db, "default", search="ORBITAL")
    assert [row["provider_item_id"] for row in by_album] == ["s-3"]

    no_hits, total = await list_tracks(db, "default", search="nonexistent")
    assert no_hits == []
    assert total == 0


async def test_search_ignores_like_wildcards_in_the_term(db):
    await get_or_insert_track(db, "local", "w-1", {"title": "100% Pure"})
    await get_or_insert_track(db, "local", "w-2", {"title": "One Zero Zero Pure"})

    hits, _ = await list_tracks(db, "default", search="100% pure")
    assert [row["provider_item_id"] for row in hits] == ["w-1"]


async def test_pagination_covers_every_row_exactly_once(db):
    await _seed(db, 25)

    seen = []
    for offset in (0, 10, 20):
        rows, total = await list_tracks(db, "default", limit=10, offset=offset)
        assert total == 25
        seen.extend(row["id"] for row in rows)

    assert len(seen) == 25
    assert len(set(seen)) == 25, "pages must not overlap"

    first_page, _ = await list_tracks(db, "default", limit=10, offset=0)
    # Newest first: date_added DESC with id DESC as the deterministic tie-break.
    assert [row["id"] for row in first_page] == list(range(25, 15, -1))


async def test_rating_join_is_user_filtered(db):
    await get_or_insert_track(db, "local", "u-1", {"title": "Shared"})
    rows, _ = await list_tracks(db, "alice", search="Shared")
    row_id = rows[0]["id"]

    before, _ = await list_tracks(db, "alice")
    assert before[0]["rating"] == 0, "unrated track reads as 0 for the user"

    await set_user_rating(db, row_id, "alice", 74)
    await set_user_rating(db, row_id, "bob", 12)

    alice_view, _ = await list_tracks(db, "alice")
    bob_view, _ = await list_tracks(db, "bob")
    alice_ratings = {row["id"]: row["rating"] for row in alice_view}
    bob_ratings = {row["id"]: row["rating"] for row in bob_view}
    assert alice_ratings[row_id] == 74
    assert bob_ratings[row_id] == 12


async def test_search_and_pagination_compose(db):
    await _seed(db, 12)
    rows, total = await list_tracks(db, "default", search="Artist 0", limit=5, offset=0)
    assert total == 3  # artists repeat with period 5: i in {0, 5, 10}
    assert len(rows) == 3
    rows, total = await list_tracks(db, "default", search="Artist 1", limit=1, offset=1)
    assert total == 3  # i in {1, 6, 11} -> ids 2, 7, 12; newest first: 12, 7, 2
    assert [row["id"] for row in rows] == [7]
