"""App-level telemetry wiring (unit-03 step 3): the create_app lifespan
wires the listener + pipeline, and GET /api/telemetry is the observable
surface (intent D10).

Covers completion criteria 8-11 (HA down at startup, no token, ingress,
shutdown) plus the app-level end-to-end smoke of criterion 1: a mock HA
WS server seeds a `playing` state at bootstrap, a row appears in the DB,
and /api/telemetry shows plays: 1 with the connected state. The mock HA
WS server (tests.ha_ws_mock) is the observation device; verification is
tests-only (TestClient + the in-test mock server).
"""

import asyncio
import re
import time
from collections.abc import Callable

from fastapi.testclient import TestClient

from app.ha.config import HAConfig
from app.main import create_app
from tests.ha_ws_mock import BlackHoleServer, MockHAServer, make_state
from tests.ma_fixtures import MockMA

TRACK_URI = "spotify://track/abc123"

# Invariant 16: UTC ISO-8601 TEXT stamped by now_utc().
DATE_ADDED_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")

ZERO_COUNTERS = {
    "events_received": 0,
    "media_player_events": 0,
    "plays": 0,
    "skips": 0,
    "unresolvable": 0,
    "dropped": 0,
    "errors": 0,
}


def playing_state() -> dict:
    return make_state(
        "media_player.tv",
        "playing",
        media_content_id=TRACK_URI,
        media_content_type="music",
        media_title="Song",
        media_artist="Artist Name",
        media_album_name="Album Name",
        media_duration=200,
        media_position=0,
        entity_picture="https://example.com/cover.jpg",
    )


def make_app(tmp_path, ha_config: HAConfig):
    return create_app(
        db_path=tmp_path / "sonduit.db",
        ma_client=MockMA().client(),
        ha_config=ha_config,
    )


def telemetry_body(client: TestClient) -> dict:
    response = client.get("/api/telemetry")
    assert response.status_code == 200
    return response.json()


