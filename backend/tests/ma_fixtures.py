"""Mock Music Assistant server: fixture data + dispatching MockTransport.

Fixture data mirrors the MA 2.10.x API models (music-assistant-models
1.1.205) as verified in unit 03: ProviderInstance, MediaItem/Track/Album,
ItemMapping with injected ``image`` field, MediaItemImage with opaque
``proxy_id``, BrowseFolder (media_type "folder", browse ``path``),
SearchResults. MA serializes ``external_ids`` as [type, value] pairs.

This is a snapshot for tests, not the contract — when in doubt, verify
against the MA source/docs (AGENTS.md fixtures-drift trap).
"""

import json
from typing import Any

import httpx

from app.ma.config import MAConfig

BASE = "http://ma.test:2291"
TOKEN = "test-token"

LOCAL = "local--1"
SPOTIFY = "spotify--s"
TIDAL = "tidal--t"
QOBUZ = "qobuz--q"

# Not in PROVIDERS: tests add it to simulate a provider appearing in MA
# after first start (unit 04 criterion 4).
QOBUZ_PROVIDER: dict[str, Any] = {
    "type": "music",
    "domain": "qobuz",
    "name": "Qobuz",
    "instance_id": QOBUZ,
    "supported_features": ["browse", "search"],
    "available": True,
    "is_streaming_provider": True,
}

# Fixed, realistic-looking MusicBrainz ids (uuid4 shape).
MB_ARTIST = "1a2b3c4d-0001-4a2b-8c3d-0000000000a1"
MB_ALBUM = "1a2b3c4d-0002-4a2b-8c3d-0000000000a2"
MB_RECORDING = "1a2b3c4d-0003-4a2b-8c3d-0000000000a3"
MB_TRACKID = "1a2b3c4d-0004-4a2b-8c3d-0000000000a4"
MB_LOCAL_RECORDING = "1a2b3c4d-0005-4a2b-8c3d-0000000000a5"
MB_LOCAL_TRACKID = "1a2b3c4d-0008-4a2b-8c3d-0000000000a8"
MB_LOCAL_ALBUM = "1a2b3c4d-0006-4a2b-8c3d-0000000000a6"
MB_LOCAL_ARTIST = "1a2b3c4d-0007-4a2b-8c3d-0000000000a7"

# Opaque imageproxy ids (MA injects these into API responses; the client
# must build <base>/imageproxy/<id> URLs, never the raw local path).
PROXY_ALBUM = "ab12" * 16
PROXY_ARTIST = "cd34" * 16
PROXY_LOCAL = "ef56" * 16
PROXY_PLAYLIST = "0f17" * 16

PROVIDERS: list[dict[str, Any]] = [
    {
        "type": "music",
        "domain": "filesystem",
        "name": "Local Files",
        "instance_id": LOCAL,
        "supported_features": ["browse", "search"],
        "available": True,
        "is_streaming_provider": False,
    },
    {
        "type": "music",
        "domain": "spotify",
        "name": "Spotify",
        "instance_id": SPOTIFY,
        "supported_features": ["browse", "search"],
        "available": True,
        "is_streaming_provider": True,
    },
    {
        "type": "music",
        "domain": "tidal",
        "name": "Tidal",
        "instance_id": TIDAL,
        "supported_features": ["browse"],
        "available": False,
        "is_streaming_provider": True,
    },
    {
        "type": "player",
        "domain": "chromecast",
        "name": "Chromecast",
        "instance_id": "chromecast",
        "supported_features": [],
        "available": True,
        "is_streaming_provider": None,
    },
]

