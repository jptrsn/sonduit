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
