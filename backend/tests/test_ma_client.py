"""Client-level tests for the MA provider client (unit 03, criteria 1-5).

Each test cites the completion criterion it guards; fixtures mirror MA's
2.10.x API shapes (tests/ma_fixtures.py).
"""

import httpx
import pytest

from app.ma.client import (
    MAAPIError,
    MAAuthenticationError,
    MAConnectionError,
    MusicAssistantClient,
)
from app.ma.config import MAConfig
from app.ma.models import ProviderInfo
from tests.ma_fixtures import (
    BASE,
    LOCAL,
    MB_ALBUM,
    MB_ARTIST,
    MB_LOCAL_ALBUM,
    MB_LOCAL_ARTIST,
    MB_LOCAL_RECORDING,
    MB_RECORDING,
    PREVIEW_URL_ABSOLUTE,
    PROXY_ALBUM,
    PROXY_ARTIST,
    PROXY_LOCAL,
    PROXY_PLAYLIST,
    SEARCH_SPOTIFY_ONLY,
    SPOTIFY,
    SPOTIFY_ALBUM,
    SPOTIFY_TRACK,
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


async def test_list_providers_returns_active_and_inactive(ma) -> None:
    """Criterion 1: list_providers returns active and inactive providers with correct fields."""
    mock, client = ma
    providers = await client.list_providers()
    by_id = {p.provider_id: p for p in providers}
    assert by_id[LOCAL] == ProviderInfo(
        provider_id=LOCAL,
        domain="filesystem_local",
        name="Local Files",
        type="music",
        active=True,
    )
    assert by_id[SPOTIFY].active is True
    assert by_id["tidal--t"].active is False
    assert by_id["chromecast"].type == "player"
    # The command API shape: message_id + command + args, Bearer token sent.
    request, body = mock.requests[0]
    assert body["command"] == "providers"
    assert body["message_id"]
    assert request.headers["authorization"] == f"Bearer {TOKEN}"


async def test_list_providers_music_only_filter(ma) -> None:
    """Criterion 1: an optional provider_type filter passes through to MA."""
    mock, client = ma
    providers = await client.list_providers(provider_type="music")
    assert [p.provider_id for p in providers] == [LOCAL, SPOTIFY, "tidal--t"]
    _, body = mock.requests[0]
    assert body["args"] == {"provider_type": "music"}


async def test_browse_root_lists_browsable_providers(ma) -> None:
    """Criterion 2: browse at the root returns one folder per provider."""
    mock, client = ma
    items = await client.browse()
    assert [(i.name, i.path) for i in items] == [
        ("Local Files", f"{LOCAL}://"),
        ("Spotify", f"{SPOTIFY}://"),
    ]
    assert all(i.is_folder for i in items)
    _, body = mock.requests[0]
    assert body["command"] == "music/browse"
    assert body["args"] == {}  # root: no path arg


async def test_browse_local_provider_walks_to_tracks(ma) -> None:
    """Criterion 2: local provider shape - top level, then a directory of tracks."""
    _, client = ma
    top = await client.browse(provider=LOCAL)
    folders = [i for i in top if i.is_folder and i.name != ".."]
    assert [(i.name, i.path) for i in folders] == [("Music", f"{LOCAL}://Music")]
    loose = [i for i in top if i.media_type == "track"][0]
    assert loose.track is not None
    assert loose.track.title == "No Metadata"

    tracks = await client.browse(path=f"{LOCAL}://Music")
    track = next(i for i in tracks if i.media_type == "track")
    assert track.track is not None
    assert track.track.provider_item_id == "f-1"
    assert track.name == "Midnight City"


async def test_track_candidate_normalization_local(ma) -> None:
    """Criterion 2: normalization into TrackCandidate (identity, metadata, MB ids, artwork)."""
    _, client = ma
    tracks = await client.browse(path=f"{LOCAL}://Music")
    track = next(i for i in tracks if i.media_type == "track").track
    assert track is not None
    assert track.provider == LOCAL
    assert track.provider_item_id == "f-1"
    assert track.title == "Midnight City"
    assert track.artist == "M83"
    assert track.album == "Hurry Up, We're Dreaming"
    assert track.duration == 245
    # MB ids: the recording id is the anchor, not the album-track id.
    assert track.mb_track_id == MB_LOCAL_RECORDING
    assert track.mb_album_id == MB_LOCAL_ALBUM
    assert track.mb_artist_id == MB_LOCAL_ARTIST
    # Artwork: local files are exposed via the imageproxy URL, never the path.
    assert track.artwork_url == f"{BASE}/imageproxy/{PROXY_LOCAL}"
    assert track.uri == f"{LOCAL}://track/f-1"


async def test_browse_streaming_provider_walks_artists_albums_tracks(ma) -> None:
    """Criterion 2: streaming provider shape - artists -> albums -> tracks."""
    _, client = ma
    top = await client.browse(provider=SPOTIFY)
    assert [i.name for i in top if i.is_folder and i.name != ".."] == [
        "Artists",
        "Albums",
        "Tracks",
        "Playlists",
    ]

    artists = await client.browse(path=f"{SPOTIFY}://artists")
    artist = next(i for i in artists if i.media_type == "artist")
    assert artist.name == "Daft Punk"
    assert artist.artwork_url == f"{BASE}/imageproxy/{PROXY_ARTIST}"

    albums = await client.browse(path=f"{SPOTIFY}://artists/A1")
    album = next(i for i in albums if i.media_type == "album")
    assert album.name == "Random Access Memories"
    assert album.artwork_url == f"{BASE}/imageproxy/{PROXY_ALBUM}"

    tracks = await client.browse(path=f"{SPOTIFY}://albums/AL1")
    track = next(i for i in tracks if i.media_type == "track").track
    assert track is not None
    assert track.title == "Get Lucky"
    assert track.artist == "Daft Punk"
    assert track.album == "Random Access Memories"
    assert track.duration == 369
    assert track.mb_track_id == MB_RECORDING
    # Album/artist MB ids come from the nested items, not the track itself.
    assert track.mb_album_id == MB_ALBUM
    assert track.mb_artist_id == MB_ARTIST
    # No images of its own: artwork falls back to the album art.
    assert track.artwork_url == f"{BASE}/imageproxy/{PROXY_ALBUM}"


async def test_search_returns_combined_results(ma) -> None:
    """Criterion 3: search returns combined cross-provider results."""
    _, client = ma
    results = await client.search("midnight")
    assert [r.media_type for r in results] == ["artist", "album", "track", "track", "playlist"]
    assert {r.provider for r in results} == {SPOTIFY, LOCAL}
    spotify_track = next(r for r in results if r.provider == SPOTIFY and r.media_type == "track")
    assert spotify_track.name == "Get Lucky"
    assert spotify_track.mb_track_id == MB_RECORDING
    assert spotify_track.mb_album_id == MB_ALBUM
    assert spotify_track.artist == "Daft Punk"
    local_track = next(r for r in results if r.provider == LOCAL)
    assert local_track.name == "Midnight City"
    assert local_track.mb_track_id == MB_LOCAL_RECORDING
    assert local_track.mb_artist_id == MB_LOCAL_ARTIST
    playlist = next(r for r in results if r.media_type == "playlist")
    assert playlist.artwork_url == f"{BASE}/imageproxy/{PROXY_PLAYLIST}"


async def test_search_honors_provider_filter() -> None:
    """Criterion 3: search respects the optional provider filter."""
    mock = MockMA(search_results=SEARCH_SPOTIFY_ONLY)
    client = mock.client()
    try:
        results = await client.search("get lucky", providers=[SPOTIFY])
        assert all(r.provider == SPOTIFY for r in results)
        _, body = mock.requests[0]
        assert body["command"] == "music/search"
        assert body["args"]["providers"] == [SPOTIFY]
        assert body["args"]["search_query"] == "get lucky"
    finally:
        await client.aclose()


async def test_get_stream_url_returns_ma_provided_token_url(ma) -> None:
    """Criterion 4: get_stream_url returns the token-bearing URL MA provides."""
    mock, client = ma
    stream = await client.get_stream_url(LOCAL, "f-1")
    # MA-hosted preview: relative, absolutized against the MA base URL.
    assert stream.stream_url == f"{BASE}/preview?token=eyJ-preview.abc123"
    assert stream.uri == f"{LOCAL}://track/f-1"
    assert stream.quality is None
    _, body = mock.requests[0]
    assert body["command"] == "music/tracks/preview"
    assert body["args"] == {"provider_instance_id_or_domain": LOCAL, "item_id": "f-1"}


async def test_get_stream_url_passthrough_absolute_url() -> None:
    """Criterion 4: absolute provider-provided preview URLs pass through."""
    mock = MockMA(preview_url=PREVIEW_URL_ABSOLUTE)
    client = mock.client()
    try:
        stream = await client.get_stream_url(SPOTIFY, "T1", quality="q128")
        assert stream.stream_url == PREVIEW_URL_ABSOLUTE
        assert stream.quality == "q128"
        assert stream.uri == f"{SPOTIFY}://track/T1"
    finally:
        await client.aclose()


async def test_artwork_url_for_album_and_track_items() -> None:
    """Criterion 5: artwork URL extraction works for album and track items."""
    mock = MockMA()
    client = mock.client()
    try:
        # Album item with an injected proxy id -> imageproxy URL.
        assert client.get_artwork_url(SPOTIFY, SPOTIFY_ALBUM) == f"{BASE}/imageproxy/{PROXY_ALBUM}"
        # Track item with no images of its own -> album art fallback.
        assert client.get_artwork_url(SPOTIFY, SPOTIFY_TRACK) == f"{BASE}/imageproxy/{PROXY_ALBUM}"
        # Item with a remote path and no proxy id -> the remote path.
        remote = {
            "item_id": "x",
            "image": {
                "type": "thumb",
                "path": "https://img.example/a.jpg",
                "remotely_accessible": True,
            },
        }
        assert client.get_artwork_url(SPOTIFY, remote) == "https://img.example/a.jpg"
        # Item with only a local path -> None (never expose local paths).
        local_only = {
            "item_id": "y",
            "image": {"type": "thumb", "path": "/media/a.jpg", "remotely_accessible": False},
        }
        assert client.get_artwork_url(LOCAL, local_only) is None
    finally:
        await client.aclose()


async def test_ma_http_error_raises_api_error() -> None:
    """Criterion 6 (client layer): MA HTTP errors surface as typed errors."""
    mock = MockMA(fail="http500")
    client = mock.client()
    try:
        with pytest.raises(MAAPIError) as excinfo:
            await client.list_providers()
        assert excinfo.value.status_code == 500
    finally:
        await client.aclose()


async def test_ma_auth_error_raises_auth_error() -> None:
    """Criterion 6 (client layer): a rejected token is an auth error."""
    mock = MockMA(fail="http401")
    client = mock.client()
    try:
        with pytest.raises(MAAuthenticationError):
            await client.list_providers()
    finally:
        await client.aclose()


async def test_ma_unreachable_raises_connection_error() -> None:
    """Criterion 6 (client layer): an unreachable MA is a connection error."""
    mock = MockMA(fail="connect")
    client = mock.client()
    try:
        with pytest.raises(MAConnectionError):
            await client.browse()
    finally:
        await client.aclose()


async def test_no_token_omits_bearer_header() -> None:
    """The Bearer header is sent only when an access token is configured."""
    mock = MockMA()
    client = MusicAssistantClient(MAConfig(base_url=BASE), transport=mock.transport())
    try:
        await client.list_providers()
        request, _ = mock.requests[0]
        assert "authorization" not in request.headers
    finally:
        await client.aclose()


async def test_timeout_raises_connection_error() -> None:
    """A hung MA connection surfaces as MAConnectionError (criterion 6)."""

    def hang(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    client = MusicAssistantClient(
        MAConfig(base_url=BASE, timeout=0.01), transport=httpx.MockTransport(hang)
    )
    try:
        with pytest.raises(MAConnectionError, match="timed out"):
            await client.list_providers()
    finally:
        await client.aclose()


async def test_config_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Env-driven config with sane defaults (AGENTS.md)."""
    monkeypatch.delenv("MA_BASE_URL", raising=False)
    monkeypatch.delenv("MA_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("MA_STREAM_BASE_URL", raising=False)
    cfg = MAConfig.from_env()
    assert cfg.base_url == "http://homeassistant:2291"
    assert cfg.access_token == ""
    assert cfg.has_token is False
    # Stream server defaults to API port + 2.
    assert cfg.stream_base_url == "http://homeassistant:2293"
    assert cfg.api_url == "http://homeassistant:2291/api"

    monkeypatch.setenv("MA_BASE_URL", "http://ma.local:8095/")
    monkeypatch.setenv("MA_ACCESS_TOKEN", " tok ")
    cfg = MAConfig.from_env()
    assert cfg.base_url == "http://ma.local:8095"
    assert cfg.access_token == "tok"
    assert cfg.stream_base_url == "http://ma.local:8097"

    monkeypatch.setenv("MA_STREAM_BASE_URL", "http://stream.local:9999/")
    cfg = MAConfig.from_env()
    assert cfg.stream_base_url == "http://stream.local:9999"


# ---------------------------------------------------------------------------
# Unit 04 step 1: the playlist-mirror client surface (unit-04 frozen contract,
# intent facts 9/10/11/12). Each method must issue EXACTLY its command with
# the pinned arg set, over MockMA's in-memory playlist store.
# ---------------------------------------------------------------------------


async def test_playlist_library_items_issues_pinned_command(ma) -> None:
    """U4 criterion 5 (client half): one command, FULL pinned arg set, raw
    Playlist dicts unchanged (fact 9/11)."""
    mock, client = ma
    created = await client.playlist_create("Road Trip")
    before = len(mock.requests)
    items = await client.playlist_library_items(provider="builtin")
    assert len(mock.requests) == before + 1  # exactly one MA command
    _, body = mock.requests[-1]
    assert body["command"] == "music/playlists/library_items"
    assert body["args"] == {"provider": "builtin", "search": None, "limit": 500, "offset": 0}
    # Fact 11 shape passes through unchanged; the internal track list is not
    # part of the listing dict.
    assert items == [
        {
            "item_id": created["item_id"],
            "name": "Road Trip",
            "provider": "builtin",
            "uri": created["uri"],
        }
    ]
    # Provider filter is honored by the mock store (S2's mirror-set read).
    assert await client.playlist_library_items(provider="spotify") == []


async def test_playlist_library_items_honors_limit_offset(ma) -> None:
    """U4 criterion 5 (client half): limit/offset pass through in the args
    and slice the listing."""
    mock, client = ma
    await client.playlist_create("A")
    await client.playlist_create("B")
    page = await client.playlist_library_items(limit=1, offset=1)
    _, body = mock.requests[-1]
    assert body["args"] == {"provider": None, "search": None, "limit": 1, "offset": 1}
    assert [p["name"] for p in page] == ["B"]


async def test_playlist_create_returns_created_playlist(ma) -> None:
    """Fact 9: create_playlist(name) — builtin default, returns the raw
    Playlist dict (carries item_id + uri); the store holds it."""
    mock, client = ma
    created = await client.playlist_create("Road Trip")
    _, body = mock.requests[-1]
    assert body["command"] == "music/playlists/create_playlist"
    assert body["args"] == {"name": "Road Trip"}
    assert created["name"] == "Road Trip"
    assert created["provider"] == "builtin"  # media_types/provider omitted
    assert isinstance(created["item_id"], int)
    assert created["uri"] == f"builtin://playlist/{created['item_id']}"
    assert mock.playlists[created["item_id"]]["uris"] == []


@pytest.mark.parametrize("bad_name", ["a/b", "c\\d", "x..y"])
async def test_playlist_create_rejects_unsafe_name(ma, bad_name: str) -> None:
    """Fact 12: MA's is_safe_name (helpers/security.py:33-35 @2.10.6)
    rejects /, \\ and .. — MAAPIError, store unchanged."""
    mock, client = ma
    seeded = await client.playlist_create("Keep Me")
    with pytest.raises(MAAPIError):
        await client.playlist_create(bad_name)
    assert list(mock.playlists) == [seeded["item_id"]]


async def test_playlist_add_tracks_returns_background_task(ma) -> None:
    """Fact 9/10: add_playlist_tracks(db_playlist_id, uris) returns the
    BackgroundTask dict and appends the URIs in order."""
    mock, client = ma
    created = await client.playlist_create("Road Trip")
    uris = [f"{LOCAL}://track/f-1", f"{SPOTIFY}://track/T1"]
    task = await client.playlist_add_tracks(created["item_id"], uris)
    _, body = mock.requests[-1]
    assert body["command"] == "music/playlists/add_playlist_tracks"
    assert body["args"] == {"db_playlist_id": created["item_id"], "uris": uris}
    assert set(task) == {"id", "status"}
    assert task["id"]
    assert task["status"] == "success"  # default knob: completes immediately
    assert mock.playlists[created["item_id"]]["uris"] == uris


async def test_playlist_add_tracks_missing_playlist_raises(ma) -> None:
    """Fact 9: a db id the store doesn't know is a command error →
    MAAPIError."""
    _, client = ma
    with pytest.raises(MAAPIError):
        await client.playlist_add_tracks(9999, [f"{LOCAL}://track/f-1"])


async def test_task_get_returns_task_dict(ma) -> None:
    """Fact 9: tasks/get(task_id) returns the BackgroundTask dict."""
    mock, client = ma
    created = await client.playlist_create("Road Trip")
    task = await client.playlist_add_tracks(created["item_id"], [f"{LOCAL}://track/f-1"])
    polled = await client.task_get(task["id"])
    _, body = mock.requests[-1]
    assert body["command"] == "tasks/get"
    assert body["args"] == {"task_id": task["id"]}
    assert polled == {"id": task["id"], "status": "success"}


async def test_task_get_poll_sequence_transitions_running_to_success() -> None:
    """Fact 9: the pending→success knob — the poll sequence a bounded
    task_get loop observes before the done status."""
    mock = MockMA(task_running_polls=2)
    client = mock.client()
    try:
        created = await client.playlist_create("Road Trip")
        task = await client.playlist_add_tracks(created["item_id"], [f"{LOCAL}://track/f-1"])
        assert task["status"] == "pending"  # in flight, not done
        statuses = [(await client.task_get(task["id"]))["status"] for _ in range(3)]
        assert statuses == ["running", "running", "success"]
    finally:
        await client.aclose()


async def test_playlist_tracks_reads_ordered_uris(ma) -> None:
    """Fact 9 (orchestrator addition, U4/S2): music/playlists/playlist_tracks
    args {"item_id", "provider_instance_id_or_domain" == "builtin" default}
    (playlists.py:126-132 @2.10.6) — the stateless membership read the
    coordinator's 'identical ordered URI list' test runs on. Returns MA's
    serialized items unchanged; missing playlist -> MAAPIError."""
    mock, client = ma
    created = await client.playlist_create("Road Trip")
    uris = [f"{LOCAL}://track/f-1", f"{LOCAL}://track/f-2"]
    await client.playlist_add_tracks(created["item_id"], uris)
    tracks = await client.playlist_tracks(created["item_id"])
    _, body = mock.requests[-1]
    assert body["command"] == "music/playlists/playlist_tracks"
    assert body["args"] == {
        "item_id": created["item_id"],
        "provider_instance_id_or_domain": "builtin",
    }
    assert [track["uri"] for track in tracks] == uris
    from app.ma.client import MAAPIError

    with pytest.raises(MAAPIError):
        await client.playlist_tracks(99999)


async def test_playlist_remove_deletes(ma) -> None:
    """Fact 9: music/playlists/remove args {"item_id": <db id>} — deletes
    from the store (gone from the listing)."""
    mock, client = ma
    created = await client.playlist_create("Road Trip")
    await client.playlist_remove(created["item_id"])
    _, body = mock.requests[-1]
    assert body["command"] == "music/playlists/remove"
    assert body["args"] == {"item_id": created["item_id"]}
    assert mock.playlists == {}
    assert await client.playlist_library_items() == []


async def test_playlist_remove_missing_raises(ma) -> None:
    """Fact 9: removing an id the store doesn't know → MAAPIError."""
    _, client = ma
    with pytest.raises(MAAPIError):
        await client.playlist_remove(1234)
