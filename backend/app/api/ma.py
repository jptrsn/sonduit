"""Thin API surface over the Music Assistant client (unit 03, invariant 8).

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
from app.ma.models import BrowseItem, ProviderInfo, SearchResult, StreamUrl

router = APIRouter()


def _ma(request: Request) -> MusicAssistantClient:
    return request.app.state.ma


@router.get("/providers", response_model=list[ProviderInfo])
async def list_providers(request: Request) -> list[ProviderInfo]:
    """All music provider instances, active and inactive (criterion 1)."""
    return await _ma(request).list_providers(provider_type="music")


@router.get("/providers/{provider_id}/browse", response_model=list[BrowseItem])
async def browse_provider(
    request: Request, provider_id: str, path: str | None = None
) -> list[BrowseItem]:
    """Browse one level of a provider's tree (criterion 2).

    MA's browse is path-based (invariant 18): omit ``path`` for the
    provider's top level, or pass a full browse path (e.g.
    ``local--1://Music``) for a deeper level.
    """
    return await _ma(request).browse(provider=provider_id, path=path)


@router.get("/search", response_model=list[SearchResult])
async def search(request: Request, q: str, provider: str | None = None) -> list[SearchResult]:
    """Combined cross-provider search results (criterion 3, spec 6.2)."""
    return await _ma(request).search(q, provider=provider)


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
