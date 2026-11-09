"""Unit 04 step 2: MirrorCoordinator reconcile (frozen contract, coordinator half).

Observables per invariant 23: MockMA's command log (``mock.requests``) and
its in-memory builtin-playlist store (``mock.playlists``) — plus the
sonduit DB as a byte-compare (invariant 2: the mirror writes nothing).
Seeding goes through the playlist API (intent 3 patterns, per-user
``X-Remote-User-Id``); ``sync_once()`` is driven directly with the app's
``Database`` and a separate ``MockMA().client()``.
"""

import asyncio
import logging
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import set_user_rating
from app.db.playlists import get_items, list_all_user_ids, list_playlists
from app.ma.client import MAAPIError, MAError
from app.main import _playlist_mirror_enabled, create_app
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


# ============================================================================
# Step 3 — triggers + option + startup/shutdown wiring (main.py half).
# ============================================================================

MIRROR_LOGGER = "app.main"
_MIRROR_COMMANDS = {
    "music/playlists/library_items",
    "music/playlists/create_playlist",
    "music/playlists/add_playlist_tracks",
    "music/playlists/remove",
    "music/playlists/playlist_tracks",
    "tasks/get",
}


async def _wait_for(predicate: Any, what: str) -> None:
    deadline = time.monotonic() + 5.0
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        await asyncio.sleep(0.01)


def _mirror_app(tmp_path: Any, mock: MockMA) -> TestClient:
    """A plain app (mirror option OFF -- no startup sync, app.state carries
    None); the hooks tests *attach* a coordinator via _attach(), so seeding
    and non-mirror mutations never pollute the log and the startup path
    stays exclusively the option-matrix test's observable."""
    app = create_app(db_path=tmp_path / "mirror.db", ma_client=mock.client())
    test_client = TestClient(app)
    test_client.__enter__()
    return test_client


def _attach(client: TestClient, mock: MockMA) -> MirrorCoordinator:
    coord = MirrorCoordinator(client.app.state.db, mock.client())
    client.app.state.ma_playlist_mirror = coord
    return coord


def _run_mutations(client: TestClient) -> list[tuple[int, Any]]:
    """The full mutation sequence over all seven mutating actions (the
    exact requests, copied from test_playlists_api shapes):
    create, rename, add items, move, remove item, rules, delete."""
    out: list[tuple[int, Any]] = []
    created = client.post(
        "/api/playlists",
        json={"name": "M", "items": [_track("m1", "One"), _track("m2", "Two")]},
        headers=ALICE,
    )
    out.append((created.status_code, created.json() if created.status_code < 300 else None))
    pid = created.json()["id"]
    track_id = created.json()["items"][0]["id"] if "items" in created.json() else None
    out.append(
        (
            client.patch(f"/api/playlists/{pid}", json={"name": "M2"}, headers=ALICE).status_code,
            None,
        )
    )
    items = client.post(
        f"/api/playlists/{pid}/items", json={"items": [_track("m3", "Three")]}, headers=ALICE
    )
    out.append((items.status_code, None))
    if track_id is None:  # resolve a track id from the stored items
        rows = client.get(f"/api/playlists/{pid}/items", headers=ALICE).json()
        track_id = rows[0]["id"]
    out.append(
        (
            client.patch(
                f"/api/playlists/{pid}/items",
                json={"track_id": track_id, "position": 1},
                headers=ALICE,
            ).status_code,
            None,
        )
    )
    out.append(
        (client.delete(f"/api/playlists/{pid}/items/{track_id}", headers=ALICE).status_code, None)
    )
    smart = client.post(
        "/api/playlists",
        json={
            "name": "S",
            "is_smart": True,
            "rules": {
                "logic": "ALL",
                "conditions": [{"field": "title", "op": "contains", "value": "o"}],
            },
        },
        headers=ALICE,
    )
    out.append((smart.status_code, None))
    sid = smart.json()["id"]
    out.append(
        (
            client.patch(
                f"/api/playlists/{sid}",
                json={
                    "rules": {
                        "logic": "ALL",
                        "conditions": [{"field": "artist", "op": "contains", "value": "One"}],
                    }
                },
                headers=ALICE,
            ).status_code,
            None,
        )
    )
    out.append((client.delete(f"/api/playlists/{sid}", headers=ALICE).status_code, None))
    out.append((client.delete(f"/api/playlists/{pid}", headers=ALICE).status_code, None))
    return out


