"""The stateless sync manifest builder (local-file-sync unit-03, intent-8 D3).

One playlist reduced to what an offline sync client needs — every member with
its per-file identity, plus a ``version`` that lets the client ask "anything
changed since what I hold?" without the server remembering anything.

STATELESS is the point and it is load-bearing (invariant 30's lesson, which D3
applies to sync): a per-(user, playlist) sync-state table would have to be
migrated, pruned and invalidated, and every restart would be a cold-start
hazard. So nothing here persists. The client is the diff engine; the
``since_version`` round-trip is the entire delta protocol, and ``changed``
stays ``null`` because this design has no per-item delta to send.

Two sources of truth, both frozen and both read-only:

- **membership** — the repo's frozen ``app.db.get_items``: static rows in
  ``position`` order, a smart playlist's membership COMPUTED per request by
  the unit-01 compiler. Documented staleness (intent-6 D7's precedent, which
  the unit spec's frozen text inherits): the answer is the library as of *now*
  and is identical for two requests over an unchanged rule set, even if other
  ``tracks`` columns moved in between. Membership order never enters
  ``version`` (``manifest_version`` sorts), so a smart rule whose sort keys
  live in columns the manifest does not show cannot force clients to
  re-download unchanged files.
- **``sync`` / ``reason`` / ``path_token`` / ``mtime``** — the U1 rule in
  ``app/sync/eligibility.py``, expressed once there (invariant 32). Nothing
  here re-derives eligibility: ``sync`` is ``eligible()`` is not None, so
  ``sync: true`` ⟺ U1's rule by construction, and ``file_mapping``
  (available-blind) plus ``is_ha_served`` supply the REASON a member cannot
  sync. Both are answers over the (item, scan-root) pair, so the operator's
  declared root is resolved ONCE per request — a mid-request option change
  cannot mix two roots into one manifest.

The reason arms, in the frozen order: ``file_missing`` when MA has no item for
the member URI; otherwise ``not_media_served`` when a ``filesystem_local``
mapping exists but its composed path is not under ``/media/`` (an operator
root outside the media share); otherwise ``not_local_file`` when no
``filesystem_local`` mapping exists at all — which also covers the network
domains (``filesystem_smb``/``nfs``/``*_drive``/``webdav``, intent-8 fact 3),
so an SMB row reads honestly as "not a local file" rather than as a lie about
the media share. The one arm the frozen contract does not name — a
``filesystem_local`` mapping that IS ``/media/``-served but ``available:
false`` — gets no invented token: U1's ``available`` gate makes ``sync``
false while neither named arm applies, so ``reason`` stays ``null`` there.
That gap is raised in the unit report rather than resolved locally.

Invariant 2 by construction: no ``tracks``/playlist write path is imported, so
a manifest request cannot mint a library row. The one table the build may write
is ``file_sync_meta`` — reached only through the delegation below, and only on a
cache miss or a changed file, so a warm build performs no write at all. The
byte-identity pins live in the tests: ``test_sync_file_meta.py`` dumps every
OTHER table across every arm (``test_sync_manifest.py``'s
``test_manifest_reads_no_write_path`` greps this file, which cannot see a
delegation — that is why the dump, not the grep, is the load-bearing pin). MA is
reached only through the injected client (invariant 8), one
``music/item_by_uri`` per distinct member URI, served from the redirect
surface's OWN item cache (``app.subsonic.media_api._ITEM_CACHE`` — see
``_fetch_item`` for why sharing it, rather than keeping a second one, is the
contract's "U1's shared item cache"), and zero calls for an empty playlist.

Nothing here opens a file, builds a URL or touches bytes (invariant 9); the
bytes path stays HA's own signed ``/media`` response. U4 landed the size/hash
half of §6.4 as a DELEGATION, not an implementation: ``total_bytes`` and the
per-item ``size``/``sha256`` come from ``app/sync/file_meta.py`` — the only
module in the sync surface allowed to open a file, and only when the
``SONDUIT_SYNC_MEDIA_PATH`` media map is configured (D4's mode). Unset option:
this module behaves exactly as U3 shipped it, and api.py keeps its
``budget_unsupported`` refusal.
"""

import hashlib
import os
from collections.abc import Iterable
from dataclasses import dataclass

from app.db import get_items
from app.db.database import Database
from app.ma.client import MusicAssistantClient
from app.subsonic import media_api