LOCAL_TRACK: dict[str, Any] = {
    "item_id": "f-1",
    "provider": LOCAL,
    "name": "Midnight City",
    "media_type": "track",
    "uri": f"{LOCAL}://track/f-1",
    "duration": 245,
    # A local track carries the full MB set in its own external_ids.
    "external_ids": [
        ["musicbrainz_recordingid", MB_LOCAL_RECORDING],
        ["musicbrainz_trackid", MB_LOCAL_TRACKID],
        ["musicbrainz_albumid", MB_LOCAL_ALBUM],
        ["musicbrainz_artistid", MB_LOCAL_ARTIST],
    ],
    "artists": [
        {
            "item_id": "a-m83",
            "provider": LOCAL,
            "name": "M83",
            "media_type": "artist",
            "external_ids": [["musicbrainz_artistid", MB_LOCAL_ARTIST]],
        }
    ],
    "album": {
        "item_id": "al-dreaming",
        "provider": LOCAL,
        "name": "Hurry Up, We're Dreaming",
        "media_type": "album",
    },
    "metadata": {
        "images": [
            {
                # Local file path: must NOT be exposed; only via imageproxy.
                "type": "thumb",
                "path": "/media/music/M83/HurryUpWeAreDreaming/front.jpg",
                "provider": LOCAL,
                "remotely_accessible": False,
                "proxy_id": PROXY_LOCAL,
            }
        ]
    },
}

SPOTIFY_TRACK: dict[str, Any] = {
    "item_id": "T1",
    "provider": SPOTIFY,
    "name": "Get Lucky",
    "media_type": "track",
    "uri": f"{SPOTIFY}://track/T1",
    "duration": 369,
    # Streaming tracks anchor on the recording id; album/artist ids live on
    # the nested items (MA listings return full items here, ItemMappings in
    # shallower views).
    "external_ids": [
        ["musicbrainz_recordingid", MB_RECORDING],
        ["musicbrainz_trackid", MB_TRACKID],
    ],
    "artists": [
        {
            "item_id": "A1",
            "provider": SPOTIFY,
            "name": "Daft Punk",
            "media_type": "artist",
            "external_ids": [["musicbrainz_artistid", MB_ARTIST]],
        }
    ],
    "album": {
        "item_id": "AL1",
        "provider": SPOTIFY,
        "name": "Random Access Memories",
        "media_type": "album",
        "year": 2013,
        "external_ids": [["musicbrainz_albumid", MB_ALBUM], ["musicbrainz_artistid", MB_ARTIST]],
        "artists": [
            {"item_id": "A1", "provider": SPOTIFY, "name": "Daft Punk", "media_type": "artist"}
        ],
        "image": {
            "type": "thumb",
            "path": "https://i.scdn.co/image/AL1.jpg",
            "provider": SPOTIFY,
            "remotely_accessible": True,
            "proxy_id": PROXY_ALBUM,
        },
    },
    # No images of its own: MA's Track.image property falls back to album art.
    "metadata": {"images": []},
}

SPOTIFY_ARTIST: dict[str, Any] = {
    "item_id": "A1",
    "provider": SPOTIFY,
    "name": "Daft Punk",
    "media_type": "artist",
    "uri": f"{SPOTIFY}://artist/A1",
    "external_ids": [["musicbrainz_artistid", MB_ARTIST]],
    "image": {
        "type": "thumb",
        "path": "https://i.scdn.co/image/A1.jpg",
        "provider": SPOTIFY,
        "remotely_accessible": True,
        "proxy_id": PROXY_ARTIST,
    },
}

SPOTIFY_ALBUM: dict[str, Any] = {
    "item_id": "AL1",
    "provider": SPOTIFY,
    "name": "Random Access Memories",
    "media_type": "album",
    "uri": f"{SPOTIFY}://album/AL1",
    "year": 2013,
    "external_ids": [["musicbrainz_albumid", MB_ALBUM], ["musicbrainz_artistid", MB_ARTIST]],
    "artists": [
        {"item_id": "A1", "provider": SPOTIFY, "name": "Daft Punk", "media_type": "artist"}
    ],
    "image": {
        "type": "thumb",
        "path": "https://i.scdn.co/image/AL1.jpg",
        "provider": SPOTIFY,
        "remotely_accessible": True,
        "proxy_id": PROXY_ALBUM,
    },
}

SPOTIFY_PLAYLIST: dict[str, Any] = {
    "item_id": "PL1",
    "provider": SPOTIFY,
    "name": "Liked Songs",
    "media_type": "playlist",
    "uri": f"{SPOTIFY}://playlist/PL1",
    "image": {
        "type": "thumb",
        "path": "https://i.scdn.co/image/PL1.jpg",
        "provider": SPOTIFY,
        "remotely_accessible": True,
        "proxy_id": PROXY_PLAYLIST,
    },
}

