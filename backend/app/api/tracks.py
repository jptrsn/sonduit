"""Library catalog + rating API surface (unit-01, intent 4 — US-03/US-04 backend half).

Thin routes over the existing repositories: ``GET /tracks`` pages the local
catalog (the D4 row shape — the D7 item shape minus ``position``, with the
owner's rating COALESCE-joined), ``PUT /tracks/{id}/rating`` is the
lazy-insertion trigger (b) write path, per-user via X-Remote-User-Id
(invariant 7). No repository code, no schema delta, no MA calls; the D7
playlist contract is untouched. Errors follow the structured
``{"error": {"type", "detail"}}`` model with handlers for specific exception
classes only (invariant 23); validation uses standard pydantic 422s. The
Ingress path prefix is applied by the app middleware (invariant 14).
"""

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt

from app.db import REMOTE_USER_HEADER, list_tracks, set_user_rating
from app.db.users import resolve_user_id

router = APIRouter()


class TrackNotFound(LookupError):
    """No ``tracks`` row with that id. Track ids are global (invariant 4),
    not user-scoped — the 404 is a plain "no such row", no existence leak."""


# ------------------------------------------------------------------- models


class TrackOut(BaseModel):
    id: int
    provider: str
    provider_item_id: str
    title: str
    artist: str | None = None
    album: str | None = None
    duration: int | None = None
    artwork_url: str | None = None
    play_count: int
    skip_count: int
    rating: int
    date_added: str
    last_played: str | None = None
    last_skipped: str | None = None


class TrackListOut(BaseModel):
    items: list[TrackOut]
    total: int


class RatingUpdate(BaseModel):
    # StrictInt: `true`, `12.0` and `"80"` are 422s, not coerced ratings;
    # the repository re-validates (defence in depth).
    rating: StrictInt = Field(ge=0, le=100)


class RatingOut(BaseModel):
    track_id: int
    rating: int


# ----------------------------------------------------------------- helpers


def _user(request: Request) -> str:
    return resolve_user_id(request.headers.get(REMOTE_USER_HEADER))


def _db(request: Request):
    return request.app.state.db


# -------------------------------------------------------------------- list


@router.get("/tracks", response_model=TrackListOut)
async def list_tracks_route(
    request: Request,
    q: str | None = None,
    limit: int = Query(50, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> TrackListOut:
    """The owner's view of the global catalog: rows are global, the joined
    ``rating`` is the resolved user's (0 when unrated). Ordered by the
    repository's ``date_added DESC, id DESC``."""
    rows, total = await list_tracks(
        _db(request), _user(request), search=q, limit=limit, offset=offset
    )
    return TrackListOut(items=[TrackOut(**row) for row in rows], total=total)


# ------------------------------------------------------------------ rating


@router.put("/tracks/{track_id}/rating", response_model=RatingOut)
async def set_rating_route(request: Request, track_id: int, body: RatingUpdate) -> RatingOut:
    """Assign the resolved user's 0-100 rating (trigger (b)). The model
    validates before any DB touch; the repository upserts the
    (track_id, user_id) row, so a re-PUT updates, never duplicates. The
    write touches only `user_ratings` — the tracks row is never rewritten
    (invariant 3)."""
    try:
        await set_user_rating(_db(request), track_id, _user(request), body.rating)
    except LookupError as exc:  # the repository's _require_track
        raise TrackNotFound(str(exc)) from exc
    return RatingOut(track_id=track_id, rating=body.rating)


# --------------------------------------------------------- error handlers


def register_track_error_handlers(application) -> None:
    """Structured 404 for a missing track id.

    Only the specific `TrackNotFound` class is registered (the providers.py
    pattern, invariant 23) — no base-class handler, and the repository's
    `ValueError`s are not handled at app level (the model validates first,
    so they cannot reach the surface here)."""

    @application.exception_handler(TrackNotFound)
    async def track_not_found(request: Request, exc: TrackNotFound) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"error": {"type": "track_not_found", "detail": str(exc)}},
        )
