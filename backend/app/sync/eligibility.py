"""The file-eligibility rule, expressed once (local-file-sync unit-01, D5,
amended 2026-11-25 — B3 path-source fork closed via option (a'), human-approved:
``.agent/reports/pr53-b3-fork-a-amendment-proposal.md``).

Two questions, answered from Music Assistant's **raw** serialized item (the
dict ``app/ma/client.py:get_item_by_uri`` returns unchanged — invariant 18):

1. ``file_mapping`` — "did MA hand out a local file for this item, and where
   does it sit on the HA host?" The path is **composed, never read**:
   ``posixpath.join(scan_root, provider_mappings[*].item_id)``. The mapping's
   own path field is never consulted — MA never sets it on a track
   (``_parse_track_impl``, providers/filesystem_local/__init__.py @2.10.13:2437
   passes no ``url=``; live-verified ``url: null`` on the wire, intent-8
   fact 2), and folder-level values of that field are provider-relative
   directories. ``item_id`` is ``file_item.relative_path`` — provider-relative
   (live-verified shape: ``"SonduitTest/ForkTest/0Alpha.mp3"``) — so the root
   must come from somewhere MA never serializes: the provider's scan root
   lives in ``setup_data`` (``base_path = get_setup_value(CONF_PATH)``,
   ``__init__.py`` @2.10.13:234), models ``ProviderConfig.__post_serialize__``
   drops it from the API, and ``config/providers/get_value`` errors on it
   (intent-8 fact 7, live-verified on the HA add-on 2026-11-25). So the root
   is the operator's single declared option, ``SONDUIT_MA_LOCAL_PATH``, read
   by ``ma_local_scan_root`` — unset means NOTHING is eligible (an honest
   refusal, never a guessed root). Only the ``filesystem_local`` provider
   domain counts (fact 3): the network filesystems are *separate* MA domains
   (``filesystem_smb``, ``filesystem_nfs``, ``filesystem_google_drive``,
   ``filesystem_onedrive``, ``webdav``), so the domain check doubles as
   invariant 12's scope guard (offline sync covers local-library files only).
   MA's file-change token is ``provider_mappings[*].details`` (fact 4 —
   ``str(int(st_mtime))``).
2. ``is_ha_served`` — "can Home Assistant actually serve this path?" Only the
   ``/media/`` namespace, which is what ``LocalMediaView`` serves with a
   Range-capable ``FileResponse`` (inherited intent-6 fact 11; in the add-on
   the media share is mounted there — intent-8 fact 7).

``eligible`` is the conjunction plus MA's own ``available`` gate, and is what
a redirect (Subsonic ``stream``/``download``, later ``/api/sync/file``)
requires: MA's own reader of these mappings refuses an unavailable mapping
(``_track_representative_path`` @2.10.13:1429 — "an unavailable mapping is a
stale library row, not a resolvable path"), and it is expressed here, once
(invariant 32). The two gates stay separate because the manifest unit needs
the REASON a member cannot sync: a ``/share/...`` local file (operator
declared a root outside the media share) or an offline provider row is still
a real file (``file_mapping`` returns it) that cannot sync (``eligible``
returns None) — reporting that as "streaming" would make the client invent a
reason.

Invariant 9 stays intact by construction: this module only inspects dicts and
pure string paths. It never opens a file, never builds a stream URL, and
never proxies bytes — the bytes path is always HA's own signed URL.

Nothing here raises for a malformed item: MA's JSON is the input, and an
omitted or re-typed field degrades to "not a local file" rather than a 500 on
the Subsonic or sync surface.
"""

import posixpath
from dataclasses import dataclass

FILESYSTEM_LOCAL_DOMAIN = "filesystem_local"  # intent-8 fact 3, verbatim

# Inherited intent-6 fact 11: HA's LocalMediaView serves this namespace.
_HA_SERVED_PREFIX = "/media/"

# Intent-8 fact 7 (B3 amendment, D-A1): the operator-declared scan root.
_SCAN_ROOT_OPTION = "SONDUIT_MA_LOCAL_PATH"


@dataclass(frozen=True)
class FileMapping:
    """One MA provider mapping, reduced to what eligibility needs.

    Frozen because the value is shared between the redirect decision and
    (from unit 03) the manifest's ``path_token``/``mtime`` — a consumer
    mutating it would silently change a sync decision or a ``version`` hash.

    ``url`` is the COMPOSED path (``scan_root`` + ``item_id``), never a value
    MA serialized; ``available`` is carried so ``file_mapping`` can stay
    available-blind while ``eligible`` is not.
    """

    url: str  # COMPOSED: posixpath.join(scan_root, mapping.item_id)
    details: str | None  # MA's change token (fact 4: str(int(st_mtime)))
    domain: str  # provider_mappings[*].provider_domain
    instance_id: str  # provider_mappings[*].provider_instance
    available: bool  # provider_mappings[*].available (gates eligible() only)