_BROWSE_LOCAL_TOP = [
    {
        "item_id": "root",
        "provider": "library",
        "name": "..",
        "media_type": "folder",
        "path": "root",
    },
    {
        "item_id": "Music",
        "provider": LOCAL,
        "name": "Music",
        "media_type": "folder",
        "path": f"{LOCAL}://Music",
        "uri": f"{LOCAL}://Music",
    },
    {
        "item_id": "f-2",
        "provider": LOCAL,
        "name": "No Metadata",
        "media_type": "track",
        "uri": f"{LOCAL}://track/f-2",
        "duration": 0,
        "external_ids": [],
        "artists": [],
        "album": None,
        "metadata": {"images": []},
    },
]

_BROWSE_LOCAL_MUSIC = [
    {
        "item_id": "back",
        "provider": "filesystem",
        "name": "..",
        "media_type": "folder",
        "path": f"{LOCAL}://",
        "uri": f"{LOCAL}://",
    },
    dict(LOCAL_TRACK),
]

_BROWSE_SPOTIFY_TOP = [
    {
        "item_id": "back",
        "provider": "spotify",
        "name": "..",
        "media_type": "folder",
        "path": f"{SPOTIFY}://",
        "uri": f"{SPOTIFY}://",
    },
    {
        "item_id": "artists",
        "provider": SPOTIFY,
        "name": "Artists",
        "media_type": "folder",
        "path": f"{SPOTIFY}://artists",
        "uri": f"{SPOTIFY}://artists",
    },
    {
        "item_id": "albums",
        "provider": SPOTIFY,
        "name": "Albums",
        "media_type": "folder",
        "path": f"{SPOTIFY}://albums",
        "uri": f"{SPOTIFY}://albums",
    },
    {
        "item_id": "tracks",
        "provider": SPOTIFY,
        "name": "Tracks",
        "media_type": "folder",
        "path": f"{SPOTIFY}://tracks",
        "uri": f"{SPOTIFY}://tracks",
    },
    {
        "item_id": "playlists",
        "provider": SPOTIFY,
        "name": "Playlists",
        "media_type": "folder",
        "path": f"{SPOTIFY}://playlists",
        "uri": f"{SPOTIFY}://playlists",
    },
]

_BROWSE_SPOTIFY_ARTISTS = [
    {
        "item_id": "back",
        "provider": "spotify",
        "name": "..",
        "media_type": "folder",
        "path": f"{SPOTIFY}://",
        "uri": f"{SPOTIFY}://",
    },
    dict(SPOTIFY_ARTIST),
    {
        "item_id": "A2",
        "provider": SPOTIFY,
        "name": "The Weeknd",
        "media_type": "artist",
        "uri": f"{SPOTIFY}://artist/A2",
        "external_ids": [],
    },
]

_BROWSE_ARTIST_A1 = [
    {
        "item_id": "back",
        "provider": "spotify",
        "name": "..",
        "media_type": "folder",
        "path": f"{SPOTIFY}://artists",
        "uri": f"{SPOTIFY}://artists",
    },
    dict(SPOTIFY_ALBUM),
]

_BROWSE_ALBUM_AL1 = [
    {
        "item_id": "back",
        "provider": "spotify",
        "name": "..",
        "media_type": "folder",
        "path": f"{SPOTIFY}://artists/A1",
        "uri": f"{SPOTIFY}://artists/A1",
    },
    dict(SPOTIFY_TRACK),
]

