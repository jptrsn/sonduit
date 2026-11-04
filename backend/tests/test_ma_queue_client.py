"""Contract tests for the MA queue/player seam (unit 01, criteria 1-7).

RED contract tests (TDD step 1): these exercise the frozen Step 2 interfaces
(app/ma/models.py PlayerInfo/QueueItemInfo/QueueSnapshot; app/ma/client.py
list_players/get_item_by_uri/queue_play_media/get_active_queue/queue_items/
player_cmd) and the Step 3 MockMA state machine (KITCHEN/BEDROOM/PLAYERS/
MOCK_SESSION_ID) before either exists — the red run is the deliverable.

Raw payloads mirror MA 2.10.6 verified against the source (music-assistant/
server tag 2.10.6 controllers/player_queues/controller.py and
controllers/players/controller.py; music-assistant/models 1.1.205 Player,
PlayerQueue, QueueItem) — intent "Verified external facts" 2-3, 11-12:

- ``players/all`` -> list of Player dicts; ``players/cmd/{action}`` args
  ``{"player_id"}``.
- ``player_queues/get_active_queue`` -> PlayerQueue dict or JSON null;
  ``player_queues/items`` -> list[QueueItem] with args ``{"queue_id",
  "limit", "offset": 0}`` (limit never > 500, fact 11); ``QueueItem`` has NO
  top-level ``uri`` key — the uri comes from ``media_item.uri`` — and its
  ``streamdetails`` never carries a ``path`` key (serialize="omit", fact 5).
- ``player_queues/play_media`` args ``{"queue_id", "media", "option",
  "shuffle": False}``; ``music/item_by_uri`` args ``{"uri"}``.
"""

import inspect
import json
import typing
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.ma.client import MAAPIError, MusicAssistantClient
from app.ma.config import MAConfig
from app.ma.models import PlayerInfo, QueueItemInfo, QueueSnapshot
from tests.ma_fixtures import (
    BASE,
    BEDROOM,
    KITCHEN,
    LOCAL,
    MOCK_SESSION_ID,
    PLAYERS,
    SPOTIFY,
    TOKEN,
    MockMA,
)


@pytest.fixture
async def ma() -> tuple[MockMA, MusicAssistantClient]:
    mock = MockMA()
    client = mock.client()
    try:
        yield mock, client
    finally:
        await client.aclose()


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> MusicAssistantClient:
    """A client pointed at MA's base URL with a per-test recording handler."""
    return MusicAssistantClient(
        MAConfig(base_url=BASE, access_token=TOKEN), transport=httpx.MockTransport(handler)
    )


def _null_result() -> httpx.Response:
    """MA serializes a None command result as the JSON document ``null``
    (2.10.6 webserver ``_localized_json_response`` -> ``web.json_response``)
    — never an empty body."""
    return httpx.Response(200, content=b"null", headers={"content-type": "application/json"})


def _queue_item(
    queue_id: str, queue_item_id: str, uri: str, title: str, artist: str | None
) -> dict[str, Any]:
    """Raw QueueItem dict (models 1.1.205): no top-level "uri", no
    "path" key inside streamdetails (both are the fixture-drift traps)."""
    return {
        "queue_id": queue_id,
        "queue_item_id": queue_item_id,
        "name": title,
        "duration": 245,
        "sort_index": 0,
        "streamdetails": None,
        "media_item": {
            "uri": uri,
            "name": title,
            "media_type": "track",
            "artists": [] if artist is None else [{"name": artist}],
        },
        "image": None,
        "index": 0,
        "available": True,
    }


