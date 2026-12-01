"""The ``/api/sync`` surface: the credential gate's routes + its 401 handler.

Four routes so far. ``GET /api/sync/ping`` (unit-02) is the gate's observable
half: it answers the authenticated row's ``user_id``, so a passing request
proves identity came from the credential (the two-claim control that makes the
401s real gate behaviour rather than a 404 shadow). ``GET /api/sync/manifest``
(unit-03, D3) is the sync contract: a stateless, versioned playlist manifest
whose per-member ``sync``/``reason``/``path_token``/``mtime`` come from U1's
frozen rule (``app/sync/manifest.py``), never re-derived here.
``GET /api/sync/file/{track_id}`` (unit-05) is the download half: a 302 to HA's
signed URL, verbatim — it reuses the manifest's classifier for its reasons and
the redirect surface's caches for its MA/HA budgets, so it adds no second
source of truth and composes nothing itself. ``POST /api/sync/scrobbles``
(unit-06, D6) is the reconnect telemetry half: a per-item idempotent batch
whose ONLY counter writer is the imported ``update_playback_stats`` (see
``app/sync/scrobbles.py`` — the counter rule lives with the counter).

Every route calls ``authenticate_sync`` itself — no endpoint is exempt — and
reads the owner off ``request.state.sync_user_id``, so ownership cannot be
claimed through a header (invariant 33). Ownership scoping reuses the repo's
``PlaylistNotFound`` handler for the 404, which is what gives the no-
existence-leak answer for free: a foreign id and a nonexistent id are the same
``None`` from ``app.db.get_playlist`` and therefore the same response.

The router carries its own ``/api/sync`` prefix, so ``include_router`` takes no
prefix argument; every route therefore starts ``/api/sync`` and the existing
``X-Ingress-Path`` middleware gives bare + prefixed duality by construction
(invariants 10/14 — no middleware change).

``register_sync_error_handlers`` registers for the SPECIFIC class
``SyncUnauthorized`` only (invariant 23): a base-class handler would rewrite
error semantics for every other route in the app, which the sibling surfaces
have been bitten by before (see the playlists canary test). The manifest route
adds NO handler: its 404 rides ``PlaylistNotFound``'s registered handler and
its 422s are FastAPI's own.
"""

import os
import re
from typing import Literal

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt, StrictStr
from starlette.responses import Response

from app.api.tracks import TrackNotFound
from app.db import PlaylistNotFound, get_playlist
from app.db.database import Database
from app.db.repositories import get_track_by_id, track_in_user_playlists
from app.ha.media_signing import _ITEM_CACHE, _cache_put, signed_media_url
from app.ma.client import MusicAssistantClient
from app.subsonic.ids import MAX_SQLITE_INT
from app.sync.auth import SyncUnauthorized, authenticate_sync
from app.sync.eligibility import eligible, file_mapping, ma_local_scan_root
from app.sync.manifest import ERROR_BUDGET_UNSUPPORTED, build_manifest, member_reason
from app.sync.scrobbles import ScrobbleItem, apply_scrobble_batch

router = APIRouter(prefix="/api/sync", tags=["sync"])


# ``playlist_id``: required, StrictInt, ≥ 1 — ``true``, a quoted number, ``1.5``
# and anything ≤ 0 are FastAPI 422s, never coerced ids (``api/tracks.py``'s
# rating and ``api/playback.py``'s priority arms are this repo's StrictInt
# precedent). Module-level because B008 forbids a call in an argument default
# and names this form as the alternative.
_PLAYLIST_ID_QUERY = Query(..., ge=1)


class SyncPingResponse(BaseModel):
    """The probe shape: ``ok`` plus the identity the credential produced."""

    ok: Literal[True]
    user_id: str


