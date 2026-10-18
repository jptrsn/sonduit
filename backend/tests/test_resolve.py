"""resolve.py tests (unit 02, step 1).

Guards the unit's completion criteria 1-2: ``parse_ma_uri`` accepts
exactly the MA 2.x three-segment URI shape (intent 2 verified external
fact 4) and returns None for every rejection shape listed in the unit's
Scope; ``track_fields_from_state`` maps state attributes onto
``TRACK_FIELDS`` keys with ``media_title`` required (None/blank -> None),
``entity_picture`` accepted only as an absolute http(s):// URL, and
unknown/extra attributes ignored (intent D5). The state dicts are built
with ``tests.ha_ws_mock.make_state`` — the same shape unit 01's listener
delivers (invariant 21).
"""

import pytest

from app.db import TRACK_FIELDS
from app.db.repositories import _validate_track_fields
from app.telemetry import MARef, parse_ma_uri, track_fields_from_state
from tests.ha_ws_mock import make_state

ACCEPTED = [
    pytest.param("spotify://track/abc123", MARef("spotify", "track", "abc123"), id="track-uri"),
    pytest.param(
        "spotify--s://track/xyz", MARef("spotify--s", "track", "xyz"), id="instance-id-provider"
    ),
    pytest.param(
        "local://track/track-001", MARef("local", "track", "track-001"), id="local-provider"
    ),
    pytest.param("tidal://album/999", MARef("tidal", "album", "999"), id="shape-only-non-track"),
]

REJECTED = [
    pytest.param("http://a/b/c", id="four-segments"),
    pytest.param("media-source://x", id="one-path-segment"),
    pytest.param("party", id="no-scheme"),
    pytest.param("now_playing/p1", id="no-scheme-slash"),
    pytest.param("spotify://track", id="missing-item-id"),
    pytest.param("://track/x", id="empty-provider"),
    pytest.param("spotify://track/x/extra", id="extra-segment"),
    pytest.param("spotify://track/", id="empty-item-id"),
    pytest.param("spotify:///x", id="empty-media-type"),
    pytest.param("spotify:track/x", id="single-colon"),
    pytest.param("a://b://c", id="double-scheme"),
    pytest.param("", id="empty-string"),
    pytest.param(None, id="none"),
    pytest.param(42, id="non-string"),
]


@pytest.mark.parametrize(("content_id", "expected"), ACCEPTED)
def test_parse_ma_uri_accepts(content_id: str, expected: MARef) -> None:
    """Criterion 1: valid MA 2.x URIs parse to structured refs."""
    assert parse_ma_uri(content_id) == expected


@pytest.mark.parametrize("content_id", REJECTED)
def test_parse_ma_uri_rejects(content_id: object) -> None:
    """Criterion 1: every Scope rejection shape -> None."""
    assert parse_ma_uri(content_id) is None


FULL_ATTRS = {
    "media_content_id": "spotify://track/abc123",
    "media_content_type": "music",
    "media_title": "Song Title",
    "media_artist": "Artist Name",
    "media_album_name": "Album Name",
    "media_duration": 214,
    "media_position": 42,
    "entity_picture": "https://example.com/cover.jpg",
    "friendly_name": "Living Room",
    "volume_level": 0.5,
}


def _state(**overrides: object) -> dict:
    return make_state("media_player.tv", "playing", **{**FULL_ATTRS, **overrides})


def test_full_attributes_produce_complete_track_fields() -> None:
    """Criterion 2: full attributes -> complete derivable field set."""
    fields = track_fields_from_state(_state())
    assert fields == {
        "title": "Song Title",
        "artist": "Artist Name",
        "album": "Album Name",
        "duration": 214,
        "artwork_url": "https://example.com/cover.jpg",
    }
    assert set(fields) <= set(TRACK_FIELDS)


def test_full_fields_pass_repository_validation() -> None:
    """Criterion 2: "no other keys (the repo validates against TRACK_FIELDS)"."""
    fields = track_fields_from_state(_state())
    _validate_track_fields("spotify", "abc123", fields)  # must not raise


@pytest.mark.parametrize("title", [None, "", "   "])
def test_missing_or_blank_media_title_returns_none(title: object) -> None:
    """Criterion 2: media_title required (None/blank -> whole result None)."""
    assert track_fields_from_state(_state(media_title=title)) is None


@pytest.mark.parametrize("picture", ["/local/cover.jpg", "/api/media_source/abc", ""])
def test_relative_or_empty_entity_picture_omitted(picture: str) -> None:
    """Criterion 2: entity_picture -> artwork_url only for absolute http(s)."""
    fields = track_fields_from_state(_state(entity_picture=picture))
    assert fields is not None
    assert "artwork_url" not in fields
    assert fields["title"] == "Song Title"


def test_only_title_produces_title_only_fields() -> None:
    fields = track_fields_from_state(make_state("media_player.tv", "playing", media_title="Solo"))
    assert fields == {"title": "Solo"}


def test_unknown_attributes_are_ignored() -> None:
    """Criterion 2: unknown/extra attributes ignored."""
    fields = track_fields_from_state(_state())
    extras = (
        "media_content_id",
        "media_content_type",
        "media_position",
        "friendly_name",
        "volume_level",
    )
    for key in extras:
        assert key not in fields
    assert set(fields) <= set(TRACK_FIELDS)


@pytest.mark.parametrize(
    ("attribute", "field"),
    [
        ("media_artist", "artist"),
        ("media_album_name", "album"),
        ("media_duration", "duration"),
        ("entity_picture", "artwork_url"),
    ],
)
def test_missing_optional_attributes_omitted(attribute: str, field: str) -> None:
    """Criterion 2: optional attributes absent -> mapped key omitted."""
    attrs = {k: v for k, v in FULL_ATTRS.items() if k != attribute}
    fields = track_fields_from_state(make_state("media_player.tv", "playing", **attrs))
    assert fields is not None
    assert fields["title"] == "Song Title"
    assert field not in fields


def test_media_duration_is_coerced_to_int() -> None:
    fields = track_fields_from_state(_state(media_duration=214.0))
    assert fields is not None
    assert fields["duration"] == 214