from .eligibility import FileMapping, eligible, file_mapping, is_ha_served, ma_local_scan_root
from .file_meta import FileMetaResult, file_meta

# The three non-eligible reasons the frozen contract names: ``file_missing``
# is MA's answer, the other two come from the eligibility rule.
REASON_NOT_LOCAL_FILE = "not_local_file"
REASON_NOT_MEDIA_SERVED = "not_media_served"
REASON_FILE_MISSING = "file_missing"

# The frozen version builder's separators (D3, verbatim): fields joined by
# "|", records joined by "\n", a missing token spelled "-".
_FIELD_SEPARATOR = "|"
_RECORD_SEPARATOR = "\n"
_MISSING_FIELD = "-"

# The error type api.py answers 400 with while ``max_bytes`` has no meaning
# (U4's media-map mode is what gives it one).
ERROR_BUDGET_UNSUPPORTED = "budget_unsupported"


@dataclass(frozen=True)
class ManifestItem:
    """One manifest member, as the version builder sees it.

    Frozen for U1's reason (``FileMapping``): the value feeds the ``version``
    hash, and a consumer mutating it would silently change a sync decision.
    Only these five fields take part in the hash — the display fields
    (title/artist/album/duration) and U4's ``mtime_disk`` deliberately do NOT,
    because MA re-normalising one of them would otherwise force every client
    to re-download an unchanged file (and ``mtime_disk`` measures the disk,
    which is already fully described by ``size`` + ``sha256``).
    """

    track_id: int
    path_token: str | None
    mtime: str | None
    size: int | None = None
    sha256: str | None = None


def version_token(item: ManifestItem) -> str:
    """The frozen record (invariant 34, amended 2026-11-30 for U4):
    ``f"{track_id}|{path_token or '-'}|{mtime or '-'}|{size or '-'}|{sha256 or '-'}"``.

    The two U4 terms append UNCONDITIONALLY, so every member's token changed
    once on the U4 merge — unmapped mode included, where both render ``'-'``.
    That is invariant 34's ACCEPTED ONE-TIME COST, not churn: read the WHY
    before "fixing" it back to three terms."""
    return _FIELD_SEPARATOR.join(
        (
            # Each term is the contract's f-string form, ``f"{value or '-'}"``:
            # an int size stringifies, and 0 (or None) renders '-'.
            f"{item.track_id}",
            f"{item.path_token or _MISSING_FIELD}",
            f"{item.mtime or _MISSING_FIELD}",
            # The contract's `{size or '-'}` read literally: a 0-byte file's
            # size renders '-' too. Harmless — the sha256 term still pins that
            # file exactly (the empty digest), so no two distinct files share
            # a token — and a formula this load-bearing is not quietly forked.
            f"{item.size or _MISSING_FIELD}",
            f"{item.sha256 or _MISSING_FIELD}",
        )
    )


def manifest_version(items: Iterable[ManifestItem]) -> str:
    """The frozen builder: ``sha1("\\n".join(sorted(tokens))).hexdigest()``.

    Over ALL members, sync-able and non-sync-able alike, so a member that
    becomes eligible (or disappears) moves the version. ``sorted()`` makes the
    answer a function of the member SET and never of ``position`` or of a
    smart rule's sort. Stable across restarts because both tokens come from
    MA's own serialization, not from process state.
    """
    records = sorted(version_token(item) for item in items)
    return hashlib.sha1(_RECORD_SEPARATOR.join(records).encode("utf-8")).hexdigest()


def member_reason(item: dict | None, mapping: FileMapping | None) -> str | None:
    """The reason a member cannot sync, or ``None`` when it can.

    ``item`` is MA's answer (``None`` ⇒ ``file_missing``); ``mapping`` is U1's
    available-blind ``file_mapping``, so a local file whose provider is
    offline is still reported as the local file it is rather than being
    collapsed into "streaming" (the reason ``file_mapping`` and ``eligible``
    are kept separate upstream). No scan-root re-read: ``mapping`` was
    composed against the root this request already resolved, and recomputing
    it here could report a reason derived from a different root.
    """
    if item is None:
        return REASON_FILE_MISSING
    if mapping is None:
        return REASON_NOT_LOCAL_FILE
    if not is_ha_served(mapping):
        return REASON_NOT_MEDIA_SERVED
    return None


