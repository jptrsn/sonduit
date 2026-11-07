"""Playback session seam (unit-02 steps 3-4): play + queue readback + the
whitelisted player-command wrapper (intent D6).

`start_playback` is the **internal seam intent 7 must reuse** — its
`play_playlist` service is to call this function, not the routes (intent.md
D6/domain model). The plan comes from the SAME builder as the read-only
route (no duplication); playback is exactly ONE
`player_queues/play_media` with `option="replace"` **fixed** (D6 — no option
param anywhere), then a readback via `get_active_queue` + `queue_items`
(≤ 500, fact 11). Enrichment is in place on the plan items: each gains
`queue_item_id`, and `next_hint` gains `queue_item_id` (D3: queue-bound
responses gain it). Zero writes (invariant 2): play never indexes tracks —
tracked plays index via the telemetry (c)-trigger only.

Player validation is an **existence** pre-check against `players/all`
(D6): unknown `player_id` → `PlayerNotFound` (structured 404
`player_not_found`, registered by `register_playback_error_handlers` for the
specific class — invariant 23). There is no availability 422: availability
is UI-only, the picker renders unavailable players disabled (U1 spec). MA
errors ride the existing 502/503 handlers (fact 12 — nothing added here).

`player_cmd` (step 4) is the whitelisted transport-command wrapper: one
existence pre-check, one `players/cmd/{action}` through the client, then the
queue snapshot from the same readback the queue GET uses.
"""

from typing import TYPE_CHECKING, Literal

from app.api.tracks import TrackNotFound
from app.playback.plan import build_plan

if TYPE_CHECKING:
    from app.db.database import Database
    from app.ma.client import MusicAssistantClient


class PlayerNotFound(LookupError):
    """MA has no player with that id (existence pre-check, D6).

    Registered as a specific class by `register_playback_error_handlers`
    (invariant 23) → structured 404 `player_not_found`.
    """


_VALID_FORMS = ({"playlist_id"}, {"track_id"}, {"provider", "item_id"})


def _validated(selector: dict) -> dict:
    """Exactly one selector form (frozen contract), else ValueError.

    Key-set equality (not truthiness): the builder keyword args must arrive
    complete, so `{}` / two forms / a half provider pair all refuse.
    """
    if set(selector) not in _VALID_FORMS:
        raise ValueError(
            "exactly one selector form is required: {playlist_id}, {track_id},"
            " or {provider, item_id}"
        )
    return selector


async def _require_player(ma: "MusicAssistantClient", player_id: str) -> None:
    """Existence-only pre-check against `players/all` (D6)."""
    players = await ma.list_players()
    if not any(player.player_id == player_id for player in players):
        raise PlayerNotFound(f"player {player_id} not found")


def _enrich(plan_items: list[dict], raw_items: list) -> None:
    """Queue-bound enrichment in place (D3): items gain `queue_item_id`,
    `next_hint` gains the *next* raw item's id; past the 500-item readback
    cap (fact 11) the ids stay None."""
    for index, item in enumerate(plan_items):
        item["queue_item_id"] = raw_items[index].queue_item_id if index < len(raw_items) else None
        if item["next_hint"] is not None:
            item["next_hint"]["queue_item_id"] = (
                raw_items[index + 1].queue_item_id if index + 1 < len(raw_items) else None
            )