async def wait_for(predicate: Callable[[], bool], what: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        await asyncio.sleep(0.02)


async def test_bootstrapped_play_appears_in_db_and_telemetry_api(tmp_path) -> None:
    # Criterion 1 (app-level half): the mock HA WS server seeds a playing
    # state at bootstrap; the listener -> pipeline -> DB chain applies it.
    server = await MockHAServer(token="tok", states=[playing_state()]).start()
    try:
        app = make_app(tmp_path, HAConfig(ws_url=server.uri, token="tok", enabled=True))
        with TestClient(app) as client:
            await wait_for(
                lambda: telemetry_body(client)["counters"]["plays"] == 1,
                "bootstrapped play applied",
            )
            body = telemetry_body(client)
            assert body["enabled"] is True
            assert body["connected"] is True
            assert body["counters"]["plays"] == 1
            rows = await app.state.db.query("SELECT * FROM tracks ORDER BY id")
            assert len(rows) == 1
            row = rows[0]
            assert row["provider"] == "spotify"
            assert row["provider_item_id"] == "abc123"
            assert row["title"] == "Song"
            assert row["artist"] == "Artist Name"
            assert row["album"] == "Album Name"
            assert row["duration"] == 200
            assert row["play_count"] == 1
            assert row["last_played"] is not None
            assert DATE_ADDED_RE.match(row["date_added"])
            assert row["skip_count"] == 0
            assert row["last_skipped"] is None
    finally:
        await server.stop()


async def test_ha_down_at_startup_app_serves_with_connected_false(tmp_path) -> None:
    # Criterion 8: HA at a dead port degrades to retries (D7); the app
    # serves, and /api/telemetry reports enabled: true, connected: false.
    hole = await BlackHoleServer().start()
    try:
        app = make_app(tmp_path, HAConfig(ws_url=hole.uri, token="tok", enabled=True))
        with TestClient(app) as client:
            assert client.get("/api/health").status_code == 200
            body = telemetry_body(client)
            assert body["enabled"] is True
            assert body["connected"] is False
            assert body["counters"] == ZERO_COUNTERS
    finally:
        await hole.stop()


async def test_no_token_serves_disabled_and_makes_no_ws_attempt(tmp_path, monkeypatch) -> None:
    # Criterion 9: no resolvable token in the environment -> enabled:
    # false, and no WS connection attempt even though the env-resolved
    # URL points at a live mock server.
    server = await MockHAServer(token="tok").start()
    try:
        monkeypatch.setenv("HA_WS_URL", server.uri)
        monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
        monkeypatch.delenv("HA_ACCESS_TOKEN", raising=False)
        app = create_app(db_path=tmp_path / "sonduit.db", ma_client=MockMA().client())
        with TestClient(app) as client:
            await asyncio.sleep(0.2)  # room for a spurious attempt to show up
            body = telemetry_body(client)
            assert body["enabled"] is False
            assert body["connected"] is False
            assert body["counters"] == ZERO_COUNTERS
            assert server.connection_count == 0
    finally:
        await server.stop()


def test_telemetry_served_at_bare_path_and_under_ingress_prefix(client) -> None:
    # Criterion 10 / invariant 14: the new route goes through the existing
    # ingress middleware — the bare path and the X-Ingress-Path prefix
    # serve the same body.
    bare = telemetry_body(client)
    response = client.get("/api/sonduit/api/telemetry", headers={"X-Ingress-Path": "/api/sonduit"})
    assert response.status_code == 200
    assert response.json() == bare


async def test_shutdown_cancels_worker_and_closes_ws_without_leaks(tmp_path) -> None:
    # Criterion 11: app shutdown (the lifespan finally) stops the listener
    # and the worker before the DB closes — no live session, no worker
    # task, no open WS on the server side.
    server = await MockHAServer(token="tok", states=[playing_state()]).start()
    try:
        app = make_app(tmp_path, HAConfig(ws_url=server.uri, token="tok", enabled=True))
        with TestClient(app) as client:
            # Known-present control: the loop really ran before shutdown.
            await wait_for(
                lambda: telemetry_body(client)["counters"]["plays"] == 1,
                "bootstrapped play applied",
            )
        assert app.state.ha_listener.connected is False
        assert app.state.telemetry.running is False
        assert app.state.db.is_open is False
        await wait_for(lambda: server.subscribed_count == 0, "WS session closed")
    finally:
        await server.stop()


# --------------------------------------------------------------------- wiring
#
# ha-media-player-bridge unit-02 step 2 (criterion 7): main.py attaches the
# HaBridge — and the second `sonduit_command` subscription — iff a listener
# exists. Both directions observed here through create_app's real lifespan:
# token present ⇒ dual subscription + live round-trip (the acceptance-shaped
# proof the wiring is end-to-end, not just state attributes); tokenless ⇒
# neither listener nor bridge, no WS attempt (intent-6 behaviour untouched).
# The router itself is pinned in test_ha_bridge_command.py.


async def test_ha_enabled_startup_subscribes_both_channels_and_round_trips(tmp_path) -> None:
    # Criterion 7 (present side): after lifespan startup the single HA
    # session (invariant 21) carries subscriptions to BOTH state_changed
    # and sonduit_command; app.state.ha_bridge is attached; and a full
    # round-trip through create_app works: send_command_event -> bridge ->
    # frozen seam (MockMA) -> exactly one sonduit_command_result, ok: True.
    # Local imports (frozen U1 names): this file is append-only (S2), so
    # the top-level import block stays byte-identical.
    from app.ha.events import COMMAND_EVENT, COMMAND_RESULT_EVENT
    from tests.ma_fixtures import KITCHEN

    server = await MockHAServer(token="tok").start()
    try:
        app = make_app(tmp_path, HAConfig(ws_url=server.uri, token="tok", enabled=True))
        with TestClient(app) as client:
            await wait_for(
                lambda: (
                    server.subscribed_count == 1
                    and any(conn.is_subscribed(COMMAND_EVENT) for conn in server._connections)
                ),
                "state_changed + sonduit_command subscriptions",
            )
            assert app.state.ha_bridge is not None
            assert app.state.ha_listener is not None
            # Seed through the app API: default user (no header), matching
            # send_command_event's default context (user_id None -> the
            # resolve_user_id fallback).
            items = [
                {
                    "provider": "local",
                    "provider_item_id": f"w{i}",
                    "title": f"Wired {i}",
                    "duration": 60 + i,
                }
                for i in range(2)
            ]
            response = client.post("/api/playlists", json={"name": "Wired", "items": items})
            assert response.status_code == 201
            pid = response.json()["id"]
            await server.send_command_event(
                {"action": "play_playlist", "playlist_id": pid, "player_id": KITCHEN}
            )
            await wait_for(lambda: len(server.fired_events) == 1, "command result event")
            entry = server.fired_events[0]
            assert entry["type"] == "fire_event"
            assert entry["event_type"] == COMMAND_RESULT_EVENT
            assert entry["event_data"]["ok"] is True
            assert entry["event_data"]["action"] == "play_playlist"
            assert entry["event_data"]["items"] == 2
            assert entry["event_data"]["queue"]["queue_id"] == KITCHEN
    finally:
        await server.stop()


async def test_tokenless_startup_attaches_neither_listener_nor_bridge(
    tmp_path, monkeypatch
) -> None:
    # Criterion 7 (absent side): no resolvable token -> no pipeline, no
    # listener, no bridge — and no WS connection at all even though the
    # env-resolved URL points at a live mock server, so no
    # subscribe_events for sonduit_command either (the existing tokenless
    # idiom: connection_count == 0 proves the whole channel is silent).
    server = await MockHAServer(token="tok").start()
    try:
        monkeypatch.setenv("HA_WS_URL", server.uri)
        monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
        monkeypatch.delenv("HA_ACCESS_TOKEN", raising=False)
        app = create_app(db_path=tmp_path / "sonduit.db", ma_client=MockMA().client())
        with TestClient(app):  # lifespan: the (non-)wiring is the subject
            await asyncio.sleep(0.2)  # room for a spurious attempt to show up
            assert app.state.ha_listener is None
            assert app.state.ha_bridge is None
            assert server.connection_count == 0
            assert server.fired_events == []
    finally:
        await server.stop()
