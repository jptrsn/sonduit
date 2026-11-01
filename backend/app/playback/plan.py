"""Playback plan builder (unit-02 step 1): read-only plans over the DB.

Intent D1/D2/D3 are normative. The playlist and track_id selectors make **no
MA call** (criterion 1); `stream_url` is always null (D1/D3 — MA gives no
per-item full-track URL, clients resolve 60 s previews lazily through the
existing stream-url route); `next_hint` is pure ordering with zero MA calls,
null on the last entry (D3). Smart membership flows through the frozen
compiler via `get_items` — no rule logic duplicated here.

Reads only (invariant 2): the builder never writes `tracks` (nor
playlist_items / user_ratings). The (provider, item_id) un-indexed dispatch
lands with step 2 (S2).
"""

from dataclasses import dataclass, field

from app.db import PlaylistNotFound, get_items, get_playlist, get_track_by_id, now_utc
from app.db.database import Database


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


async def build_plan(
    db: Database,
    user_id: str,
    *,
    playlist_id: int | None = None,
    track_id: int | None = None,
    provider: str | None = None,
    item_id: str | None = None,
) -> Plan | None:
    """Build a read-only plan for exactly one selector form.

    Returns None when the `track_id` pin matches no row — the router raises
    the existing `TrackNotFound` (whose registered handler answers 404
    track_not_found). A missing/foreign playlist raises the existing
    `app.db.PlaylistNotFound` (global handler: 404 playlist_not_found).

    Zero MA calls on these paths; zero writes (invariant 2).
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
        # S2 (step 2): un-indexed candidate via one music/item_by_uri call.
        raise NotImplementedError("unit-02 step 2")
    raise ValueError("exactly one selector form is required")
