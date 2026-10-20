"""Rule semantics against a real temp-file SQLite DB (the `db` fixture).

Guards unit-01 completion criteria 7-10: nested ALL/ANY sets, the vacuous
(1=1)/(1=0) forms, per-owner ratings, D2 NULL semantics, injection payloads
staying literal bound values, and limit+sort determinism. The DB is real
(migrated, WAL), so the observation here is SQLite's own semantics, not a
restatement of the compiler.
"""

import pytest

from app.db.repositories import get_or_insert_track, set_user_rating
from app.playlists import compile_count, compile_items, validate_rules


async def _seed(db) -> dict[str, int]:
    """A fixed catalog: five tracks with distinct metadata; alice/bob ratings."""
    rows = {}
    specs = [
        ("s1", "Alpha", "Nova", "First", {"play_count": 5}),
        ("s2", "Beta", "Nova", "First", {"play_count": 0}),
        ("s3", "Gamma", "Orbit", "Second", {"play_count": 2}),
        ("s4", "Delta", "Orbit", "Second", {"play_count": 0}),
        ("s5", "Epsilon", "Drift", "Third", {"play_count": 1}),
    ]
    for key, title, artist, album, stats in specs:
        fields = {"title": title, "artist": artist, "album": album, "duration": 100 + len(key)}
        row, _ = await get_or_insert_track(db, "local", key, fields)
        rows[key] = row["id"]
        if "play_count" in stats:
            # get_or_insert_track's field allowlist is the lazy-insertion
            # surface (invariant 2); playback counters are written by the
            # telemetry path, so the fixture seeds them the same way.
            await db.execute(
                "UPDATE tracks SET play_count = ? WHERE id = ?", (stats["play_count"], rows[key])
            )

    # Percy the owner of nothing; alice and bob rate s1..s4 differently.
    for key, user, rating in [
        ("s1", "alice", 90),
        ("s2", "alice", 10),
        ("s3", "alice", 55),
        ("s4", "bob", 95),
        ("s1", "bob", 5),
    ]:
        await set_user_rating(db, rows[key], user, rating)
    return rows


async def _execute(db, rules: dict, owner: str) -> list[dict]:
    compiled, params = compile_items(validate_rules(rules), owner)
    return await db.query(compiled, params)


async def _keys(db, rules: dict, owner: str) -> set[str]:
    return {row["provider_item_id"] for row in await _execute(db, rules, owner)}


async def _count(db, rules: dict, owner: str) -> int:
    compiled, params = compile_count(validate_rules(rules), owner)
    return int(await db.scalar(compiled, params))


# ---------------------------------------------------------------- membership


async def test_nested_all_any_yields_exactly_the_expected_set(db):
    """Criterion 7: nested ALL/ANY produce the expected track set."""
    await _seed(db)
    # (play_count = 0 AND artist contains 'nova') OR (title = 'Gamma')
    rules = {
        "logic": "ANY",
        "conditions": [
            {
                "logic": "ALL",
                "conditions": [
                    {"field": "play_count", "op": "=", "value": 0},
                    {"field": "artist", "op": "contains", "value": "NOVA"},
                ],
            },
            {"field": "title", "op": "=", "value": "Gamma"},
        ],
    }
    assert await _keys(db, rules, "alice") == {"s2", "s3"}


async def test_all_children_all_must_hold(db):
    """Criterion 7: ALL is a conjunction at the root."""
    await _seed(db)
    rules = {
        "logic": "ALL",
        "conditions": [
            {"field": "album", "op": "=", "value": "Second"},
            {"field": "play_count", "op": "<", "value": 1},
        ],
    }
    assert await _keys(db, rules, "alice") == {"s4"}


async def test_any_children_any_holds(db):
    """Criterion 7: ANY is a disjunction at the root."""
    await _seed(db)
    rules = {
        "logic": "ANY",
        "conditions": [
            {"field": "title", "op": "=", "value": "Alpha"},
            {"field": "title", "op": "=", "value": "Epsilon"},
        ],
    }
    assert await _keys(db, rules, "alice") == {"s1", "s5"}


async def test_vacuous_all_is_every_track(db):
    """Criterion 7: `{ALL, []}` = the everything playlist."""
    await _seed(db)
    assert await _keys(db, {"logic": "ALL", "conditions": []}, "alice") == {
        "s1",
        "s2",
        "s3",
        "s4",
        "s5",
    }
    assert await _count(db, {"logic": "ALL", "conditions": []}, "alice") == 5