# --- criterion 6: each mutating action triggers a (coalesced) sync ----------


async def test_each_mutation_triggers_a_sync(tmp_path) -> None:
    """D5 trigger points: every one of the seven mutating actions, once the
    coordinator is attached, lands >=1 music/playlists/library_items in the
    MockMA log **after its own mark** (the sync ran in the background; the
    route returned first)."""
    mock = MockMA()
    client = _mirror_app(tmp_path, mock)
    try:
        coord = _attach(client, mock)
        assert isinstance(coord, MirrorCoordinator)

        async def fire(label: str, mutate: Any) -> Any:
            mark = len(mock.requests)
            response = mutate()
            assert response.status_code in (200, 201, 204), (label, response.text)
            await _wait_for(
                lambda: "music/playlists/library_items" in _command_names(mock, mark),
                f"sync after {label}",
            )
            return response

        created = await fire(
            "create",
            lambda: client.post(
                "/api/playlists",
                json={"name": "X1", "items": [_track("x1", "T1"), _track("x2", "T2")]},
                headers=ALICE,
            ),
        )
        pid = created.json()["id"]
        rows = client.get(f"/api/playlists/{pid}/items", headers=ALICE).json()
        first_track = rows[0]["id"]
        await fire(
            "rename",
            lambda: client.patch(f"/api/playlists/{pid}", json={"name": "X1r"}, headers=ALICE),
        )
        await fire(
            "add_items",
            lambda: client.post(
                f"/api/playlists/{pid}/items", json={"items": [_track("x3", "T3")]}, headers=ALICE
            ),
        )
        await fire(
            "move_item",
            lambda: client.patch(
                f"/api/playlists/{pid}/items",
                json={"track_id": first_track, "position": 1},
                headers=ALICE,
            ),
        )
        await fire(
            "remove_item",
            lambda: client.delete(f"/api/playlists/{pid}/items/{first_track}", headers=ALICE),
        )
        rules = {"logic": "ALL", "conditions": [{"field": "title", "op": "contains", "value": "T"}]}
        smart = await fire(
            "create-smart",
            lambda: client.post(
                "/api/playlists",
                json={"name": "XS", "is_smart": True, "rules": rules},
                headers=ALICE,
            ),
        )
        sid = smart.json()["id"]
        await fire(
            "update_rules",
            lambda: client.patch(
                f"/api/playlists/{sid}",
                json={
                    "rules": {
                        "logic": "ANY",
                        "conditions": [{"field": "title", "op": "contains", "value": "T"}],
                    }
                },
                headers=ALICE,
            ),
        )
        await fire("delete", lambda: client.delete(f"/api/playlists/{pid}", headers=ALICE))
    finally:
        client.__exit__(None, None, None)


