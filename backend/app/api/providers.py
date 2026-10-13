"""Provider scope configuration endpoints (unit 04, US-01).

The Ingress UI (intent 4) manages the catalog scope here:
``PUT /providers/{id}/config`` enables/disables a provider, and
``POST /providers/refresh`` reconciles the scope with MA's current
provider list (the same operation the app runs at start).
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.db.database import Database
from app.ma.client import MusicAssistantClient
from app.providers import scope
from app.providers.scope import ProviderConfigStatus, ProviderDisabledError

router = APIRouter()


class ProviderConfigUpdate(BaseModel):
    enabled: bool


def _db(request: Request) -> Database:
    return request.app.state.db


def _ma(request: Request) -> MusicAssistantClient:
    return request.app.state.ma


def _status(row: dict) -> ProviderConfigStatus:
    return ProviderConfigStatus(
        provider_id=row["provider_id"], enabled=bool(row["enabled"]), updated_at=row["updated_at"]
    )


@router.put("/providers/{provider_id}/config", response_model=ProviderConfigStatus)
async def update_provider_config(
    request: Request, provider_id: str, update: ProviderConfigUpdate
) -> ProviderConfigStatus:
    """Enable or disable a provider for this install.

    Upsert: scope is local state, so this works before the first
    successful reconcile and while MA is unreachable.
    """
    row = await scope.set_enabled(_db(request), provider_id, update.enabled)
    return _status(row)


@router.post("/providers/refresh", response_model=list[ProviderConfigStatus])
async def refresh_provider_scope(request: Request) -> list[ProviderConfigStatus]:
    """Reconcile the scope with MA's active music providers now.

    MA unreachable -> 503 ma_unavailable (registered handler).
    """
    rows = await scope.reconcile_with_ma(_db(request), _ma(request))
    return [_status(row) for row in rows]


def register_scope_error_handlers(application) -> None:
    """Out-of-scope browse/search targets get a structured 404 (unit 04)."""

    @application.exception_handler(ProviderDisabledError)
    async def provider_disabled(request: Request, exc: ProviderDisabledError) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"error": {"type": "provider_disabled", "detail": str(exc)}},
        )
