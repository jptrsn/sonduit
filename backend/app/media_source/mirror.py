"""Opt-in mirror of sonduit playlists into MA builtin playlists (unit 04, D5).

The §6.5 "playlists as HA media sources" surface is delivered by reconciling
sonduit playlists into Music Assistant **builtin** playlists, which the
``music_assistant`` integration's browse already surfaces in the HA media
browser (facts 9/10/13) — sonduit never composes a per-item URL (invariants
18/B2). Sonduit is the source of truth (D5): MA-side edits to a mirrored
playlist are reconciled away on the next sync (delete-and-recreate on any
drift). Reads only on the sonduit DB (invariant 2 — the three repository
calls here are the ``list_all_user_ids``/``list_playlists``/``get_items``
read surface, the same compiler the playback plan uses, so smart playlists
are computed at sync time; staleness documented in the intent).

Option-gating (invariant 20) happens at **construction**: ``main.py`` (S3)
never builds the coordinator while ``SONDUIT_MA_PLAYLIST_MIRROR`` is off, so
``request_sync()`` here carries no enabled flag and an absent coordinator is
a no-op at the call site.

MA traffic goes exclusively through the injected ``MusicAssistantClient``
(invariants 8/18); the background-task poll uses the client module's frozen
consts — this module owns the loop, the client owns the single commands.
"""

import asyncio
import contextlib
import logging
import re
import time
from typing import Any

from app.db.database import Database
from app.db.playlists import get_items, list_all_user_ids, list_playlists
from app.ma.client import (
    TASK_DONE_STATUSES,
    TASK_FAILED_STATUSES,
    TASK_POLL_INTERVAL_SECONDS,
    TASK_POLL_TIMEOUT_SECONDS,
    MAError,
    MusicAssistantClient,
)

logger = logging.getLogger(__name__)

MARKER_PREFIX = "sonduit · "
_MARKER_RE = re.compile(r"^sonduit · (.*) · #(\d+)$")


class MirrorError(MAError):
    """The mirror's own MA-side failure (add task FAILED/CANCELLED or timed
    out) — an ``MAError`` subclass so callers catch it with the MA family."""


def sanitize(name: str) -> str:
    """Make any name safe for MA's ``is_safe_name`` (fact 12: rejects ``/``,
    ``\\``, ``..``).

    Total and deterministic: replace ``/`` and ``\\`` with ``-``, then
    collapse every ``..`` to ``.`` repeatedly until none remains (a single
    pass is not enough — ``"...."`` becomes ``".."`` and needs the loop).
    No input can survive with a rejected substring, so ``playlist_create``
    can never fail on the sanitized form.
    """
    safe = name.replace("/", "-").replace("\\", "-")
    while ".." in safe:
        safe = safe.replace("..", ".")
    return safe


def marker_for(name: str, playlist_id: int) -> str:
    """The D5 name marker: stable across renames via the ``#<id>`` suffix,
    collision-free across users (ids are global), greppable."""
    return f"{MARKER_PREFIX}{sanitize(name)} · #{playlist_id}"


def parse_marker(name: str) -> int | None:
    """The sonduit playlist id from a marker name, or None for a name that
    does not conform (``sonduit · `` prefix without a `` · #<digits>``
    suffix — such items are strays)."""
    match = _MARKER_RE.match(name)
    return int(match.group(2)) if match else None


