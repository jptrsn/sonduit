"""``GET /api/library/surprise`` — the weighted without-replacement sampler (U4, D5).

One route over the local DB: draw up to ``limit`` of the resolved user's
lazy-indexed ``tracks`` rows in proportion to ``max(affinity, SURPRISE_MIN_WEIGHT)``,
skipping tracks they played themselves inside the last ``SURPRISE_EXCLUDE_DAYS``, and
answer the frozen ``TrackOut`` rows plus the score. It writes nothing and never
reaches MA (NFR-1): a surprise is NOT a play, so no history row and no ``tracks``
mutation — the client's own playback flow does the (c)-trigger later. Intent D5's
rejected alternative (create a temp playlist) is what invariant 2's byte-identity
pin across the call exists to rule out.

Three decisions here are load-bearing rather than stylistic:

* **The affinity comes from U3's ONE implementation.** ``history.affinity_rows`` is
  imported, never restated (invariant 37(c)). The wire ``score`` is the RAW affinity;
  only the sampling weight is floored. Returning the floored weight would hide the
  negative-score arm the frozen formula legitimately produces (skips-only rows score
  below zero), and flooring before drawing would tie every cold-start row at
  ``SURPRISE_MIN_WEIGHT`` and flatten the ``date_added`` recency term that D5's
  fresh-user promise rests on.
* **Efraimidis–Spirakis keys, ``key = u ** (1/w)``, stdlib ``random`` only.** Top
  ``limit`` keys, output in DRAW ORDER (key DESC). A ``seed`` builds
  ``random.Random(seed)`` so a reported draw is reproducible; without one the
  instance is seeded from ``random.SystemRandom()``'s entropy — same key math, so the
  production path is exercisable under a monkeypatched entropy source rather than
  being a second code path. The response echoes ``seed: null`` in that arm because
  the server's own draw seed could be advertised but never replayed.
* **Identity is the header alone** (invariant 7), because identity decides WHICH rows
  are excluded: reading it from a query parameter would let any link un-ghost another
  person's recent plays (invariant 33/37(b)'s forbidden shape).

The router carries its own ``/api/library`` prefix (``app/api/stats.py``'s pattern),
so ``main.py`` includes it with no prefix argument — a second one would double it. The
existing ``X-Ingress-Path`` middleware gives bare + prefixed duality by construction
(invariants 10/14). NO exception handler is registered, exactly as on ``/api/stats``:
the only refusals are FastAPI's own 422s, and a base-class handler would rewrite error
semantics for every other route in the app (invariant 23, the playlist-engine F1
lesson).
"""

import random
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, StrictInt

from app.api.tracks import TrackOut
from app.db import history
from app.db.repositories import list_tracks
from app.db.users import REMOTE_USER_HEADER, resolve_user_id
from app.subsonic.ids import MAX_SQLITE_INT

router = APIRouter(prefix="/api/library", tags=["library"])

# D5's two human-approved knobs, named so retuning stays a one-place edit (the
# ``history.AFFINITY_W`` precedent, whose literal values test_surprise.py pins).
SURPRISE_EXCLUDE_DAYS = 7
SURPRISE_MIN_WEIGHT = 0.05

# The contract's clamp range and default. Out of range is CLAMPED rather than refused
# — D3's stats surface clamps the same way, and a toolbar button should answer a
# slightly-off client instead of 422-ing it. A value that is not an integer at all
# stays the client's error: both parameters are ``StrictInt`` (api/tracks.py's rating
# and sync/api.py's playlist_id are the repo's precedent).
_LIMIT_MIN, _LIMIT_MAX = 1, 50
_DEFAULT_LIMIT = 10

# The unseeded draw's entropy width. 64 bits is plenty for a draw a user asks for by
# clicking, and it is a value a client could have passed itself.
_ENTROPY_BITS = 64


# ------------------------------------------------------------------- models


class SurpriseItemOut(TrackOut):
    """A ``TrackOut`` row plus the affinity it was drawn with.

    Subclass rather than a parallel model: the frozen shape is ``api/tracks.py``'s,
    and reusing it by import is what makes U6's VirtualTable/``TrackContextMenu``
    reuse contractual — a field added to or dropped from ``TrackOut`` flows through
    here automatically instead of drifting until a renderer breaks.
    """

    score: float


class SurpriseOut(BaseModel):
    """``{"items": [...], "seed": int|null}``.

    Deliberately NOT a bare array (the repo's list-route convention): a surprise has
    to echo the seed that makes the draw reproducible, and the absent-seed arm echoes
    ``null`` because its own seed is unreproducible by design.
    """

    items: list[SurpriseItemOut]
    seed: int | None = None


# ------------------------------------------------------------------ helpers


def _user(request: Request) -> str:
    return resolve_user_id(request.headers.get(REMOTE_USER_HEADER))


def _db(request: Request):
    return request.app.state.db


def _clamp(value: int, low: int, high: int) -> int:
    return min(max(value, low), high)