class SyncManifestItem(BaseModel):
    """One member (the frozen shape in ``app/sync/manifest.py``).

    U1's single eligibility rule decides every field, so they cannot disagree:
    ``sync: true`` carries a ``null`` reason and the file tokens, and a member
    with a reason always has ``sync: false`` and null tokens. One honest
    remainder — a ``filesystem_local`` mapping that is ``/media``-served but
    ``available: false`` — is ``sync: false`` with a ``null`` reason too,
    because the frozen contract names no token for it (see the unit report's
    FINDINGS; pinned by
    ``test_unavailable_mapping_is_not_syncable_and_names_no_invented_token``).

    U4's four fields exist only in D4's mapped-disk mode. The route serializes
    with ``response_model_exclude_unset``, so the builder omitting a key is
    what makes it ABSENT on the wire (a ``null`` would be a different answer,
    and ``mtime_disk``'s equal-arm is pinned as absent): in unmapped mode none
    of them is sent, and ``size``/``sha256``/``selected``/``mtime_disk`` are
    all unset there. ``mtime_disk`` is ``int`` — the disk side of the same
    quantity MA spells ``str(int(st_mtime))`` in ``mtime`` — and is set only
    when the two disagree.
    """

    track_id: int
    sync: bool
    reason: Literal["not_local_file", "not_media_served", "file_missing"] | None = None
    provider: str
    provider_item_id: str
    title: str
    artist: str | None = None
    album: str | None = None
    duration: int | None = None
    path_token: str | None = None
    mtime: str | None = None
    size: int | None = None
    sha256: str | None = None
    mtime_disk: int | None = None
    selected: bool = False


class SyncManifestResponse(BaseModel):
    """The frozen manifest envelope.

    A ``since_version`` hit answers ``changed`` AND ``items`` both ``null`` —
    the client keeps its copy — with every other field still present, so a
    delta response is self-describing. ``changed`` is always ``null`` at this
    unit: the stateless design (D3) has no per-item delta, only
    full-or-nothing.

    ``total_bytes`` is the sum over every ``sync: true`` item and
    ``selected_bytes`` the sum over the ``max_bytes`` prefix actually selected
    — two distinct aggregates, never conflated. Both are unset (absent) while
    the media map option is empty, which is also when ``max_bytes`` is refused.
    """

    playlist_id: int
    name: str
    is_smart: bool
    updated_at: str
    version: str
    changed: list[SyncManifestItem] | None = None
    items: list[SyncManifestItem] | None = None
    total_bytes: int | None = None
    selected_bytes: int | None = None


def _db(request: Request) -> Database:
    return request.app.state.db


def _ma(request: Request) -> MusicAssistantClient:
    return request.app.state.ma


@router.get("/ping", response_model=SyncPingResponse)
async def sync_ping(request: Request) -> SyncPingResponse:
    """Credential-gated probe (D2: the surface answers 401 until credentials exist).

    Reads identity off ``request.state`` — where ``authenticate_sync`` put it
    from the credential row — so the body cannot be satisfied by a header.
    """
    await authenticate_sync(request, _db(request))
    return SyncPingResponse(ok=True, user_id=request.state.sync_user_id)


@router.get("/manifest", response_model=SyncManifestResponse, response_model_exclude_unset=True)
async def sync_manifest(
    request: Request,
    playlist_id: StrictInt = _PLAYLIST_ID_QUERY,
    since_version: str | None = None,
    # Validated as an int in both modes: a value that is not an integer is the
    # client's error (FastAPI's 422) whether or not the budget means anything.
    max_bytes: int | None = None,
) -> SyncManifestResponse | JSONResponse:
    """The stateless versioned manifest for one owned playlist (D3 + U4's D4 arm).

    Frozen order: authenticate, then the request-shape refusals, then the
    owner-scoped playlist read (404), then the build. ``max_bytes`` answers 400
    ``budget_unsupported`` whenever it is supplied WITHOUT the media map — an
    honest no rather than a silently ignored budget the client believes was
    honoured (D4: sizes only exist once the map provides them). With the option
    set it is a real budget: a deterministic prefix in playlist position order
    over the ``sync: true`` items.

    The media map is read ONCE, at ``create_app``, onto ``app.state`` — a
    mid-request option change must not mix two roots into one manifest, the
    same rule the scan root follows. The version never depends on
    ``max_bytes`` (invariant 34): every ``sync: true`` member is hashed
    regardless of the budget, so the same files answer a byte-identical version
    under any budget.
    """
    await authenticate_sync(request, _db(request))
    media_root: str = request.app.state.sync_media_path
    if max_bytes is not None and not media_root:
        # The frozen body carries no ``detail``: there is nothing to explain
        # beyond the type. The option's name belongs in a diagnostic, and
        # naming it here would turn an error body into an option advertisement.
        return JSONResponse(status_code=400, content={"error": {"type": ERROR_BUDGET_UNSUPPORTED}})
    playlist = await get_playlist(_db(request), request.state.sync_user_id, playlist_id)
    if playlist is None:
        # Missing and foreign are one answer (the repo's no-existence-leak
        # semantics, D6): get_playlist's own 404 shape, registered handler.
        raise PlaylistNotFound(f"playlist {playlist_id} not found")
    manifest = await build_manifest(
        _db(request),
        _ma(request),
        request.state.sync_user_id,
        playlist,
        media_root=media_root,
        max_bytes=max_bytes,
    )
    if since_version is not None and since_version == manifest["version"]:
        # Delta hit: keep every field, send neither item list. The build still
        # ran, so the MA calls behind it came from the shared item cache
        # (``app/sync/manifest.py`` documents the identity) — a client polling
        # an unchanged playlist costs MA nothing, and the version it compares
        # against is recomputed rather than remembered (invariant 30's lesson).
        manifest = {**manifest, "changed": None, "items": None}
    return SyncManifestResponse(**manifest)


