"""Unit 04 step 2: MirrorCoordinator reconcile (frozen contract, coordinator half).

Observables per invariant 23: MockMA's command log (``mock.requests``) and
its in-memory builtin-playlist store (``mock.playlists``) — plus the
sonduit DB as a byte-compare (invariant 2: the mirror writes nothing).
Seeding goes through the playlist API (intent 3 patterns, per-user
``X-Remote-User-Id``); ``sync_once()`` is driven directly with the app's
``Database`` and a separate ``MockMA().client()``.
"""

import asyncio
import time
from typing import Any

import pytest

from app.db import set_user_rating
from app.db.playlists import get_items, list_all_user_ids, list_playlists
from app.ma.client import MAAPIError, MAError
from app.media_source import mirror as mirror_module
from app.media_source.mirror import (
    MARKER_PREFIX,
    MirrorCoordinator,
    MirrorError,
    marker_for,
    parse_marker,
    sanitize,
)
from tests.ma_fixtures import LOCAL, SPOTIFY, MockMA

ALICE = {"X-Remote-User-Id": "alice"}
BOB = {"X-Remote-User-Id": "bob"}


# --------------------------------------------------------------------- helpers


def _track(item_id: str, title: str, provider: str = LOCAL) -> dict[str, Any]:
    return {"provider": provider, "provider_item_id": item_id, "title": title}