async def test_rapid_mutations_coalesce_to_one_extra_sync(tmp_path) -> None:
    """D5 coalescing through the real hooks: two mutations fired while a
    sync is in flight produce at most one re-run (started == 2 finishes 2,
    library_items issued twice, not three times)."""
    mock = MockMA()
    client = _mirror_app(tmp_path, mock)
    try:
        coord = _attach(client, mock)
        started: list[int] = []
        finished: list[int] = []
        holder = {"release": False}  # plain flag: the sync runs on the
        # TestClient portal loop, the polling below on the test loop — an
        # asyncio.Event would cross loops (its future would belong to the
        # app loop while set() is called from this thread).
        real_sync = coord.sync_once

        async def counted():
            started.append(1)
            if len(started) == 1:
                while not holder["release"]:
                    await asyncio.sleep(0.01)
            try:
                return await real_sync()
            finally:
                finished.append(1)

        coord.sync_once = counted  # type: ignore[method-assign]

        client.post(
            "/api/playlists", json={"name": "A", "items": [_track("a1", "A1")]}, headers=ALICE
        )
        while not started:
            await asyncio.sleep(0.01)  # first sync in flight on the flag
        client.post(
            "/api/playlists", json={"name": "B", "items": [_track("b1", "B1")]}, headers=ALICE
        )
        client.post(
            "/api/playlists", json={"name": "C", "items": [_track("c1", "C1")]}, headers=ALICE
        )
        holder["release"] = True
        deadline = time.monotonic() + 5
        while len(finished) < 2 and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert len(started) == 2 and len(finished) == 2
        assert _command_names(mock).count("music/playlists/library_items") == 2
    finally:
        client.__exit__(None, None, None)


# --- criterion 7: the option matrix (default off) ----------------------------


