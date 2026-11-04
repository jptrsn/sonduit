"""Playback plan builder + session seam, DB level (unit-02, criteria 1-6).

Exercises `app.playback.build_plan` directly on the temp-file `db` fixture:
stored-position order, the uri/next_hint composition, the frozen PlanItem
field set, smart membership equality against `get_items` (the frozen
compiler — no rule logic duplicated here), owner scoping, the track_id pin,
the un-indexed (provider, item_id) selector (one `music/item_by_uri` call,
criterion 4), the zero-write invariant (invariant 2) asserted at the DB, and
step 3's `start_playback` seam (selector ValueError shapes; play indexes
nothing — invariant 2/D8.7).

Unit 03 (D4) extends the un-indexed selector with the provider-priority
re-rank: the pin/playlist no-touch cases (criteria 5/6), the frozen dedup
key called directly, and the pinned exclude-branch fix.
"""

import httpx
import pytest

import app.playback.plan as plan_module
from app.api.playback import PlanItem
from app.db import (
    PlaylistNotFound,
    add_items,
    create_playlist,
    find_sibling_tracks,
    get_items,
    get_or_insert_track,
    now_utc,
    replace_priority,
    set_user_rating,
)
from app.ma.client import MusicAssistantClient
from app.ma.config import MAConfig
from app.playback import build_plan, start_playback
from app.playback.plan import CandidateNotFound, compose_uri
from tests.ma_fixtures import (
    BASE,
    KITCHEN,
    LOCAL,
    MB_LOCAL_RECORDING,
    MB_RECORDING,
    PROXY_ALBUM,
    SPOTIFY,
    TOKEN,
    MockMA,
)

PLAN_ITEM_KEYS = {
    "track",
    "provider",
    "provider_item_id",
    "stream_url",
    "duration",
    "artwork_url",
    "next_hint",
    "title",
    "artist",
    "album",
    "uri",
    "queue_item_id",
}


def _item(key: str, title: str | None = None, **extra) -> dict:
    payload = {"provider": "local", "provider_item_id": key, "title": title or f"Track {key}"}
    payload.update(extra)
    return payload


async def _seed_static(db, user: str = "test-user", name: str = "PL"):
    meta = await create_playlist(db, user, name)
    await add_items(
        db,
        user,
        meta["id"],
        [
            _item(
                "a",
                "Alpha",
                artist="Nova",
                album="Orbit",
                duration=100,
                artwork_url="http://a/1.png",
            ),
            _item("b", "Beta", artist="Kite", duration=200),
            _item("c", "Gamma"),
        ],
    )
    return meta


async def _snapshot(db, table: str) -> list[dict]:
    return await db.query(f"SELECT * FROM {table} ORDER BY rowid")


# ------------------------------------------------------- static playlist path


async def test_static_plan_order_fields_and_chain(db):
    """Criterion 1: stored-position order, §6.3 names, uri, next_hint chain."""
    meta = await _seed_static(db)
    plan = await build_plan(db, "test-user", playlist_id=meta["id"])

    assert plan.selector == "playlist_id"
    assert plan.playlist == {"id": meta["id"], "name": "PL", "is_smart": False}
    assert plan.generated_at  # non-empty stamp from now_utc()
    assert [i["provider_item_id"] for i in plan.items] == ["a", "b", "c"]

    first, second, third = plan.items
    for item in plan.items:
        assert set(item) == PLAN_ITEM_KEYS
        assert item["stream_url"] is None  # D1/D3: always null in plan-only
        assert item["queue_item_id"] is None
        assert item["uri"] == f"local://track/{item['provider_item_id']}"
    assert first["next_hint"] == {
        "provider": "local",
        "provider_item_id": "b",
        "uri": "local://track/b",
    }
    assert second["next_hint"] == {
        "provider": "local",
        "provider_item_id": "c",
        "uri": "local://track/c",
    }
    assert third["next_hint"] is None  # null on the last entry (D3)

    assert (first["title"], first["artist"], first["album"]) == ("Alpha", "Nova", "Orbit")
    assert (first["duration"], first["artwork_url"]) == (100, "http://a/1.png")
    assert (second["duration"], second["artwork_url"]) == (200, None)

    # `track` is the DB row object (the playlist-item row get_items returns).
    rows = await get_items(db, "test-user", meta)
    assert [i["track"] for i in plan.items] == rows


