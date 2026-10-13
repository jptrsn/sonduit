"""Health endpoint for the app and the Supervisor watchdog."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class HealthResponse(BaseModel):
    status: Literal["ok"]
    db: Literal["ok", "unavailable"]


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    # db stays "unavailable" on purpose: the aiosqlite check lands in unit-02.
    return HealthResponse(status="ok", db="unavailable")