async def test_vacuous_any_is_nothing(db):
    """Criterion 7: `{ANY, []}` matches none."""
    await _seed(db)
    assert await _keys(db, {"logic": "ANY", "conditions": []}, "alice") == set()
    assert await _count(db, {"logic": "ANY", "conditions": []}, "alice") == 0


async def test_nested_vacuous_group_follows_its_logic(db):
    """Criterion 7: a vacuous nested group is neutral per its logic."""
    await _seed(db)
    under_all = {
        "logic": "ALL",
        "conditions": [
            {"field": "title", "op": "=", "value": "Alpha"},
            {"logic": "ANY", "conditions": []},
        ],
    }
    assert await _keys(db, under_all, "alice") == set()
    under_any = {
        "logic": "ANY",
        "conditions": [
            {"field": "title", "op": "=", "value": "Alpha"},
            {"logic": "ALL", "conditions": []},
        ],
    }
    assert await _keys(db, under_any, "alice") == {"s1", "s2", "s3", "s4", "s5"}


# ---------------------------------------------------------------- per owner


async def test_same_rule_differs_per_owner(db):
    """Criterion 7: rating conditions see only the owner's ratings (D2, invariant 6)."""
    await _seed(db)
    rules = {"logic": "ALL", "conditions": [{"field": "rating", "op": ">=", "value": 50}]}
    assert await _keys(db, rules, "alice") == {"s1", "s3"}
    assert await _keys(db, rules, "bob") == {"s4"}
    assert await _keys(db, rules, "percy") == set()
    assert await _count(db, rules, "alice") == 2
    assert await _count(db, rules, "bob") == 1


async def test_rating_selects_the_owners_value(db):
    """Criterion 7: the returned rating column is the owner's, 0 when unrated."""
    await _seed(db)
    rules = {"logic": "ALL", "conditions": [{"field": "provider", "op": "=", "value": "local"}]}
    alice = {row["provider_item_id"]: row["rating"] for row in await _execute(db, rules, "alice")}
    bob = {row["provider_item_id"]: row["rating"] for row in await _execute(db, rules, "bob")}
    percy = {row["provider_item_id"]: row["rating"] for row in await _execute(db, rules, "percy")}
    assert alice == {"s1": 90, "s2": 10, "s3": 55, "s4": 0, "s5": 0}
    assert bob == {"s1": 5, "s2": 0, "s3": 0, "s4": 95, "s5": 0}
    assert percy == {"s1": 0, "s2": 0, "s3": 0, "s4": 0, "s5": 0}


async def test_changing_the_owners_rating_changes_membership(db):
    """Criterion 7: rating is live state, not a snapshot."""
    rows = await _seed(db)
    rules = {"logic": "ALL", "conditions": [{"field": "rating", "op": "=", "value": 90}]}
    assert await _keys(db, rules, "alice") == {"s1"}
    await set_user_rating(db, rows["s2"], "alice", 90)
    assert await _keys(db, rules, "alice") == {"s1", "s2"}


# ---------------------------------------------------------------- NULL semantics


async def test_never_played_matches_neither_side_of_a_date_comparison(db):
    """Criterion 8: NULL last_played < X is false and NULL >= X is false (D2)."""
    rows = await _seed(db)
    await db.execute(
        "UPDATE tracks SET last_played = ? WHERE id IN (?, ?)",
        ("2026-10-01T00:00:00.000000Z", rows["s1"], rows["s3"]),
    )
    cutoff = "2026-10-15T00:00:00.000000Z"
    older = {"logic": "ALL", "conditions": [{"field": "last_played", "op": "<", "value": cutoff}]}
    newer = {"logic": "ALL", "conditions": [{"field": "last_played", "op": ">=", "value": cutoff}]}
    assert await _keys(db, older, "alice") == {"s1", "s3"}
    assert await _keys(db, newer, "alice") == set()


