"""Playback plan API surface (unit-02 steps 1-2: GET /playback-plan).

The frozen D6 contract: selector XOR query params (none / two forms / an
incomplete provider+item_id pair → standard FastAPI 422 via
RequestValidationError), response `{selector, playlist, generated_at,
items}`, and the §6.3 PlanItem field set + title/artist/album/uri +
queue_item_id. `stream_url` is always null (D1/D3). The playlist/pinned
reads make zero MA calls; the un-indexed selector enriches through the
builder's single `music/item_by_uri` call and answers MA-404 as structured
404 `candidate_not_found`. MA errors ride the existing
register_ma_error_handlers (502/503). User resolution honours
X-Remote-User-Id (invariant 7); the Ingress prefix is applied by the app
middleware (invariant 14).
"""

from typing import Any

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api.tracks import TrackNotFound
from app.db import REMOTE_USER_HEADER, resolve_user_id
from app.playback import build_plan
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
    queue_item_id: int | None = None


class PlaylistMetaOut(BaseModel):
    id: int
    name: str
    is_smart: bool


class PlaybackPlanOut(BaseModel):
    selector: str
    playlist: PlaylistMetaOut | None
    generated_at: str
    items: list[PlanItem]


# ----------------------------------------------------------------- helpers


def _user(request: Request) -> str:
    return resolve_user_id(request.headers.get(REMOTE_USER_HEADER))


def _db(request: Request):
    return request.app.state.db


def _check_selector(
    *, playlist_id: int | None, track_id: int | None, provider: str | None, item_id: str | None
) -> None:
    """D2 selector XOR: exactly one form, else the standard 422."""
    if (provider is None) != (item_id is None):
        raise RequestValidationError(
            [
                {
                    "loc": ("query", "provider"),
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
                    "loc": ("query",),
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


# --------------------------------------------------------- error handlers


def register_playback_error_handlers(application) -> None:
    """The playback surface's structured error handlers.

    Specific exception classes only, the providers.py pattern (invariant
    23). `CandidateNotFound` (un-indexed selector, MA-side 404) answers the
    structured 404 `candidate_not_found`. The playlist/track_id 404s ride
    the existing global handlers (PlaylistNotFound, TrackNotFound); MA
    failures ride register_ma_error_handlers (502/503 — no new handler,
    fact 12). `player_not_found` arrives with step 3/4.
    """

    @application.exception_handler(CandidateNotFound)
    async def candidate_not_found(request: Request, exc: CandidateNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=404, content={"error": {"type": "candidate_not_found", "detail": str(exc)}}
        )