class MirrorCoordinator:
    """Reconciles sonduit playlists into MA builtin playlists (D5).

    ``request_sync()`` is the fire-and-forget trigger (startup / playlist
    mutations / the ``sync_playlists`` command action, S3's wiring): at most
    one sync runs at a time, and any number of requests during a run
    collapse into a single pending re-run — rapid mutations produce at most
    one extra sync, and the caller is never blocked.

    ``sync_once()`` is the reconcile step and the unit-test entry. The
    current mirror set comes from ``playlist_library_items``; the ordered
    URI list of a candidate is read statelessly via ``playlist_tracks``
    (intent fact 9 — the listing dict itself carries no per-playlist URIs,
    fact 11), so an unchanged playlist (identical marker **and** identical
    ordered URI list, read back from MA) is untouched on any process's
    first sync too — no startup write storm; anything else (missing,
    rename, membership/order drift, MA-side deletion) ⇒ delete-and-recreate
    (sonduit is source-of-truth). A per-playlist MA failure is logged as
    one line and recorded in the returned summary while the sync continues
    with the rest (failure isolation); a structural failure of the listing
    read itself propagates to the caller (the trigger hooks swallow).
    """

    def __init__(self, db: Database, ma: MusicAssistantClient) -> None:
        self._db = db
        self._ma = ma
        self._task: asyncio.Task[None] | None = None
        self._pending = False

    def request_sync(self) -> None:
        """Schedule a background sync; returns immediately (never blocks the
        caller — the mutation routes call this as a hook line)."""
        if self._task is not None and not self._task.done():
            self._pending = True
            return
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Cancel + await an in-flight sync at app shutdown (lifespan).

        The reconcile is fully stateless (the "untouched" decision is a
        MA-side ``playlist_tracks`` read, not process memory), so an
        interrupted sync leaves no trusted partial state: the next boot's
        sync converges. Cancellation is awaited so no task outlives the
        loop that owns it.
        """
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._task = None

    async def _run(self) -> None:
        # A structural sync failure (e.g. MA unreachable at startup) must
        # surface as ONE mirror-owned log line, never as asyncio's
        # "Task exception was never retrieved" at GC time (review round 1,
        # Minor 2). The reconcile itself is stateless, so the next trigger
        # re-converges; the trigger points' "never blocks, never raises"
        # contract is preserved (this task is the caller's swallow).
        try:
            while True:
                self._pending = False
                await self.sync_once()
                if not self._pending:
                    break
        except Exception:
            logger.exception("playlist mirror: background sync run failed")
        finally:
            self._task = None

    async def sync_once(self) -> dict[str, Any]:
        """One reconcile pass; returns a summary rather than raising
        per-playlist failures (structural MA failures do propagate)."""
        items = await self._ma.playlist_library_items(provider="builtin", limit=500)
        current: dict[int, list[dict]] = {}
        strays: list[tuple[int | None, dict]] = []
        for item in items:
            name = item.get("name")
            if not isinstance(name, str) or not name.startswith(MARKER_PREFIX):
                continue  # defense filter: only our own namespace is touched
            playlist_id = parse_marker(name)
            if playlist_id is None:
                strays.append((None, item))
                continue
            current.setdefault(playlist_id, []).append(item)

        desired: dict[int, tuple[str, tuple[str, ...]]] = {}
        for user_id in await list_all_user_ids(self._db):
            for meta in await list_playlists(self._db, user_id):
                rows = await get_items(self._db, user_id, meta)
                uris = tuple(f"{row['provider']}://track/{row['provider_item_id']}" for row in rows)
                desired[meta["id"]] = (marker_for(meta["name"], meta["id"]), uris)

        summary: dict[str, Any] = {
            "created": [],
            "recreated": [],
            "unchanged": [],
            "removed": [],
            "failed": [],
        }

        for playlist_id, (marker, uris) in desired.items():
            candidates = current.pop(playlist_id, [])
            strays.extend((playlist_id, extra) for extra in candidates[1:])
            matched = candidates[0] if candidates else None
            try:
                unchanged = (
                    matched is not None
                    and matched.get("name") == marker
                    # Stateless membership read (fact 9's playlist_tracks):
                    # the listing dict carries no URIs (fact 11), so this
                    # read -- not a memoized cache -- decides "untouched",
                    # making idempotence hold on a cold process too.
                    and await self._current_uris(matched["item_id"]) == list(uris)
                )
                if unchanged:
                    summary["unchanged"].append(playlist_id)
                    continue
                if matched is not None:
                    await self._ma.playlist_remove(matched["item_id"])
                    summary["removed"].append(matched["item_id"])
                created = await self._ma.playlist_create(marker)
                new_item_id = created["item_id"]
                task = await self._ma.playlist_add_tracks(new_item_id, list(uris))
                await self._await_task(task)
            except MAError as exc:
                logger.warning(
                    "playlist mirror: playlist %s (%r) failed: %s", playlist_id, marker, exc
                )
                summary["failed"].append(
                    {
                        "stage": "reconcile",
                        "playlist_id": playlist_id,
                        "marker": marker,
                        "error": str(exc),
                    }
                )
                continue
            (summary["created"] if matched is None else summary["recreated"]).append(playlist_id)

        # Current-but-not-desired (deleted playlists, renames, strays,
        # duplicate ids) and non-conforming names: remove.
        strays.extend((playlist_id, item) for group in current.values() for item in group)
        for playlist_id, item in strays:
            try:
                await self._ma.playlist_remove(item["item_id"])
            except MAError as exc:
                logger.warning(
                    "playlist mirror: removing stray %r failed: %s", item.get("name"), exc
                )
                summary["failed"].append(
                    {
                        "stage": "remove",
                        "playlist_id": playlist_id,
                        "marker": item.get("name"),
                        "error": str(exc),
                    }
                )
                continue
            summary["removed"].append(item["item_id"])

        return summary

    async def _current_uris(self, item_id: int) -> list[str]:
        """Ordered track URIs of a mirrored playlist (stateless read).

        ``playlist_tracks`` is MA's own membership read (intent fact 9;
        ``controllers/music/media/playlists.py:126-132`` @2.10.6) — the
        coordinator's "identical ordered track-URI list" test never trusts
        process memory, so a fresh process reconciles to zero writes.
        """
        tracks = await self._ma.playlist_tracks(item_id)
        return [track["uri"] for track in tracks]

    async def _await_task(self, task: dict) -> None:
        """Bounded poll of one ``add_playlist_tracks`` BackgroundTask until
        done (client consts; FAILED/CANCELLED or the timeout raise
        ``MirrorError``, an ``MAError`` subclass)."""
        task_id = task.get("id")
        deadline = time.monotonic() + TASK_POLL_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            polled = await self._ma.task_get(str(task_id))
            status = str(polled.get("status", "")).lower()
            if status in TASK_DONE_STATUSES:
                return
            if status in TASK_FAILED_STATUSES:
                raise MirrorError(f"add task {task_id!r} ended with status {status!r}")
            await asyncio.sleep(TASK_POLL_INTERVAL_SECONDS)
        raise MirrorError(
            f"add task {task_id!r} did not finish within {TASK_POLL_TIMEOUT_SECONDS}s"
        )
