"""Unit 05 step 2: the full-bridge acceptance journey (ONE ordered test).

The intent's success criteria observed end to end through the real
``create_app`` (TestClient + real lifespan) with ``MockHAServer`` + ``MockMA``
and the env set exactly like the container (HA token + both bridge options
on — conftest scrubs all six HA/mirror vars, so the setenv below is the only
source). The journey, in order:

1. Playlists seeded through the **API routes** (static across two users plus
   a smart one; the POSTs' D5 mutation hooks coalesce into background syncs).
2. ``sonduit_command`` ``play_playlist`` fired with a seeded non-default
   ``context.user_id`` (fact 2) -> MockMA observes exactly one
   ``player_queues/play_media`` carrying the inherited intent-5 pins
   (``option: "replace"``, ``shuffle: false`` — frozen, not weakened) and
   MockHA records exactly one ``sonduit_command_result`` (D3 shape).
3. MA-player ``state_changed`` transitions drive the telemetry pipeline ->
   ``sonduit_playback`` frames (play, then a skip transition -> skip, then
   the paired next play) with the D4 payload keys, byte-equal to the rows.
4. The counters advanced exactly as intent 3 predicts for those transitions,
   and the play_playlist + sync legs wrote ZERO sonduit rows (invariant 2,
   the byte-identity ``_dump`` technique of test_ha_bridge_command /
   test_media_source_mirror).
5. ``sync_playlists`` command -> ok:true result -> the background mirror
   converges MockMA's store to one ``sonduit · <name> · #<id>`` marker per
   seeded playlist of every user (D5; marker format frozen by U4).
6. A second sync: zero write commands in the MockMA log delta — reads only.

Shutdown hygiene is U4's surface, not re-asserted here; the TestClient
``with`` block is the lifespan. Determinism (learned this run): every gate
is a plain mutable observation polled with ``await asyncio.sleep(...)`` —
never an ``asyncio.Event`` across the test loop and the TestClient portal
loop — and every MockMA/mock-HA observation is mark-and-wait on the delta
(the ``_wait_for``/``_command_names``/``_send`` patterns of the sibling
suites, reused verbatim).
"""

import asyncio
import sqlite3
import time
from typing import Any

from fastapi.testclient import TestClient

from app.db.playlists import get_items, list_all_user_ids, list_playlists
from app.ha.config import SUPERVISOR_TOKEN_ENV, WS_URL_ENV
from app.ha.events import COMMAND_EVENT, COMMAND_RESULT_EVENT, PLAYBACK_EVENT
from app.main import create_app
from app.media_source.mirror import marker_for
from tests.ha_ws_mock import MockHAServer, make_state
from tests.ma_fixtures import KITCHEN, MockMA

ENTITY = "media_player.tv"
ALICE = {"X-Remote-User-Id": "alice"}
BOB = {"X-Remote-User-Id": "bob"}

HOME_ITEMS = [
    {
        "provider": "local",
        "provider_item_id": "h1",
        "title": "Home One",
        "artist": "Artist A",
        "album": "Album A",
        "duration": 100,
    },
    {
        "provider": "spotify",
        "provider_item_id": "h2",
        "title": "Home Two",
        "artist": "Artist B",
        "album": "Album B",
        "duration": 200,
    },
    {
        "provider": "local",
        "provider_item_id": "h3",
        "title": "Home Three",
        "artist": "Artist A",
        "album": "Album A",
        "duration": 150,
    },
]
SMART_RULES = {
    "logic": "ALL",
    "conditions": [{"field": "title", "op": "contains", "value": "Home"}],
}

# The frozen seam's own MA-call budget (intent-5 D6 / invariant 8): exactly
# these four commands for one play_playlist, nothing else (B2: no stream-URL
# command can appear).
SEAM_COMMANDS = sorted(
    [
        "players/all",
        "player_queues/play_media",
        "player_queues/get_active_queue",
        "player_queues/items",
    ]
)
WRITE_COMMANDS = {
    "music/playlists/create_playlist",
    "music/playlists/add_playlist_tracks",
    "music/playlists/remove",
    "tasks/get",
}
READ_COMMANDS = {"music/playlists/library_items", "music/playlists/playlist_tracks"}

# Intent 3 (D10) prediction for exactly the two deliveries this journey
# injects (one seed play, one content change = skip + next play).
JOURNEY_COUNTERS = {
    "events_received": 2,
    "media_player_events": 2,
    "plays": 2,
    "skips": 1,
    "unresolvable": 0,
    "dropped": 0,
    "errors": 0,
}