async def start_playback(
    db: "Database",
    ma: "MusicAssistantClient",
    user_id: str,
    selector: dict,
    player_id: str,
) -> tuple:
    """Start queue playback for one selector form on one player (D6, verbatim).

    The internal seam intent 7 must reuse. Flow: player existence
    pre-check; the SAME `build_plan` builder (a missing `track_id` pin
    raises the existing `TrackNotFound` — the plan is built **before** any
    queue command); exactly one `queue_play_media` with `option="replace"`
    (D6 — fixed, no option param); readback via `get_active_queue` +
    `queue_items` (500, client-clamped — fact 11); in-place enrichment.
    Returns `(plan, queue)` with `queue = {queue_id, state, current_index}`;
    a None snapshot (defensive) yields the idle shape and unenriched items.
    Zero writes (invariant 2).

    Ordering (review F3, RESOLVED 2026-11-04): the frozen
    ``queue_play_media`` arg set ({queue_id, media, option}) omitted
    ``shuffle``, which let MA follow the queue's own persisted shuffle
    setting (player_queues controller.py:513-517 @ 2.10.6) — a user-enabled
    shuffle inside the MA UI would have mislabeled the index-position
    enrichment (``queue_item_id`` / ``next_hint.queue_item_id``). The human
    approved the spec change: the client now sends ``shuffle: False`` on
    every launch (see ``queue_play_media``'s docstring); v1 still ships no
    shuffle control (D8.4 out of scope).
    """
    _validated(selector)
    await _require_player(ma, player_id)
    plan = await build_plan(db, user_id, ma=ma, **selector)
    if plan is None:
        raise TrackNotFound(f"track {selector['track_id']} not found")
    await ma.queue_play_media(player_id, [item["uri"] for item in plan.items], "replace")
    snap = await ma.get_active_queue(player_id)
    raw_items = await ma.queue_items(player_id, 500)
    if snap is None:
        return plan, {"queue_id": player_id, "state": "idle", "current_index": None}
    _enrich(plan.items, raw_items)
    return plan, {
        "queue_id": snap.queue_id,
        "state": snap.state,
        "current_index": snap.current_index,
    }


async def _snapshot(ma: "MusicAssistantClient", player_id: str) -> dict:
    """Queue readback in the frozen D6 shape (no pre-check — the caller's job).

    current_item carries {queue_item_id, uri, title, artist, artwork_url},
    next_item {queue_item_id, uri, title}; a None snapshot (defensive) is
    the never-played idle/null shape.
    """
    snap = await ma.get_active_queue(player_id)
    if snap is None:
        return {
            "queue_id": player_id,
            "state": "idle",
            "current_index": None,
            "current_item": None,
            "next_item": None,
            "elapsed_time": None,
        }
    return {
        "queue_id": snap.queue_id,
        "state": snap.state,
        "current_index": snap.current_index,
        "current_item": (
            None
            if snap.current_item is None
            else {
                "queue_item_id": snap.current_item.queue_item_id,
                "uri": snap.current_item.uri,
                "title": snap.current_item.title,
                "artist": snap.current_item.artist,
                "artwork_url": snap.current_item.artwork_url,
            }
        ),
        "next_item": (
            None
            if snap.next_item is None
            else {
                "queue_item_id": snap.next_item.queue_item_id,
                "uri": snap.next_item.uri,
                "title": snap.next_item.title,
            }
        ),
        "elapsed_time": snap.elapsed_time,
    }


async def queue_snapshot(ma: "MusicAssistantClient", player_id: str) -> dict:
    """Pre-checked queue readback in the frozen D6 shape (the queue GET)."""
    await _require_player(ma, player_id)
    return await _snapshot(ma, player_id)


async def player_cmd(
    ma: "MusicAssistantClient", player_id: str, action: Literal["play_pause", "next", "previous"]
) -> dict:
    """One whitelisted transport command, then the queue snapshot (D6).

    The existence pre-check runs **once per request**: the readback shares
    `_snapshot` instead of re-entering the pre-checked `queue_snapshot`. The
    `Literal` mirrors the client's whitelist — the command goes through the
    U1 client only (invariants 8/18); the route's own `Literal` path param
    turns any other action into FastAPI's standard 422 before this runs. MA
    errors ride the existing 502/503 handlers (fact 12 — nothing added).
    """
    await _require_player(ma, player_id)
    await ma.player_cmd(player_id, action)
    return await _snapshot(ma, player_id)
