"""Playback plan builder (unit-02): read-only plans over the DB (plus one
documented MA call on the un-indexed selector).

Intent D1/D2/D3 are normative. The playlist and track_id selectors make **no
MA call** (criterion 1); `stream_url` is always null (D1/D3 — MA gives no
per-item full-track URL, clients resolve 60 s previews lazily through the
existing stream-url route); `next_hint` is pure ordering with zero MA calls,
null on the last entry (D3). Smart membership flows through the frozen
compiler via `get_items` — no rule logic duplicated here.

Reads only (invariant 2): the builder never writes `tracks` (nor
playlist_items / user_ratings) — including the (provider, item_id)
un-indexed selector, which enriches via **one** `music/item_by_uri` call
(D2/D6) and projects `{title, artist, album, duration, artwork_url}` with
`track: null`; a MA-side 404 raises `CandidateNotFound` (structured 404
`candidate_not_found`), any other MA error propagates to the existing
502/503 handlers.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.db import PlaylistNotFound, get_items, get_playlist, get_track_by_id, now_utc
from app.db.database import Database
from app.ma import normalize

if TYPE_CHECKING:
    from app.ma.client import MusicAssistantClient


class CandidateNotFound(LookupError):
    """MA has no item for the composed URI (un-indexed selector, D2).

    Registered as a specific class by `register_playback_error_handlers`
    (invariant 23) → structured 404 `candidate_not_found`.
    """


def compose_uri(provider: str, provider_item_id: str) -> str:
    """The `{provider}://track/{provider_item_id}` URI (D2/D6, verbatim)."""
    return f"{provider}://track/{provider_item_id}"


@dataclass
class Plan:
    """The built plan: selector echo, playlist meta (or None), items.

    `items` are plain dicts in the frozen D6/§6.3 PlanItem shape; the API
    layer serializes them through its response models.
    """

    selector: str
    playlist: dict | None
    generated_at: str
    items: list[dict] = field(default_factory=list)


def _item_from_row(row: dict, next_row: dict | None) -> dict:
    """One PlanItem (frozen field set) projected from an indexed row.

    `track` is the DB row object (playlist item row / track row);
    `queue_item_id` is null in plan-only responses (queue-bound enrichment
    arrives with step 3's play readback).
    """
    provider = row["provider"]
    provider_item_id = row["provider_item_id"]
    next_hint = None
    if next_row is not None:
        next_provider = next_row["provider"]
        next_pii = next_row["provider_item_id"]
        next_hint = {
            "provider": next_provider,
            "provider_item_id": next_pii,
            "uri": compose_uri(next_provider, next_pii),
        }
    return {
        "track": row,
        "provider": provider,
        "provider_item_id": provider_item_id,
        "stream_url": None,
        "duration": row.get("duration"),
        "artwork_url": row.get("artwork_url"),
        "next_hint": next_hint,
        "title": row.get("title"),
        "artist": row.get("artist"),
        "album": row.get("album"),
        "uri": compose_uri(provider, provider_item_id),
        "queue_item_id": None,
    }


def _chain(rows: list[dict]) -> list[dict]:
    """Project rows into PlanItems with the next_hint chain (last: null)."""
    last = len(rows) - 1
    return [
        _item_from_row(row, None if index == last else rows[index + 1])
        for index, row in enumerate(rows)
    ]


def _item_from_raw(raw: dict, provider: str, item_id: str, base_url: str) -> dict:
    """One PlanItem (frozen field set) projected from a raw MA item dict.

    The un-indexed selector's projection (D2/D6: `{title, artist, album,
    duration, artwork_url}`, `track: null`). Every field is defensive
    against MA's loose shape (empty-name items included): a missing or
    wrongly-typed value reads as null, never a 500. Artwork resolves
    through the shared `normalize.artwork_url` resolver (invariant 8 keeps
    MA normalization in the seam).
    """
    name = raw.get("name")
    title = name if isinstance(name, str) and name else None
    album = raw.get("album")
    album_name = album.get("name") if isinstance(album, dict) else None
    album_out = album_name if isinstance(album_name, str) and album_name else None
    duration = raw.get("duration")
    if not isinstance(duration, int) or isinstance(duration, bool):
        duration = None
    return {
        "track": None,
        "provider": provider,
        "provider_item_id": item_id,
        "stream_url": None,
        "duration": duration,
        "artwork_url": normalize.artwork_url(raw, base_url),
        "next_hint": None,  # single item == last entry (D3)
        "title": title,
        "artist": normalize.artist_str(raw),
        "album": album_out,
        "uri": compose_uri(provider, item_id),
        "queue_item_id": None,
    }


async def build_plan(
    db: Database,
    user_id: str,
    *,
    ma: "MusicAssistantClient | None" = None,
    playlist_id: int | None = None,
    track_id: int | None = None,
    provider: str | None = None,
    item_id: str | None = None,
) -> Plan | None:
    """Build a read-only plan for exactly one selector form.

    Returns None when the `track_id` pin matches no row — the router raises
    the existing `TrackNotFound` (whose registered handler answers 404
    track_not_found). A missing/foreign playlist raises the existing
    `app.db.PlaylistNotFound` (global handler: 404 playlist_not_found). The
    un-indexed form needs `ma` and raises `CandidateNotFound` when MA has
    no item for the composed URI; other MA errors propagate (502/503).
    Zero writes (invariant 2) on every path.
    """
    if playlist_id is not None:
        meta = await get_playlist(db, user_id, playlist_id)
        if meta is None:
            raise PlaylistNotFound(f"playlist {playlist_id} not found")
        rows = await get_items(db, user_id, meta)
        playlist = {"id": meta["id"], "name": meta["name"], "is_smart": bool(meta["is_smart"])}
        return Plan(
            selector="playlist_id",
            playlist=playlist,
            generated_at=now_utc(),
            items=_chain(rows),
        )
    if track_id is not None:
        row = await get_track_by_id(db, track_id)
        if row is None:
            return None
        return Plan(
            selector="track_id",
            playlist=None,
            generated_at=now_utc(),
            items=_chain([row]),
        )
    if provider is not None or item_id is not None:
        if provider is None or item_id is None:
            raise ValueError("provider and item_id must be provided together")
        if ma is None:
            raise ValueError("ma required for the provider+item_id selector")
        uri = compose_uri(provider, item_id)
        raw = await ma.get_item_by_uri(uri)
        if raw is None:
            raise CandidateNotFound(f"no MA item for {uri}")
        return Plan(
            selector="provider_item_id",
            playlist=None,
            generated_at=now_utc(),
            items=[_item_from_raw(raw, provider, item_id, ma.base_url)],
        )
    raise ValueError("exactly one selector form is required")
