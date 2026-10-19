"""Playback telemetry (intent 2, units 02/03).

Resolution (MA URI parsing + state attributes -> track fields) and the
per-player session state machine are pure logic (resolve.py, sessions.py) —
no I/O, deterministic given the HA event stream (invariant 21 delivers the
raw states). pipeline.py is the async glue: the listener-fed queue + worker
that applies tracker transitions to the DB through the intent-1 primitives
(unit 03, steps 1-2).
"""

from .pipeline import TelemetryPipeline
from .resolve import MARef, parse_ma_uri, track_fields_from_state
from .sessions import SessionTracker, Transition

__all__ = [
    "MARef",
    "SessionTracker",
    "TelemetryPipeline",
    "Transition",
    "parse_ma_uri",
    "track_fields_from_state",
]