async def test_plan_duration_casts_float_member_to_int(db):
    # PR #29 review round 1 (same class as the Subsonic (c) adjudication):
    # PlanItem.duration is frozen int | None, so a REAL (MA-float) member
    # ValidationError'd every plan endpoint to a 500. ONE int() at the
    # _item_from_row projection, truncation like _child/_playlist; the
    # `track` row stays verbatim (frozen D6) -- the faithful DB row is
    # pinned on both sides.
    meta = await create_playlist(db, "test-user", "FLOATS")
    await add_items(db, "test-user", meta["id"], [_item("f1", "Half", duration=61.5)])
    rows = await get_items(db, "test-user", meta)
    assert rows[0]["duration"] == 61.5  # DB stays faithful (trigger-(a))
    plan = await build_plan(db, "test-user", playlist_id=meta["id"])
    assert plan.items[0]["duration"] == 61 and isinstance(plan.items[0]["duration"], int)
    assert plan.items[0]["track"]["duration"] == 61.5  # row verbatim
    PlanItem(**plan.items[0])  # the frozen response model accepts it (was a 500)


async def test_smart_plan_order_equals_get_items(db):
    """Criterion 2: plan order == the frozen compiler's result (get_items)."""
    rows = {}
    for key, title, plays in [("s1", "Alpha", 5), ("s2", "Beta", 0), ("s3", "Gamma", 2)]:
        row, _ = await get_or_insert_track(db, "local", key, {"title": title, "artist": "Nova"})
        rows[key] = row["id"]
        await db.execute("UPDATE tracks SET play_count = ? WHERE id = ?", (plays, row["id"]))
    await set_user_rating(db, rows["s1"], "test-user", 90)
    await set_user_rating(db, rows["s2"], "test-user", 10)

    meta = await create_playlist(
        db,
        "test-user",
        "Smart",
        is_smart=True,
        rules={
            "logic": "ALL",
            "conditions": [{"field": "rating", "op": ">=", "value": 50}],
            "limit": 2,
            "sort": {"field": "rating", "direction": "desc"},
        },
    )
    plan = await build_plan(db, "test-user", playlist_id=meta["id"])

    # Equality against get_items directly — the compiler is the single source.
    assert [i["provider_item_id"] for i in plan.items] == [
        i["provider_item_id"] for i in await get_items(db, "test-user", meta)
    ]
    assert [i["provider_item_id"] for i in plan.items] == ["s1"]
    assert plan.playlist == {"id": meta["id"], "name": "Smart", "is_smart": True}


async def test_empty_playlist_plan_is_empty_items_not_error(db):
    meta = await create_playlist(db, "test-user", "Empty")
    plan = await build_plan(db, "test-user", playlist_id=meta["id"])
    assert plan.items == []


# ------------------------------------------------------------ ownership/404s


async def test_missing_or_foreign_playlist_raises_playlist_not_found(db):
    """Criterion 3 (builder half): app.db.PlaylistNotFound for missing/foreign."""
    meta = await create_playlist(db, "alice", "Mine")
    with pytest.raises(PlaylistNotFound):
        await build_plan(db, "bob", playlist_id=meta["id"])
    with pytest.raises(PlaylistNotFound):
        await build_plan(db, "alice", playlist_id=999999)


# -------------------------------------------------------------- track_id pin


async def test_track_id_pin_preserves_provider_and_row(db):
    """Criterion 4 (builder half): pins exactly that row, provider preserved."""
    await _seed_static(db)
    row, _ = await get_or_insert_track(
        db, "spotify", "T9", {"title": "Pinned", "artist": "DJ", "duration": 300}
    )
    plan = await build_plan(db, "test-user", track_id=row["id"])

    assert plan is not None
    assert plan.selector == "track_id"
    assert plan.playlist is None  # non-playlist selectors (D6)
    (item,) = plan.items
    assert item["provider"] == "spotify"  # provider preserved
    assert item["provider_item_id"] == "T9"
    assert item["uri"] == "spotify://track/T9"
    assert item["track"] == row  # the tracks row object
    assert item["next_hint"] is None  # single entry == last entry
    assert set(item) == PLAN_ITEM_KEYS


