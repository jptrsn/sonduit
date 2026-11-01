"""Playback session seam (unit-02 step 3): play + queue readback (intent D6).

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
"""

from typing import TYPE_CHECKING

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


async def queue_snapshot(ma: "MusicAssistantClient", player_id: str) -> dict:
    """Pre-checked queue readback in the frozen D6 shape.

    current_item carries {queue_item_id, uri, title, artist, artwork_url},
    next_item {queue_item_id, uri, title}; a None snapshot (defensive) is
    the never-played idle/null shape.
    """
    await _require_player(ma, player_id)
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
