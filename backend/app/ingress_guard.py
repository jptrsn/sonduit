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
import os

ALLOWLIST_ENV = "SONDUIT_INGRESS_ALLOWLIST"


def resolve_allow_ip(override: str | None = None) -> str | None:
    """The configured allowlist IP, or ``None`` (gate off).

    An explicit ``override`` (``create_app`` parameter, same override
    convention as ``db_path``/``ma_client``/``ha_config``) wins over the
    environment — including ``""``, which forces the gate off regardless
    of the environment. Resolution happens at app-factory time, like
    ``MAConfig.from_env``/``HAConfig.from_env``; the entrypoint has
    already exported the options.
    """
    raw = override if override is not None else os.environ.get(ALLOWLIST_ENV, "")
    value = raw.strip()
    return value or None


def peer_allowed(peer: str | None, allow_ip: str) -> bool:
    """Pure predicate behind the middleware: exact match against the
    allowlist, or loopback (the in-container healthcheck). A malformed or
    absent peer is denied — never trusted into the app."""
    if peer is None:
        return False
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return address.is_loopback or peer == allow_ip