async def test_non_canonical_cutoffs_compare_chronologically(db):
    """Invariant 16: a fraction-less or short-fraction cutoff, and a bare
    date, are canonicalised before binding, so SQLite's lexicographic TEXT
    compare stays chronological within the same second.

    Pre-canonicalisation, SQLite evaluated
    `'2026-10-15T12:00:00.500000Z' < '2026-10-15T12:00:00Z'` as TRUE
    (`.` 0x2E sorts before `Z` 0x5A), so a track played 0.5 s after the
    cutoff matched a `<` comparison against it; the same reversal hit short
    fractions (`'…T12:00:00.123456Z' < '…T12:00:00.123Z'`) and the bare-date
    prefix made a strict `>` match the same instant.
    """
    rows = await _seed(db)
    await db.execute(
        "UPDATE tracks SET last_played = ? WHERE id = ?",
        ("2026-10-15T12:00:00.500000Z", rows["s1"]),
    )
    # 12:00:00.5 is after each of these cutoffs; `<` must not match s1.
    for cutoff in ("2026-10-15T12:00:00Z", "2026-10-15T12:00:00.123Z", "2026-10-15"):
        rules = {
            "logic": "ALL",
            "conditions": [{"field": "last_played", "op": "<", "value": cutoff}],
        }
        assert await _keys(db, rules, "alice") == set(), cutoff
    # Same-instant edge: the midnight stamp is not > its own bare date.
    await db.execute(
        "UPDATE tracks SET last_played = ? WHERE id = ?",
        ("2026-10-15T00:00:00.000000Z", rows["s1"]),
    )
    rules = {
        "logic": "ALL",
        "conditions": [{"field": "last_played", "op": ">", "value": "2026-10-15"}],
    }
    assert await _keys(db, rules, "alice") == set()
    # Positive control: the harness sees the track — 12:00:00.5 is before 12:00:01.
    await db.execute(
        "UPDATE tracks SET last_played = ? WHERE id = ?",
        ("2026-10-15T12:00:00.500000Z", rows["s1"]),
    )
    rules = {
        "logic": "ALL",
        "conditions": [{"field": "last_played", "op": "<", "value": "2026-10-15T12:00:01Z"}],
    }
    assert await _keys(db, rules, "alice") == {"s1"}


async def test_null_artist_matches_neither_contains_nor_equals(db):
    """Criterion 8: a track without an artist matches neither text operator (D2)."""
    await _seed(db)
    await get_or_insert_track(db, "local", "s6", {"title": "Untitled", "artist": None})
    contains = {
        "logic": "ALL",
        "conditions": [{"field": "artist", "op": "contains", "value": "nova"}],
    }
    equals = {"logic": "ALL", "conditions": [{"field": "artist", "op": "=", "value": "Nova"}]}
    # NULL never satisfies LIKE or =, so "Untitled" is excluded either way.
    assert await _keys(db, contains, "alice") == {"s1", "s2"}
    assert await _keys(db, equals, "alice") == {"s1", "s2"}


async def test_never_rated_track_matches_rating_equals_zero(db):
    """Criterion 8 / D2: an unrated track has COALESCE'd rating 0, so `= 0` matches it.

    D2 pins "a track the owner never rated matches `rating = 0` (via
    COALESCE)". The predicate is the COALESCE'd expression, so the comparison
    never involves NULL; the D2 NULL rule (raw columns last_played/artist)
    is unaffected and pinned by the tests above.
    """
    await _seed(db)
    rules = {"logic": "ALL", "conditions": [{"field": "rating", "op": "=", "value": 0}]}
    # percy rated nothing -> every track COALESCEs to 0.
    assert await _keys(db, rules, "percy") == {"s1", "s2", "s3", "s4", "s5"}
    # alice rated s1/s2/s3; s4/s5 are unrated -> 0.
    assert await _keys(db, rules, "alice") == {"s4", "s5"}
    # bob rated s1/s4; s2/s3/s5 are unrated -> 0.
    assert await _keys(db, rules, "bob") == {"s2", "s3", "s5"}
    # The predicate compares the COALESCE'd value: bob's s1 rating of 5 still matches `= 5`.
    rules = {"logic": "ALL", "conditions": [{"field": "rating", "op": "=", "value": 5}]}
    assert await _keys(db, rules, "bob") == {"s1"}


# ---------------------------------------------------------------- injection


async def test_contains_payload_is_literal_and_leaves_tracks_intact(db):
    """Criterion 9: the value matches only the seeded literal title; tables intact."""
    await _seed(db)
    payload = "x'; DROP TABLE tracks; --"
    await get_or_insert_track(db, "local", "s7", {"title": payload, "artist": "Nova"})
    rules = {"logic": "ALL", "conditions": [{"field": "title", "op": "contains", "value": payload}]}
    assert await _keys(db, rules, "alice") == {"s7"}
    assert await db.scalar("SELECT COUNT(*) FROM tracks") == 6


async def test_wildcards_in_values_behave_as_literals(db):
    """Criterion 9: %, _ behave literally (list_tracks' escape semantics)."""
    await _seed(db)
    await get_or_insert_track(db, "local", "w1", {"title": "100% Pure"})
    await get_or_insert_track(db, "local", "w2", {"title": "1000 Pure"})
    await get_or_insert_track(db, "local", "w3", {"title": "a_b"})
    await get_or_insert_track(db, "local", "w4", {"title": "axb"})

    percent = {
        "logic": "ALL",
        "conditions": [{"field": "title", "op": "contains", "value": "100%"}],
    }
    underscore = {
        "logic": "ALL",
        "conditions": [{"field": "title", "op": "contains", "value": "a_b"}],
    }
    assert await _keys(db, percent, "alice") == {"w1"}
    assert await _keys(db, underscore, "alice") == {"w3"}


