"""HA media-source surface (unit 04, intent D5): the opt-in playlist mirror.

Sonduit playlists are exposed to the HA media browser by reconciling them
into Music Assistant **builtin** playlists (facts 9/10/13) — this package
owns only the mirror coordinator; option-gating happens at construction
(``main.py`` never builds the coordinator when ``SONDUIT_MA_PLAYLIST_MIRROR``
is off, invariant 20).
"""

from .mirror import MirrorCoordinator, MirrorError, sanitize

__all__ = ["MirrorCoordinator", "MirrorError", "sanitize"]
