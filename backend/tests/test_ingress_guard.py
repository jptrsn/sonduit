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

from app.ingress_guard import (
    ALLOWLIST_ENV,
    peer_allowed,
    resolve_allow_ip,
    resolve_allow_ips,
)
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


# --- D7 comma-separated widening (local-file-sync unit-06) --------------------
# ADDITIVE pins only: every test above stays green UNMODIFIED (the frozen
# criterion). The widening exists because a LAN sync client is a foreign peer
# under the single-IP gate (blockers.md B1 / intent-8 D7); a single value
# remains byte-identical to the pre-widening behaviour, so the class above IS
# the single-value regression pin.

LAN_CLIENT = "192.168.1.50"
LAN_PHONE = "192.168.1.51"


def test_resolve_splits_comma_separated_entries() -> None:
    assert resolve_allow_ips(f"{HA_HOST},{LAN_CLIENT}") == [HA_HOST, LAN_CLIENT]
    # Whitespace-trimmed, empty entries dropped (a trailing comma is a
    # formatting accident, not a misconfiguration).
    assert resolve_allow_ips(f" {HA_HOST} , ,{LAN_CLIENT} , ") == [HA_HOST, LAN_CLIENT]
    assert resolve_allow_ips(f"{HA_HOST},") == [HA_HOST]
    # Canonicalization runs per entry, and folds v4-mapped values the same
    # way the single-value path always did.
    assert resolve_allow_ips("2001:DB8::1,::ffff:10.0.0.9") == ["2001:db8::1", "10.0.0.9"]
    # Off states are still off.
    assert resolve_allow_ips("") is None
    assert resolve_allow_ips("  ,, ") is None
    assert resolve_allow_ips(None) is None  # env scrubbed (conftest)


def test_resolve_any_bad_entry_denies_the_whole_gate(caplog: pytest.LogCaptureFixture) -> None:
    # Half-active is the dangerous state: an operator who typos one peer must
    # not get a gate that silently dropped it while allowing the rest. Gate
    # OFF with a loud log, exactly the single-value policy.
    assert resolve_allow_ips(f"{HA_HOST},not-an-ip") is None
    assert "not an IP address" in caplog.text
    caplog.clear()
    assert resolve_allow_ips(f"{HA_HOST},fe80::1%eth0") is None
    assert "scope id" in caplog.text


def test_single_value_view_declines_multi_values() -> None:
    # resolve_allow_ip is the pre-widening contract: a single value answers
    # byte-identically (the class above pins that); a list has no single
    # answer, so it returns None rather than pretending one entry is "the"
    # allowlist.
    assert resolve_allow_ip(HA_HOST) == HA_HOST
    assert resolve_allow_ip(f"{HA_HOST},{LAN_CLIENT}") is None


def test_predicate_accepts_a_list_and_loopback_still_passes() -> None:
    allow = [HA_HOST, LAN_CLIENT]
    assert peer_allowed(HA_HOST, allow) is True
    assert peer_allowed(LAN_CLIENT, allow) is True
    assert peer_allowed(LAN_PHONE, allow) is False  # foreign among the allowlisted
    assert peer_allowed("127.0.0.1", allow) is True
    assert peer_allowed("::1", allow) is True
    assert peer_allowed(None, allow) is False
    assert peer_allowed("not-an-ip", allow) is False
    # A bare string still works (the single-value callers/pins above).
    assert peer_allowed(LAN_CLIENT, LAN_CLIENT) is True
    # Post-canonicalization equality per entry, like the single-value rule.
    assert peer_allowed("2001:DB8::1", ["2001:db8::1"]) is True


async def test_multi_value_gate_allows_each_listed_peer_and_denies_foreign(tmp_path: Path) -> None:
    """The acceptance arm: a foreign peer 403s, EACH allowlisted peer passes,
    through the real middleware (connection peers via ASGITransport)."""
    for peer in (HA_HOST, LAN_CLIENT, "127.0.0.1"):
        app = _app(tmp_path, ingress_allow_ip=f"{HA_HOST}, {LAN_CLIENT} ,")
        async with _client(app, peer) as c:
            r = await c.get("/api/health")
        assert r.status_code == 200, peer
    app = _app(tmp_path, ingress_allow_ip=f"{HA_HOST},{LAN_CLIENT}")
    async with _client(app, LAN_PHONE) as c:
        r = await c.get("/api/health")
    assert r.status_code == 403
    assert r.content == b""


async def test_multi_value_gate_covers_the_sync_surface(tmp_path: Path) -> None:
    """The reason D7 exists: the sync route a LAN client dials is behind the
    same gate — foreign peer 403s even with a valid credential, allowlisted
    peer reaches the credential gate (401, not 403)."""
    app = _app(tmp_path, ingress_allow_ip=f"{HA_HOST},{LAN_CLIENT}")
    async with _client(app, LAN_PHONE) as c:
        r = await c.post("/api/sync/scrobbles", json={"items": []})
    assert r.status_code == 403  # denied before routing, before auth
    # A second app: the shared MockMA client closes with the first lifespan.
    app = _app(tmp_path, ingress_allow_ip=f"{HA_HOST},{LAN_CLIENT}")
    async with _client(app, LAN_CLIENT) as c:
        r = await c.post("/api/sync/scrobbles", json={"items": []})
    assert r.status_code == 401  # reached the app: the credential gate speaks


def test_env_enables_multi_value_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ALLOWLIST_ENV, f"{HA_HOST},{LAN_CLIENT}")
    assert resolve_allow_ips() == [HA_HOST, LAN_CLIENT]