async def test_track_id_missing_returns_not_found_signal(db):
    """Criterion 4 (builder half): no row -> the signal the router 404s."""
    assert await build_plan(db, "test-user", track_id=999999) is None


# ------------------------------------------------------------ zero-write (2)


async def test_plan_gets_never_write(db):
    """Criterion 5: seeded rows byte-identical before/after both builder paths."""
    meta = await _seed_static(db)
    row, _ = await get_or_insert_track(db, "spotify", "T9", {"title": "Pinned"})
    await set_user_rating(db, row["id"], "test-user", 60)

    before = {
        "tracks": await _snapshot(db, "tracks"),
        "playlist_items": await _snapshot(db, "playlist_items"),
        "user_ratings": await _snapshot(db, "user_ratings"),
    }

    assert (await build_plan(db, "test-user", playlist_id=meta["id"])).items
    assert (await build_plan(db, "test-user", track_id=row["id"])).items
    await build_plan(db, "test-user", track_id=999999)  # not-found path too

    after = {
        "tracks": await _snapshot(db, "tracks"),
        "playlist_items": await _snapshot(db, "playlist_items"),
        "user_ratings": await _snapshot(db, "user_ratings"),
    }
    assert after == before  # invariant 2: plan GETs never touch tracks


async def test_no_selector_raises_value_error(db):
    with pytest.raises(ValueError, match="selector"):
        await build_plan(db, "test-user")


# ------------------------------------------------- un-indexed (provider, item_id)


def _ma_calls(mock: MockMA) -> list[str]:
    """Commands in the mock's request log (call-count assertions, criterion 4)."""
    return [body.get("command") for _, body in mock.requests]


async def test_unindexed_selector_projects_with_exactly_one_ma_call(db):
    """Criterion 4: track null, enriched fields, ONE music/item_by_uri call."""
    mock = MockMA()
    plan = await build_plan(db, "test-user", ma=mock.client(), provider=SPOTIFY, item_id="T1")

    assert plan.selector == "provider_item_id"
    assert plan.playlist is None
    assert plan.generated_at
    (item,) = plan.items
    assert set(item) == PLAN_ITEM_KEYS
    assert item["track"] is None  # un-indexed candidate (D6)
    assert item["provider"] == SPOTIFY  # preserved as given
    assert item["provider_item_id"] == "T1"
    assert item["uri"] == compose_uri(SPOTIFY, "T1")
    assert item["stream_url"] is None
    assert item["queue_item_id"] is None
    assert item["next_hint"] is None  # single item == last entry (D3)
    assert item["title"] == "Get Lucky"
    assert item["artist"] == "Daft Punk"
    assert item["album"] == "Random Access Memories"
    assert item["duration"] == 369
    # Fixture reality: the track has no images of its own, so the resolver
    # (normalize.artwork_url — the shared resolver, invariant 8) falls back to the album image's
    # injected imageproxy id.
    assert item["artwork_url"] == f"{BASE}/imageproxy/{PROXY_ALBUM}"
    # Exactly one music/item_by_uri and nothing else on this path.
    assert _ma_calls(mock) == ["music/item_by_uri"]


async def test_unindexed_selector_ma_not_found_raises_candidate_not_found(db):
    """Criterion 4: MA 404 (client -> None) becomes CandidateNotFound."""
    mock = MockMA()
    with pytest.raises(CandidateNotFound, match="spotify--s://track/NOPE"):
        await build_plan(db, "test-user", ma=mock.client(), provider=SPOTIFY, item_id="NOPE")
    assert _ma_calls(mock) == ["music/item_by_uri"]  # one lookup, then the raise


async def test_unindexed_selector_requires_ma(db):
    """The provider+item_id form cannot run without the client (D2)."""
    with pytest.raises(ValueError, match="ma required"):
        await build_plan(db, "test-user", provider="local", item_id="x")


async def test_unindexed_selector_half_pair_raises_value_error(db):
    """Router 422s the half-pair; the builder still refuses it directly."""
    mock = MockMA()
    with pytest.raises(ValueError, match="together"):
        await build_plan(db, "test-user", ma=mock.client(), provider="local")
    assert _ma_calls(mock) == []