async def test_option_off_default_full_sequence_zero_mirror_commands(tmp_path) -> None:
    """Invariant 20 / criterion 7: with the option unset (conftest-scrubbed)
    the coordinator is never constructed; the full mutation sequence plus
    startup issues ZERO music/playlists/* and ZERO tasks/get commands in
    MockMA's full-run log, and every route still answers its normal status
    (byte-identical intent-2 behaviour: 201/200/204s)."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "off.db", ma_client=mock.client())
    with TestClient(app) as client:
        assert client.app.state.ma_playlist_mirror is None
        codes = _run_mutations(client)
        assert [code for code, _ in codes] == [201, 200, 200, 200, 204, 201, 200, 204, 204]
    commands = {body["command"] for _, body in mock.requests}
    assert not commands & _MIRROR_COMMANDS


async def test_option_explicit_false_zero_commands_true_flows(tmp_path, monkeypatch) -> None:
    """ "false" behaves exactly like unset; "true" flows (a startup sync
    lands -- criterion 6's startup half, scheduled not awaited: TestClient
    startup returns while the sync completes asynchronously; the structural
    non-blocking claim is request_sync's task-spawn, main.py lifespan)."""
    monkeypatch.setenv("SONDUIT_MA_PLAYLIST_MIRROR", "false")
    mock_off = MockMA()
    app_off = create_app(db_path=tmp_path / "false.db", ma_client=mock_off.client())
    with TestClient(app_off) as client:
        assert client.app.state.ma_playlist_mirror is None
    assert not {b["command"] for _, b in mock_off.requests} & _MIRROR_COMMANDS

    monkeypatch.setenv("SONDUIT_MA_PLAYLIST_MIRROR", "true")
    mock_on = MockMA()
    app_on = create_app(db_path=tmp_path / "true.db", ma_client=mock_on.client())
    with TestClient(app_on):
        pass  # startup scheduled the initial sync
    await _wait_for(
        lambda: "music/playlists/library_items" in [b["command"] for _, b in mock_on.requests],
        "startup mirror sync",
    )


async def test_option_unparseable_defaults_off_with_named_warning(tmp_path, caplog) -> None:
    """Invariant 20: anything unparseable falls back to the documented
    default (off) with exactly one warning naming the value; no coordinator,
    no mirror commands."""
    caplog.set_level(logging.WARNING, logger=MIRROR_LOGGER)
    import os

    os.environ["SONDUIT_MA_PLAYLIST_MIRROR"] = "banana"
    try:
        mock = MockMA()
        app = create_app(db_path=tmp_path / "banana.db", ma_client=mock.client())
        with TestClient(app) as client:
            assert client.app.state.ma_playlist_mirror is None
    finally:
        del os.environ["SONDUIT_MA_PLAYLIST_MIRROR"]
    warnings = [r for r in caplog.records if r.name == MIRROR_LOGGER]
    assert len(warnings) == 1
    assert "banana" in warnings[0].getMessage()
    assert not {b["command"] for _, b in mock.requests} & _MIRROR_COMMANDS


def test_playlist_mirror_enabled_parses_like_the_sibling_option() -> None:
    """Pure helper semantics (frozen contract option bullet): default off;
    strip + case-insensitive; unparseable -> off; exactly one warning for
    the unparseable value only."""
    env = "SONDUIT_MA_PLAYLIST_MIRROR"
    assert _playlist_mirror_enabled() is False  # scrubbed host env
    assert _playlist_mirror_enabled({}) is False
    assert _playlist_mirror_enabled({env: ""}) is False
    assert _playlist_mirror_enabled({env: "true"}) is True
    assert _playlist_mirror_enabled({env: "TRUE "}) is True
    assert _playlist_mirror_enabled({env: "false"}) is False
    assert _playlist_mirror_enabled({env: " false "}) is False
    assert _playlist_mirror_enabled({env: "banana"}) is False


# --- shutdown hygiene: coordinator.stop() ------------------------------------


async def test_stop_cancels_in_flight_sync_and_coord_is_reusable(client, ma) -> None:
    """Lifespan shutdown: an in-flight reconcile is cancelled and awaited
    promptly (no task outlives the loop); afterwards request_sync still
    works (a fresh sync runs -- the stateless read makes interruption
    safe: nothing partial is trusted)."""
    mock, ma_client = ma
    _seed_mixed(client)
    coord = MirrorCoordinator(client.app.state.db, ma_client)

    started: list[int] = []
    gate = asyncio.Event()
    real_sync = coord.sync_once

    async def counted():
        started.append(1)
        await gate.wait()  # never released until stop's cancel lands
        return await real_sync()

    coord.sync_once = counted  # type: ignore[method-assign]
    coord.request_sync()
    while not started:
        await asyncio.sleep(0.01)

    stop_deadline = time.monotonic() + 2.0
    await coord.stop()
    assert time.monotonic() < stop_deadline  # cancellation is prompt
    assert coord._task is None

    # Reusable after stop: a fresh request_sync completes normally.
    gate.set()  # (the cancelled task never observes it; harmless)
    coord.sync_once = real_sync  # type: ignore[method-assign]
    coord.request_sync()
    await _wait_for(
        lambda: "music/playlists/create_playlist" in [b["command"] for _, b in mock.requests],
        "post-stop sync",
    )
    await coord.stop()


# ------------------------------------------- review round 1 close-out tests ---


def test_shared_glue_request_mirror_sync_semantics() -> None:
    """Review r1 Minor 1: the shared glue both playlist surfaces use —
    records request_sync when attached, total no-op when state carries
    None (option off) or predates the attribute (defensive), never raises."""
    from types import SimpleNamespace

    from app.media_source import request_mirror_sync

    calls: list[int] = []

    class _Stub:
        def request_sync(self) -> None:
            calls.append(1)

    state = SimpleNamespace(ma_playlist_mirror=_Stub())
    attached = SimpleNamespace(app=SimpleNamespace(state=state))
    request_mirror_sync(attached)
    assert calls == [1]

    off = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(ma_playlist_mirror=None)))
    request_mirror_sync(off)  # option off: no-op
    legacy = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    request_mirror_sync(legacy)  # no attribute at all: no-op, no raise
    assert calls == [1]