async def test_list_players_posts_players_all_and_types_result() -> None:
    """Criterion 1: list_players POSTs {"command": "players/all"} and returns
    typed PlayerInfo; a payload without ``powered`` yields None."""
    requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json=[
                {
                    "player_id": KITCHEN,
                    "provider": "chromecast",
                    "type": "player",
                    "name": "Kitchen Speaker",
                    "available": True,
                    "powered": True,
                    "device_info": {"model": "HomePod mini", "manufacturer": "Apple"},
                    "playback_state": "playing",
                },
                {
                    "player_id": BEDROOM,
                    "provider": "chromecast",
                    "type": "player",
                    "name": "Bedroom Speaker",
                    "available": False,
                    "device_info": {},
                    "playback_state": "idle",
                },
            ],
        )

    client = _client(handler)
    try:
        players = await client.list_players()
    finally:
        await client.aclose()
    assert len(requests) == 1
    assert requests[0]["command"] == "players/all"
    assert requests[0]["args"] == {}
    assert all(isinstance(p, PlayerInfo) for p in players)
    assert [p.player_id for p in players] == [KITCHEN, BEDROOM]
    assert players[0] == PlayerInfo(
        player_id=KITCHEN, name="Kitchen Speaker", available=True, powered=True
    )
    assert players[1].powered is None


async def test_queue_play_media_single_call_exact_payload() -> None:
    """Criterion 2: queue_play_media sends exactly one player_queues/play_media
    with args {"queue_id", "media": [<uris in order>], "option": "replace",
    "shuffle": False} (shuffle:False pinned — human decision 2026-11-04,
    F3 resolution: the queue's own shuffle state must not reorder a
    positional plan)."""
    requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return _null_result()

    uris = [f"{LOCAL}://track/f-1", f"{SPOTIFY}://track/T1", f"{LOCAL}://track/f-2"]
    client = _client(handler)
    try:
        assert await client.queue_play_media(KITCHEN, uris) is None
    finally:
        await client.aclose()
    assert len(requests) == 1
    assert requests[0]["command"] == "player_queues/play_media"
    assert requests[0]["args"] == {
        "queue_id": KITCHEN,
        "media": uris,
        "option": "replace",
        "shuffle": False,
    }