def _rng(seed: int | None) -> random.Random:
    """``random.Random(seed)`` under a seed; else an instance seeded from
    ``random.SystemRandom()``'s entropy.

    Both arms return a ``random.Random``, so the key draw is the same Mersenne-Twister
    sequence the algorithm is defined over and the unseeded production path is not a
    separate implementation that tests cannot reach.
    """
    if seed is not None:
        return random.Random(seed)
    return random.Random(random.SystemRandom().getrandbits(_ENTROPY_BITS))


def _weight(score: float) -> float:
    """The sampling weight: D5's floor on the raw affinity.

    The floor is what keeps a never-played, never-rated track in the draw at all — its
    raw score can be 0.0 or negative, and a non-positive weight would make
    ``u ** (1/w)`` a ZeroDivisionError as well as a mathematical impossibility. It is
    applied HERE and nowhere else: the wire ``score`` stays the raw affinity.
    """
    return max(score, SURPRISE_MIN_WEIGHT)


# -------------------------------------------------------------------- route


@router.get("/surprise", response_model=SurpriseOut)
async def surprise_route(
    request: Request,
    # The unit spec pins both parameters as ``StrictInt``; ``strict=False`` is needed to
    # satisfy the documented request at all, because a query value is ALWAYS text and a
    # strict union 422s ``?seed=42`` (measured — FastAPI's path-B trap). What IS
    # observable, and what test_surprise.py pins, is pydantic's lax int-string parse:
    # ``true``, ``3.5``, ``1e3``, ``abc`` and the empty string are FastAPI's own 422s,
    # while decimal text — signed, zero-padded, huge — parses. ``StrictInt`` vs plain
    # ``int`` is NOT observable on a query value (measured identical on 26 inputs); the
    # annotation states the contract and keeps a coercion out if a typed client arrives.
    #
    # ``Annotated`` rather than ``= Query(...)`` because the repo's ruff config selects
    # B008, which flags a call in an argument default (stats.py predates that selection).
    limit: Annotated[StrictInt, Query(strict=False)] = _DEFAULT_LIMIT,
    seed: Annotated[StrictInt | None, Query(strict=False)] = None,
) -> SurpriseOut:
    """Draw up to ``limit`` tracks, weighted by affinity, without replacement.

    Order of operations: resolve the user, then the candidates (their lazy-indexed
    ``tracks`` rows via the ``list_tracks`` owner model, so the joined ``rating`` is
    the requester's), minus their own recent plays, then the ONE-source affinity for
    exactly those candidates, then the keys.

    The candidate read is unpaged (``LIMIT`` at the bindable ceiling, the repo's
    ``MAX_SQLITE_INT``) because a draw over a page is a different product: sampling
    the first 50 rows and returning 10 of them would make ``limit=50`` and ``limit=10``
    answer the same subset, and the lazy-indexed catalog is bounded by design (US-05).
    """
    database = _db(request)
    user = _user(request)
    drawn_limit = _clamp(limit, _LIMIT_MIN, _LIMIT_MAX)
    rows, _total = await list_tracks(database, user, limit=MAX_SQLITE_INT, offset=0)
    excluded = await history.recently_played_set(
        database, user, SURPRISE_EXCLUDE_DAYS, now=history.now_utc()
    )
    candidates = [row for row in rows if row["id"] not in excluded]
    # The page size is the CATALOG count, not the candidate count: ``affinity_rows``
    # ranks over every ``tracks`` row before slicing, so a page sized to the
    # (smaller) candidate set would cut off a low-ranked candidate and the draw would
    # die on a missing score. The SQL pass aggregates the whole table either way, so
    # asking for all of it costs nothing.
    scores = await _scores(database, user, len(rows))
    rng = _rng(seed)
    keyed = [(rng.random() ** (1.0 / _weight(scores[row["id"]])), row) for row in candidates]
    # DRAW ORDER = key DESC. ``id`` breaks a tie so the order is total and one seed
    # cannot answer two different lists across requests (equal keys are reachable:
    # the floored weight makes every cold-start row compete at the same w).
    keyed.sort(key=lambda item: (-item[0], item[1]["id"]))
    return SurpriseOut(
        items=[
            SurpriseItemOut(**{**row, "score": scores[row["id"]]}) for _, row in keyed[:drawn_limit]
        ],
        seed=seed,
    )


async def _scores(database, user: str, page: int) -> dict[int, float]:
    """The frozen affinity for every catalog row, from U3's one source.

    ``page`` is the catalog size: ``affinity_rows`` ranks all ``tracks`` rows before
    slicing, so a smaller page would cut off the low-ranked candidates that the
    exclusion set leaves behind, and a candidate with no score is a KeyError at the
    draw. That loud failure is deliberate — "silently skipped" is how a sampler
    quietly stops sampling half the library. An empty catalog ⇒ no query.
    """
    if page < 1:
        return {}
    rows = await history.affinity_rows(database, user, page, 0)
    return {row["track_id"]: row["score"] for row in rows}
