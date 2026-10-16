"""MA item resolution from HA playback events (intent 2, unit 02, step 1).

Pure functions, no I/O: parse a media_player ``media_content_id`` into an
MA 2.x item ref, and map a state's attributes onto the track-fields
contract (``TRACK_FIELDS`` in app/db/repositories.py) that
``get_or_insert_track`` validates against.

URI contract (intent 2 "Verified external facts" #4 — do not re-derive):
MA 2.x ``create_uri`` produces ``<provider>://<media_type>/<item_id>``
with the provider segment equal to ``tracks.provider`` by construction,
so a parsed ref resolves to a track row by exact
``(provider, provider_item_id)`` match. The parser is shape-only;
"only ``media_type == 'track'`` is indexable" (intent D2) is applied by
the session tracker, not here.
"""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MARef:
    """A resolved MA 2.x item: ``<provider>://<media_type>/<item_id>``."""

    provider: str
    media_type: str
    item_id: str


def parse_ma_uri(content_id: str | None) -> MARef | None:
    """Parse an MA 2.x URI; ``None`` for anything that is not exactly
    three non-empty segments (``<provider>://<media_type>/<item_id>``).
    """
    if not isinstance(content_id, str):
        return None
    provider, separator, path = content_id.partition("://")
    if not separator or not provider or "://" in path:
        return None
    segments = path.split("/")
    if len(segments) != 2 or not all(segments):
        return None
    return MARef(provider=provider, media_type=segments[0], item_id=segments[1])


def track_fields_from_state(state: dict[str, Any] | None) -> dict[str, Any] | None:
    """Map a media_player state's attributes onto ``TRACK_FIELDS`` keys.

    ``media_title`` is required (None/blank -> the whole result is None);
    ``entity_picture`` becomes ``artwork_url`` only when it is an absolute
    ``http(s)://`` URL (otherwise omitted); every other attribute is
    ignored. Result keys are always a subset of ``TRACK_FIELDS`` so the
    repo-level validation in ``get_or_insert_track`` passes.
    """
    if not isinstance(state, dict):
        return None
    attributes = state.get("attributes")
    if not isinstance(attributes, dict):
        attributes = {}
    title = attributes.get("media_title")
    if not isinstance(title, str) or not title.strip():
        return None
    fields: dict[str, Any] = {"title": title}
    artist = attributes.get("media_artist")
    if isinstance(artist, str) and artist.strip():
        fields["artist"] = artist
    album = attributes.get("media_album_name")
    if isinstance(album, str) and album.strip():
        fields["album"] = album
    duration = attributes.get("media_duration")
    if isinstance(duration, (int, float)) and not isinstance(duration, bool):
        fields["duration"] = int(duration)
    picture = attributes.get("entity_picture")
    if isinstance(picture, str) and picture.startswith(("http://", "https://")):
        fields["artwork_url"] = picture
    return fields
