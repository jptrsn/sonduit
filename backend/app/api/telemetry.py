"""Telemetry status endpoint (intent 2 D10): the loop's observable surface.

``GET /api/telemetry`` reports whether the telemetry loop is enabled,
whether the HA WS session is live, and the seven D10 counters the pipeline
maintains. When the app was created without a resolvable HA token the loop
is not built at all and the endpoint answers ``enabled: false`` with zeroed
counters. Ingress handling is the existing middleware (invariant 14): the
route is registered under the ``/api`` prefix like its siblings.
"""

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.telemetry.pipeline import TelemetryPipeline

router = APIRouter()


class TelemetryCounters(BaseModel):
    """The seven D10 counter keys, exactly as the pipeline maintains them."""

    events_received: int
    media_player_events: int
    plays: int
    skips: int
    unresolvable: int
    dropped: int
    errors: int


class TelemetryResponse(BaseModel):
    enabled: bool
    connected: bool
    counters: TelemetryCounters


@router.get("/telemetry", response_model=TelemetryResponse)
async def telemetry(request: Request) -> TelemetryResponse:
    pipeline: TelemetryPipeline | None = getattr(request.app.state, "telemetry", None)
    if pipeline is None:
        # No resolvable HA token: no listener, no pipeline, zero counters.
        return TelemetryResponse(
            enabled=False,
            connected=False,
            counters=TelemetryCounters.model_validate(
                {name: 0 for name in TelemetryCounters.model_fields}
            ),
        )
    listener = request.app.state.ha_listener
    # model_validate (not **) keeps the model the single source of truth
    # for the D10 key set: a key the property dropped or added would 500
    # here instead of silently missing (review PR 8, F3).
    return TelemetryResponse(
        enabled=True,
        connected=listener.connected,
        counters=TelemetryCounters.model_validate(pipeline.counters),
    )
