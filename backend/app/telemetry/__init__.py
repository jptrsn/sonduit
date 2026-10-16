"""Playback telemetry (intent 2, unit 02): pure play/skip session logic.

Resolution (MA URI parsing + state attributes -> track fields) lives in
resolve.py; the per-player session state machine (unit 02, step 2) will
live in sessions.py. No I/O, no DB, no asyncio — deterministic given the
HA event stream (invariant 21 delivers the raw states).
"""

from .resolve import MARef, parse_ma_uri, track_fields_from_state

__all__ = [
    "MARef",
    "parse_ma_uri",
    "track_fields_from_state",
]
