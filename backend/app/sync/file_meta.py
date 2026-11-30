"""The media-map stat + lazy sha256 half of the manifest (local-file-sync U4, D4).

D4's provenance rule: ``size``/``sha256`` are read from the operator-mounted
read-only media share — the option ``SONDUIT_SYNC_MEDIA_PATH`` — and never
from MA, which serializes neither (facts 2/5). Empty option means the mode is
off and no path here is ever consulted.

Invariant 9 survives on D4's WHY, and this module is the whole reason it had
to be written down: reading the file to compute a digest is a SERVER-SIDE disk
read of a file the client is going to fetch from HA's own signed ``/media``
response anyway. It never serves bytes, never buffers them beyond one 64 KiB
block, and never builds a URL — the bytes path stays HA's. The read-only
mount (fact 5) means this code cannot mutate the share either.

Two halves:

- ``resolve_disk_path`` — the map/ confinement gate. MA's composed ``url`` is
  trusted only as far as the media root: the answer is ``media_root`` joined
  to the ``/media/``-relative remainder, and NOTHING outside the real root is
  ever returned. ``normpath`` alone is not the gate — a symlink escapes it
  unchanged — so the decision runs on ``realpath`` of the deepest existing
  ancestor (lstat, never follow-through), which stays correct for a vanished
  trailing component. A non-absolute remainder, an escaping ``..``, a symlink
  out of the share, or a resolved path that is merely the root itself all
  answer None.
- ``file_meta`` — stat, then the cached digest. A cache hit is a stored row
  whose ``mtime`` equals the fresh stat's AND whose ``sha256`` is not None;
  anything else re-reads the file and writes the row back through
  ``db.file_sync_meta.put_meta`` (the table's only writer). "Lazy" per
  invariant 34 means files that appear in ANY manifest, never the whole
  library: the manifest asks for every ``sync: true`` member regardless of
  the budget, so ``version`` stays a pure function of library state and not
  of the caller's ``max_bytes``.
"""

import asyncio
import hashlib
import os
import posixpath
import stat
from dataclasses import dataclass

from app.db import file_sync

from .eligibility import FileMapping

# The HA media namespace the composed ``/media/``-prefixed urls live in
# (inherited intent-6 fact 11) — the prefix this map strips, and the reason
# a ``/media`` option and an HA-served mapping are the same fact seen twice.
_MEDIA_PREFIX = "/media/"

# The option D4 added (app/config.yaml's option of the same name, applied to
# the environment by invariant 20's bridge). ``""`` (the default) = off.
_MEDIA_PATH_OPTION = "SONDUIT_SYNC_MEDIA_PATH"

# The hash read is a server-side read of bytes the client fetches from HA
# anyway (D4's WHY for invariant 9): stream, never read the whole file.
_HASH_BLOCK_SIZE = 64 * 1024


@dataclass(frozen=True)
class FileMetaResult:
    """What the disk said about one mapped file.

    Frozen for U1's reason (``FileMapping``): the digest feeds the ``version``
    hash, and a consumer mutating it would silently change a sync decision.
    ``mtime`` is ``int(st_mtime)`` — the disk-side sibling of MA's ``details``
    token (fact 4 spells the same quantity ``str(int(st_mtime))``); the two
    are compared as ints precisely because one is a string (the manifest's
    ``mtime_disk`` divergence arm).
    """

    size: int
    mtime: int
    sha256: str
    disk_path: str


def sync_media_path(environ: dict) -> str:
    """The mapped media dir (D4's option). Pure over ``environ`` —
    ``ma_local_scan_root``'s precedent — so tests drive it directly; unset,
    blank or non-``str`` ⇒ ``""`` ⇒ the mode is off."""
    value = environ.get(_MEDIA_PATH_OPTION, "")
    if not isinstance(value, str):
        return ""
    return value.strip()


def _escapes_map(rest: str) -> bool:
    """True when a ``/media/``-relative remainder could not stay in the map.

    Three arms, none of which may reach the disk: an empty remainder (the
    share root itself is not a file), an absolute remainder (``..%2fetc``
    arrives from a URL as a leading ``/``, and ``os.path.join`` would silently
    swallow the root the way eligibility's ``_compose`` refuses to), and a
    ``..`` segment (rejected outright, not normpath-ed away — eligibility's
    D-A3 rule, and a composed MA path containing one is re-typed input)."""
    return rest == "" or posixpath.isabs(rest) or ".." in rest.split("/")


