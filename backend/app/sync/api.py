"""The ``/api/sync`` surface: router skeleton + its 401 handler (unit-02, D2).

One probe route for this unit — ``GET /api/sync/ping`` — which is the gate's
observable half: it answers the authenticated row's ``user_id``, so a passing
request proves identity came from the credential (the two-claim control that
makes the 401s real gate behaviour rather than a 404 shadow). The U3-U6 route
modules (manifest / file / scrobbles) attach to this router later.

The router carries its own ``/api/sync`` prefix, so ``include_router`` takes no
prefix argument; every route therefore starts ``/api/sync`` and the existing
``X-Ingress-Path`` middleware gives bare + prefixed duality by construction
(invariants 10/14 — no middleware change).

``register_sync_error_handlers`` registers for the SPECIFIC class
``SyncUnauthorized`` only (invariant 23): a base-class handler would rewrite
error semantics for every other route in the app, which the sibling surfaces
have been bitten by before (see the playlists canary test).
"""

from typing import Literal

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.db.database import Database
from app.sync.auth import SyncUnauthorized, authenticate_sync

router = APIRouter(prefix="/api/sync", tags=["sync"])


class SyncPingResponse(BaseModel):
    """The probe shape: ``ok`` plus the identity the credential produced."""

    ok: Literal[True]
    user_id: str


def _db(request: Request) -> Database:
    return request.app.state.db


@router.get("/ping", response_model=SyncPingResponse)
async def sync_ping(request: Request) -> SyncPingResponse:
    """Credential-gated probe (D2: the surface answers 401 until credentials exist).

    Reads identity off ``request.state`` — where ``authenticate_sync`` put it
    from the credential row — so the body cannot be satisfied by a header.
    """
    await authenticate_sync(request, _db(request))
    return SyncPingResponse(ok=True, user_id=request.state.sync_user_id)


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