BROWSE: dict[str | None, list[dict[str, Any]]] = {
    None: [
        {
            "item_id": "root",
            "provider": "filesystem",
            "name": "Local Files",
            "media_type": "folder",
            "path": f"{LOCAL}://",
            "uri": f"{LOCAL}://",
        },
        {
            "item_id": "root",
            "provider": "spotify",
            "name": "Spotify",
            "media_type": "folder",
            "path": f"{SPOTIFY}://",
            "uri": f"{SPOTIFY}://",
        },
    ],
    f"{LOCAL}://": _BROWSE_LOCAL_TOP,
    f"{LOCAL}://Music": _BROWSE_LOCAL_MUSIC,
    f"{SPOTIFY}://": _BROWSE_SPOTIFY_TOP,
    f"{SPOTIFY}://artists": _BROWSE_SPOTIFY_ARTISTS,
    f"{SPOTIFY}://artists/A1": _BROWSE_ARTIST_A1,
    f"{SPOTIFY}://albums/AL1": _BROWSE_ALBUM_AL1,
}

SEARCH: dict[str, Any] = {
    "artists": [dict(SPOTIFY_ARTIST)],
    "albums": [dict(SPOTIFY_ALBUM)],
    "tracks": [dict(SPOTIFY_TRACK), dict(LOCAL_TRACK)],
    "playlists": [dict(SPOTIFY_PLAYLIST)],
    "radio": [],
    "genres": [],
    "audiobooks": [],
    "podcasts": [],
    "sound_effects": [],
}

SEARCH_SPOTIFY_ONLY: dict[str, Any] = {
    "artists": [dict(SPOTIFY_ARTIST)],
    "albums": [dict(SPOTIFY_ALBUM)],
    "tracks": [dict(SPOTIFY_TRACK)],
    "playlists": [dict(SPOTIFY_PLAYLIST)],
    "radio": [],
    "genres": [],
    "audiobooks": [],
    "podcasts": [],
    "sound_effects": [],
}

# MA's /preview endpoint: intentionally relative to the MA webserver.
PREVIEW_URL = "/preview?token=eyJ-preview.abc123"
PREVIEW_URL_ABSOLUTE = "https://p.scdn.co/mp3-preview/abcdef12"


class MockMA:
    """Dispatches MA commands to the fixture data above and records requests.

    ``fail`` simulates MA being down or erroring: "connect" (unreachable),
    "http500", or "http401".
    """

    def __init__(
        self,
        fail: str | None = None,
        search_results: dict[str, Any] | None = None,
        preview_url: str = PREVIEW_URL,
        providers: list[dict[str, Any]] | None = None,
    ) -> None:
        self.fail = fail
        self.search_results = search_results
        self.preview_url = preview_url
        # Instance-level so tests can simulate MA provider churn (unit 04).
        self.providers = list(PROVIDERS) if providers is None else list(providers)
        self.requests: list[tuple[httpx.Request, dict[str, Any]]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append((request, body))
        command = body.get("command")
        args = body.get("args") or {}
        if self.fail == "connect":
            raise httpx.ConnectError("connection refused", request=request)
        if self.fail == "http500":
            return httpx.Response(500, text="internal error")
        if self.fail == "http401":
            return httpx.Response(401, text="unauthorized")
        if command == "providers":
            provider_type = args.get("provider_type")
            items = [p for p in self.providers if provider_type in (None, p["type"])]
            return httpx.Response(200, json=items)
        if command == "music/browse":
            items = BROWSE.get(args.get("path"))
            if items is None:
                return httpx.Response(400, text="no such browse path")
            return httpx.Response(200, json=items)
        if command == "music/search":
            results = {key: list(items) for key, items in (self.search_results or SEARCH).items()}
            allowed = args.get("providers")
            if allowed is not None:
                # MA restricts results to the requested provider instances.
                results = {
                    key: [item for item in items if item.get("provider") in allowed]
                    for key, items in results.items()
                }
            return httpx.Response(200, json=results)
        if command == "music/tracks/preview":
            return httpx.Response(200, json=self.preview_url)
        return httpx.Response(400, text=f"unknown command {command}")

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def client(self) -> Any:
        """A MusicAssistantClient pointed at this mock (test token set)."""
        from app.ma.client import MusicAssistantClient

        return MusicAssistantClient(
            MAConfig(base_url=BASE, access_token=TOKEN), transport=self.transport()
        )


def config() -> MAConfig:
    """Test config matching this fixture's base URL and token."""
    return MAConfig(base_url=BASE, access_token=TOKEN)
