"""Playback seam (unit-02): the internal plan/playback surface.

`plan.build_plan` is the read-only plan builder the API routes and intent 7's
`start_playback` share. Steps 2-4 add the single-track dispatch enrichment
and `session.start_playback` here.
"""

from .plan import Plan, build_plan

__all__ = ["Plan", "build_plan"]
