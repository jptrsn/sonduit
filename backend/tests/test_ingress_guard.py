"""B1 — ingress source-IP gate (app/ingress_guard.py, main.py middleware).

The HA App Store security docs require an ingress app to accept only the
HA host IP (172.30.32.2 from the container) and deny all others; the gate
is env-gated (SONDUIT_INGRESS_ALLOWLIST) so the dev/compose loop keeps
working (the original B1 disposition). Peers are driven through
``httpx.ASGITransport(client=...)`` — the connection peer, never a
forwarded header (a client-chosen header must not decide the gate).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from app.ingress_guard import ALLOWLIST_ENV, peer_allowed, resolve_allow_ip
from app.main import create_app
from tests.ma_fixtures import MockMA

HA_HOST = "172.30.32.2"


# --- pure predicate ---------------------------------------------------------


def test_predicate_exact_allowlist_and_loopback() -> None:
    assert peer_allowed(HA_HOST, HA_HOST) is True
    assert peer_allowed("127.0.0.1", HA_HOST) is True  # image HEALTHCHECK (Dockerfile)
    assert peer_allowed("::1", HA_HOST) is True
    assert peer_allowed("203.0.113.9", HA_HOST) is False
    assert peer_allowed(None, HA_HOST) is False
    assert peer_allowed("not-an-ip", HA_HOST) is False
    assert peer_allowed("172.30.32.20", HA_HOST) is False  # prefix is not a match


def test_resolve_allow_ip_precedence() -> None:
    assert resolve_allow_ip(None) is None  # env scrubbed (conftest)
    assert resolve_allow_ip("10.0.0.1") == "10.0.0.1"
    assert resolve_allow_ip("") is None  # explicit "" forces OFF
    assert resolve_allow_ip("  10.0.0.1  ") == "10.0.0.1"


def test_resolve_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOWLIST_ENV, "172.30.32.2")
    assert resolve_allow_ip() == "172.30.32.2"
    monkeypatch.setenv(ALLOWLIST_ENV, "   ")
    assert resolve_allow_ip() is None


# --- middleware integration (real peers via ASGITransport client) ----------


@asynccontextmanager
async def _client(app, peer: str | None) -> AsyncIterator[httpx.AsyncClient]:
    """Lifespan-managed app (opens the DB) with a controlled connection
    peer; ``peer=None`` sends a scope without a client (as some raw ASGI
    deployments can)."""
    client_tuple = (peer, 50123) if peer is not None else None
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, client=client_tuple)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            yield c


def _app(tmp_path: Path, **kwargs) -> object:
    return create_app(db_path=tmp_path / "b1.db", ma_client=MockMA().client(), **kwargs)


async def test_gate_off_allows_any_peer(tmp_path: Path) -> None:
    app = _app(tmp_path)  # default: env scrubbed -> off
    async with _client(app, "203.0.113.9") as c:
        r = await c.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


async def test_enabled_denies_foreign_peer_on_every_surface(tmp_path: Path) -> None:
    app = _app(tmp_path, ingress_allow_ip=HA_HOST)
    async with _client(app, "203.0.113.9") as c:
        for url in (
            "/api/health",
            "/api/playlists",
            "/rest/getPing",  # even with full auth params
            "/rest/getPing?u=alice&p=sesame&v=1.16.1&c=x",
        ):
            r = await c.get(url)
            assert r.status_code == 403, url
            assert r.content == b""  # plain denial, not an envelope
            assert "subsonic-response" not in r.text


async def test_enabled_allows_ha_host_and_loopback(tmp_path: Path) -> None:
    # One app per peer: the lifespan (Database open/close) is per-app, and
    # re-entering a second lifespan on the same app is not the supported
    # lifecycle (TestClient spawns a fresh app per test for the same reason).
    for peer in (HA_HOST, "127.0.0.1", "::1"):  # 127.0.0.1 = Docker HEALTHCHECK peer
        app = _app(tmp_path, ingress_allow_ip=HA_HOST)
        async with _client(app, peer) as c:
            r = await c.get("/api/health")
        assert r.status_code == 200, peer


async def test_enabled_denies_absent_peer(tmp_path: Path) -> None:
    app = _app(tmp_path, ingress_allow_ip=HA_HOST)
    async with _client(app, None) as c:
        r = await c.get("/api/health")
    assert r.status_code == 403


async def test_env_enables_gate_and_param_forces_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ALLOWLIST_ENV, HA_HOST)
    app = _app(tmp_path)
    async with _client(app, "203.0.113.9") as c:
        assert (await c.get("/api/health")).status_code == 403
    off = _app(tmp_path, ingress_allow_ip="")  # explicit "" beats the env
    async with _client(off, "203.0.113.9") as c:
        assert (await c.get("/api/health")).status_code == 200


async def test_denial_precedes_routing_and_auth(tmp_path: Path) -> None:
    """The 403 must not depend on anything downstream: an unknown path and
    a /rest path that WOULD answer an envelope (missing credential -> 40)
    both answer 403 — no envelope leaks, no handler ran."""
    app = _app(tmp_path, ingress_allow_ip=HA_HOST)
    async with _client(app, "198.51.100.7") as c:
        unknown = await c.get("/no/such/route")
        rest = await c.get("/rest/getPing?u=alice&v=1.16.1&c=x")
    assert unknown.status_code == 403
    assert rest.status_code == 403  # would be an auth envelope if routed
    assert "subsonic-response" not in rest.text


def test_resolve_canonicalizes_and_rejects_garbage(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # PR #29 review round 1: the peer comparison is a string compare, so
    # resolve is the ONE place the operator's value is validated and
    # canonicalized -- a typo answers gate-OFF-with-loud-log, never a
    # silent denial of the real HA host.
    assert resolve_allow_ip("2001:DB8::1") == "2001:db8::1"
    assert resolve_allow_ip("172.30.32.002") is None
    assert "not an IP address" in caplog.text


def test_predicate_matches_post_canonicalization() -> None:
    assert peer_allowed("2001:DB8::1", "2001:db8::1") is True  # uvicorn sends canonical peers
    assert peer_allowed("172.30.32.002", "172.30.32.2") is False  # malformed peer never trusted in


def test_resolve_rejects_scoped_ipv6(caplog: pytest.LogCaptureFixture) -> None:
    # Review round 2: ipaddress happily parses fe80::1%eth0, but a
    # connection peer is presented bare by uvicorn -- a scoped allow value
    # would validate and never match (silent denial of the real host).
    # Gate OFF with a loud log, like any other unusable value.
    assert resolve_allow_ip("fe80::1%eth0") is None
    assert "scope id" in caplog.text


def test_resolve_folds_ipv4_mapped_values() -> None:
    # Round-3 nit: ipaddress parses '::ffff:172.30.32.2' but str() gives
    # the hex form, unmatchable against dotted-quad peers (uvicorn binds
    # IPv4) -- an operator's mapped entry must fold to the mapped v4
    # rather than silently deny the host it meant to allow.
    assert resolve_allow_ip("::ffff:172.30.32.2") == "172.30.32.2"
    assert peer_allowed("172.30.32.2", "172.30.32.2") is True
