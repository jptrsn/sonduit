"""Health endpoint for the app and the Supervisor watchdog."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

router = APIRouter()


class HealthResponse(BaseModel):
    status: Literal["ok"]
    db: Literal["ok", "unavailable"]


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    database = request.app.state.db
    return HealthResponse(status="ok", db="ok" if await database.ping() else "unavailable")