def _manifest_entry(
    row: dict,
    mapping: FileMapping | None,
    *,
    sync: bool,
    reason: str | None,
    meta: FileMetaResult | None = None,
    mapped: bool = False,
) -> dict:
    """The frozen item shape, assembled once (api.py's response model mirrors it).

    ``path_token``/``mtime`` are U1's composed ``url`` and MA's ``details``
    (fact 4) for eligible members — the client never reads meaning out of
    ``path_token``, it is the file identity for diffs — and both ``null`` for
    anything carrying a reason. The display fields come from the ``tracks``
    row, which is the repo's truth for a member and costs no MA round-trip.

    U4's fields ride the media-map mode only (``mapped`` — the option set), so
    an unmapped build returns U3's shape byte-for-byte: ``size``/``sha256``/
    ``selected``/``mtime_disk`` keys ABSENT (never ``null``: api.py's response
    model drops unset fields), and no ``selected_bytes`` in the envelope.
    With a media map, ``size``/``sha256`` come from the disk and
    ``mtime_disk`` rides ONLY the divergence arm — ``int(details) != st_mtime``
    (``int()`` on BOTH sides, per the #42 decision: MA's token is a decimal
    string of integer seconds, and comparing it to a raw float mtime would
    report every fractional-mtime file as stale). ``mtime`` stays the string
    token, never coerced.
    """
    carry = mapping if sync and mapping is not None else None
    entry: dict = {
        "track_id": row["id"],
        "sync": sync,
        "reason": reason,
        "provider": row["provider"],
        "provider_item_id": row["provider_item_id"],
        "title": row["title"],
        "artist": row["artist"],
        "album": row["album"],
        "duration": row["duration"],
        "path_token": carry.url if carry is not None else None,
        "mtime": carry.details if carry is not None else None,
    }
    if mapped:
        entry["size"] = meta.size if meta is not None else None
        entry["sha256"] = meta.sha256 if meta is not None else None
        entry["selected"] = False  # the budget pass below is what sets this True
        if meta is not None and _mtime_diverges(carry, meta):
            entry["mtime_disk"] = meta.mtime
    return entry


def _mtime_diverges(mapping: FileMapping | None, meta: FileMetaResult) -> bool:
    """True when the disk's mtime disagrees with MA's ``details`` token.

    A missing/non-numeric token is read as divergence, not as equality: the
    key exists to tell the client "the file moved and MA has not caught up",
    and an unparseable token is exactly the state where that claim cannot be
    ruled out. The comparison is int-vs-int for the reason recorded on #42.
    """
    if mapping is None:
        return False
    try:
        ma_mtime = int(mapping.details)
    except (TypeError, ValueError):
        return True
    return ma_mtime != meta.mtime


async def _fetch_item(ma: MusicAssistantClient, uri: str) -> dict | None:
    """One MA ``music/item_by_uri``, fronted by the redirect surface's cache.

    The contract's "served through U1's shared item cache when the route
    composes repeatedly" names U1's cache, and the identity matters: this is
    literally ``app.subsonic.media_api._ITEM_CACHE`` (the dict
    ``stream``/``download`` fill), reached through the same module-level name
    and written with the same bounded, insertion-ordered ``_cache_put`` — one
    cache, one eviction rule, one process-wide MA-call budget per URI, so a
    member fetched for a Subsonic redirect is not re-fetched for a manifest
    (and vice versa). Success-only: a ``None`` (MA 404) is never put, so MA
    recovering heals without a restart — the documented judgment ``media_api``
    records for its own cache. Importing the two names rather than copying the
    eviction helper is what keeps the shared-ness from silently decaying into
    two caches.
    """
    cached = media_api._ITEM_CACHE.get(uri)
    if cached is not None:
        return cached
    item = await ma.get_item_by_uri(uri)
    if item is None:
        return None
    media_api._cache_put(media_api._ITEM_CACHE, uri, item)
    return item


