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

# The deterministic token ``auth/token/create`` answers with (app-distribution
# U05). Fixed rather than random so the callback tests can pin "the stored row
# holds exactly what MA minted" — and so a token value that must never appear in
# a log, a body, or a redirect is a known string the assertions can search for.
# Fixture data only: the command's SHAPE is pinned against
# music-assistant/client v1.8.1 music_assistant_client/auth.py:26-40 in
# tests/test_ma_credentials.py, never against this mock (AGENTS.md's
# fixtures-drift trap).
MINTED_TOKEN = "ma-long-lived-minted-token-0f2a3b4c"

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
        # unit-01 (intent-8 fact 3): the local-disk provider's real MA domain
        # is filesystem_local — the network filesystems are separate domains.
        # "filesystem" (this fixture's old value) is not a real domain.
        "domain": "filesystem_local",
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
    # unit-01 (intent-8 facts 2/4/7, B3 amendment): the serialized Track has
    # NO top-level ``url``, and its track mapping carries ``url: null`` —
    # ``_parse_track_impl`` (@2.10.13:2437) passes no ``url=``; live-verified
    # ``"url": null`` on the add-on's ``music/item_by_uri`` (2026-11-25). The
    # file identity is ``item_id`` (``file_item.relative_path``,
    # provider-relative — live-verified shape
    # ``"SonduitTest/ForkTest/0Alpha.mp3"``) COMPOSED with the
    # operator-declared scan root (fact 7); MA's change token is ``details``
    # (fact 4 — ``str(int(st_mtime))``). The test scan root is ``/media``
    # (the add-on's media share), so this mapping composes the old
    # fabricated-path value byte-for-byte and the redirect assertions stand.
    "provider_mappings": [
        {
            "item_id": "local/Music/daft-punk/one.flac",
            "provider_domain": "filesystem_local",
            "provider_instance": LOCAL,
            "available": True,
            "in_library": True,
            "is_unique": False,
            "audio_format": {},
            "url": None,
            "details": "1730000000",
        }
    ],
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

# unit-05: a local-file track whose MA path is OUTSIDE the HA media_source
# /media/ namespace (/share/...): the honest-error-0 arm of stream/download.
# The provider is the bare ``local`` (not the ``local--1`` instance id) so
# its uri cannot collide with the frozen "No Metadata" f-2 dispatch above.
LOCAL_TRACK_OUTSIDE: dict[str, Any] = {
    "item_id": "f-2",
    "provider": "local",
    "name": "Share Mount",
    "media_type": "track",
    "uri": "local://track/f-2",
    "duration": 201,
    "external_ids": [],
    "artists": [],
    "album": None,
    "metadata": {"images": []},
    # unit-01 (facts 2/4/7): same wire shape — the mapping carries
    # ``url: null`` and the identity is the relative ``item_id``. This arm
    # composes OUTSIDE the media namespace: its test declares the scan root
    # as ``/share``, so eligibility's second gate (not the first) is what
    # rejects it.
    "provider_mappings": [
        {
            "item_id": "nas/music/two.flac",
            "provider_domain": "filesystem_local",
            "provider_instance": "local",
            "available": True,
            "in_library": True,
            "is_unique": False,
            "audio_format": {},
            "url": None,
            "details": "1730000001",
        }
    ],
}

# unit-01 D5's drift guard: a filesystem_local item whose dict carries ONLY a
# top-level ``url`` and no ``provider_mappings`` — the shape ma_fixtures used
# to invent and the real MA serialization never produces (intent-8 fact 2).
# It MUST NOT redirect: it is the negative control proving stream/download
# reads the mapping rather than a flat key, and the reason the fixture
# correction above is verifiable rather than self-consistent. Pinned by
# tests/test_sync_eligibility.py's AST walk (it is the sanctioned exception).
LOCAL_TRACK_FLAT_URL: dict[str, Any] = {
    "item_id": "f-3",
    "provider": LOCAL,
    "name": "Drift Guard",
    "media_type": "track",
    "uri": f"{LOCAL}://track/f-3",
    "duration": 180,
    "external_ids": [],
    "artists": [],
    "album": None,
    "metadata": {"images": []},
    "url": "/media/local/Music/daft-punk/drift.flac",
}

