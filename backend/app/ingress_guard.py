"""Ingress source-IP gate (blocker B1; HA App Store security docs).

The security docs require an ingress app to accept connections only from
the HA host — seen from the app container as ``172.30.32.2`` (the
Supervisor on the app network) — and deny all others. Enforcement is
env-gated (``SONDUIT_INGRESS_ALLOWLIST``), because the unconditional
restriction the docs describe would break the dev/compose loop the test
criteria rely on (the original B1 disposition). The Supervisor install
turns it on by setting the option — ``/data/options.json`` reaches the
environment through the invariant-20 options bridge (``app/ha_options.py``)
with no entrypoint change.

The option is COMMA-SEPARATED (local-file-sync unit-06, D7's B1 widening):
a LAN sync client is a foreign peer under the single-IP gate and would 403,
so the operator adds its address (or addresses) to the list. A SINGLE value
behaves byte-identically to the pre-widening gate — entries are stripped,
empty entries dropped, each must parse — and the operator duty "add the
client subnet when sync clients connect directly" is recorded in
``docs/offline-sync.md``. There is no CIDR or subnet matching (D7 rejects
it): each entry is one exact address, so the widening adds peers by name,
never by range.

Loopback is ALWAYS allowed (v4 and v6): the image HEALTHCHECK dials
127.0.0.1 from inside the container (``app/Dockerfile``), and under the
Supervisor nothing outside the container can present a loopback peer.
"""

from __future__ import annotations

import ipaddress
import logging
import os

logger = logging.getLogger(__name__)

ALLOWLIST_ENV = "SONDUIT_INGRESS_ALLOWLIST"


def _canonical(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    # Round-3 nit (single-value era, preserved per entry): an IPv4-mapped v6
    # value str()s to the hex form ('::ffff:172.30.32.2' ->
    # '::ffff:ac1e:2002'), which could never match the dotted-quad peers
    # uvicorn presents (IPv4 --host) -- the same silent-denial class as the
    # scope id, so fold to the mapped v4 rather than deny quietly.
    return str(getattr(address, "ipv4_mapped", None) or address)


def resolve_allow_ips(override: str | None = None) -> list[str] | None:
    """The configured allowlist, canonicalized — or ``None`` (gate off).

    Comma-separated (D7): whitespace-trimmed entries, empty entries dropped.
    An explicit ``override`` (``create_app`` parameter, same override
    convention as ``db_path``/``ma_client``/``ha_config``) wins over the
    environment — including ``""``, which forces the gate off regardless
    of the environment. Resolution happens at app-factory time, like
    ``MAConfig.from_env``/``HAConfig.from_env``; the entrypoint has already
    exported the options.

    Every entry is canonicalized through ``ipaddress`` (PR #29 review round
    1): the peer comparison is a string compare, so an operator's
    ``172.30.32.002`` or uppercase IPv6 must not silently deny the real
    host. An unparseable value is a misconfiguration, not a partial gate:
    ANY bad entry answers gate-OFF with a loud error — never a startup crash
    (the HEALTHCHECK must survive), never a half-active filter that quietly
    dropped the typo'd peer the operator meant to allow. A single valid
    value returns a one-entry list that behaves byte-identically to the
    pre-widening single-IP gate.
    """
    raw = override if override is not None else os.environ.get(ALLOWLIST_ENV, "")
    entries = [entry for entry in (value.strip() for value in raw.split(",")) if entry]
    if not entries:
        return None
    canonical: list[str] = []
    for value in entries:
        if "%" in value:
            # A link-local scope id can never appear on a connection peer
            # (uvicorn presents the bare address), so a scoped value would
            # validate yet never match -- the same silent-denial class the
            # canonicalization exists to kill: gate OFF, loudly.
            logger.error(
                "%s=%r carries an IPv6 scope id no peer can present; ingress gate stays OFF",
                ALLOWLIST_ENV,
                value,
            )
            return None
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            logger.error(
                "%s entry %r is not an IP address; ingress gate stays OFF",
                ALLOWLIST_ENV,
                value,
            )
            return None
        canonical.append(_canonical(address))
    return canonical


def resolve_allow_ip(override: str | None = None) -> str | None:
    """Back-compatible single-value view of :func:`resolve_allow_ips`.

    Kept because the pre-widening pins (``test_ingress_guard.py``) and any
    external caller name it: a single-value configuration answers exactly
    what it answered before D7. A multi-value configuration has no single
    answer, so it returns ``None`` (the single-value view declines to
    pretend); consumers that support the list use ``resolve_allow_ips``.
    """
    resolved = resolve_allow_ips(override)
    if resolved is None or len(resolved) != 1:
        return None
    return resolved[0]


def peer_allowed(peer: str | None, allow_ip: str | list[str]) -> bool:
    """Pure predicate behind the middleware: exact match (post-canonical
    form) against the allowlist, or loopback (the in-container
    healthcheck). A malformed or absent peer is denied — never trusted
    into the app. ``allow_ip`` arrives canonicalized from
    ``resolve_allow_ips``, so comparing ``str(address)`` is exact; a bare
    string is accepted for the single-value callers and pins (D7 widened
    the parameter to a list; a lone address behaves identically)."""
    if peer is None:
        return False
    allow = [allow_ip] if isinstance(allow_ip, str) else allow_ip
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return address.is_loopback or str(address) in allow