async def test_unindexed_selector_empty_name_item_reads_as_nulls(db):
    """Spec "empty-name items": name "" -> title None, still a built plan."""

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "item_id": "E1",
                "provider": SPOTIFY,
                "name": "",
                "media_type": "track",
                "artists": [],
                "album": None,
                "metadata": {"images": []},
            },
        )

    ma = MusicAssistantClient(
        MAConfig(base_url=BASE, access_token=TOKEN), transport=httpx.MockTransport(handler)
    )
    try:
        plan = await build_plan(db, "test-user", ma=ma, provider=SPOTIFY, item_id="E1")
    finally:
        await ma.aclose()
    (item,) = plan.items
    assert (item["title"], item["artist"], item["album"]) == (None, None, None)
    assert item["duration"] is None  # missing -> null, never a 500
    assert item["artwork_url"] is None
    assert item["uri"] == compose_uri(SPOTIFY, "E1")


async def test_unindexed_plan_writes_nothing(db):
    """Criterion 5: the un-indexed selector leaves zero new rows (invariant 2)."""
    await _seed_static(db)
    row, _ = await get_or_insert_track(db, "local", "z", {"title": "Rated"})
    await set_user_rating(db, row["id"], "test-user", 70)
    before = {
        table: await _snapshot(db, table) for table in ("tracks", "playlist_items", "user_ratings")
    }
    count_before = (await db.query("SELECT COUNT(*) AS n FROM tracks"))[0]["n"]

    # SPOTIFY/T1 is absent from tracks: the plan must resolve it without
    # inserting it (lazy insertion is the telemetry trigger's job, D8.7).
    plan = await build_plan(db, "test-user", ma=MockMA().client(), provider=SPOTIFY, item_id="T1")
    assert plan.items and plan.items[0]["track"] is None

    after = {
        table: await _snapshot(db, table) for table in ("tracks", "playlist_items", "user_ratings")
    }
    assert after == before  # byte-identical seeded rows
    assert (await db.query("SELECT COUNT(*) AS n FROM tracks"))[0]["n"] == count_before


# ------------------------------------------- provider-priority re-rank (U3, D4)


# The mock answers music/item_by_uri for spotify--s://track/T1 with
# SPOTIFY_TRACK, whose recording id is MB_RECORDING — the sibling row below
# shares exactly that fixture-derived anchor (never a hardcoded MB id).
LOCAL_SIBLING = {
    "title": "Get Lucky (24/96)",
    "artist": "Daft Punk",
    "album": "Random Access Memories",
    "duration": 372,
    "artwork_url": "http://local/art.png",
    "mb_track_id": MB_RECORDING,
}


async def _seed_local_sibling(db) -> dict:
    row, _ = await get_or_insert_track(db, LOCAL, "loc-1", dict(LOCAL_SIBLING))
    return row


async def _candidate_item(db, user: str = "test-user", mock: MockMA | None = None):
    """build_plan on the un-indexed SPOTIFY/T1 candidate (the URI MockMA answers)."""
    mock = mock or MockMA()
    plan = await build_plan(db, user, ma=mock.client(), provider=SPOTIFY, item_id="T1")
    (item,) = plan.items
    return plan, item, mock


async def test_rerank_pins_preferred_in_scope_sibling(db):
    """Criterion 5 (D4): the preferred in-scope sibling wins, row-side fields,
    track still null, and STILL exactly one music/item_by_uri call."""
    await _seed_local_sibling(db)
    await replace_priority(
        db,
        "test-user",
        [{"provider_id": LOCAL, "priority": 0}, {"provider_id": SPOTIFY, "priority": 1}],
    )
    before = {
        table: await _snapshot(db, table) for table in ("tracks", "playlist_items", "user_ratings")
    }
    mock = MockMA()
    plan, item, _ = await _candidate_item(db, mock=mock)
    after = {
        table: await _snapshot(db, table) for table in ("tracks", "playlist_items", "user_ratings")
    }

    assert plan.selector == "provider_item_id"  # selector echo unchanged (D6)
    assert plan.playlist is None
    assert set(item) == PLAN_ITEM_KEYS
    assert item["provider"] == LOCAL
    assert item["provider_item_id"] == "loc-1"
    assert item["uri"] == compose_uri(LOCAL, "loc-1")  # recomposed from the sibling
    assert item["track"] is None  # criterion 5: not a pin, still the candidate's source
    assert item["stream_url"] is None
    assert item["next_hint"] is None
    assert item["queue_item_id"] is None
    assert item["title"] == LOCAL_SIBLING["title"]  # metadata from the ROW, not the raw
    assert item["album"] == LOCAL_SIBLING["album"]
    assert item["duration"] == 372
    assert item["artwork_url"] == "http://local/art.png"
    # Call-count contract: re-rank adds NO MA call — one lookup, zero others.
    assert _ma_calls(mock) == ["music/item_by_uri"]
    # Per-user (invariants 6/7): another user's plan is not re-ranked.
    other_plan, other_item, _ = await _candidate_item(db, user="other-user")
    assert other_item["provider"] == SPOTIFY
    assert other_plan.items[0]["track"] is None
    assert after == before  # invariant 2: re-rank never writes — candidate stays un-indexed


