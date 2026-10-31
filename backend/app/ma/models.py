"""Pydantic models for the Music Assistant client (invariant 11).

These are sonduit-side shapes, normalized from MA's API models
(ProviderInstance, MediaItem/Track/Album, BrowseFolder, SearchResults).
``TrackCandidate`` mirrors the ``tracks`` table exactly (invariant 2).
"""

from pydantic import BaseModel


class ProviderInfo(BaseModel):
    """A normalized MA provider instance.

    ``provider_id`` is MA's ``instance_id`` (e.g. ``local--1``,
    ``spotify--s``); ``active`` is MA's ``available`` flag.
    """

    provider_id: str
    domain: str
    name: str
    type: str
    active: bool


class TrackCandidate(BaseModel):
    """A track ready for lazy indexing (invariant 2).

    Exactly the fields sonduit stores: the identity (provider,
    provider_item_id), the metadata columns, and the optional MusicBrainz
    anchors (spec 6.2).
    """

    provider: str
    provider_item_id: str
    title: str
    artist: str | None = None
    album: str | None = None
    duration: int | None = None
    artwork_url: str | None = None
    mb_track_id: str | None = None
    mb_album_id: str | None = None
    mb_artist_id: str | None = None
    uri: str | None = None


class BrowseItem(BaseModel):
    """One entry of an MA browse listing (folder or media item).

    ``path`` is present only on folders; MA's browse is path-based
    (invariant 18). Track entries additionally carry a normalized
    ``track`` candidate and mirrored metadata columns.
    """

    item_id: str
    provider: str
    name: str
    media_type: str | None = None
    is_folder: bool = False
    path: str | None = None
    uri: str | None = None
    artwork_url: str | None = None
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    duration: int | None = None
    track: TrackCandidate | None = None


class SearchResult(BaseModel):
    """One entry of a combined MA search result (spec 6.2).

    Search is the catalog path: results are combined across the requested
    media types and (optionally) filtered to one provider.
    """

    media_type: str
    provider: str
    item_id: str
    name: str
    uri: str | None = None
    artwork_url: str | None = None
    artist: str | None = None
    album: str | None = None
    duration: int | None = None
    mb_track_id: str | None = None
    mb_album_id: str | None = None
    mb_artist_id: str | None = None


class StreamUrl(BaseModel):
    """A short-lived, token-bearing stream URL provided by MA for an item.

    MA 2.10.x exposes no per-item full-track stream URL command (invariant
    18); the item-keyed URL it does provide is the preview token URL, which
    is what ``stream_url`` carries. ``uri`` is the MA item URI so callers
    (intent 5, playback plan) have the playback handle.
    """

    stream_url: str
    uri: str
    quality: str | None = None


class PlayerInfo(BaseModel):
    """A normalized MA player (unit 01, criteria 1; MA 2.10.6 ``Player``).

    ``player_id`` doubles as the queue id for queue commands (MA keys
    ``player_queues/*`` by player_id). ``powered`` is None when MA omits
    it (player type without a power attribute).
    """

    player_id: str
    name: str
    available: bool
    powered: bool | None = None


class QueueItemInfo(BaseModel):
    """One item of an MA queue (unit 01, criteria 3/5; models 1.1.205
    ``QueueItem``).

    ``uri`` comes from the nested ``media_item`` — ``QueueItem`` itself
    serializes no top-level uri (it is a property over ``media_item.uri``).
    """

    queue_item_id: str
    uri: str
    title: str | None
    artist: str | None
    artwork_url: str | None
    duration: int | None


class QueueSnapshot(BaseModel):
    """MA's active-queue state for a player (unit 01, criterion 3; models
    1.1.205 ``PlayerQueue`` from ``player_queues/get_active_queue``).

    ``state`` is MA's raw ``PlaybackState`` string (no enum mapping —
    MockMA and MA share the values); ``current_item``/``next_item`` are
    MA's own pointers into the queue.
    """

    queue_id: str
    state: str
    current_index: int | None
    current_item: QueueItemInfo | None
    next_item: QueueItemInfo | None
    elapsed_time: float | None