async def test_backslash_in_value_is_literal(db):
    """Criterion 9: the escape character itself is doubled by _like_escape."""
    await _seed(db)
    await get_or_insert_track(db, "local", "b1", {"title": r"AC\DC"})
    await get_or_insert_track(db, "local", "b2", {"title": "ACDC"})
    rules = {"logic": "ALL", "conditions": [{"field": "title", "op": "contains", "value": "C\\D"}]}
    assert await _keys(db, rules, "alice") == {"b1"}


# ---------------------------------------------------------------- limit + sort


async def test_limit_and_sort_return_exactly_limit_rows_in_order(db):
    """Criterion 10: with limit+sort exactly `limit` rows come back, in sort order."""
    await _seed(db)
    rules = {
        "logic": "ALL",
        "conditions": [],
        "limit": 3,
        "sort": {"field": "play_count", "direction": "desc"},
    }
    rows = await _execute(db, rules, "alice")
    assert [row["provider_item_id"] for row in rows] == ["s1", "s3", "s5"]
    assert len(rows) == 3


async def test_repeated_executions_return_identical_order_including_ties(db):
    """Criterion 10: ties (play_count 0 on s2/s4) still order deterministically."""
    await _seed(db)
    rules = {
        "logic": "ALL",
        "conditions": [],
        "sort": {"field": "play_count", "direction": "asc"},
    }
    first = [row["provider_item_id"] for row in await _execute(db, rules, "alice")]
    second = [row["provider_item_id"] for row in await _execute(db, rules, "alice")]
    assert first == second
    assert first == ["s2", "s4", "s5", "s3", "s1"]


async def test_sort_by_rating_orders_by_the_owners_value(db):
    """Criterion 10 / 6: rating sort is the owner's, COALESCE'd to 0."""
    await _seed(db)
    rules = {
        "logic": "ALL",
        "conditions": [{"field": "provider", "op": "=", "value": "local"}],
        "sort": {"field": "rating", "direction": "desc"},
    }
    # Ties on the COALESCE'd 0 break by t.id in the same direction (DESC here).
    assert [row["provider_item_id"] for row in await _execute(db, rules, "alice")] == [
        "s1",
        "s3",
        "s2",
        "s5",
        "s4",
    ]
    assert [row["provider_item_id"] for row in await _execute(db, rules, "bob")] == [
        "s4",
        "s1",
        "s5",
        "s3",
        "s2",
    ]


async def test_sort_ascending_and_descending_are_mirrors(db):
    """Criterion 10: direction reaches SQLite."""
    await _seed(db)
    base = {"logic": "ALL", "conditions": [], "sort": {"field": "title", "direction": "asc"}}
    asc = [row["provider_item_id"] for row in await _execute(db, base, "alice")]
    desc_rules = {
        "logic": "ALL",
        "conditions": [],
        "sort": {"field": "title", "direction": "desc"},
    }
    desc = [row["provider_item_id"] for row in await _execute(db, desc_rules, "alice")]
    assert asc == ["s1", "s2", "s4", "s5", "s3"]
    assert desc == list(reversed(asc))


async def test_count_matches_items_membership_regardless_of_limit(db):
    """Criterion 10 (D7 track_count): compile_count is the full membership count."""
    await _seed(db)
    rules = {
        "logic": "ANY",
        "conditions": [
            {"field": "artist", "op": "=", "value": "Nova"},
            {"field": "album", "op": "=", "value": "Third"},
        ],
        "limit": 1,
        "sort": {"field": "title", "direction": "asc"},
    }
    rows = await _execute(db, rules, "alice")
    assert len(rows) == 1
    assert await _count(db, rules, "alice") == 3


@pytest.mark.parametrize("direction", ["asc", "desc"])
async def test_limit_with_rating_sort_is_deterministic(db, direction):
    """Criterion 10: the join-gated sort is stable across executions (empty catalog edge)."""
    await _seed(db)
    rules = {
        "logic": "ANY",
        "conditions": [{"field": "title", "op": "=", "value": "Delta"}],
        "limit": 1,
        "sort": {"field": "rating", "direction": direction},
    }
    first = await _execute(db, rules, "bob")
    second = await _execute(db, rules, "bob")
    assert first == second
    assert [row["provider_item_id"] for row in first] == ["s4"]