async def test_rerank_no_priority_rows_keeps_candidate(db):
    """No-rerank (a): a user with no rows is unaffected — candidate as given
    (fast path: the builder returns before any sibling/scope SQL)."""
    await _seed_local_sibling(db)
    _, item, mock = await _candidate_item(db)
    assert item["provider"] == SPOTIFY
    assert item["provider_item_id"] == "T1"
    assert item["uri"] == compose_uri(SPOTIFY, "T1")
    assert item["title"] == "Get Lucky"  # the raw projection, not the sibling row's
    assert _ma_calls(mock) == ["music/item_by_uri"]


async def test_rerank_candidate_preferred_or_tied_keeps_candidate(db):
    """No-rerank (b): candidate 0 < sibling 1 → as given; equal numbers →
    candidate kept (the sibling wins only STRICTLY lower)."""
    await _seed_local_sibling(db)
    await replace_priority(
        db,
        "test-user",
        [{"provider_id": SPOTIFY, "priority": 0}, {"provider_id": LOCAL, "priority": 1}],
    )
    _, item, _ = await _candidate_item(db)
    assert item["provider"] == SPOTIFY
    assert item["title"] == "Get Lucky"

    await replace_priority(
        db,
        "test-user",
        [{"provider_id": SPOTIFY, "priority": 1}, {"provider_id": LOCAL, "priority": 1}],
    )
    _, tied, _ = await _candidate_item(db)
    assert tied["provider"] == SPOTIFY  # equal numbers keep the candidate


async def test_rerank_without_sibling_keeps_candidate(db):
    """No-rerank (c): priorities exist, but no row matches the dedup key."""
    await get_or_insert_track(
        db,
        LOCAL,
        "unrelated",
        {"title": "Something Else", "artist": "Nobody", "mb_track_id": MB_LOCAL_RECORDING},
    )
    await replace_priority(
        db,
        "test-user",
        [{"provider_id": LOCAL, "priority": 0}, {"provider_id": SPOTIFY, "priority": 1}],
    )
    _, item, _ = await _candidate_item(db)
    assert item["provider"] == SPOTIFY
    assert item["title"] == "Get Lucky"


async def test_rerank_out_of_scope_sibling_never_wins(db):
    """No-rerank (d), invariant 19: a disabled provider_config row keeps the
    sibling out of scope even though the priority list favours it."""
    await _seed_local_sibling(db)
    await db.execute(
        "INSERT INTO provider_config (provider_id, enabled, updated_at) VALUES (?, 0, ?)",
        (LOCAL, now_utc()),
    )
    await replace_priority(
        db,
        "test-user",
        [{"provider_id": LOCAL, "priority": 0}, {"provider_id": SPOTIFY, "priority": 1}],
    )
    _, item, _ = await _candidate_item(db)
    assert item["provider"] == SPOTIFY
    assert item["title"] == "Get Lucky"


