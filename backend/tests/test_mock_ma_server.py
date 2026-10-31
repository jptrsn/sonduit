"""ASGI smoke test for the standalone mock MA (unit 01 criterion 8).

Drives ``tests/mock_ma_server.app`` through ``httpx.ASGITransport`` — the
same single-process e2e device U4/U5 will reuse for the Playwright e2e
(intent 5 D5/D7): the app-under-test and this stub speak the identical
``POST /api`` command contract.

The server dispatches through a module-level ``MockMA`` singleton
(``mock_ma_server._mock``), so tests asserting on played-queue state use
that singleton consistently, and parity comparisons (criterion 8) run a
fresh direct ``MockMA`` through the same command sequence.
"""

import json
from typing import Any

import httpx

from tests import mock_ma_server
from tests.ma_fixtures import (
    BEDROOM,
    KITCHEN,
    LOCAL,
    LOCAL_TRACK,
    MOCK_SESSION_ID,
    SPOTIFY_TRACK,
    MockMA,
)

PLAY_URIS = [LOCAL_TRACK["uri"], SPOTIFY_TRACK["uri"], f"{LOCAL}://track/f-2"]


def _body(command: str, args: dict[str, Any]) -> bytes:
    return json.dumps({"message_id": "smoke-1", "command": command, "args": args}).encode()


def _app_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_ma_server.app),
        base_url="http://mock-ma.local",
    )


async def _post(client: httpx.AsyncClient, command: str, args: dict[str, Any]) -> httpx.Response:
    return await client.post("/api", content=_body(command, args))


def _direct(mock: MockMA, command: str, args: dict[str, Any]) -> httpx.Response:
    return mock.handler(
        httpx.Request("POST", "http://mock-ma.local/api", content=_body(command, args))
    )


async def test_players_all_lists_both_fixture_players() -> None:
    """Criterion 8: the standalone app answers players/all with the two
    fixture players (kitchen available/powered, bedroom not)."""
    async with _app_client() as client:
        response = await _post(client, "players/all", {})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    by_id = {p["player_id"]: p for p in response.json()}
    assert set(by_id) == {KITCHEN, BEDROOM}
    assert by_id[KITCHEN]["available"] is True
    assert by_id[KITCHEN]["powered"] is True
    assert by_id[BEDROOM]["available"] is False
    assert by_id[BEDROOM]["powered"] is False


async def test_item_by_uri_raw_known_and_404_unknown() -> None:
    """Criterion 8: item_by_uri returns the raw fixture dict for a known
    URI; unknown -> 404 plain text (the mock's not-found convention)."""
    async with _app_client() as client:
        known = await _post(client, "music/item_by_uri", {"uri": LOCAL_TRACK["uri"]})
        unknown = await _post(client, "music/item_by_uri", {"uri": f"{LOCAL}://track/nope"})
    assert known.status_code == 200
    assert known.json() == LOCAL_TRACK  # raw passthrough, unchanged
    assert unknown.status_code == 404
    assert unknown.headers["content-type"].startswith("text/plain")
    assert unknown.text == "item not found"


async def test_play_media_unknown_queue_is_400_plain_text() -> None:
    """Criterion 8: play_media on an unknown queue -> MA-style 400 plain
    text (the mock's simplification of MA's command-error 500)."""
    async with _app_client() as client:
        response = await _post(
            client,
            "player_queues/play_media",
            {"queue_id": "attic-speaker", "media": PLAY_URIS, "option": "replace"},
        )
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text == "Queue attic-speaker is not available"