# unit-01 review F1 (kept after the B3 amendment as the primary-source arm):
# a track built from MA 2.10.13's REAL track-mapping field set —
# ``_parse_track_impl`` (``providers/filesystem_local/__init__.py:2437``)
# passes only item_id / provider_domain / provider_instance / audio_format /
# details / in_library, and the wire carries ``url`` as None (live-verified
# on the HA add-on, 2026-11-25). ``ProviderMapping.url`` is documented
# "link to provider details page if exists" (models 1.1.205
# ``provider_mapping.py:34-35``) and no MA provider ever puts a filesystem
# path — let alone a ``/media/`` one — in it. Under the declared-root
# amendment this arm REDIRECTS (``item_id`` + scan root is the path source);
# it is what the fabricated mapping ``url`` could never substitute for.
LOCAL_TRACK_MA_REAL: dict[str, Any] = {
    "item_id": "Music/daft-punk/get-lucky.flac",
    "provider": LOCAL,
    "name": "Get Lucky",
    "media_type": "track",
    "uri": f"{LOCAL}://track/Music/daft-punk/get-lucky.flac",
    "duration": 240,
    "external_ids": [],
    "artists": [],
    "album": None,
    "metadata": {"images": []},
    "provider_mappings": [
        {
            "item_id": "Music/daft-punk/get-lucky.flac",
            "provider_domain": "filesystem_local",
            "provider_instance": LOCAL,
            "available": True,
            "in_library": True,
            "is_unique": None,
            "audio_format": {"content_type": "flac", "sample_rate": 44100},
            "url": None,
            "details": "1730000002",
        }
    ],
}