async def test_track_id_selector_never_reranks(db):
    """No-rerank (e), criterion 6: a pin is honored even with a preferred
    sibling sharing its mb id; the plan is identical with and without rows."""
    pinned, _ = await get_or_insert_track(
        db, SPOTIFY, "T9", {"title": "Pinned", "artist": "Nova", "mb_track_id": "mb-pin-1"}
    )
    await get_or_insert_track(
        db, LOCAL, "loc-1", {"title": "Pinned", "artist": "Nova", "mb_track_id": "mb-pin-1"}
    )
    before = await build_plan(db, "test-user", track_id=pinned["id"])
    await replace_priority(
        db,
        "test-user",
        [{"provider_id": LOCAL, "priority": 0}, {"provider_id": SPOTIFY, "priority": 1}],
    )
    after = await build_plan(db, "test-user", track_id=pinned["id"])

    assert after.items == before.items  # byte-for-byte, rows included
    assert after.selector == before.selector == "track_id"
    assert after.playlist == before.playlist is None
    (item,) = after.items
    assert item["provider"] == SPOTIFY  # pin honored, provider preserved
    assert item["provider_item_id"] == "T9"
    assert item["track"] == pinned


async def test_playlist_plans_byte_identical_with_and_without_priorities(db):
    """No-rerank (f), criterion 6: static AND smart plans, full-items compare,
    unaffected by the user's priority rows (even matching ones)."""
    static_meta = await _seed_static(db)  # "local" rows incl. Alpha/Nova/Orbit/100
    matching, _ = await get_or_insert_track(
        db, LOCAL, "loc-1", {"title": "Alpha", "artist": "Nova", "album": "Orbit", "duration": 100}
    )
    row, _ = await get_or_insert_track(db, "local", "s1", {"title": "Alpha", "artist": "Nova"})
    await set_user_rating(db, row["id"], "test-user", 90)
    smart_meta = await create_playlist(
        db,
        "test-user",
        "Smart",
        is_smart=True,
        rules={
            "logic": "ALL",
            "conditions": [{"field": "rating", "op": ">=", "value": 50}],
            "sort": {"field": "rating", "direction": "desc"},
        },
    )

    def _frozen(plan):
        return {"selector": plan.selector, "playlist": plan.playlist, "items": plan.items}

    before = [
        _frozen(await build_plan(db, "test-user", playlist_id=meta["id"]))
        for meta in (static_meta, smart_meta)
    ]
    await replace_priority(
        db,
        "test-user",
        [{"provider_id": LOCAL, "priority": 0}, {"provider_id": "local", "priority": 1}],
    )
    after = [
        _frozen(await build_plan(db, "test-user", playlist_id=meta["id"]))
        for meta in (static_meta, smart_meta)
    ]

    assert after == before  # full items compare, playlist rows included
    assert matching["provider_item_id"] == "loc-1"  # the bait row exists, was never used


async def test_rerank_hook_unreachable_from_pin_and_playlist_branches(db, monkeypatch):
    """Criterion 6 structural half: the hook sits in the un-indexed branch
    only — playlist and track_id builds must not touch it."""

    async def boom(*args, **kwargs):
        raise AssertionError("re-rank hook reached outside the un-indexed branch")

    monkeypatch.setattr(plan_module, "_rerank_candidate", boom)
    meta = await _seed_static(db)
    row, _ = await get_or_insert_track(db, "spotify", "T9", {"title": "Pinned"})
    assert (await build_plan(db, "test-user", playlist_id=meta["id"])).items
    assert (await build_plan(db, "test-user", track_id=row["id"])).items


# -------------------------------------------- dedup key (frozen, unit-03 D4)


def _pseudo(**overrides) -> dict:
    """Candidate pseudo-row for direct find_sibling_tracks calls (no id key)."""
    base = {"title": "Alpha", "artist": "Nova", "album": "Orbit", "duration": 100}
    base.update(overrides)
    return base


async def test_dedup_key_mb_match_wins_across_differing_metadata(db):
    """mb branch: same mb_track_id is enough despite every text field and the
    duration differing."""
    await get_or_insert_track(
        db,
        LOCAL,
        "mb1",
        {
            "title": "Totally Different",
            "artist": "Other",
            "album": "Elsewhere",
            "duration": 999,
            "mb_track_id": "mb-x",
        },
    )
    found = await find_sibling_tracks(db, _pseudo(mb_track_id="mb-x"))
    assert [r["provider_item_id"] for r in found] == ["mb1"]