async def test_queue_play_media_unknown_queue_raises_api_error() -> None:
    """Criterion 2: MA answering 400 (unknown queue) raises MAAPIError(400)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text="queue not found")

    client = _client(handler)
    try:
        with pytest.raises(MAAPIError) as excinfo:
            await client.queue_play_media("attic-speaker", [f"{LOCAL}://track/f-1"])
    finally:
        await client.aclose()
    assert excinfo.value.status_code == 400


async def test_get_active_queue_returns_snapshot_or_none() -> None:
    """Criterion 3: get_active_queue(known) -> QueueSnapshot (state "playing",
    current_index 0, current_item.title, next_item set); JSON null -> None."""
    requests: list[dict[str, Any]] = []
    player_queue = {
        "queue_id": KITCHEN,
        "active": True,
        "display_name": "Kitchen Speaker",
        "available": True,
        "items": 2,
        "current_index": 0,
        "state": "playing",
        "elapsed_time": 12.5,
        "current_item": _queue_item(
            KITCHEN, "qi-1", f"{LOCAL}://track/f-1", "Midnight City", "M83"
        ),
        "next_item": _queue_item(
            KITCHEN, "qi-2", f"{SPOTIFY}://track/T1", "Get Lucky", "Daft Punk"
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=player_queue)

    client = _client(handler)
    try:
        snap = await client.get_active_queue(KITCHEN)
    finally:
        await client.aclose()
    assert requests[0]["command"] == "player_queues/get_active_queue"
    assert requests[0]["args"] == {"player_id": KITCHEN}
    assert isinstance(snap, QueueSnapshot)
    assert snap.queue_id == KITCHEN
    assert snap.state == "playing"
    assert snap.current_index == 0
    assert snap.elapsed_time == 12.5
    assert isinstance(snap.current_item, QueueItemInfo)
    assert snap.current_item.queue_item_id == "qi-1"
    assert snap.current_item.title == "Midnight City"
    assert snap.current_item.artist == "M83"
    assert snap.current_item.uri == f"{LOCAL}://track/f-1"
    assert isinstance(snap.next_item, QueueItemInfo)
    assert snap.next_item.title == "Get Lucky"

    none_client = _client(lambda request: _null_result())
    try:
        assert await none_client.get_active_queue(BEDROOM) is None
    finally:
        await none_client.aclose()


async def test_player_cmd_posts_players_cmd_action() -> None:
    """Criterion 4: player_cmd(pid, "next") POSTs players/cmd/next with
    args {"player_id": pid}."""
    requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return _null_result()

    client = _client(handler)
    try:
        assert await client.player_cmd(KITCHEN, "next") is None
    finally:
        await client.aclose()
    assert requests[0]["command"] == "players/cmd/next"
    assert requests[0]["args"] == {"player_id": KITCHEN}


async def test_player_cmd_action_is_frozen_literal() -> None:
    """Criterion 4: the signature admits exactly the three whitelisted actions
    (Literal asserted type-level — the whitelist IS the contract, D6)."""
    param = inspect.signature(MusicAssistantClient.player_cmd).parameters["action"]
    assert typing.get_args(param.annotation) == ("play_pause", "next", "previous")


async def test_queue_items_args_limit_clamp_and_fields() -> None:
    """Criterion 5: queue_items passes limit through, never exceeds 500
    (fact 11); items carry queue_item_id/uri/title."""
    requests: list[dict[str, Any]] = []
    items = [
        _queue_item(KITCHEN, "qi-1", f"{LOCAL}://track/f-1", "Midnight City", "M83"),
        _queue_item(KITCHEN, "qi-2", f"{SPOTIFY}://track/T1", "Get Lucky", "Daft Punk"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=items)

    client = _client(handler)
    try:
        got = await client.queue_items(KITCHEN, 50)
        assert requests[0]["command"] == "player_queues/items"
        assert requests[0]["args"] == {"queue_id": KITCHEN, "limit": 50, "offset": 0}
        assert all(isinstance(i, QueueItemInfo) for i in got)
        assert [i.queue_item_id for i in got] == ["qi-1", "qi-2"]
        assert [i.uri for i in got] == [f"{LOCAL}://track/f-1", f"{SPOTIFY}://track/T1"]
        assert [i.title for i in got] == ["Midnight City", "Get Lucky"]
        assert got[0].duration == 245

        await client.queue_items(KITCHEN, 1000)
        assert requests[1]["args"] == {"queue_id": KITCHEN, "limit": 500, "offset": 0}
    finally:
        await client.aclose()


async def test_get_item_by_uri_raw_passthrough_and_error_semantics() -> None:
    """Criterion 6: get_item_by_uri POSTs music/item_by_uri {"uri"} and
    returns MA's raw dict; the mock's 404 not-found -> None; 500 -> raises."""
    raw_item = {
        "item_id": "f-1",
        "provider": LOCAL,
        "name": "Midnight City",
        "media_type": "track",
        "uri": f"{LOCAL}://track/f-1",
        "duration": 245,
    }
    requests: list[dict[str, Any]] = []
    uri = f"{LOCAL}://track/f-1"

    def ok(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=raw_item)

    client = _client(ok)
    try:
        item = await client.get_item_by_uri(uri)
    finally:
        await client.aclose()
    assert requests[0]["command"] == "music/item_by_uri"
    assert requests[0]["args"] == {"uri": uri}
    assert item == raw_item  # raw JSON, unchanged (U2's enrichment normalizes)

    not_found = _client(lambda request: httpx.Response(404, text="item not found"))
    try:
        assert await not_found.get_item_by_uri(uri) is None
    finally:
        await not_found.aclose()

    broken = _client(lambda request: httpx.Response(500, text="boom"))
    try:
        with pytest.raises(MAAPIError):
            await broken.get_item_by_uri(uri)
    finally:
        await broken.aclose()


async def test_mockma_lists_fixture_players_typed(ma) -> None:
    """Criteria 1/7: MockMA answers players/all with the two fixture players
    typed; bedroom unavailable pins the disabled-picker case (D7)."""
    mock, client = ma
    players = await client.list_players()
    by_id = {p.player_id: p for p in players}
    assert set(by_id) == {KITCHEN, BEDROOM}
    assert by_id[KITCHEN].available is True
    assert by_id[KITCHEN].powered is True
    assert by_id[BEDROOM].available is False
    assert by_id[BEDROOM].powered is False
    assert len(PLAYERS) == 2
    _, body = mock.requests[0]
    assert body["command"] == "players/all"
    assert body["args"] == {}


async def test_mockma_queue_state_machine(ma) -> None:
    """Criteria 3/4 + D7: play_media starts the queue (playing, index 0,
    titles joined from the track fixtures); next/previous advance and clamp;
    play_pause toggles playing<->paused. Deterministic, no timers."""
    _, client = ma
    uris = [f"{LOCAL}://track/f-1", f"{SPOTIFY}://track/T1", f"{LOCAL}://track/f-2"]
    await client.queue_play_media(KITCHEN, uris)

    snap = await client.get_active_queue(KITCHEN)
    assert snap is not None
    assert snap.state == "playing"
    assert snap.current_index == 0
    assert snap.current_item is not None
    assert snap.current_item.title == "Midnight City"
    assert snap.current_item.artist == "M83"
    assert snap.next_item is not None
    assert snap.next_item.title == "Get Lucky"

    await client.player_cmd(KITCHEN, "next")
    snap = await client.get_active_queue(KITCHEN)
    assert snap.current_index == 1
    assert snap.current_item is not None
    assert snap.current_item.title == "Get Lucky"

    await client.player_cmd(KITCHEN, "next")
    await client.player_cmd(KITCHEN, "next")  # clamped at the last item
    snap = await client.get_active_queue(KITCHEN)
    assert snap.current_index == 2
    assert snap.current_item is not None
    assert snap.current_item.title == "No Metadata"
    assert snap.current_item.artist is None
    assert snap.next_item is None

    for _ in range(4):
        await client.player_cmd(KITCHEN, "previous")  # clamped at 0
    snap = await client.get_active_queue(KITCHEN)
    assert snap.current_index == 0

    await client.player_cmd(KITCHEN, "play_pause")
    snap = await client.get_active_queue(KITCHEN)
    assert snap.state == "paused"
    await client.player_cmd(KITCHEN, "play_pause")
    snap = await client.get_active_queue(KITCHEN)
    assert snap.state == "playing"

    # Criterion 3 "unknown -> None": MA types get_active_queue as
    # PlayerQueue | None and answers null for an unregistered player —
    # MockMA must mirror that (not a 400; U2's routes pre-check separately).
    assert await client.get_active_queue("attic-speaker") is None


async def test_mockma_queue_items_ids_uris_and_session(ma) -> None:
    """Criteria 5/7: queue_items returns qi-1..n stamped in RECEIVED URI
    order; the queue carries the fixed mock session id."""
    mock, client = ma
    uris = [f"{SPOTIFY}://track/T1", f"{LOCAL}://track/f-1", f"{LOCAL}://track/f-2"]
    await client.queue_play_media(KITCHEN, uris)
    items = await client.queue_items(KITCHEN, 500)
    assert [i.queue_item_id for i in items] == ["qi-1", "qi-2", "qi-3"]
    assert [i.uri for i in items] == uris
    assert [i.title for i in items] == ["Get Lucky", "Midnight City", "No Metadata"]
    assert mock.queues[KITCHEN]["session_id"] == MOCK_SESSION_ID


async def test_mockma_empty_media_never_crashes_the_snapshot(ma) -> None:
    """Review PR 19 round 1, F1: play_media with an empty media list (U2's
    play on an empty playlist) must not turn the shared mock into an
    IndexError — MA's PlayerQueue.current_item/next_item are Optional
    (models 1.1.205), so the pointers are null for an empty queue."""
    _, client = ma
    await client.queue_play_media(KITCHEN, [])
    snap = await client.get_active_queue(KITCHEN)
    assert snap is not None
    assert snap.current_item is None
    assert snap.next_item is None
    assert await client.queue_items(KITCHEN, 500) == []
    # MA answers [] for an unknown queue id too (queues_controller items():
    # queue_data.get(queue_id) is None -> []) — pin the status+body so the
    # mock cannot drift back to a 400 (parity compares app-vs-same-handler).
    assert await client.queue_items("attic-speaker", 500) == []


async def test_mockma_get_item_by_uri(ma) -> None:
    """Criterion 6: get_item_by_uri returns MA's raw item for a fixture URI
    and None on MA's not-found error."""
    _, client = ma
    item = await client.get_item_by_uri(f"{LOCAL}://track/f-1")
    assert item is not None
    assert item["name"] == "Midnight City"
    assert item["uri"] == f"{LOCAL}://track/f-1"
    assert item["media_type"] == "track"
    assert await client.get_item_by_uri(f"{LOCAL}://track/nope") is None


