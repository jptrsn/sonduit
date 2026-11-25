"""The file-eligibility rule, expressed once (local-file-sync unit-01, D5).

Two questions, answered from Music Assistant's **raw** serialized item (the
dict ``app/ma/client.py:get_item_by_uri`` returns unchanged — invariant 18):

1. ``file_mapping`` — "did MA hand out a local file for this item?" The real
   ``music/item_by_uri`` serialization has **no top-level ``url``** (intent-8
   fact 2, music-assistant-models 1.1.205 ``media_item.py``): the path is
   ``provider_mappings[*].url`` and MA's file-change token is
   ``provider_mappings[*].details`` (fact 4 — ``str(int(st_mtime))``,
   ``providers/filesystem_local/helpers.py:151-175``). Only the
   ``filesystem_local`` provider domain counts (fact 3): the network
   filesystems are *separate* MA domains (``filesystem_smb``,
   ``filesystem_nfs``, ``filesystem_google_drive``, ``filesystem_onedrive``,
   ``webdav``), so the domain check doubles as invariant 12's scope guard
   (offline sync covers local-library files only).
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


def _sort_key(mapping: dict) -> tuple[str, str]:
    """The deterministic pick key: ``(instance_id, item_id)``.

    MA's list order is not a contract, so the winner must not depend on it.
    ``item_id`` is ordering-only (it is not part of the returned value), so a
    missing one sorts first as ``""``; ``provider_instance`` is required by
    ``_qualifies`` and is already a ``str`` by the time sorting runs.
    """
    return (mapping["provider_instance"], _str_or_none(mapping.get("item_id")) or "")


def file_mapping(item: dict) -> FileMapping | None:
    """The FIRST mapping (deterministic: sort by ``(instance_id, item_id)``
    over ``provider_mappings``) whose domain is ``FILESYSTEM_LOCAL_DOMAIN``
    and whose ``url`` is a non-empty ``str``; ``None`` when
    ``provider_mappings`` is missing/not-a-list or no mapping qualifies."""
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
