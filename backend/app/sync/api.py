"""The ``/api/sync`` surface: the credential gate's routes + its 401 handler.

Two routes so far. ``GET /api/sync/ping`` (unit-02) is the gate's observable
half: it answers the authenticated row's ``user_id``, so a passing request
proves identity came from the credential (the two-claim control that makes the
401s real gate behaviour rather than a 404 shadow). ``GET /api/sync/manifest``
(unit-03, D3) is the sync contract: a stateless, versioned playlist manifest
whose per-member ``sync``/``reason``/``path_token``/``mtime`` come from U1's
frozen rule (``app/sync/manifest.py``), never re-derived here.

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

from typing import Literal

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt

from app.db import PlaylistNotFound, get_playlist
from app.db.database import Database
from app.ma.client import MusicAssistantClient
from app.sync.auth import SyncUnauthorized, authenticate_sync
from app.sync.manifest import ERROR_BUDGET_UNSUPPORTED, build_manifest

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
    selected: bool | None = None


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