async def _wait_for(predicate: Any, what: str, timeout: float = 5.0) -> None:
    """Plain-flag polling (the test_media_source_mirror _wait_for pattern):
    the gate must never be an asyncio.Event created on the test loop and
    awaited on the TestClient portal loop (cross-loop breakage)."""
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        await asyncio.sleep(0.01)


def track_attrs(uri: str, **overrides: Any) -> dict[str, Any]:
    attrs: dict[str, Any] = {
        "media_content_id": uri,
        "media_content_type": "music",
        "media_title": overrides.pop("title", "Song"),
        "media_artist": overrides.pop("artist", "Artist Name"),
        "media_album_name": overrides.pop("album", "Album Name"),
        "media_duration": overrides.pop("duration", 200),
        "media_position": overrides.pop("position", 0),
        "entity_picture": overrides.pop("picture", "https://example.com/cover.jpg"),
        **overrides,
    }
    return attrs


def playing(uri: str, **kwargs: Any) -> dict:
    return make_state(ENTITY, "playing", **track_attrs(uri, **kwargs))


def _track(item_id: str, title: str, provider: str = "local") -> dict[str, Any]:
    return {"provider": provider, "provider_item_id": item_id, "title": title}


def _create(client: TestClient, headers: dict[str, str], **payload: Any) -> int:
    response = client.post("/api/playlists", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _command_names(mock: MockMA, since: int = 0) -> list[str]:
    return [body["command"] for _, body in mock.requests[since:]]


def _command_args(mock: MockMA, command: str) -> list[dict]:
    return [body["args"] for _, body in mock.requests if body["command"] == command]


def _playback_frames(server: MockHAServer) -> list[dict]:
    return [entry for entry in server.fired_events if entry.get("event_type") == PLAYBACK_EVENT]


# ------------------------------------------------------------------ zero write

_TABLES = (
    "tracks",
    "playlist_items",
    "user_ratings",
    "playlists",
    # review r1 Nit 1: harden the byte-compare across the whole
    # reachable schema, not just the tables the command could touch.
    "provider_config",
    "subsonic_credentials",
    "user_provider_priority",
    "schema_version",
)


def _dump(db_path) -> dict:
    """Full SELECT dumps + the play/skip counter columns of every track row
    (side connection; WAL readers see everything the app committed) — the
    test_ha_bridge_command/test_unindexed_plan_writes_nothing technique."""
    con = sqlite3.connect(db_path)
    try:
        dumps = {
            table: con.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            for table in _TABLES
        }
        dumps["counters"] = con.execute(
            "SELECT id, play_count, skip_count FROM tracks ORDER BY rowid"
        ).fetchall()
        return dumps
    finally:
        con.close()


def _row(db_path, provider: str, provider_item_id: str) -> dict:
    con = sqlite3.connect(db_path)
    try:
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT * FROM tracks WHERE provider = ? AND provider_item_id = ?",
            (provider, provider_item_id),
        ).fetchall()
    finally:
        con.close()
    assert len(rows) == 1
    return dict(rows[0])


def _payload(kind: str, provider: str, item_id: str, row: dict) -> dict:
    """D4 verbatim: kind/entity_id/provider/provider_item_id/track_id
    always; title/artist/album only when the row carries them (omitted,
    never null); no user field."""
    payload: dict[str, Any] = {
        "kind": kind,
        "entity_id": ENTITY,
        "provider": provider,
        "provider_item_id": item_id,
        "track_id": row["id"],
    }
    for key in ("title", "artist", "album"):
        if row[key] is not None:
            payload[key] = row[key]
    return payload


# ------------------------------------------------------------- bridge plumbing


async def _quiesce(mirror) -> None:
    """Wait for the coalescing coordinator to idle (no in-flight sync;
    pending re-runs are consumed inside the run before _task clears)."""
    while mirror._task is not None:
        await asyncio.sleep(0.01)


async def _drain(bridge) -> None:
    """Let the bridge's scheduled result-fire tasks finish (the fire runs on
    a task so the listener's sole reader stays free — bridge.handle_command)."""
    await _wait_for(lambda: not bridge._pending_fires, "scheduled result fires drained")


async def _settle(server: MockHAServer, bridge, expected: int) -> None:
    """Exactly-one teeth: drain any still-scheduled fire, then a short
    settle proves no second frame arrives (the test_ha_bridge_command
    _settle pattern)."""
    await _drain(bridge)
    await asyncio.sleep(0.1)
    assert len(server.fired_events) == expected