def _create(client: Any, headers: dict[str, str], **payload: Any) -> dict[str, Any]:
    response = client.post("/api/playlists", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _uris(rows: list[dict]) -> list[str]:
    """The fact-11 URI form the mirror must send (intent-5 fixture form)."""
    return [f"{row['provider']}://track/{row['provider_item_id']}" for row in rows]


def _command_args(mock: MockMA, command: str) -> list[dict]:
    return [body["args"] for _, body in mock.requests if body["command"] == command]


def _command_names(mock: MockMA, since: int = 0) -> list[str]:
    return [body["command"] for _, body in mock.requests[since:]]


def _is_safe_name(name: str) -> bool:
    """Local re-implementation of MA's is_safe_name (fact 12,
    helpers/security.py:33-35 @2.10.6): no '/', no '\\', no '..'."""
    return "/" not in name and "\\" not in name and ".." not in name


async def _expected(client: Any) -> dict[str, list[str]]:
    """Desired marker -> ordered URIs, computed through the same compiler
    the plan uses (get_items), exactly as the coordinator enumerates."""
    db = client.app.state.db
    expected: dict[str, list[str]] = {}
    for user_id in await list_all_user_ids(db):
        for meta in await list_playlists(db, user_id):
            rows = await get_items(db, user_id, meta)
            expected[marker_for(meta["name"], meta["id"])] = _uris(rows)
    return expected


def _seed_mixed(client: Any) -> None:
    """Statics (seed-ordered) + a smart playlist across two users."""
    _create(
        client,
        ALICE,
        name="Road Trip",
        items=[_track("t1", "Song One"), _track("t2", "Song Two", SPOTIFY)],
    )
    _create(
        client,
        ALICE,
        name="Smart Picks",
        is_smart=True,
        rules={
            "logic": "ALL",
            "conditions": [{"field": "title", "op": "contains", "value": "Song"}],
        },
    )
    _create(client, BOB, name="Workout", items=[_track("t3", "Gains")])


@pytest.fixture()
async def ma():
    mock = MockMA()
    client = mock.client()
    yield mock, client
    await client.aclose()


@pytest.fixture()
def coordinator(client: Any, ma):
    mock, ma_client = ma
    return MirrorCoordinator(client.app.state.db, ma_client), mock


# ------------------------------------------------------- criterion 1: convergence


async def test_sync_converges_store_to_desired(client, coordinator):
    """U4 criterion 1: exactly one marker per sonduit playlist; static URIs
    byte-equal to seed order, smart membership == a direct get_items call
    (facts 9/11)."""
    coord, mock = coordinator
    _seed_mixed(client)

    await coord.sync_once()

    expected = await _expected(client)
    assert len(expected) == 3
    names = [playlist["name"] for playlist in mock.playlists.values()]
    assert sorted(names) == sorted(expected)  # exactly one per playlist
    for playlist in mock.playlists.values():
        assert playlist["uris"] == expected[playlist["name"]]
        assert playlist["provider"] == "builtin"
    # Seed order pinned for the statics, marker form pinned verbatim.
    road_trip = next(p for p in mock.playlists.values() if "Road Trip" in p["name"])
    assert road_trip["uris"] == [f"{LOCAL}://track/t1", f"{SPOTIFY}://track/t2"]
    assert road_trip["name"].startswith(MARKER_PREFIX)
    assert road_trip["name"].endswith("· #1")


# ---------------------------------------------------------- criterion 2: idempotence


async def test_second_sync_issues_only_reads(client, coordinator):
    """U4 criterion 2 (D5): a second sync_once() with no changes writes
    zero commands — the log holds only reads (the listing + the per-
    playlist playlist_tracks membership read; the orchestrator added the
    stateless read because library_items carries no URIs, fact 11)."""
    coord, mock = coordinator
    _seed_mixed(client)
    await coord.sync_once()

    mark = len(mock.requests)
    summary = await coord.sync_once()

    assert set(_command_names(mock, mark)) == {
        "music/playlists/library_items",
        "music/playlists/playlist_tracks",
    }
    # Zero WRITE commands (the criterion's literal demand).
    assert [
        name
        for name in _command_names(mock, mark)
        if name
        in {
            "music/playlists/create_playlist",
            "music/playlists/add_playlist_tracks",
            "music/playlists/remove",
            "tasks/get",
        }
    ] == []
    assert summary["created"] == [] and summary["recreated"] == []
    assert summary["removed"] == [] and summary["failed"] == []
    assert summary["unchanged"] == [1, 2, 3]  # the seed order (fresh DB ids)


async def test_cold_process_reconcile_writes_nothing(client, coordinator):
    """A fresh coordinator (new process, no state) reconciling an
    already-mirrored MA store still issues ZERO write commands: the
    'untouched' decision comes from the stateless playlist_tracks read,
    not a memoized cache -- startup sync (D5's trigger) must not rewrite
    every playlist on every boot."""
    coord, mock = coordinator
    _seed_mixed(client)
    await coord.sync_once()

    from app.media_source.mirror import MirrorCoordinator

    cold = MirrorCoordinator(coord._db, mock.client())
    mark = len(mock.requests)
    summary = await cold.sync_once()

    assert [
        name
        for name in _command_names(mock, mark)
        if name
        in {
            "music/playlists/create_playlist",
            "music/playlists/add_playlist_tracks",
            "music/playlists/remove",
            "tasks/get",
        }
    ] == []
    assert summary["unchanged"] == [1, 2, 3]
    assert summary["created"] == [] and summary["recreated"] == []


# --------------------------------------------------------------- criterion 3: drift


async def test_rename_recreates_and_preserves_membership(client, coordinator):
    coord, mock = coordinator
    meta = _create(client, ALICE, name="Old Name", items=[_track("t1", "One")])
    await coord.sync_once()
    (old_item_id,) = list(mock.playlists)
    old_uris = mock.playlists[old_item_id]["uris"]

    response = client.patch(
        f"/api/playlists/{meta['id']}", json={"name": "New Name"}, headers=ALICE
    )
    assert response.status_code == 200
    summary = await coord.sync_once()

    assert summary["recreated"] == [meta["id"]]
    assert summary["created"] == [] and summary["failed"] == []
    assert old_item_id not in mock.playlists  # the drifted item was removed
    new_marker = marker_for("New Name", meta["id"])
    matches = [p for p in mock.playlists.values() if p["name"] == new_marker]
    assert len(matches) == 1
    assert matches[0]["uris"] == old_uris  # membership preserved across the rename
    assert _command_args(mock, "music/playlists/remove")[-1] == {"item_id": old_item_id}


async def test_membership_drift_recreates(client, coordinator):
    coord, mock = coordinator
    meta = _create(client, ALICE, name="Static", items=[_track("t1", "One")])
    await coord.sync_once()
    (item_id,) = list(mock.playlists)

    added = client.post(
        f"/api/playlists/{meta['id']}/items",
        json={"items": [_track("t2", "Two")]},
        headers=ALICE,
    )
    assert added.status_code == 200
    summary = await coord.sync_once()

    assert summary["recreated"] == [meta["id"]]
    assert list(mock.playlists) != [item_id]  # deleted and re-created, not edited
    assert [p["name"] for p in mock.playlists.values()] == [marker_for("Static", meta["id"])]
    assert next(iter(mock.playlists.values()))["uris"] == [
        f"{LOCAL}://track/t1",
        f"{LOCAL}://track/t2",
    ]


async def test_deleted_playlists_stray_is_removed_next_sync(client, coordinator):
    coord, mock = coordinator
    meta = _create(client, ALICE, name="Doomed", items=[_track("t1", "One")])
    await coord.sync_once()
    (item_id,) = list(mock.playlists)
    assert client.delete(f"/api/playlists/{meta['id']}", headers=ALICE).status_code == 204

    summary = await coord.sync_once()

    assert summary["removed"] == [item_id]
    assert _command_args(mock, "music/playlists/remove")[-1] == {"item_id": item_id}
    assert mock.playlists == {}


# ------------------------------------------------------------- criterion 4: names


@pytest.mark.parametrize(
    "name",
    ["a/b", "c\\d", "x..y", "....", "/ \\ ..", "", "sonduit · fake · #1", "..", "a/./b"],
)
def test_sanitize_is_total_deterministic_and_safe(name: str):
    """U4 criterion 4 (fact 12): for EVERY input the sanitized name passes
    MA's is_safe_name; sanitize is idempotent; the marker round-trips its id."""
    safe = sanitize(name)
    assert _is_safe_name(safe)
    assert sanitize(safe) == safe
    assert parse_marker(marker_for(name, 42)) == 42


async def test_hostile_names_sync_as_clean_markers(client, coordinator):
    coord, mock = coordinator
    for name in ["a/b", "c\\d", "x..y"]:
        _create(client, ALICE, name=name, items=[_track(f"k{name}", "T")])

    summary = await coord.sync_once()

    assert summary["failed"] == [] and len(summary["created"]) == 3
    for playlist in mock.playlists.values():
        assert _is_safe_name(playlist["name"])
    assert sorted(p["name"] for p in mock.playlists.values()) == sorted(await _expected(client))


async def test_unsafe_create_surfaces_as_logged_failure_and_sync_continues(
    client, coordinator, monkeypatch, caplog
):
    """U4 criterion 4: a create the fixture rejects (sanitize bypassed —
    the spec's fixture-bypass path) is a logged one-line failure; the sync
    continues for the rest."""
    coord, mock = coordinator
    bad = _create(client, ALICE, name="evil..name", items=[_track("b1", "B")])
    good = _create(client, ALICE, name="Fine", items=[_track("g1", "G")])
    monkeypatch.setattr(mirror_module, "sanitize", lambda name: name)  # fixture bypass

    with caplog.at_level("WARNING", logger="app.media_source.mirror"):
        summary = await coord.sync_once()

    assert [entry["playlist_id"] for entry in summary["failed"]] == [bad["id"]]
    assert summary["created"] == [good["id"]]
    assert "400" in summary["failed"][0]["error"]
    names = [p["name"] for p in mock.playlists.values()]
    assert names == [marker_for("Fine", good["id"])]  # rejected create left nothing
    assert any("evil..name" in record.getMessage() for record in caplog.records)


def test_mirror_error_is_in_the_ma_error_family():
    assert issubclass(MirrorError, MAError)
    assert isinstance(MirrorError("x"), MAError)


async def test_defense_filter_and_stray_removal(client, coordinator):
    """Only the 'sonduit · ' namespace is touched: a foreign builtin
    playlist is never removed, a non-conforming 'sonduit · ' name is a
    stray, and a marker-named foreign-provider item is out of the
    (provider=builtin) listing and left alone."""
    coord, mock = coordinator
    _seed_mixed(client)
    mock.playlists[900] = {
        "item_id": 900,
        "name": "Keep Me",
        "provider": "builtin",
        "uri": "builtin://playlist/900",
        "uris": [],
    }
    mock.playlists[901] = {
        "item_id": 901,
        "name": "sonduit · broken marker",
        "provider": "builtin",
        "uri": "builtin://playlist/901",
        "uris": [],
    }
    mock.playlists[902] = {
        "item_id": 902,
        "name": "sonduit · foreign · #424242",
        "provider": "spotify",
        "uri": "spotify://playlist/902",
        "uris": [],
    }

    summary = await coord.sync_once()

    assert summary["failed"] == []
    assert 901 in summary["removed"]
    assert 901 not in mock.playlists
    assert 900 in mock.playlists and 902 in mock.playlists  # never touched


async def test_remove_error_is_logged_and_the_sync_continues(client, ma, monkeypatch, caplog):
    """Failure isolation: a playlist_remove error is one logged line and a
    summary entry; the remaining work still runs."""
    mock, ma_client = ma
    _seed_mixed(client)
    mock.playlists[901] = {
        "item_id": 901,
        "name": "sonduit · broken marker",
        "provider": "builtin",
        "uri": "builtin://playlist/901",
        "uris": [],
    }
    real_remove = ma_client.playlist_remove

    async def flaky_remove(db_playlist_id: int) -> None:
        if db_playlist_id == 901:
            raise MAAPIError(400, "boom", "music/playlists/remove")
        return await real_remove(db_playlist_id)

    coord = MirrorCoordinator(client.app.state.db, ma_client)
    monkeypatch.setattr(ma_client, "playlist_remove", flaky_remove)
    with caplog.at_level("WARNING", logger="app.media_source.mirror"):
        summary = await coord.sync_once()

    assert [entry["stage"] for entry in summary["failed"]] == ["remove"]
    assert [entry["marker"] for entry in summary["failed"]] == ["sonduit · broken marker"]
    assert 901 in mock.playlists  # still there — the removal failed
    assert summary["removed"] == []  # nothing else needed removing
    assert len(summary["created"]) == 3  # everything else synced
    assert any("broken marker" in record.getMessage() for record in caplog.records)


# ---------------------------------------------------------- criterion 5: task paths


async def test_task_poll_pending_to_success(client, ma):
    """Fact 9/10: with the pending→success knob (2 running polls) the
    bounded poll reaches done and the sync completes; the tasks/get
    sequence is the one the mock pins (running, running, success)."""
    _seed_mixed(client)
    slow = MockMA(task_running_polls=2)
    slow_client = slow.client()
    try:
        coord = MirrorCoordinator(client.app.state.db, slow_client)
        summary = await coord.sync_once()
    finally:
        await slow_client.aclose()

    assert summary["failed"] == [] and len(summary["created"]) == 3
    polls = [body["args"]["task_id"] for _, body in slow.requests if body["command"] == "tasks/get"]
    assert len(polls) == 9  # three tasks, each polled running, running, success
    assert {polls.count(f"task-{n}") for n in (1, 2, 3)} == {3}
    expected = await _expected(client)
    assert sorted(p["name"] for p in slow.playlists.values()) == sorted(expected)


async def test_add_task_failed_is_logged_and_other_playlists_still_sync(
    client, ma, monkeypatch, caplog
):
    """Fact 9/10: a FAILED add task raises MirrorError (MAError family)
    inside the per-playlist isolation — logged, recorded, and the other
    playlists still converge."""
    mock, ma_client = ma
    aaa = _create(client, ALICE, name="AAA", items=[_track("a1", "A")])
    zzz = _create(client, ALICE, name="ZZZ", items=[_track("z1", "Z")])
    coord = MirrorCoordinator(client.app.state.db, ma_client)
    original = ma_client.task_get

    async def flaky(task_id: str) -> dict:
        if task_id == "task-2":  # the second processed add (name order: AAA, ZZZ)
            return {"id": task_id, "status": "failed"}
        return await original(task_id)

    monkeypatch.setattr(ma_client, "task_get", flaky)
    with caplog.at_level("WARNING", logger="app.media_source.mirror"):
        summary = await coord.sync_once()

    assert summary["created"] == [aaa["id"]]
    assert [entry["playlist_id"] for entry in summary["failed"]] == [zzz["id"]]
    names = {p["name"] for p in mock.playlists.values()}
    assert marker_for("AAA", aaa["id"]) in names
    # Observed precisely: the mock appends uris synchronously, so the
    # failed playlist's create+add DID land before its task reported
    # FAILED — the log shows exactly create+add for it and no more.
    assert marker_for("ZZZ", zzz["id"]) in names
    assert _command_args(mock, "music/playlists/create_playlist") == [
        {"name": marker_for("AAA", aaa["id"])},
        {"name": marker_for("ZZZ", zzz["id"])},
    ]
    assert any("failed" in record.getMessage() for record in caplog.records)


async def test_add_task_timeout_raises_mirror_error_shape(client, ma, monkeypatch):
    """Timeout arm of the poll loop: MirrorError (an MAError subclass) is
    raised — logged as a per-playlist failure, the sync returns a summary;
    with a zero timeout the loop never burns a poll."""
    mock, ma_client = ma
    _create(client, ALICE, name="Solo", items=[_track("s1", "S")])
    coord = MirrorCoordinator(client.app.state.db, ma_client)

    async def never_finish(task_id: str) -> dict:
        return {"id": task_id, "status": "running"}

    monkeypatch.setattr(ma_client, "task_get", never_finish)
    monkeypatch.setattr(mirror_module, "TASK_POLL_TIMEOUT_SECONDS", 0.0)
    monkeypatch.setattr(mirror_module, "TASK_POLL_INTERVAL_SECONDS", 0.0)

    summary = await coord.sync_once()

    assert [entry["playlist_id"] for entry in summary["failed"]] == [1]
    assert "did not finish" in summary["failed"][0]["error"]
    assert _command_names(mock).count("tasks/get") == 0  # deadline already past, zero polls


# ------------------------------------------------- criteria 1/2: multi-user distinct


async def test_same_named_playlists_across_users_get_distinct_markers(client, coordinator):
    """D5: the #<id> suffix makes markers collision-free across users;
    list_all_user_ids enumerates distinct and ordered."""
    coord, mock = coordinator
    alice = _create(client, ALICE, name="Mix", items=[_track("m1", "One")])
    bob = _create(client, BOB, name="Mix", items=[_track("m2", "Two")])
    assert alice["id"] != bob["id"]

    await coord.sync_once()

    names = {p["name"] for p in mock.playlists.values()}
    assert names == {marker_for("Mix", alice["id"]), marker_for("Mix", bob["id"])}
    expected = await _expected(client)
    for playlist in mock.playlists.values():
        assert playlist["uris"] == expected[playlist["name"]]
    assert await list_all_user_ids(client.app.state.db) == ["alice", "bob"]


# ----------------------------------------------------------- invariant 2: zero writes


async def test_sync_writes_nothing_to_the_sonduit_db(client, coordinator):
    """Invariant 2: every table the mirror could dirty is byte-identical
    across sync runs (the mirror is reads-only)."""
    coord, _ = coordinator
    _seed_mixed(client)
    db = client.app.state.db
    track_id = await db.scalar("SELECT id FROM tracks WHERE provider_item_id = ?", ("t1",))
    await set_user_rating(db, track_id, "alice", 60)

    async def dump() -> dict[str, list[dict]]:
        return {
            table: await db.query(f"SELECT * FROM {table} ORDER BY {order}")
            for table, order in (
                ("tracks", "id"),
                ("playlists", "id"),
                ("playlist_items", "playlist_id, track_id"),
                ("user_ratings", "track_id, user_id"),
            )
        }

    before = await dump()
    await coord.sync_once()
    first = await dump()
    await coord.sync_once()
    second = await dump()

    assert before == first == second


# ------------------------------------------------------------------- coalescing


async def test_request_sync_coalesces_to_one_extra_run(client, ma):
    """D5/frozen contract: one in-flight sync; requests during a run
    collapse into a single pending re-run — rapid mutations ⇒ at most one
    extra sync — and request_sync returns without waiting."""
    mock, ma_client = ma
    _seed_mixed(client)
    coord = MirrorCoordinator(client.app.state.db, ma_client)

    started: list[int] = []
    finished: list[int] = []
    gate = asyncio.Event()
    real_sync = coord.sync_once

    async def counted():
        started.append(1)
        if len(started) == 1:
            await gate.wait()  # hold the first sync mid-flight
        try:
            return await real_sync()
        finally:
            finished.append(1)

    coord.sync_once = counted  # type: ignore[method-assign]

    coord.request_sync()
    while not started:
        await asyncio.sleep(0.01)  # the first sync is now in flight (on the gate)

    coord.request_sync()  # three requests DURING the run…
    coord.request_sync()
    coord.request_sync()
    assert not gate.is_set()  # …and all returned while the first sync still ran

    gate.set()
    deadline = time.monotonic() + 5
    while len(finished) < 2 and time.monotonic() < deadline:
        await asyncio.sleep(0.01)

    assert len(started) == 2  # the run + exactly one coalesced re-run
    assert len(finished) == 2
    reads = [
        body for _, body in mock.requests if body["command"] == "music/playlists/library_items"
    ]
    assert len(reads) == 2  # command-log side of the same observation
