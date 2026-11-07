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

Unit 03 (intent D4) adds the provider-priority re-rank to that branch
*only*: after the one enrichment call, the candidate's dedup-key fields
feed `find_sibling_tracks`; a strictly-preferred (lower number, ties by
`provider_id` asc), in-scope (invariant 19), priority-listed sibling is
re-pinned row-side — `track` stays null, still zero writes, still
**one** MA call (re-rank never touches MA). `track_id` pins and every
playlist row are never re-ranked (criteria 6).
"""

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.db import (
    PlaylistNotFound,
    find_sibling_tracks,
    get_items,
    get_playlist,
    get_track_by_id,
    list_priority,
    now_utc,
)
from app.db.database import Database
from app.ma import normalize
from app.providers.scope import is_in_scope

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


def _plan_duration(row: dict) -> int | None:
    """ONE cast for the PlanItem.duration projection (PR #29 review round 1,
    same ruling as the Subsonic ``_child``/(c) cast): MA ``media_duration``
    floats ride trigger-(a) into the DB verbatim, and ``PlanItem.duration``
    is frozen ``int | None`` (api/playback.py) — uncast, one REAL member
    ValidationError'd every plan endpoint to a 500. Truncation matches
    ``_child``/``_playlist``; the ``track`` row stays verbatim (frozen D6).
    """
    duration = row.get("duration")
    return None if duration is None else int(duration)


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
        "duration": _plan_duration(row),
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


def _title_from_raw(raw: dict) -> str | None:
    name = raw.get("name")
    return name if isinstance(name, str) and name else None


def _album_from_raw(raw: dict) -> str | None:
    album = raw.get("album")
    album_name = album.get("name") if isinstance(album, dict) else None
    return album_name if isinstance(album_name, str) and album_name else None


def _duration_from_raw(raw: dict) -> int | None:
    duration = raw.get("duration")
    if not isinstance(duration, int) or isinstance(duration, bool):
        return None
    return duration


def _mb_recording_from_raw(raw: dict) -> str | None:
    """The candidate's MB recording id from its own ``external_ids`` pairs.

    Keyed by `normalize.MB_RECORDING` — ``tracks.mb_track_id`` stores the
    recording id, and "musicbrainz_trackid" (an album-relative reference)
    must never fill it (normalize.py:29-31).
    """
    for entry in raw.get("external_ids") or []:
        if isinstance(entry, (list, tuple)) and len(entry) == 2:
            ext_type, value = entry
            if ext_type == normalize.MB_RECORDING and isinstance(value, str) and value:
                return value
    return None


def _item_from_raw(raw: dict, provider: str, item_id: str, base_url: str) -> dict:
    """One PlanItem (frozen field set) projected from a raw MA item dict.

    The un-indexed selector's projection (D2/D6: `{title, artist, album,
    duration, artwork_url}`, `track: null`). Every field is defensive
    against MA's loose shape (empty-name items included): a missing or
    wrongly-typed value reads as null, never a 500. Artwork resolves
    through the shared `normalize.artwork_url` resolver (invariant 8 keeps
    MA normalization in the seam).
    """
    return {
        "track": None,
        "provider": provider,
        "provider_item_id": item_id,
        "stream_url": None,
        "duration": _duration_from_raw(raw),
        "artwork_url": normalize.artwork_url(raw, base_url),
        "next_hint": None,  # single item == last entry (D3)
        "title": _title_from_raw(raw),
        "artist": normalize.artist_str(raw),
        "album": _album_from_raw(raw),
        "uri": compose_uri(provider, item_id),
        "queue_item_id": None,
    }


def _candidate_pseudo_row(raw: dict) -> dict:
    """Dedup-key inputs for the un-indexed candidate (unit-03 frozen key).

    Built from the enriched raw dict via the *same* helpers `_item_from_raw`
    projects, so the projection and the sibling search can never drift;
    `mb_track_id` is the raw item's MB_RECORDING external id (else None).
    No `id` key: nothing is excluded (the candidate is not a tracks row).
    """
    return {
        "title": _title_from_raw(raw),
        "artist": normalize.artist_str(raw),
        "album": _album_from_raw(raw),
        "duration": _duration_from_raw(raw),
        "mb_track_id": _mb_recording_from_raw(raw),
    }


async def _pick_sibling(
    db: Database, siblings: list[dict], priorities: dict[str, int], own: float
) -> dict | None:
    """The re-rank winner among siblings, or None (candidate kept).

    Keeps only in-scope providers (invariant 19; results cached per
    provider) that HAVE a priority row, picks the lowest number with ties
    by `provider_id` ascending (`find_sibling_tracks` returns provider asc,
    so the strict `<` keeps the first seen), and the sibling wins only if
    strictly lower than the candidate's own priority (unranked candidate =
    infinity; equal numbers keep the candidate). The candidate–sibling tie
    is an incumbent-keeps decision: the candidate is what the user clicked,
    and re-pinning on a tie would silently override that click (intent.md
    D4's elaboration note: "no explicit user pin is ever silently
    overridden") — the `priority >= own` skip encodes it, so do not "fix"
    ties toward provider_id-asc.
    """
    best: tuple[int, dict] | None = None
    scope_cache: dict[str, bool] = {}
    for sibling in siblings:
        provider = sibling["provider"]
        priority = priorities.get(provider)
        if priority is None or priority >= own:
            continue
        if provider not in scope_cache:
            scope_cache[provider] = await is_in_scope(db, provider)
        if not scope_cache[provider]:
            continue
        if best is None or priority < best[0]:
            best = (priority, sibling)
    return best[1] if best else None


async def _rerank_candidate(db: Database, user_id: str, raw: dict, provider: str) -> dict | None:
    """D4 re-rank of the un-indexed candidate, or None (candidate as given).

    Fast path: a user with **no** priority rows is unaffected — return
    before any sibling/scope SQL (unit spec: "users with no priority rows
    are unaffected"; observable as zero extra SQL). Otherwise the winning
    sibling is re-pinned row-side through `_item_from_row` with `track`
    forced back to null (criterion 5: the plan is still about the
    un-indexed candidate's resolved source, not a pin). Zero writes, zero
    MA calls.
    """
    rows = await list_priority(db, user_id)
    if not rows:
        return None
    priorities = {row["provider_id"]: row["priority"] for row in rows}
    own = priorities.get(provider, math.inf)
    siblings = await find_sibling_tracks(db, _candidate_pseudo_row(raw))
    winner = await _pick_sibling(db, siblings, priorities, own)
    if winner is None:
        return None
    item = _item_from_row(winner, None)
    item["track"] = None
    return item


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
        # D4 re-rank hook: the ONLY plan-side re-rank site. It adds no MA
        # call (one enrichment lookup above) and no writes (invariant 2);
        # None keeps the candidate exactly as given.
        item = await _rerank_candidate(db, user_id, raw, provider)
        if item is None:
            item = _item_from_raw(raw, provider, item_id, ma.base_url)
        return Plan(
            selector="provider_item_id",
            playlist=None,
            generated_at=now_utc(),
            items=[item],
        )
    raise ValueError("exactly one selector form is required")
