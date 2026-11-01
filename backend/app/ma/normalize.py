"""Normalize raw MA API dicts into sonduit models (invariant 8).

Raw shapes mirror Music Assistant 2.10.x API models (music-assistant-models
1.1.205): ``ProviderInstance``, ``MediaItem``/``Track``/``Album``,
``ItemMapping``, ``MediaItemImage``, ``BrowseFolder``, ``SearchResults``.
MA serializes ``external_ids`` as a list of ``[type, value]`` pairs and
injects an opaque imageproxy ``proxy_id`` into every image on API responses.
Keep ``tests/ma_fixtures.py`` in sync with these — MA's shape is the
contract, the fixtures are a snapshot of it.
"""

from typing import Any

from .models import (
    BrowseItem,
    PlayerInfo,
    ProviderInfo,
    QueueItemInfo,
    QueueSnapshot,
    SearchResult,
    TrackCandidate,
)

# MA's ExternalID values we care about (music-assistant-models ExternalID).
MB_RECORDING = "musicbrainz_recordingid"
MB_ALBUM = "musicbrainz_albumid"
MB_ARTIST = "musicbrainz_artistid"

# A track's unique anchor is its *recording* id (MA's Track.mbid uses
# MB_RECORDING). "musicbrainz_trackid" is the track's reference within a
# specific album — not the unique anchor, so it never fills mb_track_id.
_TRACK_ID_SOURCE = {
    MB_RECORDING: "mb_track_id",
    MB_ALBUM: "mb_album_id",
    MB_ARTIST: "mb_artist_id",
}

# Search result keys sonduit's catalog covers, in display order (spec 6.2:
# search is the catalog path; combined results across providers).
_SEARCH_KEYS = ("artists", "albums", "tracks", "playlists", "radio")


def _image_dict(item: dict[str, Any]) -> dict[str, Any] | None:
    """First image of an item: metadata.images (thumb preferred), else the
    injected ``image`` field (present on ItemMapping in listings)."""
    images = (item.get("metadata") or {}).get("images")
    if isinstance(images, list) and images:
        for image in images:
            if isinstance(image, dict) and image.get("type") == "thumb":
                return image
        first = images[0]
        return first if isinstance(first, dict) else None
    image = item.get("image")
    return image if isinstance(image, dict) else None


def artwork_url(item: dict[str, Any], base_url: str) -> str | None:
    """Artwork URL for a raw MA media item (album, track, artist, ...).

    Canonical form is the server-injected imageproxy URL
    (``<base>/imageproxy/<proxy_id>``) — it works for local files too.
    Fallback: the provider's remote path when MA marks it
    ``remotely_accessible``. Local file paths are never exposed to the API
    (MA's own web client does the same).
    """
    image = _image_dict(item)
    if image is None and item.get("media_type") == "track":
        album = item.get("album")
        if isinstance(album, dict):
            image = _image_dict(album)  # MA's Track.image property falls back to album art
    if image is None:
        return None
    proxy_id = image.get("proxy_id")
    if isinstance(proxy_id, str) and proxy_id:
        return f"{base_url.rstrip('/')}/imageproxy/{proxy_id}"
    path = image.get("path")
    if (
        image.get("remotely_accessible")
        and isinstance(path, str)
        and path.startswith(("http://", "https://"))
    ):
        return path
    return None


def _external_ids(item: dict[str, Any]) -> list[tuple[str, str]]:
    ids = []
    for entry in item.get("external_ids") or []:
        if isinstance(entry, (list, tuple)) and len(entry) == 2:
            ext_type, value = entry
            if isinstance(ext_type, str) and isinstance(value, str):
                ids.append((ext_type, value))
    return ids


def mb_ids(item: dict[str, Any]) -> dict[str, str | None]:
    """MusicBrainz anchors for a track item (spec 6.2).

    Sources, in order: the item's own external_ids, then the nested album,
    then the nested artists (when MA returns full objects with their own
    external_ids, e.g. from ``music/item``). First hit wins per field.
    """
    found: dict[str, str | None] = {"mb_track_id": None, "mb_album_id": None, "mb_artist_id": None}
    sources = [item]
    album = item.get("album")
    if isinstance(album, dict):
        sources.append(album)
    artists = item.get("artists")
    if isinstance(artists, list):
        sources.extend(a for a in artists if isinstance(a, dict))
    for source in sources:
        for ext_type, value in _external_ids(source):
            target = _TRACK_ID_SOURCE.get(ext_type)
            if target and found[target] is None:
                found[target] = value
    return found


def _artist_str(item: dict[str, Any]) -> str | None:
    """Join artist names with '/', MA's own ``Track.artist_str`` convention."""
    artists = item.get("artists")
    if not isinstance(artists, list):
        return None
    names = [a.get("name") for a in artists if isinstance(a, dict) and a.get("name")]
    return "/".join(names) if names else None


def artist_str(item: dict[str, Any]) -> str | None:
    """Public join of artists[].name (unit-02 review F5: cross-module use
    of the private helper was a nit — this is the supported entry)."""
    return _artist_str(item)


def normalize_provider(raw: dict[str, Any]) -> ProviderInfo:
    """MA ProviderInstance -> sonduit ProviderInfo (instance_id -> provider_id)."""
    return ProviderInfo(
        provider_id=raw.get("instance_id") or "",
        domain=raw.get("domain") or "",
        name=raw.get("name") or "",
        type=raw.get("type") or "",
        active=bool(raw.get("available", False)),
    )


