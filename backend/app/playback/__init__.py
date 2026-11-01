"""Playback seam (unit-02): the internal plan/playback surface.

`plan.build_plan` is the read-only plan builder the API routes and intent 7's
`start_playback` share; `session.start_playback` is the play + queue-readback
seam intent 7 must reuse (D6), with `session.queue_snapshot` as the pre-
checked queue readback, `session.player_cmd` as the whitelisted
(play_pause|next|previous) command wrapper returning the same snapshot, and
`session.PlayerNotFound` as the existence pre-check error.
"""

from .plan import Plan, build_plan
from .session import PlayerNotFound, player_cmd, queue_snapshot, start_playback

__all__ = [
    "Plan",
    "PlayerNotFound",
    "build_plan",
    "player_cmd",
    "queue_snapshot",
    "start_playback",
]