async def test_queue_flow_through_standalone_app() -> None:
    """Criterion 8: play_media -> null result; get_active_queue reports
    playing + derived item pointers; cmd/next advances; items are qi-1..n.
    State assertions go against the server's module singleton."""
    async with _app_client() as client:
        played = await _post(
            client,
            "player_queues/play_media",
            {"queue_id": KITCHEN, "media": PLAY_URIS, "option": "replace"},
        )
        assert played.status_code == 200
        assert played.content == b"null"  # web.json_response(None) mirror
        assert played.headers["content-type"].startswith("application/json")

        snap = (
            await _post(client, "player_queues/get_active_queue", {"player_id": KITCHEN})
        ).json()
        assert snap["state"] == "playing"
        assert snap["current_index"] == 0
        assert snap["display_name"] == "Kitchen Speaker"
        assert snap["available"] is True
        assert snap["items"] == 3
        assert snap["current_item"]["queue_item_id"] == "qi-1"
        assert snap["next_item"]["queue_item_id"] == "qi-2"

        advanced = await _post(client, "players/cmd/next", {"player_id": KITCHEN})
        assert advanced.status_code == 200 and advanced.content == b"null"
        snap = (
            await _post(client, "player_queues/get_active_queue", {"player_id": KITCHEN})
        ).json()
        assert snap["current_index"] == 1
        assert snap["current_item"]["queue_item_id"] == "qi-2"

        items = (
            await _post(
                client, "player_queues/items", {"queue_id": KITCHEN, "limit": 500, "offset": 0}
            )
        ).json()
        assert [i["queue_item_id"] for i in items] == ["qi-1", "qi-2", "qi-3"]
        assert [i["media_item"]["uri"] for i in items] == PLAY_URIS

        # Queue state lives in the module singleton the app dispatches through.
        assert mock_ma_server._mock.queues[KITCHEN]["session_id"] == MOCK_SESSION_ID

        # Never-played known player: idle PlayerQueue dict, null pointers
        # (reads never mutate; BEDROOM is never played in this module).
        idle = (
            await _post(client, "player_queues/get_active_queue", {"player_id": BEDROOM})
        ).json()
        assert idle["state"] == "idle"
        assert idle["current_index"] is None
        assert idle["current_item"] is None
        assert idle["next_item"] is None

        # Unknown player: the JSON document null (PlayerQueue | None), not 400.
        none = await _post(client, "player_queues/get_active_queue", {"player_id": "attic-speaker"})
        assert none.status_code == 200 and none.content == b"null"


async def test_standalone_server_parity_with_direct_mock() -> None:
    """Criterion 8: for every new command the standalone app's answer
    (status + body) equals a fresh direct MockMA answer for the same
    payload, replaying the identical command sequence on both sides."""
    fresh = MockMA()
    sequence: list[tuple[str, dict[str, Any]]] = [
        ("players/all", {}),
        ("music/item_by_uri", {"uri": LOCAL_TRACK["uri"]}),
        ("music/item_by_uri", {"uri": f"{LOCAL}://track/nope"}),
        (
            "player_queues/play_media",
            {"queue_id": "attic-speaker", "media": PLAY_URIS, "option": "replace"},
        ),
        (
            "player_queues/play_media",
            {"queue_id": KITCHEN, "media": PLAY_URIS, "option": "replace"},
        ),
        ("player_queues/get_active_queue", {"player_id": KITCHEN}),
        ("player_queues/get_active_queue", {"player_id": BEDROOM}),
        ("player_queues/get_active_queue", {"player_id": "attic-speaker"}),
        ("players/cmd/next", {"player_id": KITCHEN}),
        ("player_queues/get_active_queue", {"player_id": KITCHEN}),
        ("player_queues/items", {"queue_id": KITCHEN, "limit": 500, "offset": 0}),
        ("players/cmd/next", {"player_id": "attic-speaker"}),
        ("player_queues/items", {"queue_id": "attic-speaker", "limit": 500, "offset": 0}),
        ("players/cmd/play_pause", {"player_id": KITCHEN}),
        ("player_queues/get_active_queue", {"player_id": KITCHEN}),
    ]
    async with _app_client() as client:
        for command, args in sequence:
            app_response = await _post(client, command, args)
            mock_response = _direct(fresh, command, args)
            assert app_response.status_code == mock_response.status_code, (command, args)
            if app_response.status_code >= 400:
                assert app_response.text == mock_response.text, (command, args)
                assert app_response.headers["content-type"].startswith("text/plain")
            else:
                assert app_response.json() == mock_response.json(), (command, args)
                assert app_response.headers["content-type"].startswith("application/json")