def resolve_disk_path(media_root: str, url: str) -> str | None:
    """``/media/<rest>`` → ``<media_root>/<rest>`` — confined, or None.

    The confinement contract (unit-04): the ``realpath`` must stay under
    ``realpath(media_root)``. Two details make that real rather than
    decorative:

    - The decision runs on the ``realpath`` of the deepest EXISTING ancestor
      (``lstat`` per component, so a symlink is inspected, never followed
      through). A vanished trailing component must still confine — and a
      vanished file's parent is the thing to resolve.
    - The comparison is ``base + os.sep``, never a bare prefix: with
      ``media_root=/media``, a resolved ``/mediasecret/x`` must NOT read as
      being under it.
    """
    if not isinstance(media_root, str) or media_root == "" or not isinstance(url, str):
        return None
    if not url.startswith(_MEDIA_PREFIX):
        return None
    rest = url[len(_MEDIA_PREFIX) :]
    if _escapes_map(rest):
        return None
    base = os.path.realpath(media_root)
    candidate = os.path.normpath(os.path.join(base, rest))
    if candidate == base:
        return None  # the share itself, not a file inside it
    deepest = candidate
    while not os.path.lexists(deepest):
        parent = os.path.dirname(deepest)
        if parent == deepest:
            return None  # walked off the filesystem root without finding a real ancestor
        deepest = parent
    resolved = os.path.realpath(deepest)
    if resolved != base and not resolved.startswith(base + os.sep):
        return None  # a symlink-out, or anything else that lands outside the share
    return candidate


def stat_and_hash(path: str, cached: dict | None) -> tuple[int, int, str]:
    """``(st_size, int(st_mtime), sha256)`` for one file on disk.

    The cache rule, verbatim from the contract: reuse ``cached['sha256']``
    when the row exists, its ``sha256`` is not None, and its ``mtime`` equals
    THIS stat's — MA's lagging ``details`` token is not part of it, because
    the disk is what the digest describes. Anything else (no row, a NULL
    digest, a moved mtime) re-reads the file in 64 KiB blocks.

    The regular-file check is not decoration: ``os.stat`` succeeds on a
    directory, a FIFO and a device, so without it a directory would construct
    a hash before ``open`` failed, and a FIFO would block the request inside
    ``open`` forever waiting for a writer. Rejecting on ``st_mode`` refuses all
    three before a hash object exists or a file is opened.

    Raises OSError (``FileNotFoundError`` for a vanished file,
    ``IsADirectoryError`` for anything that is not a regular file);
    ``file_meta`` is the caller that turns those into the honest None.
    """
    info = os.stat(path)
    if not stat.S_ISREG(info.st_mode):
        raise IsADirectoryError(f"{path!r} is not a regular file")
    sha256 = None
    if cached is not None and cached.get("sha256") is not None:
        if cached.get("mtime") == int(info.st_mtime):
            sha256 = cached["sha256"]
    if sha256 is None:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            while True:
                block = handle.read(_HASH_BLOCK_SIZE)
                if not block:
                    break
                digest.update(block)
        sha256 = digest.hexdigest()
    return info.st_size, int(info.st_mtime), sha256


async def file_meta(
    db, track_id: int, mapping: FileMapping, media_root: str
) -> FileMetaResult | None:
    """The manifest's per-file meta for one member, or None = ``file_missing``.

    None answers the three arms the frozen contract names — missing,
    escapes-the-map, not-a-file — which is what lets ``manifest.py`` keep one
    reason token instead of a taxonomy of disk errors. A stat that succeeds
    writes (or refreshes) the cache row; a None NEVER writes one, so a member
    that is not on the share cannot leave a stale row behind.

    One MA-free disk access per member per request, and one row per track
    after the first: the second build over an unchanged file costs a stat and
    zero hash reads (the cached-hit pin in the tests counts ``hashlib.sha256``).
    """
    disk_path = resolve_disk_path(media_root, mapping.url)
    if disk_path is None:
        return None
    try:
        cached = await file_sync.get_meta(db, track_id)
        # The hash runs off the event loop: a cold manifest over a big playlist
        # hashes every sync-able file, and a FLAC-sized read+sha256 is long
        # enough to stall every other in-flight request (the subsonic handlers
        # answer concurrently on this same loop). stat_and_hash stays the
        # frozen sync function — offloading is this caller's choice, not its
        # contract.
        size, mtime, sha256 = await asyncio.to_thread(stat_and_hash, disk_path, cached)
    except OSError:
        return None
    await file_sync.put_meta(db, track_id, disk_path, size, mtime, sha256)
    return FileMetaResult(size=size, mtime=mtime, sha256=sha256, disk_path=disk_path)