async def test_subsonic_mutations_trigger_sync(tmp_path) -> None:
    """Review r1 Minor 1: subsonic createPlaylist/updatePlaylist/
    deletePlaylist are the same source-of-truth writes ⇒ each triggers the
    mirror; the accepted-and-ignored metadata-only updatePlaylist (no repo
    call, byte-identical row) triggers NOTHING (the mutated flag)."""
    import os

    creds = {
        "SUBSONIC_USERNAME": "alice",
        "SUBSONIC_PASSWORD": "sesame",
        "SUBSONIC_API_KEYS": "",
    }
    for k, v in creds.items():
        os.environ[k] = v
    mock = MockMA()
    try:
        client = _mirror_app(tmp_path, mock)
        try:
            coord = _attach(client, mock)
            base_query = [("v", "1.16.1"), ("c", "test"), ("u", "alice"), ("p", "sesame")]

            async def fire(label: str, extra: list[tuple[str, str]], expect: bool) -> None:
                path = {
                    "create": "/rest/createPlaylist",
                    "update": "/rest/updatePlaylist",
                    "update-metadata-only": "/rest/updatePlaylist",
                    "delete": "/rest/deletePlaylist",
                }[label]
                if not expect:
                    while coord._task is not None:  # quiesce: no leaked tail
                        await asyncio.sleep(0.01)  # from the previous fire
                mark = len(mock.requests)
                response = client.get(path, params=base_query + extra)
                assert response.status_code == 200, response.text
                assert response.json()["subsonic-response"]["status"] == "ok", response.text
                if expect:
                    await _wait_for(
                        lambda: "music/playlists/library_items" in _command_names(mock, mark),
                        f"sync after subsonic {label}",
                    )
                else:
                    await asyncio.sleep(0.1)
                    assert "music/playlists/library_items" not in _command_names(mock, mark)

            await fire("create", [("name", "Sonic")], True)
            body = client.get("/rest/getPlaylists", params=base_query).json()
            pid = str(body["subsonic-response"]["playlists"]["playlist"][0]["id"])
            await fire("update", [("playlistId", pid), ("name", "Sonic2")], True)
            await fire("update-metadata-only", [("playlistId", pid), ("comment", "ignored")], False)
            await fire("delete", [("playlistId", pid)], True)
        finally:
            client.__exit__(None, None, None)
    finally:
        for k in creds:
            os.environ.pop(k, None)


async def test_task_status_case_insensitive(client, ma) -> None:
    """Review r1 Nit 1: _await_task's .lower() branch pinned — an all-
    caps SUCCESS from MA classifies as success (the defensive branch is
    load-bearing, not dead code)."""
    mock, ma_client = ma
    _create(client, ALICE, name="Case", items=[_track("cs1", "C1")])

    async def fake_task_get(task_id: str) -> dict:
        return {"id": task_id, "status": "SUCCESS"}

    ma_client.task_get = fake_task_get  # type: ignore[method-assign]
    coord = MirrorCoordinator(client.app.state.db, ma_client)
    summary = await coord.sync_once()
    assert len(summary["created"]) == 1 and summary["failed"] == []


async def test_duplicate_marker_items_converge(client, ma) -> None:
    """Review r1 Nit 2: two MA items sharing one marker (manual store
    duplication) — the canonical survives, the duplicate is strayed."""
    mock, ma_client = ma
    _create(client, ALICE, name="Dupe", items=[_track("dp1", "D1")])
    coord = MirrorCoordinator(client.app.state.db, ma_client)
    await coord.sync_once()
    keys = list(mock.playlists)
    assert len(keys) == 1
    original = mock.playlists[keys[0]]
    dup = dict(original)  # same marker, DISTINCT item_id (like a real dup)
    dup["item_id"] = 901
    mock.playlists[901] = dup
    summary = await coord.sync_once()
    assert 901 in summary["removed"]
    assert 901 not in mock.playlists
    assert keys[0] in mock.playlists  # canonical kept


async def test_capped_page_ceiling_documented(client, ma, monkeypatch) -> None:
    """Review r1 Nit 4: the single-page limit=500 read is a KNOWN ceiling —
    >500 mirrored playlists are invisible to reconciliation. Pin the
    constant's existence (a silent page-size change would be a behavior
    change the spec's fact-9 contract does not authorize)."""
    import inspect

    from app.media_source.mirror import MirrorCoordinator as _MC

    source = inspect.getsource(_MC.sync_once)
    assert "limit=500" in source  # ceiling explicit and greppable
