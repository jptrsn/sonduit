"""Playback plan API surface (unit-02: GET /playback-plan, POST play,
queue, GET /players, POST players/{id}/cmd/{action}).

The frozen D6 contract: selector XOR (none / two forms / an incomplete
provider+item_id pair → standard FastAPI 422 via RequestValidationError,
query params and play body alike), GET response `{selector, playlist,
generated_at, items}`, and the §6.3 PlanItem field set +
title/artist/album/uri + queue_item_id. `stream_url` is always null
(D1/D3). The playlist/pinned reads make zero MA calls; the un-indexed
selector enriches through the builder's single `music/item_by_uri` call and
answers MA-404 as structured 404 `candidate_not_found`. `POST
/playback-plan/play` delegates to `session.start_playback` (one
`play_media`, option fixed "replace") and returns the plan shape enriched
from the queue readback + `queue: {queue_id, state, current_index}`;
`GET /players/{player_id}/queue` serves the session's D6 snapshot shape.
`GET /players` projects the fixed `[{player_id, name, available, powered}]`
subset (never raw model passthrough) and no pre-check (it lists everyone);
`POST /players/{player_id}/cmd/{action}` delegates to `session.player_cmd`
with `action` as a `Literal` path parameter — the
`play_pause|next|previous` whitelist **is** the contract, anything else
(seek, volume, typos) is FastAPI's standard 422 before the route body runs:
a passthrough-command route is forbidden. MA errors ride the existing
register_ma_error_handlers (502/503). User resolution honours
X-Remote-User-Id (invariant 7); the Ingress prefix is applied by the app
middleware (invariant 14).
"""

from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api.tracks import TrackNotFound
from app.db import REMOTE_USER_HEADER, resolve_user_id
from app.playback import PlayerNotFound, build_plan, player_cmd, queue_snapshot, start_playback
from app.playback.plan import CandidateNotFound

router = APIRouter()


# ------------------------------------------------------------------- models


class NextHint(BaseModel):
    provider: str
    provider_item_id: str
    uri: str


class PlanItem(BaseModel):
    """The frozen D6/§6.3 PlanItem (spec §6.3 names kept literally)."""

    track: dict[str, Any] | None
    provider: str
    provider_item_id: str
    stream_url: None
    duration: int | None = None
    artwork_url: str | None = None
    next_hint: NextHint | None = None
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    uri: str
    queue_item_id: str | None = None


class PlaylistMetaOut(BaseModel):
    id: int
    name: str
    is_smart: bool


class PlaybackPlanOut(BaseModel):
    selector: str
    playlist: PlaylistMetaOut | None
    generated_at: str
    items: list[PlanItem]


class PlayRequest(BaseModel):
    """POST /playback-plan/play body: player + the same selector XOR (D6).

    XOR is enforced by `_check_selector` (standard 422), not a model
    validator — one validation path shared with the GET route.
    """

    player_id: str
    playlist_id: int | None = None
    track_id: int | None = None
    provider: str | None = None
    item_id: str | None = None


class PlayNextHint(NextHint):
    """next_hint enriched from the queue readback (D3: queue-bound
    responses gain `queue_item_id`)."""

    queue_item_id: str | None = None


class PlayPlanItem(PlanItem):
    next_hint: PlayNextHint | None = None


class QueueStateOut(BaseModel):
    queue_id: str
    state: str
    current_index: int | None


class PlayPlanOut(BaseModel):
    """The plan shape + the queue snapshot (D6, verbatim)."""

    selector: str
    playlist: PlaylistMetaOut | None
    generated_at: str
    items: list[PlayPlanItem]
    queue: QueueStateOut


class QueueCurrentItem(BaseModel):
    queue_item_id: str
    uri: str
    title: str | None
    artist: str | None
    artwork_url: str | None


class QueueNextItem(BaseModel):
    queue_item_id: str
    uri: str
    title: str | None


class QueueOut(BaseModel):
    """GET /players/{player_id}/queue — the D6 snapshot subset."""

    queue_id: str
    state: str
    current_index: int | None
    current_item: QueueCurrentItem | None
    next_item: QueueNextItem | None
    elapsed_time: float | None


class PlayerOut(BaseModel):
    """GET /players — the fixed four-field subset (D6, verbatim).

    Declaring exactly these fields is what keeps the raw MA `Player` model
    (device_info, playback_state, provider, …) out of the response: never
    raw model passthrough.
    """

    player_id: str
    name: str
    available: bool
    powered: bool | None


PlayerCmd = Literal["play_pause", "next", "previous"]


# ----------------------------------------------------------------- helpers


def _user(request: Request) -> str:
    return resolve_user_id(request.headers.get(REMOTE_USER_HEADER))


def _db(request: Request):
    return request.app.state.db


def _check_selector(
    *,
    playlist_id: int | None,
    track_id: int | None,
    provider: str | None,
    item_id: str | None,
    loc_prefix: str = "query",
) -> None:
    """D2 selector XOR: exactly one form, else the standard 422.

    `loc_prefix` labels the offending field's location: "query" for the GET
    route, "body" where the POST play route reuses this check on body fields.
    """
    if (provider is None) != (item_id is None):
        raise RequestValidationError(
            [
                {
                    "loc": (loc_prefix, "provider"),
                    "msg": "provider and item_id must be provided together",
                    "type": "value_error",
                }
            ]
        )
    forms = [playlist_id is not None, track_id is not None, provider is not None]
    if sum(forms) != 1:
        raise RequestValidationError(
            [
                {
                    "loc": (loc_prefix,),
                    "msg": "exactly one selector is required: playlist_id, track_id,"
                    " or provider+item_id",
                    "type": "value_error",
                }
            ]
        )