async def test_dedup_key_fallback_matches_case_and_whitespace_variants(db):
    """Fallback branch: lower(trim()) per column + duration within the bucket."""
    await get_or_insert_track(
        db,
        LOCAL,
        "v1",
        {"title": "  ALPHA ", "artist": "Nova ", "album": "orbit", "duration": 100},
    )
    found = await find_sibling_tracks(db, _pseudo(title="alpha", artist=" nova", duration=105))
    assert [r["provider_item_id"] for r in found] == ["v1"]


async def test_dedup_key_fallback_rejects_plus_six_seconds(db):
    await get_or_insert_track(
        db, LOCAL, "v1", {"title": "Alpha", "artist": "Nova", "album": "Orbit", "duration": 100}
    )
    assert await find_sibling_tracks(db, _pseudo(duration=106)) == []


async def test_dedup_key_fallback_rejects_differing_artist(db):
    await get_or_insert_track(
        db, LOCAL, "v1", {"title": "Alpha", "artist": "Nova", "album": "Orbit", "duration": 100}
    )
    assert await find_sibling_tracks(db, _pseudo(artist="Other")) == []


async def test_dedup_key_null_duration_matches_only_null(db):
    await get_or_insert_track(
        db, LOCAL, "n1", {"title": "Alpha", "artist": "Nova", "album": "Orbit"}
    )
    assert await find_sibling_tracks(db, _pseudo(duration=100)) == []  # NULL vs value
    found = await find_sibling_tracks(db, _pseudo(duration=None))  # NULL vs NULL
    assert [r["provider_item_id"] for r in found] == ["n1"]


async def test_find_sibling_tracks_excludes_a_real_rows_own_id(db):
    """Orchestrator-found defect (now pinned): the exclude branch built
    `WHERE t.id != :exclude ((...)` — missing AND, an OperationalError.
    A real row excludes itself; the same-key pseudo-row (no id) includes it."""
    row, _ = await get_or_insert_track(
        db,
        LOCAL,
        "e1",
        {"title": "Alpha", "artist": "Nova", "album": "Orbit", "duration": 100},
    )
    await get_or_insert_track(
        db, SPOTIFY, "e2", {"title": "Alpha", "artist": "Nova", "album": "Orbit", "duration": 100}
    )
    mine = await find_sibling_tracks(db, dict(row))
    assert [r["provider_item_id"] for r in mine] == ["e2"], "the row excludes its own id"
    pseudo = {k: row[k] for k in ("title", "artist", "album", "duration")}
    unexcluded = await find_sibling_tracks(db, pseudo)
    assert [r["provider_item_id"] for r in unexcluded] == ["e1", "e2"], (
        "a pseudo-row excludes nothing; provider asc order"
    )


# ------------------------------------------------- session seam (step 3, D6)


async def test_start_playback_rejects_invalid_selector_shapes(db):
    """Frozen contract: the selector dict is exactly one form, else ValueError
    — refused before any MA call (intent 7's reuse contract, D6)."""
    mock = MockMA()
    ma = mock.client()
    with pytest.raises(ValueError, match="selector"):
        await start_playback(db, ma, "test-user", {}, KITCHEN)
    with pytest.raises(ValueError, match="selector"):
        await start_playback(db, ma, "test-user", {"playlist_id": 1, "track_id": 2}, KITCHEN)
    with pytest.raises(ValueError, match="selector"):
        await start_playback(db, ma, "test-user", {"provider": "local"}, KITCHEN)
    assert _ma_calls(mock) == []


async def test_start_playback_writes_nothing(db):
    """Invariant 2 at the play seam: start_playback indexes NOTHING (tracked
    plays index via the telemetry (c)-trigger, never inline — D8.7)."""
    meta = await _seed_static(db)
    before = {
        table: await _snapshot(db, table) for table in ("tracks", "playlist_items", "user_ratings")
    }

    plan, queue = await start_playback(
        db, MockMA().client(), "test-user", {"playlist_id": meta["id"]}, KITCHEN
    )
    assert [i["queue_item_id"] for i in plan.items] == ["qi-1", "qi-2", "qi-3"]
    assert plan.items[0]["next_hint"]["queue_item_id"] == "qi-2"
    assert plan.items[-1]["next_hint"] is None
    assert queue == {"queue_id": KITCHEN, "state": "playing", "current_index": 0}

    after = {
        table: await _snapshot(db, table) for table in ("tracks", "playlist_items", "user_ratings")
    }
    assert after == before
