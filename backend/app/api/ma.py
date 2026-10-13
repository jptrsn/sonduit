"""Thin API surface over the Music Assistant client (unit 03, invariant 8).

Provider scope (unit 04, US-01): GET /providers marks each provider's
scope, and browse/search only serve in-scope providers — an out-of-scope
target raises ProviderDisabledError (structured 404, registered handler).

Endpoints are deliberately thin: they call the client, let its typed errors
propagate, and return the client's models directly. Resilience (criterion 6)
lives in the exception handlers registered by ``register_ma_error_handlers``:
an unreachable MA is 503, an MA error response is 502, and the rest of the
app (health, DB, static) keeps serving.
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.ma.client import (
    MAAPIError,
    MAConnectionError,
    MusicAssistantClient,
)
from app.ma.models import BrowseItem, SearchResult, StreamUrl
from app.providers import scope
from app.providers.scope import ProviderDisabledError, ProviderScopeInfo

router = APIRouter()


def _ma(request: Request) -> MusicAssistantClient:
    return request.app.state.ma


def _db(request: Request):
    return request.app.state.db


@router.get("/providers", response_model=list[ProviderScopeInfo])
async def list_providers(request: Request) -> list[ProviderScopeInfo]:
    """All music provider instances, each with the install's scope flag.

    A provider with no provider_config row is in scope (US-01 default:
    all active providers).
    """
    providers = await _ma(request).list_providers(provider_type="music")
    flags = {
        row["provider_id"]: bool(row["enabled"]) for row in await scope.list_config(_db(request))
    }
    return [
        ProviderScopeInfo(**provider.model_dump(), in_scope=flags.get(provider.provider_id, True))
        for provider in providers
    ]


@router.get("/providers/{provider_id}/browse", response_model=list[BrowseItem])
async def browse_provider(
    request: Request, provider_id: str, path: str | None = None
) -> list[BrowseItem]:
    """Browse one level of a provider's tree (criterion 2).

    MA's browse is path-based (invariant 18): omit ``path`` for the
    provider's top level, or pass a full browse path (e.g.
    ``local--1://Music``) for a deeper level. Out-of-scope providers are
    not served (unit 04).
    """
    if not await scope.is_in_scope(_db(request), provider_id):
        raise ProviderDisabledError(provider_id)
    return await _ma(request).browse(provider=provider_id, path=path)


@router.get("/search", response_model=list[SearchResult])
async def search(request: Request, q: str, provider: str | None = None) -> list[SearchResult]:
    """Combined search results, in-scope providers only (unit 04, US-01).

    Without ``provider`` the search spans the active in-scope providers
    (empty scope -> empty result, no MA call); with it, the named provider
    must be in scope.
    """
    db = _db(request)
    ma = _ma(request)
    if provider is not None:
        if not await scope.is_in_scope(db, provider):
            raise ProviderDisabledError(provider)
        return await ma.search(q, providers=[provider])
    providers = await ma.list_providers(provider_type="music")
    in_scope_ids = await scope.in_scope_provider_ids(db, providers)
    if not in_scope_ids:
        return []
    return await ma.search(q, providers=in_scope_ids)


@router.get("/providers/{provider_id}/items/{item_id:path}/stream-url", response_model=StreamUrl)
async def item_stream_url(
    request: Request, provider_id: str, item_id: str, quality: str | None = None
) -> StreamUrl:
    """Short-lived, token-bearing stream URL for an item (criterion 4)."""
    return await _ma(request).get_stream_url(provider_id, item_id, quality=quality)


def register_ma_error_handlers(application) -> None:
    """Map MA client errors to structured 502/503 responses (criterion 6)."""

    @application.exception_handler(MAConnectionError)
    async def ma_unavailable(request: Request, exc: MAConnectionError) -> JSONResponse:
        return JSONResponse(
            status_code=503, content={"error": {"type": "ma_unavailable", "detail": str(exc)}}
        )

    @application.exception_handler(MAAPIError)
    async def ma_bad_gateway(request: Request, exc: MAAPIError) -> JSONResponse:
        # Covers MAAuthenticationError (401/403): MA is reachable but the
        # token is rejected or lacks access — an operator config problem.
        return JSONResponse(
            status_code=502, content={"error": {"type": "ma_error", "detail": str(exc)}}
        )