async def _send_command(
    server: MockHAServer, bridge, data: dict, *, context_user_id: str | None = None
) -> dict:
    """Inject via the transport (U1 dispatch -> bridge); pin exactly one
    result event for this command and return its event_data."""
    base = len(server.fired_events)
    await server.send_command_event(data, context_user_id=context_user_id)
    await _wait_for(lambda: len(server.fired_events) == base + 1, "command result event")
    await _settle(server, bridge, base + 1)
    entry = server.fired_events[base]
    assert entry["type"] == "fire_event"
    assert entry["event_type"] == COMMAND_RESULT_EVENT
    return entry["event_data"]


async def _expected(db) -> dict[str, list[str]]:
    """Desired marker -> ordered URIs, computed through the same compiler
    the plan/mirror uses (the test_media_source_mirror _expected pattern)."""
    expected: dict[str, list[str]] = {}
    for user_id in await list_all_user_ids(db):
        for meta in await list_playlists(db, user_id):
            rows = await get_items(db, user_id, meta)
            expected[marker_for(meta["name"], meta["id"])] = [
                f"{row['provider']}://track/{row['provider_item_id']}" for row in rows
            ]
    return expected


# ------------------------------------------------------------------ the journey


async def test_full_bridge_journey(tmp_path, monkeypatch) -> None:
    """The unit-05 frozen-contract acceptance test, as ONE ordered journey."""
    mock = MockMA()
    server = await MockHAServer(token="tok").start()
    try:
        # Env exactly like the container, set BEFORE create_app (both option
        # gates on: D4 playback events, D5 mirror; the token resolves the
        # listener, which is what wires the bridge + sink at all).
        monkeypatch.setenv(WS_URL_ENV, server.uri)
        monkeypatch.setenv(SUPERVISOR_TOKEN_ENV, "tok")
        monkeypatch.setenv("SONDUIT_HA_PLAYBACK_EVENTS", "true")
        monkeypatch.setenv("SONDUIT_MA_PLAYLIST_MIRROR", "true")
        app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
        db_path = tmp_path / "sonduit.db"
        with TestClient(app) as client:
            bridge = app.state.ha_bridge
            mirror = app.state.ma_playlist_mirror
            pipeline = app.state.telemetry
            assert bridge is not None and mirror is not None
            assert pipeline is not None

            # Startup: one session, TWO subscriptions (invariant 21), and the
            # startup mirror sync (empty DB) settles before the legs begin —
            # then the log is cleared so every leg's delta is its own.
            await _wait_for(
                lambda: (
                    server.subscribed_count == 1
                    and any(conn.is_subscribed(COMMAND_EVENT) for conn in server._connections)
                ),
                "state_changed + sonduit_command subscriptions",
            )
            await _quiesce(mirror)
            mock.requests.clear()

            # --- Leg 1: seed through the API routes (per-user, invariant 7) ---
            home = _create(client, ALICE, name="Home", items=HOME_ITEMS)
            _create(client, BOB, name="Workout", items=[_track("w1", "Gains")])
            _create(client, ALICE, name="Song Picks", is_smart=True, rules=SMART_RULES)
            # The mutation hooks fired coalesced background syncs; let them
            # converge so no sync races the command legs below.
            await _quiesce(mirror)

            # --- Leg 2: play_playlist command (event context identity) --------
            # Exactly one sonduit_command_result, D3 shape; the seam owns the
            # MA budget (four commands, no stream-URL surface — B2).
            before_command = _dump(db_path)
            mark = len(mock.requests)
            result = await _send_command(
                server,
                bridge,
                {
                    "action": "play_playlist",
                    "playlist_id": home,
                    "player_id": KITCHEN,
                    "request_id": "journey-play",
                },
                context_user_id="alice",
            )
            assert result == {
                "request_id": "journey-play",
                "ok": True,
                "action": "play_playlist",
                "playlist_id": home,
                "player_id": KITCHEN,
                "queue": {"queue_id": KITCHEN, "state": "playing", "current_index": 0},
                "items": 3,
            }
            # Inherited intent-5 pins (frozen by test_playback_api:327 /
            # the 2026-11-04 F3 resolution): seed-order URIs, option
            # "replace", shuffle False — exactly one play_media.
            assert _command_args(mock, "player_queues/play_media") == [
                {
                    "queue_id": KITCHEN,
                    "media": [
                        "local://track/h1",
                        "spotify://track/h2",
                        "local://track/h3",
                    ],
                    "option": "replace",
                    "shuffle": False,
                }
            ]
            assert sorted(_command_names(mock, mark)) == SEAM_COMMANDS
            # Invariant 2: the command path (success branch included) wrote
            # zero rows and moved no counter.
            assert _dump(db_path) == before_command

            # --- Leg 3: telemetry play -> skip, observed as sonduit_playback --
            await server.send_state_changed(
                ENTITY,
                None,
                playing("local://track/h1", title="Home One", artist="Artist A", album="Album A"),
            )
            await _wait_for(lambda: pipeline.media_player_events == 1, "seed play settled")
            await server.send_state_changed(
                ENTITY,
                playing("local://track/h1", title="Home One", position=10),
                playing("spotify://track/h2", title="Home Two", artist="Artist B", album="Album B"),
            )
            await _wait_for(lambda: pipeline.media_player_events == 2, "skip + next play settled")
            frames = _playback_frames(server)
            assert [frame["event_data"]["kind"] for frame in frames] == ["play", "skip", "play"]
            for frame in frames:
                assert frame["type"] == "fire_event"
                assert frame["event_type"] == PLAYBACK_EVENT
            row_h1 = _row(db_path, "local", "h1")
            row_h2 = _row(db_path, "spotify", "h2")
            assert frames[0]["event_data"] == _payload("play", "local", "h1", row_h1)
            assert frames[1]["event_data"] == _payload("skip", "local", "h1", row_h1)
            assert frames[2]["event_data"] == _payload("play", "spotify", "h2", row_h2)

            # --- Leg 4: counters advanced exactly as intent 3 predicts --------
            # play/skip counts move ONLY through this (c)-trigger: the command
            # leg above wrote zero rows, and the rows it did not touch stay at
            # zero while the played/skipped ones advanced.
            assert client.get("/api/telemetry").json()["counters"] == JOURNEY_COUNTERS
            assert (row_h1["play_count"], row_h1["skip_count"]) == (1, 1)
            assert (row_h2["play_count"], row_h2["skip_count"]) == (1, 0)
            assert (_row(db_path, "local", "h3")["play_count"],) == (0,)
            assert (_row(db_path, "local", "w1")["play_count"],) == (0,)

            # --- Leg 5: sync_playlists command + marker convergence -----------
            before_sync = _dump(db_path)
            mark = len(mock.requests)
            result = await _send_command(
                server,
                bridge,
                {"action": "sync_playlists", "request_id": "journey-sync"},
            )
            assert result == {"request_id": "journey-sync", "ok": True, "action": "sync_playlists"}
            # The command scheduled the background sync (D5: it answers
            # without awaiting MA); observe its listing read on the delta,
            # then let the coordinator idle.
            await _wait_for(
                lambda: "music/playlists/library_items" in _command_names(mock, mark),
                "command-triggered background sync",
            )
            await _quiesce(mirror)
            expected = await _expected(app.state.db)
            # Literal set pin (review r1, Minor 1): len==3 alone survives a
            # silently-dropped user via the same list_all_user_ids the
            # reconciler reads; these are the seeded names/ids (fresh DB,
            # seed order), computed through marker_for so the U+00B7
            # separator is the frozen one by construction.
            assert set(expected) == {
                marker_for("Home", 1),
                marker_for("Workout", 2),
                marker_for("Song Picks", 3),
            }
            assert sorted(
                args["name"] for args in _command_args(mock, "music/playlists/create_playlist")
            ) == sorted(expected)
            assert sorted(p["name"] for p in mock.playlists.values()) == sorted(expected)
            for playlist in mock.playlists.values():
                assert playlist["provider"] == "builtin"
                assert playlist["uris"] == expected[playlist["name"]]

            # --- Leg 6: second sync is zero-write (idempotence) ---------------
            mark = len(mock.requests)
            result = await _send_command(
                server,
                bridge,
                {"action": "sync_playlists", "request_id": "journey-sync-2"},
            )
            assert result["ok"] is True and result["action"] == "sync_playlists"
            await _wait_for(
                lambda: "music/playlists/library_items" in _command_names(mock, mark),
                "second background sync",
            )
            await _quiesce(mirror)
            delta = _command_names(mock, mark)
            assert set(delta) == READ_COMMANDS  # reads only
            assert [name for name in delta if name in WRITE_COMMANDS] == []  # the criterion
            # Invariant 2 over both sync legs: the sonduit DB is byte-steady
            # while MA converges (reads-only on the DB, writes-only on MA).
            assert _dump(db_path) == before_sync

            # Whole-run cap: three commands -> exactly three result frames,
            # plus the three playback frames, and nothing else ever fired.
            assert len(server.fired_events) == 6
    finally:
        await server.stop()
