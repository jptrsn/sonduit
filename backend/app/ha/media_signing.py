"""The signed-URL leg over the frozen HA listener seam (local-file-sync unit-05).

The one place that asks Home Assistant to sign a ``/media`` path, so the two
redirect surfaces — Subsonic ``stream``/``download`` and ``GET
/api/sync/file/{track_id}`` — cannot drift on what "HA handed back a URL"
means. ``_ITEM_CACHE``, ``_SIGNED_CACHE``, ``_cache_put`` and ``_signed_url``
moved here VERBATIM from ``app/subsonic/media_api.py``, semantics unchanged by
the move: both caches bounded at 256 with first-inserted eviction,
success-only (a None item is never cached, so an MA recovery re-queries — the
documented judgment ``media_api`` records for its own cache), signed TTL 3600 s
— well under HA's ``CONTENT_AUTH_EXPIRY_TIME`` of 24 h (inherited intent-6
fact 11). They are module-level names precisely because that is how the frozen
tests pin them.

``app/subsonic/media_api.py`` re-imports the four raising names rather than
copying them, so both surfaces read and write literally the same two dicts: one
eviction rule, one ``music/item_by_uri`` budget and one
``media_source/resolve_media`` budget per key, process-wide. It keeps raising
``SubsonicError`` on the signed leg — its frozen tests pin that envelope
(invariant 23: call-site mapping, no new handlers) — while the sync surface
consumes ``signed_media_url``, the None-returning adapter at the bottom of this
file.

Invariant 9's literal lives here: nothing is composed. The module sends HA's
``media_content_id``, reads HA's ``url`` back and hands it on unchanged — no
query, no token, no bytes. Resume stays HA's (its ``FileResponse`` is
Range-capable, fact 6); sonduit never re-resolves mid-download.
"""

import os
import time

from fastapi import Request

from app.subsonic.envelope import SubsonicError
from app.sync.eligibility import eligible, ma_local_scan_root

_REPO_URL = "https://github.com/jptrsn/sonduit"
_NOT_CONNECTED = "Home Assistant is not connected — file playback requires it"

_MEDIA_URL_PREFIX = "/media/"
_MEDIA_SOURCE_PREFIX = "media-source://media_source/"
_RESOLVE_MEDIA_TYPE = "media_source/resolve_media"

# Module caches (U5-C3): plain dicts are insertion-ordered, so eviction is
# always the FIRST-inserted entry. Success-only — a None item (MA 404) is
# never cached: an MA recovery must re-query (documented judgment). The
# signed TTL sits well under HA's CONTENT_AUTH_EXPIRY_TIME of 24h (fact 11);
# tests read/patch the module-level names.
_ITEM_CACHE: dict[str, dict] = {}
_SIGNED_CACHE: dict[str, tuple[str, float]] = {}
_CACHE_MAX_ENTRIES = 256
_SIGNED_URL_TTL_SECONDS = 3600.0


def _cache_put(cache: dict, key: str, value: object) -> None:
    """Bounded insertion-ordered put: over capacity, evict the FIRST-
    inserted entry (``pop(next(iter(cache)))`` — plain dicts are
    insertion-ordered; ``OrderedDict.popitem(last=False)`` is NOT the
    plain-dict API and raises TypeError). Re-putting an EXISTING key
    keeps its original position (plain-dict semantics) — fine for a
    count bound, which is all the cache promises."""
    cache[key] = value
    while len(cache) > _CACHE_MAX_ENTRIES:
        cache.pop(next(iter(cache)))


def _media_content_id(url: str) -> str:
    """The exact derivation (the path is the ``eligible()`` COMPOSED url —
    declared scan root + ``provider_mappings[*].item_id``, intent-8 facts
    2/4/7; a mapping's serialized path field is never read):
    ``/media/<rest>`` → ``media-source://media_source/<rest>`` (MockHA's
    recorded frame asserts this byte-equal)."""
    return f"{_MEDIA_SOURCE_PREFIX}{url[len(_MEDIA_URL_PREFIX) :]}"


async def _signed_url(request: Request, uri: str, media_content_id: str) -> str:
    """The signed leg: no listener (U5-C9) or any listener failure —
    HACommandError AND the raw ws send-window exceptions (U5-C10) — is the
    not-connected 0 (nothing from HA surfaces as 500); a malformed SUCCESS
    result is an HA-side contract break, so the same 0 (documented). A fresh
    signed-cache entry answers without touching the listener."""
    listener = request.app.state.ha_listener
    if listener is None:
        raise SubsonicError(0, _NOT_CONNECTED, help_url=_REPO_URL)
    cached = _SIGNED_CACHE.get(uri)
    if cached is not None:
        signed_url, expires_at = cached
        if time.monotonic() < expires_at:
            return signed_url
    try:
        result = await listener.call(
            {"type": _RESOLVE_MEDIA_TYPE, "media_content_id": media_content_id}
        )
    except Exception as exc:
        raise SubsonicError(0, _NOT_CONNECTED, help_url=_REPO_URL) from exc
    signed_url = result.get("url") if isinstance(result, dict) else None
    if (
        not isinstance(signed_url, str)
        or not signed_url
        or "\r" in signed_url
        or "\n" in signed_url
    ):
        # Malformed SUCCESS is an HA-side contract break — same 0 as a
        # failure (documented); control chars included: they would abort
        # the transport mid-send (no header split possible, but a bare
        # abort is not an envelope).
        raise SubsonicError(0, _NOT_CONNECTED, help_url=_REPO_URL)
    _cache_put(_SIGNED_CACHE, uri, (signed_url, time.monotonic() + _SIGNED_URL_TTL_SECONDS))
    return signed_url


async def signed_media_url(request: Request, item_dict: dict) -> str | None:
    """The sync route's adapter over the same signed leg (U05's frozen shape).

    ``eligible(item, scan_root=...)`` → compose the ``media_content_id`` →
    ``_signed_url``, with every arm that cannot produce a URL mapped to
    ``None`` — which the route renders as the bare 503 ``ha_unreachable``.

    The signed-cache key is the item's own ``uri``, exactly as ``media_api``'s
    row-derived ``{provider}://track/{provider_item_id}`` keys it, so the two
    surfaces genuinely share signed entries: a file the Subsonic ``stream``
    handler just signed does not cost the sync route a second
    ``media_source/resolve_media`` (and vice versa) — that is what "shared by
    ``media_api`` … and this route" buys. The frozen adapter signature is
    ``(request, item_dict)``, so the URI is read from MA's serialization rather
    than passed in; an item that carries no usable ``uri`` falls back to the
    composed content id, because a constant key would hand one item's signature
    to every other item.

    All three HA failure arms stay folded into the one ``None`` — no listener,
    a listener raising inside the send window, a malformed SUCCESS — because to
    a sync client they are one observable (HA did not hand back a file), and
    naming the distinction on the wire would disclose which internal failure
    occurred. ``SubsonicError`` is caught, not re-raised: the sync surface has
    no Subsonic envelope to fill, and importing the protocol error type only to
    discard its message is what this adapter exists to prevent.
    """
    mapping = eligible(item_dict, scan_root=ma_local_scan_root(os.environ))
    if mapping is None:
        return None
    media_content_id = _media_content_id(mapping.url)
    uri = item_dict.get("uri") if isinstance(item_dict, dict) else None
    if not isinstance(uri, str) or not uri:
        uri = media_content_id
    try:
        return await _signed_url(request, uri, media_content_id)
    except SubsonicError:
        return None