SPOTIFY_TRACK: dict[str, Any] = {
    "item_id": "T1",
    "provider": SPOTIFY,
    "name": "Get Lucky",
    "media_type": "track",
    "uri": f"{SPOTIFY}://track/T1",
    "duration": 369,
    # unit-01 (facts 2/10): a streaming-provider track carries no
    # HA-servable mapping — the real serialization has no top-level ``url``
    # at all, and the mapping list is empty (nothing local exists).
    "provider_mappings": [],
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

# Fixture players for the queue/player seam (unit 01 criteria 1/7, intent 5
# D7): raw serialized MA Player dicts (music-assistant-models 1.1.205
# player.py). The bedroom pair available/powered False pins the
# disabled-picker case; playback_state mirrors the "playing"/"idle" pair.
KITCHEN = "kitchen-speaker"
BEDROOM = "bedroom-speaker"
MOCK_SESSION_ID = "sess-mock-1"

PLAYERS: list[dict[str, Any]] = [
    {
        "player_id": KITCHEN,
        "provider": "chromecast",
        "type": "player",
        "name": "Kitchen Speaker",
        "available": True,
        "powered": True,
        "device_info": {"model": "Chromecast Audio", "manufacturer": "Google"},
        "playback_state": "playing",
    },
    {
        "player_id": BEDROOM,
        "provider": "chromecast",
        "type": "player",
        "name": "Bedroom Speaker",
        "available": False,
        "powered": False,
        "device_info": {"model": "Chromecast Audio", "manufacturer": "Google"},
        "playback_state": "idle",
    },
]

_PLAYERS_BY_ID: dict[str, dict[str, Any]] = {p["player_id"]: p for p in PLAYERS}

# Tracks resolvable by music/item_by_uri and used to stamp queue items:
# the two full fixtures plus the "No Metadata" f-2 track from the local
# browse listing (reused, not re-declared — single source of fixture truth),
# plus the unit-05 /share-url arm (disjoint uri, dispatch untouched), the
# unit-01 flat-url drift guard, and the unit-01 review-F1 real-MA-shape arm
# (all disjoint uris: the dispatch table is unchanged, only extended — D5's
# extend-only rule).
_TRACKS_BY_URI: dict[str, dict[str, Any]] = {
    track["uri"]: track
    for track in (
        LOCAL_TRACK,
        SPOTIFY_TRACK,
        LOCAL_TRACK_OUTSIDE,
        LOCAL_TRACK_FLAT_URL,
        LOCAL_TRACK_MA_REAL,
        next(item for item in _BROWSE_LOCAL_TOP if item.get("item_id") == "f-2"),
    )
}


def _null_response() -> httpx.Response:
    """MA serializes a None command result as the JSON document ``null``
    (2.10.6 webserver ``_localized_json_response`` -> ``web.json_response``)
    — never an empty body."""
    return httpx.Response(200, content=b"null", headers={"content-type": "application/json"})


def _queue_item_from_uri(queue_id: str, position: int, uri: str) -> dict[str, Any]:
    """One raw QueueItem dict (models 1.1.205 ``queue_item.py``) for a
    played URI: fixture tracks carry their full item as ``media_item``,
    unknown URIs a minimal track stub. ``position`` is 1-based (``qi-<n>``
    ids, 0-based ``index``/``sort_index``). No top-level ``uri`` and no
    ``streamdetails.path`` — the models 1.1.205 serialization traps."""
    track = _TRACKS_BY_URI.get(uri)
    if track is None:
        media_item: dict[str, Any] = {"uri": uri, "media_type": "track"}
        name: str = uri
        duration: Any = None
        image: Any = None
    else:
        media_item = track
        title = track["name"]
        artist = "/".join(a["name"] for a in track.get("artists", []) if a.get("name"))
        name = f"{artist} - {title}" if artist else title
        duration = track["duration"]
        images = track.get("metadata", {}).get("images") or []
        album = track.get("album")
        if images:
            image = images[0]
        elif isinstance(album, dict) and isinstance(album.get("image"), dict):
            image = album["image"]  # MA's Track.image falls back to album art
        else:
            image = None
    return {
        "queue_id": queue_id,
        "queue_item_id": f"qi-{position}",
        "name": name,
        "duration": duration,
        "sort_index": position - 1,
        "streamdetails": None,
        "media_item": media_item,
        "image": image,
        "index": position - 1,
        "available": True,
    }


class MockMA:
    """Dispatches MA commands to the fixture data above and records requests.

    Queue/player commands mirror MA 2.10.6 (server
    ``controllers/player_queues/controller.py`` and
    ``controllers/players/controller.py`` for the commands and their
    ``PlayerUnavailableError`` failures,
    ``controllers/webserver/controller.py`` for the error/serialization
    mapping; music-assistant-models 1.1.205 ``Player``/``PlayerQueue``/
    ``QueueItem``). Queue state is keyed by queue_id (== player_id for the
    fixture players); ``current_item``/``next_item`` are DERIVED at read
    time from ``items`` + ``current_index`` — reads never mutate state, and
    there are no timers, randomness, or uuids (unit 01 criterion 7).

    Two deliberate mock simplifications stand in for MA's real behaviour:
    (1) unknown-queue ``play_media`` 400, unknown-URI ``music/item_by_uri``
    404, and unknown-player ``players/cmd/*`` 400 replace MA's uniform
    command-error 500 (real MA raises HTTPInternalServerError for every
    failed command, webserver.py:820-830 — these statuses are the
    elaboration-locked mock convention the Step 1 contract tests pin, which
    the client maps to None/MAAPIError); (2) queue commands mutate the
    queue state directly instead of round-tripping a player provider.
    ``player_queues/items`` and ``get_active_queue`` mirror MA's real
    non-error answers for unknown ids (``[]`` and the JSON null document —
    pq controller items()/get_active_queue), and queue item pointers are
    null — never an IndexError — for an empty queue (models 1.1.205
    PlayerQueue.current_item/next_item are Optional).

    ``fail`` simulates MA being down or erroring: "connect" (unreachable),
    "http500", or "http401".

    ``reject_token`` (app-distribution U05) simulates the narrower state the
    needs-reauth banner exists for: the credential this client already holds has
    been revoked/expired at MA, so every command answers the 401 plain-text
    convention EXCEPT ``auth/token/create``, which still accepts any Bearer and
    mints :data:`MINTED_TOKEN`. That asymmetry is what lets a test drive
    "the stored token fails, so sign in again, and the new token works" over the
    real client instead of mocking the client method.

    ``auth/token/create`` itself (U05, intent F6) accepts any Bearer value —
    including the short-lived session token the sign-in callback carries — and
    answers the deterministic token string. Fixture data only: the command's
    shape is pinned against the client 1.8.1 source, not here.

    Playlist-mirror commands (unit 04, facts 9/10/12) run over an in-memory
    builtin-playlist store (``playlists``) plus a task registry (``tasks``);
    ``task_running_polls`` makes the first N ``tasks/get`` polls of every new
    task answer "running" before "success" (default 0: tasks complete
    immediately). Existing command behaviour is frozen — these are pure
    additions (intent D7); ``get_stream_url`` stays absent (B2 tripwire).
    """

    def __init__(
        self,
        fail: str | None = None,
        search_results: dict[str, Any] | None = None,
        preview_url: str = PREVIEW_URL,
        providers: list[dict[str, Any]] | None = None,
        task_running_polls: int = 0,
        reject_token: bool = False,
        mint: str = MINTED_TOKEN,
    ) -> None:
        self.fail = fail
        self.search_results = search_results
        self.preview_url = preview_url
        self.reject_token = reject_token
        # U05: what ``auth/token/create`` answers. Instance-level so a test can
        # drive the empty-mint arm (``mock.mint = ""``) without a subclass.
        self.mint = mint
        # Instance-level so tests can simulate MA provider churn (unit 04).
        self.providers = list(PROVIDERS) if providers is None else list(providers)
        self.requests: list[tuple[httpx.Request, dict[str, Any]]] = []
        # Queue state keyed by queue_id == player_id (unit 01 criteria 3-5):
        # each entry {"state", "current_index", "session_id", "items"}.
        self.queues: dict[str, dict[str, Any]] = {}
        # Playlist-mirror store (unit 04 S1, facts 9/10/12): int db item_id ->
        # {"item_id", "name", "provider", "uri", "uris" (ordered track URIs)}.
        self.playlists: dict[int, dict[str, Any]] = {}
        self._playlist_counter = 0
        # Background tasks from add_playlist_tracks: task id -> number of
        # tasks/get polls still answered "running" before "success".
        self.task_running_polls = task_running_polls
        self.tasks: dict[str, int] = {}
        self._task_counter = 0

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
        # -- sign-in seam (app-distribution U05, intent F6) ---------------------
        if command == "auth/token/create":
            # MA mints a token for ANY authenticated caller, so any Bearer value
            # is accepted here — including the short-lived session token the
            # callback carries. The deterministic reply keeps the mock's
            # no-randomness rule (unit 01 criterion 7); the command SHAPE is
            # pinned against the client 1.8.1 source, not against this branch.
            return httpx.Response(200, json=self.mint)
        if self.reject_token:
            # The revoked/expired-credential arm: every OTHER command refuses the
            # token the client presents (MA's plain-text 401 convention), while
            # the branch above still mints. Drives the needs_reauth tests.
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
        if command == "players/all":
            return httpx.Response(200, json=list(PLAYERS))
        if command == "music/item_by_uri":
            track = _TRACKS_BY_URI.get(args.get("uri") or "")
            if track is None:
                return httpx.Response(404, text="item not found")
            return httpx.Response(200, json=track)
        if command == "player_queues/play_media":
            queue_id = args.get("queue_id") or ""
            if queue_id not in _PLAYERS_BY_ID:
                # MA-style plain-text failure (play_media raises
                # PlayerUnavailableError; mock simplification (1), 400 not 500).
                return httpx.Response(400, text=f"Queue {queue_id} is not available")
            # The mock is replace-semantics: the "option" arg is accepted and
            # deliberately ignored (sonduit only ever sends "replace"), as is
            # "shuffle" (sonduit only ever sends False — the 2026-11-04 F3
            # resolution; the mock's queue snapshot has no shuffle dimension).
            self.queues[queue_id] = {
                "state": "playing",
                "current_index": 0,
                "session_id": MOCK_SESSION_ID,
                "items": [
                    _queue_item_from_uri(queue_id, n, uri)
                    for n, uri in enumerate(args.get("media") or [], start=1)
                ],
            }
            return _null_response()
        if command == "player_queues/get_active_queue":
            player_id = args.get("player_id") or ""
            player = _PLAYERS_BY_ID.get(player_id)
            if player is None:
                # MA types the result PlayerQueue | None: null for an
                # unregistered player (never a 400 here).
                return _null_response()
            st = self.queues.get(player_id)
            items = st["items"] if st else []
            index = st["current_index"] if st else None
            state = st["state"] if st else "idle"
            # PlayerQueue dict (models 1.1.205 player_queue.py); item
            # pointers derived at read time (bounds-checked — an empty
            # queue has null pointers, never an IndexError: the models'
            # current_item/next_item are Optional), state never mutated
            # on reads. "active" approximates MA's active_source-based
            # semantics (pq controller: a started-and-paused queue stays
            # active; the mock has no active_source concept).
            active = st is not None and state in ("playing", "paused")
            return httpx.Response(
                200,
                json={
                    "queue_id": player_id,
                    "active": active,
                    "display_name": player["name"],
                    "available": player["available"],
                    "items": len(items),
                    "current_index": index,
                    "state": state,
                    "elapsed_time": 0.0,
                    "current_item": items[index]
                    if index is not None and 0 <= index < len(items)
                    else None,
                    "next_item": items[index + 1]
                    if index is not None and 0 <= index + 1 < len(items)
                    else None,
                },
            )
        if command == "player_queues/items":
            # MA answers [] for an unknown queue id (pq controller
            # items(): queue_data.get(queue_id) is None -> []) — never a
            # 400 here.
            queue_id = args.get("queue_id") or ""
            st = self.queues.get(queue_id)
            items = st["items"] if st else []
            limit = args.get("limit") or 0
            offset = args.get("offset") or 0
            return httpx.Response(200, json=items[offset : offset + limit])
        if command in ("players/cmd/play_pause", "players/cmd/next", "players/cmd/previous"):
            player_id = args.get("player_id") or ""
            if player_id not in _PLAYERS_BY_ID:
                return httpx.Response(400, text=f"Player {player_id} is not available")
            st = self.queues.get(player_id)
            if st and st["items"]:  # known but idle (no items): no state change
                if command == "players/cmd/play_pause":
                    st["state"] = "paused" if st["state"] == "playing" else "playing"
                elif command == "players/cmd/next":
                    st["current_index"] = min(st["current_index"] + 1, len(st["items"]) - 1)
                else:
                    st["current_index"] = max(st["current_index"] - 1, 0)
            return _null_response()
        # -- playlist mirror commands (unit 04 S1; facts 9/10/12) ------------
        # In-memory builtin-playlist store + background tasks. Error replies
        # follow the mock's plain-text 400 convention (simplification (1)),
        # which the client maps to MAAPIError.
        if command == "music/playlists/library_items":
            items = [{k: v for k, v in p.items() if k != "uris"} for p in self.playlists.values()]
            provider = args.get("provider")
            if provider is not None:
                items = [p for p in items if p["provider"] == provider]
            search = args.get("search")
            if search:
                # MA filters name by substring (LIKE %search%).
                items = [p for p in items if search.lower() in p["name"].lower()]
            limit = args.get("limit")
            limit = 500 if limit is None else limit  # base.py library_items default
            offset = args.get("offset") or 0
            return httpx.Response(200, json=items[offset : offset + limit])
        if command == "music/playlists/create_playlist":
            name = args.get("name") or ""
            # MA's is_safe_name (helpers/security.py:33-35 @2.10.6, fact 12):
            # no path separators or traversal components. Real MA raises
            # InvalidDataError; the mock answers the 400 plain-text convention.
            if "/" in name or "\\" in name or ".." in name:
                return httpx.Response(400, text=f"unsafe playlist name: {name}")
            self._playlist_counter += 1
            playlist = {
                "item_id": self._playlist_counter,
                "name": name,
                "provider": "builtin",
                "uri": f"builtin://playlist/{self._playlist_counter}",
                "uris": [],
            }
            self.playlists[self._playlist_counter] = playlist
            return httpx.Response(200, json={k: v for k, v in playlist.items() if k != "uris"})
        if command == "music/playlists/add_playlist_tracks":
            db_playlist_id = args.get("db_playlist_id")
            playlist = self.playlists.get(db_playlist_id)
            if playlist is None:
                return httpx.Response(400, text=f"playlist {db_playlist_id} not found")
            playlist["uris"].extend(args.get("uris") or [])
            self._task_counter += 1
            task_id = f"task-{self._task_counter}"
            self.tasks[task_id] = self.task_running_polls
            status = "pending" if self.task_running_polls > 0 else "success"
            return httpx.Response(200, json={"id": task_id, "status": status})
        if command == "music/playlists/remove":
            # base.py:230-234 remove_item_from_library(item_id, recursive=True)
            # — the db id travels as "item_id"; MA returns None (null result).
            item_id = args.get("item_id")
            if item_id not in self.playlists:
                return httpx.Response(400, text=f"playlist {item_id} not found")
            del self.playlists[item_id]
            return _null_response()
        if command == "music/playlists/playlist_tracks":
            # playlists.py:126-132 tracks(item_id, provider_instance_id_or_domain,
            # ...) -> serialized PlaylistPlayableItem list; the mirror reads the
            # ordered "uri" field (fact 11), so the mock carries uris + minimal
            # item identity (simplification: no full playable-item fields).
            item_id = args.get("item_id")
            playlist = self.playlists.get(item_id)
            if playlist is None:
                return httpx.Response(400, text=f"playlist {item_id} not found")
            return httpx.Response(
                200,
                json=[
                    {
                        "item_id": uri.rsplit("/", 1)[-1],
                        "provider": uri.split("://", 1)[0],
                        "uri": uri,
                    }
                    for uri in playlist["uris"]
                ],
            )
        if command == "tasks/get":
            task_id = args.get("task_id")
            if task_id not in self.tasks:
                return httpx.Response(400, text=f"task {task_id} not found")
            if self.tasks[task_id] > 0:
                self.tasks[task_id] -= 1
                status = "running"
            else:
                status = "success"
            return httpx.Response(200, json={"id": task_id, "status": status})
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
