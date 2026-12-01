"""Telemetry pipeline: HA state changes in, track rows and counters out.

The async glue of the telemetry loop (intent 2, unit 03, step 1): the
listener's callback (the invariant-21 ``StateCallback`` shape) feeds one
bounded ``asyncio.Queue``; a single worker dispatches each delivery through
the session tracker (unit 02) and applies the resulting transitions to the
DB through the intent-1 primitives — ``get_or_insert_track`` (lazy
insertion, D5, invariant 2c) and ``update_playback_stats`` (US-09). One
worker is the minimal correct form: the single shared connection
(invariant 17) already serializes DB work, and the queue decouples the WS
reader from DB latency (D6, NFR-2).

Dispatch: a delivery with ``old_state is None`` (the unit-01 bootstrap
marker) seeds the tracker; anything else feeds it. A ``play`` transition
lazy-inserts the track (D5) and counts ``played``; a ``skip`` transition
looks the row up read-only (``get_track``) and counts ``skipped`` — a
missing row on the skip path is an ``errors`` case with a log line, never
an insert.

Playback history (multi-user-ui-stats unit 01, D2): a feed-origin ``play``/
``skip`` appends one ``playback_history`` row after the counter write, inside
the same ``db.transaction()`` frame, attributed to the transition's
``user_id`` (the state dict's ``context.user_id`` — facts 1-2) with
``source='telemetry'``. A seed transition — the restart/reconnect
re-announce — moves counters exactly as before and writes NO history (a
re-announce is not a play; pin). The INSERT rides the
``_fire_event_sink`` failure shape: any failure is logged (WARNING) and
swallowed, so history can never move a counter or stop the worker
(invariants 6/13's sibling pin).

Failure handling (D6, completion criteria 6-7): any exception in handling
one delivery is caught in the worker, logged, counted (``errors``), and the
worker continues; a full queue drops the **oldest** queued event (counted
in ``dropped``) so the WS reader is never backpressured.

Playback events (HA bridge unit 03, D4): an optional async ``event_sink``
is awaited after each applied ``play``/``skip`` transition (post DB write,
post counter increment) with a bounded wait; its failures are logged and
never move a counter or stop the worker. No row ⇒ no event.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

from app.db import history
from app.db.database import Database
from app.db.repositories import get_or_insert_track, get_track, update_playback_stats

from .resolve import parse_ma_uri
from .sessions import ACTIVE_STATES, SessionTracker, Transition

logger = logging.getLogger(__name__)

DEFAULT_QUEUE_MAXSIZE = 1000

# Bounded wait on the (optional) playback event sink (unit-03 D4): a wedged
# HA connection must never stall the single worker indefinitely. Timeout is
# logged and swallowed like any other sink failure; the worker continues.
_EVENT_SINK_TIMEOUT_SECONDS = 5.0


class TelemetryPipeline:
    """Bounded queue + single worker turning state changes into DB writes.

    All seven D10 counters are plain ints; the worker is the single writer
    for every counter except ``events_received`` and ``dropped`` (both
    bumped by :meth:`ingest` on the producer's task — the only non-worker
    writes, both on the single producer side).
    """

    def __init__(
        self,
        db: Database,
        *,
        maxsize: int = DEFAULT_QUEUE_MAXSIZE,
        event_sink: Callable[[Transition, str, dict[str, Any] | None], Awaitable[None]]
        | None = None,
    ) -> None:
        self._db = db
        self._event_sink = event_sink
        self._tracker = SessionTracker()
        self._queue: asyncio.Queue[tuple[str, dict[str, Any] | None, dict[str, Any] | None]] = (
            asyncio.Queue(maxsize=maxsize)
        )
        self._task: asyncio.Task[None] | None = None
        self._bootstrapped = False
        self.events_received = 0
        self.media_player_events = 0
        self.plays = 0
        self.skips = 0
        self.unresolvable = 0
        self.dropped = 0
        self.errors = 0

    @property
    def running(self) -> bool:
        return self._task is not None

    @property
    def counters(self) -> dict[str, int]:
        """The D10 counter block, keyed exactly as /api/telemetry reports it."""
        return {
            "events_received": self.events_received,
            "media_player_events": self.media_player_events,
            "plays": self.plays,
            "skips": self.skips,
            "unresolvable": self.unresolvable,
            "dropped": self.dropped,
            "errors": self.errors,
        }

    async def start(self) -> None:
        """Spawn the worker task. A no-op when already running."""
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._worker(), name="telemetry-pipeline")

    async def stop(self) -> None:
        """Cancel the worker and await it; safe to call twice or before start.

        Queued-but-unprocessed deliveries are dropped with the worker — at
        app shutdown the listener is stopped first, and a (re)connect
        re-bootstraps from ``get_states`` anyway. Per-event errors never
        kill the worker (they are isolated, counted, and logged), so the
        cancellation here is the normal and only shutdown path.
        """
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await task

    async def ingest(
        self,
        entity_id: str,
        old_state: dict[str, Any] | None,
        new_state: dict[str, Any] | None,
    ) -> None:
        """Listener callback (the invariant-21 ``StateCallback`` shape).

        Counts the event and enqueues it without ever blocking the caller
        (D6: the WS reader is never backpressured). When the queue is full
        the **oldest** queued event is dropped and counted in ``dropped``;
        the new event takes its place.
        """
        self.events_received += 1
        item: tuple[str, dict[str, Any] | None, dict[str, Any] | None] = (
            entity_id,
            old_state,
            new_state,
        )
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull:
            self._queue.get_nowait()  # drop the oldest queued event
            self.dropped += 1
            # The put cannot raise QueueFull again: get_nowait just freed a
            # slot and nothing between the two calls yields the loop.
            self._queue.put_nowait(item)

    async def _worker(self) -> None:
        while True:
            entity_id, old_state, new_state = await self._queue.get()
            try:
                await self._dispatch(entity_id, old_state, new_state)
            except Exception:
                # Per-event error isolation (D6): one bad event is logged
                # and counted, and the worker keeps consuming — the stream
                # (and the listener behind it) is never stopped by it.
                self.errors += 1
                logger.exception("error handling telemetry event for %s", entity_id)
            finally:
                # After the dispatch (and its DB writes) so the counter
                # doubling as a settle signal is exact: it equals the
                # number of deliveries the worker has consumed — an
                # error-isolated one included (it was consumed, just not
                # applied). It diverges from events_received only on drops.
                self.media_player_events += 1
                self._queue.task_done()

    async def _dispatch(
        self,
        entity_id: str,
        old_state: dict[str, Any] | None,
        new_state: dict[str, Any] | None,
    ) -> None:
        if old_state is None:
            # The bootstrap/seed marker (invariant 21). reset() runs
            # exactly once — on the process's first such delivery (a no-op
            # on a fresh start). Later old_state-None deliveries — sibling
            # entities of the same get_states batch, a live entity added
            # mid-stream, or a whole WS reconnect — seed without a reset:
            # a per-delivery reset would wipe a sibling's session and make
            # its next state change re-count its play (D4: one play per
            # session). Reconnect safety comes from seed() itself: it
            # emits at most one play and never a skip (sessions.py).
            if not self._bootstrapped:
                self._tracker.reset()
                self._bootstrapped = True
            transitions = self._tracker.seed(entity_id, new_state)
            seed = True
        else:
            transitions = self._tracker.feed(entity_id, old_state, new_state)
            seed = False
        self._count_unresolvable(old_state, new_state)
        for transition in transitions:
            if transition.kind == "play":
                await self._apply_play(transition, entity_id, seed=seed)
            else:
                await self._apply_skip(transition, entity_id, seed=seed)

    def _count_unresolvable(
        self,
        old_state: dict[str, Any] | None,
        new_state: dict[str, Any] | None,
    ) -> None:
        """Count active-state content that failed the MA-URI/track filter (D2).

        Counted once per content run — the first active delivery of a new
        non-empty ``media_content_id`` — so attribute ticks within a run do
        not re-count. Dashboard entities and non-track media types (albums,
        radio streams) land here, not in the catalog.
        """
        if _state_name(new_state) not in ACTIVE_STATES:
            return
        new_content = _content_id(new_state)
        if new_content is None or new_content == _content_id(old_state):
            return
        ref = parse_ma_uri(new_content)
        if ref is None or ref.media_type != "track":
            self.unresolvable += 1

    async def _apply_play(self, transition: Transition, entity_id: str, *, seed: bool) -> None:
        if transition.fields is None:
            # D5: a play with no usable media_title is dropped with a log
            # line — title is NOT NULL and no other metadata source can
            # supply it at this moment. No row, no event (unit-03).
            logger.warning(
                "dropping play for %s/%s: state carried no usable media_title",
                transition.provider,
                transition.item_id,
            )
            return
        async with self._db.transaction():
            row, _created = await get_or_insert_track(
                self._db, transition.provider, transition.item_id, transition.fields
            )
            await update_playback_stats(self._db, row["id"], "played")
            # D2's post-write position, inside the same frame as the counter
            # (the primitives' own transaction() calls join this one): the
            # counter move and the history row commit together, and a failure
            # here can never move a counter (the try/except below).
            await self._record_history(transition, row["id"], seed=seed)
        self.plays += 1
        await self._fire_event_sink(transition, entity_id, row)

    async def _apply_skip(self, transition: Transition, entity_id: str, *, seed: bool) -> None:
        # The play is counted before the skip can exist, so the row is
        # expected to exist; a missing one (e.g. the play was title-less and
        # dropped) is an errors case with a log line — never an insert, and
        # no event (unit-03).
        row = await get_track(self._db, transition.provider, transition.item_id)
        if row is None:
            self.errors += 1
            logger.warning(
                "skip for %s/%s has no track row; counting as error, not inserting",
                transition.provider,
                transition.item_id,
            )
            return
        async with self._db.transaction():
            await update_playback_stats(self._db, row["id"], "skipped")
            await self._record_history(transition, row["id"], seed=seed)
        self.skips += 1
        await self._fire_event_sink(transition, entity_id, row)

    async def _record_history(self, transition: Transition, track_id: int, *, seed: bool) -> None:
        # D2's telemetry writer, called from INSIDE the caller's
        # ``db.transaction()`` frame so the counter move and the history row
        # commit together.
        if seed:
            # Seed pin: a restart/reconnect re-announce (the ``old_state is
            # None`` branch) moves counters exactly as today and writes ZERO
            # history — a re-announce is not a play.
            return
        # The _fire_event_sink failure shape, deliberately copied: swallow any
        # failure with one log line so a history write can never move a
        # counter, stop the worker, or fail the delivery (invariants 6/13's
        # sibling pin — pinned by the counter-integrity test). WARNING, not
        # exception(): a dropped history row is a degradation, not a bug in
        # the delivery, and the worker's own isolation already logs real
        # per-event errors at ERROR.
        try:
            await history.record(
                self._db, transition.user_id, track_id, transition.kind, "telemetry"
            )
        except Exception:
            logger.warning(
                "playback history write failed for %s %s/%s (user_id=%r); counters unaffected",
                transition.kind,
                transition.provider,
                transition.item_id,
                transition.user_id,
                exc_info=True,
            )

    async def _fire_event_sink(
        self, transition: Transition, entity_id: str, row: dict[str, Any] | None
    ) -> None:
        # Unit-03 D4: best-effort playback event after the DB write and the
        # counter increment. The sink (wired by main.py) owns the payload;
        # the pipeline only awaits it under a bounded wait and swallows any
        # failure — raised or timed out — with one log line, exactly the
        # _safe_call discipline: the worker loop and every counter are
        # untouched by the sink's existence or failure (invariants 6/13).
        if self._event_sink is None:
            return
        try:
            await asyncio.wait_for(
                self._event_sink(transition, entity_id, row),
                timeout=_EVENT_SINK_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception(
                "playback event sink failed for %s %s/%s",
                transition.kind,
                transition.provider,
                transition.item_id,
            )


def _state_name(state: dict[str, Any] | None) -> str | None:
    if not isinstance(state, dict):
        return None
    name = state.get("state")
    return name if isinstance(name, str) else None


def _content_id(state: dict[str, Any] | None) -> str | None:
    if not isinstance(state, dict):
        return None
    attributes = state.get("attributes")
    if not isinstance(attributes, dict):
        return None
    value = attributes.get("media_content_id")
    return value if isinstance(value, str) and value else None
