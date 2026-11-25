"""The file-eligibility rule, expressed once (local-file-sync unit-01, D5).

Two questions, answered from Music Assistant's **raw** serialized item (the
dict ``app/ma/client.py:get_item_by_uri`` returns unchanged — invariant 18):

1. ``file_mapping`` — "did MA hand out a local file for this item?" The real
   ``music/item_by_uri`` serialization has **no top-level ``url``** (intent-8
   fact 2, music-assistant-models 1.1.205 ``media_item.py``); the path source
   this rule reads is ``provider_mappings[*].url``, and MA's file-change token
   is ``provider_mappings[*].details`` (fact 4 — ``str(int(st_mtime))``,
   ``providers/filesystem_local/helpers.py:151-175``). Only the
   ``filesystem_local`` provider domain counts (fact 3): the network
   filesystems are *separate* MA domains (``filesystem_smb``,
   ``filesystem_nfs``, ``filesystem_google_drive``, ``filesystem_onedrive``,
   ``webdav``), so the domain check doubles as invariant 12's scope guard
   (offline sync covers local-library files only).
   OPEN (PR #53 review F1, B3): reading the mapping beats the old flat read —
   a flat ``url`` really is never there — but MA 2.10.6 also does not set
   ``url`` on a *track* mapping (``_parse_track_impl``,
   ``providers/filesystem_local/__init__.py:2450-2464`` passes no ``url=``;
   only Artist ``:2733``/Album ``:3266`` do, with provider-relative directory
   paths), and the field is documented "link to provider details page". So for
   a real track this predicate returns ``None`` and the caller answers the
   honest error 0. Do NOT treat the ``url`` in ``ma_fixtures.LOCAL_TRACK`` as
   MA's output. Where the HA-servable path legitimately comes from is a
   maintainer fork (``.agent/blockers.md`` B3); until it is settled, this is
   the rule's shape, not yet its wire-verified input.
2. ``is_ha_served`` — "can Home Assistant actually serve this path?" Only the
   ``/media/`` namespace, which is what ``LocalMediaView`` serves with a
   Range-capable ``FileResponse`` (inherited intent-6 fact 11).

``eligible`` is the conjunction, and is what a redirect (Subsonic
``stream``/``download``, later ``/api/sync/file``) requires. The two gates
stay separate because the manifest unit needs the REASON a member cannot
sync: a ``/share/...`` local file is a real file (``file_mapping`` returns it)
that HA cannot serve (``eligible`` returns None) — reporting that as
"streaming" would make the client invent a reason.

Invariant 9 stays intact by construction: this module only inspects a dict.
It never opens a file, never builds a stream URL, and never proxies bytes —
the bytes path is always HA's own signed URL.

Nothing here raises for a malformed item: MA's JSON is the input, and an
omitted or re-typed field degrades to "not a local file" rather than a 500 on
the Subsonic or sync surface.
"""

from dataclasses import dataclass

FILESYSTEM_LOCAL_DOMAIN = "filesystem_local"  # intent-8 fact 3, verbatim

# Inherited intent-6 fact 11: HA's LocalMediaView serves this namespace.
_HA_SERVED_PREFIX = "/media/"


@dataclass(frozen=True)
class FileMapping:
    """One MA provider mapping, reduced to what eligibility needs.

    Frozen because the value is shared between the redirect decision and
    (from unit 03) the manifest's ``path_token``/``mtime`` — a consumer
    mutating it would silently change a sync decision or a ``version`` hash.
    """

    url: str  # provider_mappings[*].url — the MA-reported path
    details: str | None  # MA's change token (fact 4: str(int(st_mtime)))
    domain: str  # provider_mappings[*].provider_domain
    instance_id: str  # provider_mappings[*].provider_instance


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _qualifies(mapping: dict) -> bool:
    """The frozen qualification predicate: the local-disk domain (fact 3) plus
    a non-empty string ``url`` (fact 2). ``provider_instance`` must be a
    ``str`` because it is a typed field of the returned value; anything else
    MA omits or re-types simply is not a candidate."""
    return (
        mapping.get("provider_domain") == FILESYSTEM_LOCAL_DOMAIN
        and isinstance(mapping.get("provider_instance"), str)
        and isinstance(mapping.get("url"), str)
        and mapping["url"] != ""
    )


def _sort_key(mapping: dict) -> tuple[str, str, str]:
    """The deterministic pick key: ``(instance_id, item_id, url)``.

    MA's list order is not a contract, so the winner must not depend on it —
    which means the key must be TOTAL, not just the ``(instance_id,
    item_id)`` pair the contract names. ``min()`` returns the FIRST minimum,
    so a pair-only key leaves an exact tie (two mappings sharing both fields,
    reachable from the DB's ``JSON_GROUP_ARRAY`` projection of the mappings
    table) settled by MA's list order — the very dependence this rule exists
    to remove. ``url`` refines the pair without changing any decision the
    pair already determines, so the winner is a pure function of the mapping
    SET rather than of MA's ordering. ``item_id`` is ordering-only (it is not
    part of the returned value), so a missing one sorts first as ``""``;
    ``provider_instance`` and ``url`` are guaranteed ``str`` by ``_qualifies``.
    """
    return (
        mapping["provider_instance"],
        _str_or_none(mapping.get("item_id")) or "",
        mapping["url"],
    )


def file_mapping(item: dict) -> FileMapping | None:
    """The FIRST mapping over ``provider_mappings`` (deterministic: sort by
    ``(instance_id, item_id)``, refined by ``url`` so the key is total — see
    ``_sort_key``) whose domain is ``FILESYSTEM_LOCAL_DOMAIN`` and whose
    ``url`` is a non-empty ``str``; ``None`` when ``provider_mappings`` is
    missing/not-a-list or no mapping qualifies.

    ``available`` deliberately does NOT qualify or disqualify a mapping: the
    frozen predicate is the domain + ``url`` test above, and an unavailable
    mapping is not a *different kind of file* — unit 03's manifest needs the
    path to exist in order to report why an item cannot sync. MA's own reader
    of these mappings does refuse one (``_track_representative_path``,
    providers/filesystem_local/__init__.py:1431-1435 — "an unavailable
    mapping is a stale library row, not a resolvable path"), so if a later
    unit needs the MA-side behaviour it must ask for it here, once, rather
    than re-deriving the predicate at its own call site (invariant 32).
    """
    if not isinstance(item, dict):
        return None
    mappings = item.get("provider_mappings")
    if not isinstance(mappings, list):
        return None
    candidates = [m for m in mappings if isinstance(m, dict) and _qualifies(m)]
    if not candidates:
        return None
    winner = min(candidates, key=_sort_key)
    return FileMapping(
        url=winner["url"],
        details=_str_or_none(winner.get("details")),
        domain=winner["provider_domain"],
        instance_id=winner["provider_instance"],
    )


def is_ha_served(mapping: FileMapping) -> bool:
    """``mapping.url.startswith('/media/')`` (inherited intent-6 fact 11)."""
    return mapping.url.startswith(_HA_SERVED_PREFIX)


def eligible(item: dict) -> FileMapping | None:
    """``file_mapping(item)`` if it exists and is HA-served, else ``None``.

    The answer a redirect needs; use ``file_mapping`` directly when a caller
    must distinguish "not a local file" from "a local file HA cannot serve".
    """
    mapping = file_mapping(item)
    if mapping is not None and is_ha_served(mapping):
        return mapping
    return None