# ---------------------------------------------------------------- file redirect


# The two bare error bodies (no ``detail``, matching the merged
# ``budget_unsupported`` precedent): there is nothing to explain beyond the
# type. ``ha_unreachable`` in particular folds three distinct causes — no
# listener, a listener raising in the send window, a malformed SUCCESS — into
# one arm, so any ``detail`` would either lie (a fixed string claiming one
# cause) or leak the internal distinction.
SYNC_UNREACHABLE = {"error": {"type": "sync_unreachable"}}
HA_UNREACHABLE = {"error": {"type": "ha_unreachable"}}
FILE_NOT_SYNCABLE = "file_not_syncable"

# The 404 both absent arms answer, one constant so they cannot drift: the
# non-int path param and the absent ``tracks`` row are byte-identical.
_TRACK_NOT_FOUND = "track not found"

# The path param carries no 422 story (the frozen contract), so a non-numeric
# ``track_id`` is the same 404 as an absent row. Digits-only, non-negative and
# inside the SQLite INTEGER ceiling — the bound ``app.subsonic.ids`` documents
# (carried (d), 2026-11-04): an over-ceiling id cannot bind, so the bind would
# raise OverflowError inside the handler and surface as a 500. The regex alone
# is not the bound: past ~4300 digits ``int()`` itself raises ValueError, which
# is why the conversion is guarded below (the same carried-(d) rule
# ``parse_song_id`` and ``_parse_playlist_id`` each carry).
_TRACK_ID_DIGITS = re.compile(r"[0-9]+")


def _parse_track_id(raw: str) -> int | None:
    """The path param as a bindable ``tracks.id``, or ``None``.

    Leading zeros are accepted (``07`` → 7, the ``parse_song_id`` tolerance);
    a sign, a space, a decimal point, an empty string, an over-ceiling value
    and anything else are ``None`` — one answer, the 404. Oversized digit
    strings are that same 404 too: past ``int()``'s ~4300-digit cap the
    conversion raises, and an escaping exception here would be a 500 on the one
    arm whose criterion says structured body, never a 500.
    """
    if not _TRACK_ID_DIGITS.fullmatch(raw):
        return None
    try:
        parsed = int(raw)
    except ValueError:
        return None  # >4300 ASCII digits pass the digit gate; int() caps there
    if parsed > MAX_SQLITE_INT:
        return None
    return parsed