def ma_local_scan_root(environ: dict) -> str:
    """The operator-declared scan root (intent-8 fact 7, D-A1). Pure over
    ``environ`` (the ``_playback_events_enabled`` precedent) so tests drive
    it directly; missing ⇒ ``""`` ⇒ nothing eligible."""
    value = environ.get(_SCAN_ROOT_OPTION, "")
    return value if isinstance(value, str) else ""


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _qualifies(mapping: object) -> bool:
    """The frozen qualification predicate up front: the local-disk domain
    (fact 3) and a ``str`` ``provider_instance`` (a typed field of the
    returned value). ``item_id`` composes-or-fails in ``_compose``; the
    mapping's own path field is not part of the predicate at all — it is
    never read (fact 2), so it can neither qualify nor disqualify."""
    return (
        isinstance(mapping, dict)
        and mapping.get("provider_domain") == FILESYSTEM_LOCAL_DOMAIN
        and isinstance(mapping.get("provider_instance"), str)
    )


def _compose(scan_root: str, item_id: object) -> str | None:
    """``posixpath.normpath(posixpath.join(scan_root, item_id))`` — or None
    when ``item_id`` is not a usable relative path (D-A3 traversal guard):
    non-empty ``str``, not absolute (an absolute ``item_id`` would silently
    swallow the root under ``join``), no ``..`` segment, and the composed
    path stays inside the root. ``..`` segments are rejected outright rather
    than normpath-ed away: MA's ``relative_path`` never contains them, so one
    means a re-typed or hostile input, and refusing it costs nothing.
    (Symlinks inside the root are outside this guard's scope — the scan root
    is operator-declared and HA's own view already lives under it.)"""
    if not isinstance(item_id, str) or item_id == "":
        return None
    if posixpath.isabs(item_id):
        return None
    if ".." in item_id.split("/"):
        return None
    url = posixpath.normpath(posixpath.join(scan_root, item_id))
    base = posixpath.normpath(scan_root)
    if base != "/" and not url.startswith(base + "/"):
        return None
    return url


def _sort_key(mapping: dict) -> tuple[str, str, str]:
    """The deterministic pick key: ``(instance_id, item_id, details or "")``.

    MA's list order is not a contract, so the winner must not depend on it —
    which means the key must be TOTAL, not just the ``(instance_id,
    item_id)`` pair the contract names. ``min()`` returns the FIRST minimum,
    so a pair-only key leaves an exact tie (two mappings sharing both fields,
    reachable from the DB's ``JSON_GROUP_ARRAY`` projection of the mappings
    table) settled by MA's list order — the very dependence this rule exists
    to remove. ``details`` (D-A4) refines the pair without changing any
    decision the pair already determines, so the winner is a pure function of
    the mapping SET rather than of MA's ordering. ``provider_instance`` and
    ``item_id`` are guaranteed non-empty ``str`` by ``_qualifies``/
    ``_compose``.
    """
    return (
        mapping["provider_instance"],
        mapping["item_id"],
        _str_or_none(mapping.get("details")) or "",
    )


def file_mapping(item: dict, scan_root: str = "") -> FileMapping | None:
    """The FIRST qualifying mapping (deterministic: sort by
    ``(instance_id, item_id, details or "")`` — total, see ``_sort_key``)
    whose domain is ``FILESYSTEM_LOCAL_DOMAIN`` and whose ``item_id``
    composes inside ``scan_root`` (``_compose``); ``None`` when ``scan_root``
    is not a non-empty ``str``, ``provider_mappings`` is missing/not-a-list,
    or no mapping qualifies. The returned ``url`` is the COMPOSED path (D-A2/
    D-A3) — MA's own mapping path is never read.

    ``available`` deliberately does NOT qualify or disqualify a mapping:
    unit 03's manifest needs the path to exist in order to report *why* an
    item cannot sync ("provider offline" vs "not a local file" — MA's own
    reader collapses them, ``_track_representative_path`` @2.10.13:1429).
    MA's refusal lives in ``eligible``, the once-and-only place (invariant
    32).
    """
    if not isinstance(item, dict):
        return None
    if not isinstance(scan_root, str) or scan_root == "":
        return None
    mappings = item.get("provider_mappings")
    if not isinstance(mappings, list):
        return None
    scored = []
    for mapping in mappings:
        if not _qualifies(mapping):
            continue
        url = _compose(scan_root, mapping.get("item_id"))
        if url is not None:
            scored.append((mapping, url))
    if not scored:
        return None
    winner, url = min(scored, key=lambda pair: _sort_key(pair[0]))
    return FileMapping(
        url=url,
        details=_str_or_none(winner.get("details")),
        domain=winner["provider_domain"],
        instance_id=winner["provider_instance"],
        available=winner.get("available") is True,
    )


def is_ha_served(mapping: FileMapping) -> bool:
    """``mapping.url.startswith('/media/')`` (inherited intent-6 fact 11)."""
    return mapping.url.startswith(_HA_SERVED_PREFIX)


def eligible(item: dict, scan_root: str = "") -> FileMapping | None:
    """``file_mapping(item, scan_root)`` if it exists, is available (MA's own
    refusal, @2.10.13:1429), and is HA-served; else ``None``.

    The answer a redirect needs; use ``file_mapping`` directly when a caller
    must distinguish "not a local file" from "a local file that cannot sync
    right now" (unit 03's manifest reasons)."""
    mapping = file_mapping(item, scan_root)
    if mapping is not None and mapping.available and is_ha_served(mapping):
        return mapping
    return None
