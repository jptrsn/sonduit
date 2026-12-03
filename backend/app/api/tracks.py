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

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt

from app.db import REMOTE_USER_HEADER, history, list_tracks, set_user_rating
from app.db.users import resolve_user_id
from app.subsonic.ids import MAX_SQLITE_INT

router = APIRouter()

# ``GET /tracks``' sort arms (U6): absent/``date_added`` is the repository's
# frozen order, ``affinity`` is D4's total order. A value outside the Literal is
# FastAPI's own 422 (the route's existing bound arms are the precedent) — a
# silently-ignored ``sort=bogus`` would answer date_added order under a sort the
# client did not ask for.
TrackSort = Literal["date_added", "affinity"]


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
    sort: Annotated[TrackSort, Query()] = "date_added",
) -> TrackListOut:
    """The owner's view of the global catalog: rows are global, the joined
    ``rating`` is the resolved user's (0 when unrated).

    ``sort`` is the U6 addition and only that: the default (or ``date_added``)
    answers the repository's frozen ``date_added DESC, id DESC`` order through
    the untouched ``list_tracks`` path, and ``affinity`` answers D4's total
    order (score DESC, ``tracks.id`` ASC) through the ONE affinity
    implementation, ``app/db/history.py`` — imported, never restated
    (invariants 37/38). ``total`` is the catalog row count on BOTH arms, so a
    paged client cannot tell the sorts apart from the envelope, and an offset
    page is exactly the slice of the same total order.

    The affinity arm reads the whole catalog unpaged (``MAX_SQLITE_INT``,
    ``app/api/surprise.py``'s precedent) because ``affinity_rows`` normalizes
    the play term against the requester's own maximum over all their rows:
    ranking a page and slicing it afterwards would rank against a different
    maximum than the whole-table rank and answer a different order than
    ``GET /api/stats/affinity`` for the same data. The catalog is bounded by
    design (US-05's lazy-indexed subset), so the unpaged read is the honest
    cost of an order that agrees with the stats endpoint (criterion 2's
    live-compare).
    """
    if sort == "affinity":
        return await _affinity_list(request, q=q, limit=limit, offset=offset)
    rows, total = await list_tracks(
        _db(request), _user(request), search=q, limit=limit, offset=offset
    )
    return TrackListOut(items=[TrackOut(**row) for row in rows], total=total)


async def _affinity_list(
    request: Request, *, q: str | None, limit: int, offset: int
) -> TrackListOut:
    """``sort=affinity``: D4's order mapped onto the existing ``TrackOut`` rows.

    The rows come from the same ``list_tracks`` owner model as the default arm
    (the joined ``rating`` is the requester's, the D4 row shape is byte-identical
    because it is the same function), fetched unpaged and then re-ordered to
    ``history.affinity_rows``' sequence. Re-ordering existing rows rather than
    projecting affinity rows is deliberate: the contract pins the list shape to
    ``TrackOut``, and the affinity projection carries no ``play_count``/
    ``artwork_url``/``date_added``. A track missing from the affinity page would
    be a bug worth a KeyError, not a silent drop — same reasoning as
    ``app/api/surprise.py``'s ``_scores``.
    """
    database = _db(request)
    user = _user(request)
    # ``q`` rides through: the search filter and the affinity order compose, and
    # a toolbar that has both a search box and a sort control must be able to
    # combine them. ``total`` is that filtered count.
    rows, total = await list_tracks(database, user, search=q, limit=MAX_SQLITE_INT, offset=0)
    order = await history.affinity_rows(database, user, MAX_SQLITE_INT, 0)
    # position[i] = i in D4's total order; the catalog rows are then stable-sorted
    # by it. An id with no affinity rank sorts last by id ASC (reachable only if
    # the two reads straddle a write — the row the catalog has but the affinity
    # pass does not).
    position = {row["track_id"]: index for index, row in enumerate(order)}
    ranked = sorted(rows, key=lambda row: (position.get(row["id"], len(position)), row["id"]))
    return TrackListOut(
        items=[TrackOut(**row) for row in ranked[offset : offset + limit]], total=total
    )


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