@router.get("/file/{track_id}")
async def sync_file(request: Request, track_id: str) -> Response:
    """Download one synced file: a 302 to HA's signed URL, verbatim.

    Frozen order, and the order is the contract: ``authenticate_sync`` FIRST
    (invariant 25/33 — no endpoint on this surface is exempt), then the path
    param (a non-int is the 404, not a 422), then the row, then membership,
    then MA, then HA. Every branch writes ZERO rows (invariant 2, the
    intent-6 fact-7 rule re-pinned for redirects): this route imports no write
    path, and the signed leg composes nothing (invariant 9 — HA's URL is
    carried, never built).

    Membership is the gate that keeps sync download from enumerating the whole
    catalog: the row must exist AND the requesting user must hold it in at
    least one of their playlists, smart included — so what this route serves is
    exactly what membership plus U1 ``eligible()`` allow. Note the asymmetry that
    follows: in D4 mapped mode the manifest gives the DISK the last word
    (``app/sync/manifest.py``'s ``if sync and mapped`` arm demotes a member whose
    file has left the share to ``sync: false`` / ``file_missing``) and this route
    does not, because its frozen arm stops at ``eligible()`` and this unit's Scope
    gives ``app/sync/file_meta.py`` nothing. A member the manifest reports
    ``sync: false / file_missing`` therefore still redirects here while MA lists
    its item. That is deliberate, not an oversight: adding the disk gate would put
    U4's write-through cache on a frozen surface, and the client contract is the
    place the gate belongs — a client that filters on ``sync: true`` before
    fetching never sees the divergence. It is recorded as a FINDINGS item in the
    unit's phase report for the maintainer who owns the spec to settle, and
    pinned as it behaves by
    ``test_mapped_mode_diverges_from_the_manifest_and_the_docstring_says_so``.

    The two 404 arms — absent from ``tracks`` and un-parsable param — are
    byte-identical, and the 403 answers BEFORE any MA call, its nobody-owns and
    only-others-own sub-arms equally byte-identical. What the 404-vs-403 bit
    discloses is presence in the shared ``tracks`` catalog, which every
    authenticated Subsonic user can already enumerate; what is gated is the FILE.

    A member the classifier will not serve answers the 404 carrying the
    manifest's own reason (``member_reason`` — ONE source, so a reason cannot
    drift between the two routes); a member HA will not sign answers the bare
    503. MA being unreachable is NOT mapped here: ``MAError`` rides the
    app-wide handler (invariant 23), which renders the structured off-envelope
    502/503 — a sync client gets a body, never a 500.
    """
    await authenticate_sync(request, _db(request))
    track_id_int = _parse_track_id(track_id)
    if track_id_int is None:
        raise TrackNotFound(_TRACK_NOT_FOUND)
    row = await get_track_by_id(_db(request), track_id_int)
    if row is None:
        raise TrackNotFound(_TRACK_NOT_FOUND)
    if not await track_in_user_playlists(_db(request), request.state.sync_user_id, track_id_int):
        return JSONResponse(status_code=403, content=SYNC_UNREACHABLE)
    uri = f"{row['provider']}://track/{row['provider_item_id']}"
    # The redirect surface's OWN item cache (``app/ha/media_signing.py``) — the
    # same dict object ``media_api`` re-imports and ``manifest._fetch_item``
    # writes, so one URI costs one ``music/item_by_uri`` across all three
    # surfaces. The route holds no second cache; success-only, so an MA
    # recovery re-queries.
    item = _ITEM_CACHE.get(uri)
    if item is None:
        item = await _ma(request).get_item_by_uri(uri)
        if item is not None:
            _cache_put(_ITEM_CACHE, uri, item)
    # ONE scan-root read per request, feeding both the classifier below and the
    # adapter's own ``eligible()`` call (the frozen adapter signature is
    # ``(request, item_dict)``, so it resolves the root itself).
    scan_root = ma_local_scan_root(os.environ)
    if item is not None and eligible(item, scan_root=scan_root) is not None:
        signed = await signed_media_url(request, item)
        if signed is None:
            return JSONResponse(status_code=503, content=HA_UNREACHABLE)
        return Response(status_code=302, headers={"Location": signed})
    content: dict = {"error": {"type": FILE_NOT_SYNCABLE}}
    reason = member_reason(item, file_mapping(item, scan_root) if item is not None else None)
    if reason is not None:
        # Only the three named reasons reach the wire. The arm the classifier
        # names no token for — a ``filesystem_local`` mapping that IS
        # ``/media``-served but ``available: false`` — stays token-less here
        # exactly as U3 left it ``reason: null`` in the manifest: inventing a
        # fourth value would be a lie about which gate refused.
        content["error"]["detail"] = reason
    return JSONResponse(status_code=404, content=content)


# ---------------------------------------------------------------- scrobble batch

# D6's batch ceiling. Enforced by the body model (an over-long list is the
# client's shape error, 422) rather than a runtime check, so the refusal is
# FastAPI's own structured validation error and precedes any DB work.
MAX_SCROBBLE_ITEMS = 500


