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


def resolve_allow_ip(override: str | None = None) -> str | None:
    """The configured allowlist IP (canonicalized), or ``None`` (gate off).

    An explicit ``override`` (``create_app`` parameter, same override
    convention as ``db_path``/``ma_client``/``ha_config``) wins over the
    environment — including ``""``, which forces the gate off regardless
    of the environment. Resolution happens at app-factory time, like
    ``MAConfig.from_env``/``HAConfig.from_env``; the entrypoint has
    already exported the options.

    The value is canonicalized through ``ipaddress`` (PR #29 review round
    1): the peer comparison is a string compare, so an operator's
    ``172.30.32.002`` or uppercase IPv6 must not silently deny the real
    host. An unparseable value is a misconfiguration, not a partial gate:
    it answers gate-OFF with a loud error — never a startup crash (the
    HEALTHCHECK must survive), never a half-active filter.
    """
    raw = override if override is not None else os.environ.get(ALLOWLIST_ENV, "")
    value = raw.strip()
    if not value:
        return None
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
        logger.error("%s=%r is not an IP address; ingress gate stays OFF", ALLOWLIST_ENV, value)
        return None
    # Round-3 nit: an IPv4-mapped v6 value str()s to the hex form
    # ('::ffff:172.30.32.2' -> '::ffff:ac1e:2002'), which could never
    # match the dotted-quad peers uvicorn presents (IPv4 --host) --
    # the same silent-denial class as the scope id, so fold to the
    # mapped v4 rather than deny quietly.
    return str(getattr(address, "ipv4_mapped", None) or address)


def peer_allowed(peer: str | None, allow_ip: str) -> bool:
    """Pure predicate behind the middleware: exact match (post-canonical
    form) against the allowlist, or loopback (the in-container
    healthcheck). A malformed or absent peer is denied — never trusted
    into the app. ``allow_ip`` arrives canonicalized from
    ``resolve_allow_ip``, so comparing ``str(address)`` is exact."""
    if peer is None:
        return False
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return address.is_loopback or str(address) == allow_ip