def normalize_track(item: dict[str, Any], base_url: str) -> TrackCandidate:
    """A raw MA track (or track-shaped ItemMapping) -> TrackCandidate."""
    ids = mb_ids(item)
    album = item.get("album")
    return TrackCandidate(
        provider=item.get("provider") or "",
        provider_item_id=item.get("item_id") or "",
        title=item.get("name") or "",
        artist=_artist_str(item),
        album=album.get("name") if isinstance(album, dict) else None,
        duration=item.get("duration"),
        artwork_url=artwork_url(item, base_url),
        mb_track_id=ids["mb_track_id"],
        mb_album_id=ids["mb_album_id"],
        mb_artist_id=ids["mb_artist_id"],
        uri=item.get("uri"),
    )


def normalize_browse_item(item: dict[str, Any], base_url: str) -> BrowseItem:
    """One entry of an MA browse listing. Folders (MA's BrowseFolder have
    media_type 'folder' and a browse ``path``) stay folders; tracks get a
    normalized candidate; everything else is a passthrough with artwork."""
    media_type = item.get("media_type")
    is_folder = media_type == "folder"
    track = None
    if media_type == "track":
        track = normalize_track(item, base_url)
    return BrowseItem(
        item_id=item.get("item_id") or "",
        provider=item.get("provider") or "",
        name=item.get("name") or "",
        media_type=media_type,
        is_folder=is_folder,
        path=item.get("path"),
        uri=item.get("uri"),
        artwork_url=artwork_url(item, base_url),
        title=track.title if track else (item.get("name") if not is_folder else None),
        artist=track.artist if track else (None if is_folder else _artist_str(item)),
        album=track.album if track else None,
        duration=track.duration if track else None,
        track=track,
    )


def normalize_search_results(results: dict[str, Any], base_url: str) -> list[SearchResult]:
    """MA SearchResults -> one flat, combined list (spec 6.2)."""
    flat: list[SearchResult] = []
    for key in _SEARCH_KEYS:
        for item in results.get(key) or []:
            if not isinstance(item, dict):
                continue
            ids = mb_ids(item)
            flat.append(
                SearchResult(
                    media_type=item.get("media_type") or key.rstrip("s"),
                    provider=item.get("provider") or "",
                    item_id=item.get("item_id") or "",
                    name=item.get("name") or "",
                    uri=item.get("uri"),
                    artwork_url=artwork_url(item, base_url),
                    artist=_artist_str(item),
                    album=item.get("album", {}).get("name")
                    if isinstance(item.get("album"), dict)
                    else None,
                    duration=item.get("duration"),
                    mb_track_id=ids["mb_track_id"],
                    mb_album_id=ids["mb_album_id"],
                    mb_artist_id=ids["mb_artist_id"],
                )
            )
    return flat


def normalize_player(raw: dict[str, Any]) -> PlayerInfo:
    """MA Player -> sonduit PlayerInfo (unit 01 criterion 1, MA 2.10.6
    ``controllers/players/controller.py`` ``players/all``).

    ``powered`` is only meaningful when MA sends a bool (some player types
    omit it entirely); anything else normalizes to None.
    """
    return PlayerInfo(
        player_id=raw.get("player_id") or "",
        name=raw.get("name") or "",
        available=bool(raw.get("available", False)),
        powered=raw["powered"] if isinstance(raw.get("powered"), bool) else None,
    )


def normalize_queue_item(raw: dict[str, Any], base_url: str) -> QueueItemInfo:
    """MA QueueItem -> sonduit QueueItemInfo (unit 01 criteria 3/5, models
    1.1.205 ``queue_item.py``).

    ``QueueItem`` serializes NO top-level ``uri`` — it is a property over
    ``media_item.uri`` — so uri/title come from the nested ``media_item``
    when present, falling back to the queue item's own keys; artwork
    resolves through ``artwork_url`` via the injected ``image`` field.
    """
    queue_item_id = raw.get("queue_item_id") or ""
    media_item = raw.get("media_item")
    media_item = media_item if isinstance(media_item, dict) else None
    uri: str | None = None
    if media_item is not None:
        media_uri = media_item.get("uri")
        if isinstance(media_uri, str) and media_uri:
            uri = media_uri
    if uri is None:
        top_uri = raw.get("uri")
        if isinstance(top_uri, str):
            uri = top_uri
    title: str | None = None
    if media_item is not None:
        media_name = media_item.get("name")
        if isinstance(media_name, str) and media_name:
            title = media_name
    if title is None:
        raw_name = raw.get("name")
        if isinstance(raw_name, str) and raw_name:
            title = raw_name
    return QueueItemInfo(
        queue_item_id=queue_item_id,
        uri=uri if uri is not None else queue_item_id,
        title=title,
        artist=_artist_str(media_item) if media_item is not None else None,
        artwork_url=artwork_url(raw, base_url),
        duration=raw.get("duration"),
    )


def normalize_queue_snapshot(raw: dict[str, Any], base_url: str = "") -> QueueSnapshot:
    """MA PlayerQueue -> sonduit QueueSnapshot (unit 01 criterion 3, models
    1.1.205 ``player_queue.py``, ``player_queues/get_active_queue`` result).

    ``state`` is passed through as MA's raw ``PlaybackState`` string; the
    item pointers normalize only when MA actually included a dict.
    """
    return QueueSnapshot(
        queue_id=raw.get("queue_id") or "",
        state=raw.get("state") or "idle",
        current_index=raw.get("current_index"),
        current_item=(
            normalize_queue_item(raw["current_item"], base_url)
            if isinstance(raw.get("current_item"), dict)
            else None
        ),
        next_item=(
            normalize_queue_item(raw["next_item"], base_url)
            if isinstance(raw.get("next_item"), dict)
            else None
        ),
        elapsed_time=raw.get("elapsed_time"),
    )