async def build_manifest(
    db: Database,
    ma: MusicAssistantClient,
    user_id: str,
    playlist: dict,
    *,
    media_root: str = "",
    max_bytes: int | None = None,
) -> dict:
    """The manifest for one owner-fetched playlist: meta + version + items.

    ``playlist`` is the meta ``app.db.get_playlist`` returns (already
    owner-scoped; smart rows carrying the parsed ``rules``) — the caller owns
    the 404, this function never re-reads the playlist row. ``items`` is
    membership in ``get_items`` order; ``version`` ignores that order.

    ``media_root`` is D4's mapped-disk mode: the value ``create_app`` resolved
    once from ``SONDUIT_SYNC_MEDIA_PATH`` (empty ⇒ off, and then this is
    byte-for-byte the U3 build — no disk is touched, no extra keys, ``total_bytes``
    null). Set ⇒ every ``sync: true`` member is stat'd AND hashed through
    ``file_meta`` regardless of ``max_bytes`` (invariant 34: the version
    includes the digest and must not be a function of a caller parameter), a
    member the disk cannot produce is demoted to ``sync: false`` with
    ``reason: file_missing``, and the budget selects a prefix in playlist
    position order — D3's rule, "no budget = all eligible items" — where the
    prefix keeps taking items while the running total is still under
    ``max_bytes``, so the member that crosses the budget rides along (that is
    what makes the budget a size *target*, and what the boundary pin asserts).

    MA calls: exactly one per distinct member URI, and ZERO for an empty
    playlist — the loop body never runs, so an empty playlist answers even
    with MA unreachable.
    """
    rows = await get_items(db, user_id, playlist)
    scan_root = ma_local_scan_root(os.environ)
    mapped = bool(media_root)
    entries: list[dict] = []
    fetched: set[str] = set()
    for row in rows:
        uri = f"{row['provider']}://track/{row['provider_item_id']}"
        if uri not in fetched:
            fetched.add(uri)
            item = await _fetch_item(ma, uri)
        else:
            # One MA call per URI even if two rows compose one (reachable only
            # by writing around the UNIQUE key with raw SQL). The cache holds
            # the item; a 404 is absent there and re-answers None.
            item = media_api._ITEM_CACHE.get(uri)
        mapping = file_mapping(item, scan_root) if item is not None else None
        chosen = eligible(item, scan_root=scan_root) if item is not None else None
        sync = chosen is not None
        reason = member_reason(item, mapping)
        meta: FileMetaResult | None = None
        if sync and mapped:
            # The disk gets the last word: a member MA still lists whose file
            # is gone (or outside the map) cannot be downloaded, and
            # "file_missing" is the honest reason rather than sync: true.
            meta = await file_meta(db, row["id"], chosen, media_root)
            if meta is None:
                sync = False
                reason = REASON_FILE_MISSING
        entries.append(
            _manifest_entry(
                row,
                mapping,
                sync=sync,
                reason=reason,
                meta=meta,
                mapped=mapped,
            )
        )
    total_bytes = _apply_budget(entries, max_bytes, mapped=mapped)
    version = manifest_version(
        ManifestItem(
            entry["track_id"],
            entry["path_token"],
            entry["mtime"],
            entry.get("size"),
            entry.get("sha256"),
        )
        for entry in entries
    )
    manifest = {
        "playlist_id": playlist["id"],
        "name": playlist["name"],
        "is_smart": bool(playlist["is_smart"]),
        "updated_at": playlist["updated_at"],
        "version": version,
        "changed": None,
        "items": entries,
        "total_bytes": total_bytes,
    }
    if mapped:
        manifest["selected_bytes"] = sum(entry["size"] for entry in entries if entry["selected"])
    return manifest


def _apply_budget(entries: list[dict], max_bytes: int | None, *, mapped: bool) -> int | None:
    """Set ``selected`` in playlist position order; return ``total_bytes``.

    ``total_bytes`` is the sum over ALL ``sync: true`` items and is always
    defined in mapped mode (null in unmapped mode, the U3 shape);
    ``selected_bytes`` is the sum over the selected prefix — the two
    aggregates are distinct by construction and never conflated. No budget
    selects every eligible member (D3: "no budget = all eligible items"),
    which makes ``selected_bytes`` equal ``total_bytes`` in that arm rather
    than a second question the client has to guess at.
    """
    if not mapped:
        return None
    limit = max_bytes if max_bytes is not None else float("inf")
    total_bytes = 0
    running = 0
    for entry in entries:
        if not entry["sync"]:
            continue
        total_bytes += entry["size"]
        if running < limit:
            # Crossing item included: take while the running total has not
            # yet reached the budget, so the prefix is "enough bytes" rather
            # than "bytes that fit" (budget 0 selects nothing, 250 over
            # 100/200/300 selects the first two).
            entry["selected"] = True
            running += entry["size"]
    return total_bytes
