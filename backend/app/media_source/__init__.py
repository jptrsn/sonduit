"""HA media-source surface (unit 04, intent D5): the opt-in playlist mirror.

Sonduit playlists are exposed to the HA media browser by reconciling them
into Music Assistant **builtin** playlists (facts 9/10/13) — this package
owns only the mirror coordinator; option-gating happens at construction
(``main.py`` never builds the coordinator when ``SONDUIT_MA_PLAYLIST_MIRROR``
is off, invariant 20).
"""

from .mirror import MirrorCoordinator, MirrorError, sanitize

__all__ = ["MirrorCoordinator", "MirrorError", "sanitize", "request_mirror_sync"]


def request_mirror_sync(request) -> None:
    """D5 trigger glue (U4): fire-and-forget mirror sync after a successful
    playlist mutation. Duck-typed on ``request.app.state`` so BOTH playlist
    surfaces — the /api/playlists router and the subsonic playlists API
    (review round 1, Minor 1: subsonic mutations are the same source-of-
    truth writes) — share one hook. getattr-with-default keeps it a total
    no-op when the mirror option is off (state carries None) or predates
    the mirror surface; request_sync itself never blocks and never raises,
    so a mutation route can never fail because of the hook."""
    mirror = getattr(request.app.state, "ma_playlist_mirror", None)
    if mirror is not None:
        mirror.request_sync()