async def test_mockma_play_is_deterministic_and_unknown_queue_400s() -> None:
    """Criterion 7: identical plays stamp identical queue_item_ids and
    session_id; play_media on an unknown queue -> HTTP 400 plain text (D7,
    like MA's plain-text command errors)."""
    mock = MockMA()
    client = mock.client()
    uris = [f"{LOCAL}://track/f-1", f"{SPOTIFY}://track/T1", f"{LOCAL}://track/f-2"]
    try:
        await client.queue_play_media(KITCHEN, uris)
        first = [i.queue_item_id for i in await client.queue_items(KITCHEN, 500)]
        await client.queue_play_media(KITCHEN, uris)
        second = [i.queue_item_id for i in await client.queue_items(KITCHEN, 500)]
        assert first == second == ["qi-1", "qi-2", "qi-3"]
        assert mock.queues[KITCHEN]["session_id"] == MOCK_SESSION_ID
    finally:
        await client.aclose()

    unknown = MockMA()
    request = httpx.Request(
        "POST",
        f"{BASE}/api",
        content=json.dumps(
            {
                "message_id": "m-unknown",
                "command": "player_queues/play_media",
                "args": {
                    "queue_id": "attic-speaker",
                    "media": [f"{LOCAL}://track/f-1"],
                    "option": "replace",
                },
            }
        ).encode(),
    )
    response = unknown.handler(request)
    assert response.status_code == 400
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text


async def test_b2_tripwire_mockma_has_no_stream_url_command() -> None:
    """B2 (blockers.md) / invariant 18 tripwire.

    Verified against MA 2.10.6: the command API mints no per-item stream
    URL (0 of 186 commands; ``StreamDetails.path`` is serialize-omit), so
    full-track URLs only exist as queue-session URLs (play_media, shipped
    PR #20) and the only item-keyed URL is the 60 s preview token route.
    Plans therefore carry ``stream_url: None`` and previews resolve lazily.

    If this test fails because one of these command names now ANSWERS in
    MockMA, that means MA grew the command API we were missing — do not
    just delete the entry: re-open B2, revisit invariant 18, and re-decide
    whether full-track sync can bypass the queue flow.
    """
    mock = MockMA()
    for command in (
        "music/get_stream_url",
        "music/stream_url",
        "music/tracks/stream",
        "player_queues/get_stream_url",
        "players/get_stream_url",
        "streams/get_url",
    ):
        request = httpx.Request(
            "POST",
            f"{BASE}/api",
            content=json.dumps({"message_id": "m-b2", "command": command, "args": {}}).encode(),
        )
        response = mock.handler(request)
        assert response.status_code == 400, command
        assert "unknown command" in response.text, command
