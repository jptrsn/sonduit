"""Subsonic entity ids (subsonic-api unit-02, frozen contract).

Pure derivations — same rows ⇒ byte-equal ids across calls and across
processes: no clock, no randomness, no state (invariant 4's query-time
dedup is content-addressed, never storage-mutated). Song ``tr-<tracks.id>``;
album ``al-mb-<mb_album_id>`` (first non-null member wins) else
``al-<sha1(norm(album)|norm(first_seen_artist))[:16]>``; artist
``ar-mb-<mb_artist_id>`` (any album row) else
``ar-<sha1(norm(first_seen_artist))[:16]>``. ``coverArt`` ids prefix the
entity id with ``ca-``. ``normalize`` is the contract's
``re.sub(r"\\s+", " ", s.strip()).casefold()``, shared with the intent-1
dedup family.

No DB imports here: derivation depends only on row content — catalog.py
owns the reads. ``SubsonicError`` is imported from envelope (U1 frozen),
never redefined.
"""

import hashlib
import re

from app.subsonic.envelope import SubsonicError

_WHITESPACE = re.compile(r"\s+")
_SONG_ID = re.compile(r"tr-([0-9]+)")


def normalize(value: str) -> str:
    """Trim, collapse internal whitespace runs to one space, casefold."""
    return _WHITESPACE.sub(" ", value.strip()).casefold()


def song_id(track_id: int) -> str:
    """``tr-<tracks.id>`` — the row's primary key, no hashing."""
    return f"tr-{track_id}"


def album_id(album: str, first_seen_artist: str, mb_album_id: str | None = None) -> str:
    """MB-preferred album id; the sha1 fallback keys on the normalized pair."""
    if mb_album_id:
        return f"al-mb-{mb_album_id}"
    seed = f"{normalize(album)}|{normalize(first_seen_artist)}"
    return f"al-{hashlib.sha1(seed.encode('utf-8')).hexdigest()[:16]}"


def artist_id(artist: str, mb_artist_id: str | None = None) -> str:
    """MB-preferred artist id; the sha1 fallback keys on the normalized name."""
    if mb_artist_id:
        return f"ar-mb-{mb_artist_id}"
    digest = hashlib.sha1(normalize(artist).encode("utf-8")).hexdigest()
    return f"ar-{digest[:16]}"


def cover_song_id(track_id: int) -> str:
    """``ca-tr-<id>`` for a Child whose own row carries ``artwork_url``."""
    return f"ca-tr-{track_id}"


def cover_album_id(album: str) -> str:
    """``ca-al-<album-suffix>``: the ``al-…`` id with ``ca-`` prepended."""
    return f"ca-{album}"


def cover_artist_id(artist: str) -> str:
    """``ca-ar-<artist-suffix>``: the ``ar-…`` id with ``ca-`` prepended."""
    return f"ca-{artist}"


def parse_song_id(value: str) -> int:
    """Exactly ``tr-<decimal>`` → int (leading zeros accepted, e.g. tr-07 → 7).

    Anything else — ``7``, ``tr-``, signed/spaced digits, and the foreign
    ``al-``/``ar-``/``ca-`` shapes — is the spec-fixed code 70.
    """
    if isinstance(value, str) and (match := _SONG_ID.fullmatch(value)):
        return int(match.group(1))
    raise SubsonicError(70, "Wrong ID sent from the client")


__all__ = [
    "album_id",
    "artist_id",
    "cover_album_id",
    "cover_artist_id",
    "cover_song_id",
    "normalize",
    "parse_song_id",
    "song_id",
]
