"""Stats surface (multi-user-ui-stats unit 03, intent 9 D3): self-only, read-only.

Three routes over ``playback_history`` + ``user_ratings`` + ``tracks`` —
``GET /api/stats/summary``, ``GET /api/stats/history`` and
``GET /api/stats/affinity`` — each answering the resolved user's own rows and
nothing else (invariant 7). ``/summary`` is the named-key object D3 gives;
``/history`` and ``/affinity`` are BARE JSON arrays, the repo's list-route
convention (``list_playlists_route``, ``get_playlist_items_route``) and the
shape both normative sources state; unit-04's ``{"items", "seed"}`` envelope is
the deliberate exception it is because surprise has to echo a server-generated
seed. No route here writes anything and no route reaches MA (NFR-1): the whole
surface is reads over the local DB, which is what makes the byte-identity and
zero-MA pins in ``tests/test_stats_api.py`` the assertions of that claim.

Every request-shape value is CLAMPED into the contract's range rather than
refused — ``days`` into [1, 365], the summaries ``limit`` into [1, 50], the two
list ``limit``s into [1, 200] — because D3 specifies the ranges as clamps and a
stats panel should answer a slightly-off client rather than 422 it. A value
that is not an integer at all is still the client's error and stays FastAPI's
422 (``api/tracks.py``'s bound arms are the precedent), and ``offset`` keeps
tracks.py's ``ge=0`` rejection: there is no meaningful negative page to clamp
to. The clamps are what make ``app/db/history.py``'s bound guards unreachable
from HTTP.

The router carries its own ``/api/stats`` prefix (``app/sync/api.py``'s
pattern), so ``main.py`` includes it with no prefix argument — a second one
would double it. The existing ``X-Ingress-Path`` middleware gives bare +
prefixed duality by construction (invariants 10/14).

NO error handler is registered: these routes have no id to miss and no state
that can be corrupt, so the only refusals are FastAPI's own 422s — and
registering none is the strongest form of invariant 23 (a base-class handler
would rewrite error semantics for every other route in the app, the
playlist-engine F1 lesson). ``tests/test_stats_api.py`` pins that with a
canary: a fault raised inside each route still answers 500.
"""

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from app.db import history
from app.db.users import REMOTE_USER_HEADER, resolve_user_id

router = APIRouter(prefix="/api/stats", tags=["stats"])

# The contract's clamp ranges. Named so the route signatures and the tests
# read from one place.
_DAYS_MIN, _DAYS_MAX = 1, 365
_SUMMARY_LIMIT_MIN, _SUMMARY_LIMIT_MAX = 1, 50
_LIST_LIMIT_MIN, _LIST_LIMIT_MAX = 1, 200

_DEFAULT_DAYS = 30
_DEFAULT_SUMMARY_LIMIT = 10
_DEFAULT_LIST_LIMIT = 50


# ------------------------------------------------------------------- models


class TopArtistOut(BaseModel):
    name: str
    plays: int


class TopAlbumOut(BaseModel):
    album: str
    artist: str | None = None
    plays: int


class TopTrackOut(BaseModel):
    track_id: int
    title: str
    artist: str | None = None
    album: str | None = None
    plays: int


class StatsSummaryOut(BaseModel):
    """D3's summary object. ``window_days`` is the CLAMPED window the counts
    actually used, so a client that asked for 366 days sees what it got."""

    window_days: int
    plays: int
    skips: int
    top_artists: list[TopArtistOut]
    top_albums: list[TopAlbumOut]
    top_tracks: list[TopTrackOut]


class HistoryItemOut(BaseModel):
    track_id: int
    title: str
    artist: str | None = None
    album: str | None = None
    kind: str
    source: str
    occurred_at: str


class AffinityComponentsOut(BaseModel):
    """D4's five terms, keyed as the frozen table names them (the weights'
    names, not the terms' — ``"play"`` is the normalized play term and
    ``"skip_ratio"`` is the subtracted one)."""

    rating: float
    play: float
    recency: float
    recency_added: float
    skip_ratio: float


class AffinityItemOut(BaseModel):
    track_id: int
    title: str
    artist: str | None = None
    album: str | None = None
    score: float
    components: AffinityComponentsOut


# ------------------------------------------------------------------ helpers


def _user(request: Request) -> str:
    return resolve_user_id(request.headers.get(REMOTE_USER_HEADER))


def _db(request: Request):
    return request.app.state.db


def _clamp(value: int, low: int, high: int) -> int:
    return min(max(value, low), high)


# ------------------------------------------------------------------- routes


@router.get("/summary", response_model=StatsSummaryOut)
async def summary_route(
    request: Request,
    days: int = Query(_DEFAULT_DAYS),
    limit: int = Query(_DEFAULT_SUMMARY_LIMIT),
) -> StatsSummaryOut:
    """Counts plus the three top-lists over the user's ``play`` rows.

    One resolved window AND one resolved instant for all four reads: the clamped
    ``days`` is passed to each of ``window_counts`` and the three ``top_*``
    helpers, and they all share this request's single ``now_utc()`` reading. Both
    halves matter — with four independent clock readings a row stamped between
    them could sit inside ``window_counts``' window and outside ``top_tracks``' at
    the same time, so ``plays`` would disagree with the lists by one. Same
    reasoning ``affinity_rows`` captures its ``now`` once.
    """
    window_days = _clamp(days, _DAYS_MIN, _DAYS_MAX)
    top_limit = _clamp(limit, _SUMMARY_LIMIT_MIN, _SUMMARY_LIMIT_MAX)
    database = _db(request)
    user = _user(request)
    # Resolved through the ``history`` module rather than imported by name, so the
    # clock the helpers use is the one they use when called bare — and the one
    # tests pin. A direct ``from app.db.database import now_utc`` here would give
    # the route a clock the fixture cannot freeze.
    now = history.now_utc()
    counts = await history.window_counts(database, user, window_days, now=now)
    artists = await history.top_artists(database, user, window_days, top_limit, now=now)
    albums = await history.top_albums(database, user, window_days, top_limit, now=now)
    tracks = await history.top_tracks(database, user, window_days, top_limit, now=now)
    return StatsSummaryOut(
        window_days=window_days,
        plays=counts["plays"],
        skips=counts["skips"],
        top_artists=[TopArtistOut(**row) for row in artists],
        top_albums=[TopAlbumOut(**row) for row in albums],
        top_tracks=[TopTrackOut(**row) for row in tracks],
    )


@router.get("/history", response_model=list[HistoryItemOut])
async def history_route(
    request: Request,
    limit: int = Query(_DEFAULT_LIST_LIMIT),
) -> list[HistoryItemOut]:
    """Most-recent-first history with the track projection — a bare array."""
    rows = await history.recent(
        _db(request), _user(request), _clamp(limit, _LIST_LIMIT_MIN, _LIST_LIMIT_MAX)
    )
    return [HistoryItemOut(**row) for row in rows]


@router.get("/affinity", response_model=list[AffinityItemOut])
async def affinity_route(
    request: Request,
    limit: int = Query(_DEFAULT_LIST_LIMIT),
    offset: int = Query(0, ge=0),
) -> list[AffinityItemOut]:
    """D4's affinity list, score DESC then ``track_id`` ASC — a bare array.

    The order is total, so an offset page is exactly the slice of the same
    order: two requests over the same data cannot disagree about which item
    sits at position N.
    """
    rows = await history.affinity_rows(
        _db(request),
        _user(request),
        _clamp(limit, _LIST_LIMIT_MIN, _LIST_LIMIT_MAX),
        offset,
    )
    return [AffinityItemOut(**row) for row in rows]