# -------------------------------------------------------------------- route


@router.get("/playback-plan", response_model=PlaybackPlanOut)
async def get_playback_plan(
    request: Request,
    playlist_id: int | None = None,
    track_id: int | None = None,
    provider: str | None = None,
    item_id: str | None = None,
) -> PlaybackPlanOut:
    """Read-only plan for one selector form (no writes, invariant 2).

    The playlist/pinned paths issue zero MA calls (D1); the un-indexed
    selector enriches via the builder's one `music/item_by_uri` call (D6).
    """
    _check_selector(playlist_id=playlist_id, track_id=track_id, provider=provider, item_id=item_id)
    plan = await build_plan(
        _db(request),
        _user(request),
        ma=request.app.state.ma,
        playlist_id=playlist_id,
        track_id=track_id,
        provider=provider,
        item_id=item_id,
    )
    if plan is None:
        raise TrackNotFound(f"track {track_id} not found")
    return PlaybackPlanOut(
        selector=plan.selector,
        playlist=PlaylistMetaOut(**plan.playlist) if plan.playlist is not None else None,
        generated_at=plan.generated_at,
        items=[PlanItem(**item) for item in plan.items],
    )


def _body_selector(body: PlayRequest) -> dict:
    """The one present form as the session seam's selector dict (D6)."""
    if body.playlist_id is not None:
        return {"playlist_id": body.playlist_id}
    if body.track_id is not None:
        return {"track_id": body.track_id}
    return {"provider": body.provider, "item_id": body.item_id}


@router.post("/playback-plan/play", response_model=PlayPlanOut)
async def post_playback_plan_play(request: Request, body: PlayRequest) -> PlayPlanOut:
    """Start playback through the session seam (D6): one `play_media`,
    `option: "replace"` fixed, readback-enriched items + queue snapshot.

    The plan is built before any queue command (a missing `track_id` pin
    answers 404 `track_not_found` with zero `play_media` sent); unknown
    players are the session's existence pre-check (404 `player_not_found`).
    """
    _check_selector(
        playlist_id=body.playlist_id,
        track_id=body.track_id,
        provider=body.provider,
        item_id=body.item_id,
        loc_prefix="body",
    )
    plan, queue = await start_playback(
        _db(request), request.app.state.ma, _user(request), _body_selector(body), body.player_id
    )
    return PlayPlanOut(
        selector=plan.selector,
        playlist=PlaylistMetaOut(**plan.playlist) if plan.playlist is not None else None,
        generated_at=plan.generated_at,
        items=[PlayPlanItem(**item) for item in plan.items],
        queue=QueueStateOut(**queue),
    )


@router.get("/players/{player_id}/queue", response_model=QueueOut)
async def get_player_queue(request: Request, player_id: str) -> QueueOut:
    """The player's queue snapshot in the frozen D6 subset (pre-checked)."""
    return QueueOut(**await queue_snapshot(request.app.state.ma, player_id))


@router.get("/players", response_model=list[PlayerOut])
async def get_players(request: Request) -> list[PlayerOut]:
    """All MA players as the fixed four-field subset (D6).

    No player pre-check — this route lists everyone, unavailable players
    included (the picker renders them disabled, U1). The projection through
    `PlayerOut` is the no-passthrough guarantee; the list itself comes from
    the U1 client's `list_players` (invariants 8/18).
    """
    players = await request.app.state.ma.list_players()
    return [PlayerOut.model_validate(player, from_attributes=True) for player in players]


@router.post("/players/{player_id}/cmd/{action}", response_model=QueueOut)
async def post_player_cmd(request: Request, player_id: str, action: PlayerCmd) -> QueueOut:
    """One whitelisted transport command, then the queue snapshot (D6).

    `action` is a `Literal` **path parameter**: `seek`, `volume`, typos or
    any other command never reaches the route body — FastAPI's standard 422
    answers, so no passthrough-command route exists. The session wrapper
    does the existence pre-check (404 `player_not_found`), the single
    `players/cmd/{action}` through the client, and the snapshot readback
    with no second pre-check. Same response shape as GET
    /players/{player_id}/queue.
    """
    return QueueOut(**await player_cmd(request.app.state.ma, player_id, action))


# --------------------------------------------------------- error handlers


def register_playback_error_handlers(application) -> None:
    """The playback surface's structured error handlers.

    Specific exception classes only, the providers.py pattern (invariant
    23). `CandidateNotFound` (un-indexed selector, MA-side 404) answers the
    structured 404 `candidate_not_found`; `PlayerNotFound` (session
    existence pre-check, D6) the structured 404 `player_not_found`. The
    playlist/track_id 404s ride the existing global handlers
    (PlaylistNotFound, TrackNotFound); MA failures ride
    register_ma_error_handlers (502/503 — no new handler, fact 12).
    """

    @application.exception_handler(CandidateNotFound)
    async def candidate_not_found(request: Request, exc: CandidateNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=404, content={"error": {"type": "candidate_not_found", "detail": str(exc)}}
        )

    @application.exception_handler(PlayerNotFound)
    async def player_not_found(request: Request, exc: PlayerNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=404, content={"error": {"type": "player_not_found", "detail": str(exc)}}
        )