class ScrobbleItemIn(BaseModel):
    """One request item: ``{event_id, track_id, event}``, strictly typed.

    ``StrictStr``/``StrictInt`` are the frozen contract: a bool, float or
    quoted number is a 422, never a coerced value — ``True`` silently
    becoming ``track_id == 1`` would scrobble the wrong row. ``event`` is a
    ``Literal`` of the two values ``update_playback_stats`` accepts; the
    1..64 bound on ``event_id`` is the idempotency key's stored width.

    ``track_id`` carries the repo's carried-(d) SQLite-INTEGER bound
    (``api._parse_track_id``, the sibling route's rule): an id outside
    ``[0, MAX_SQLITE_INT]`` cannot be a ``tracks.id`` and cannot bind — an
    unbound ``StrictInt`` let ``2**63`` reach the SQL layer and 500 the WHOLE
    batch with ``OverflowError``. A whole-batch 422 (nothing runs, like every
    other strictness arm) is the right answer for a malformed id; the separate
    question "in range but no row" stays the per-item ``track_not_found`` in
    ``apply_scrobble_batch``.
    """

    event_id: StrictStr = Field(min_length=1, max_length=64)
    track_id: StrictInt = Field(ge=0, le=MAX_SQLITE_INT)
    event: Literal["played", "skipped"]


class ScrobbleBatchIn(BaseModel):
    """The whole body: ``{"items": [...]}`` — empty is legal, >500 is a 422.

    ``items`` is REQUIRED (the frozen body names it): a body without the key
    is the client's shape error, 422 — a silent empty default would turn a
    broken client into a successful no-op it cannot detect.
    """

    items: list[ScrobbleItemIn] = Field(max_length=MAX_SCROBBLE_ITEMS)


class ScrobbleRejection(BaseModel):
    """One per-item rejection (request order preserved by the builder)."""

    event_id: str
    error: str


class ScrobbleBatchResponse(BaseModel):
    """The frozen result: two counters and the per-item rejections.

    An empty batch answers the identity result ``{applied: 0, duplicated: 0,
    rejected: []}`` with a 200 — the batch ran, there was simply nothing to
    apply. That is a different answer from a 422 (a malformed body), and the
    distinction is what lets a client tell "caught up" from "sending garbage".
    """

    applied: int
    duplicated: int
    rejected: list[ScrobbleRejection]


@router.post("/scrobbles", response_model=ScrobbleBatchResponse)
async def sync_scrobbles(request: Request, body: ScrobbleBatchIn) -> ScrobbleBatchResponse:
    """Replay an offline client's queued events (D6): per-item idempotent, counters
    through the imported ``update_playback_stats`` and nothing else.

    The order is the manifest route's: FastAPI validates the body shape (a
    strictness 422 costs no DB work), then ``authenticate_sync`` (invariants
    25/33 — no endpoint on this surface is exempt, identity is the credential
    row, so the idempotency scope ``user_id`` cannot be claimed through a
    header), then the batch. A malformed-AND-unauthenticated body is therefore
    the shape 422, exactly as an unauthenticated request with a non-int
    ``playlist_id`` answers the manifest's query-422 — the strictness pins
    below pin the response, not the ordering between these two refusals.

    The batch itself lives in ``app/sync/scrobbles.py`` — imported, not
    re-implemented, per the frozen contract and invariant 32's philosophy:
    the counter rule must live with the one function allowed to write the
    counter. This route adds no SQL and imports no write path of its own
    beyond that module (invariant 2's zero-insert claim is pinned there).
    """
    await authenticate_sync(request, _db(request))
    outcome = await apply_scrobble_batch(
        _db(request),
        request.state.sync_user_id,
        [
            ScrobbleItem(event_id=item.event_id, track_id=item.track_id, event=item.event)
            for item in body.items
        ],
    )
    return ScrobbleBatchResponse(
        applied=outcome.applied,
        duplicated=outcome.duplicated,
        rejected=[ScrobbleRejection(**entry) for entry in outcome.rejected],
    )


def register_sync_error_handlers(application: FastAPI) -> None:
    """Render ``SyncUnauthorized`` as the structured 401 (D1/D2's frozen body)."""

    @application.exception_handler(SyncUnauthorized)
    async def sync_unauthorized(request: Request, exc: SyncUnauthorized) -> JSONResponse:
        return JSONResponse(
            status_code=401,
            content={
                "error": {
                    "type": "sync_unauthorized",
                    "detail": "Valid sync credentials are required",
                }
            },
        )
