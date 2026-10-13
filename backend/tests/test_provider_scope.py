"""Provider scope configuration (unit 04, US-01).

Completion criteria guarded here (unit-04-provider-config):
1. First start seeds all active MA providers as enabled (fresh DB).
2. Disabling a provider excludes it from browse/search results.
3. Enabling a previously disabled provider re-includes it.
4. A new MA provider appearing later is auto-seeded as enabled on reconcile.
5. Config survives app restart (SQLite persistence).

All MA traffic is mocked (httpx MockTransport, tests/ma_fixtures.py) —
no live MA (AGENTS.md tests-only policy).
"""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers import scope
from app.providers.scope import ProviderConfigStatus
from tests.ma_fixtures import LOCAL, PROVIDERS, QOBUZ, QOBUZ_PROVIDER, SPOTIFY, MockMA


def _start_app(db_path, mock: MockMA) -> TestClient:
    """A TestClient (lifespan-run) over an existing DB file with a mock MA."""
    app = create_app(db_path=db_path, ma_client=mock.client())
    return TestClient(app)


def _refresh(client: TestClient) -> list[dict]:
    response = client.post("/api/providers/refresh")
    assert response.status_code == 200
    return response.json()


def _provider_by_id(client: TestClient, provider_id: str) -> dict:
    response = client.get("/api/providers")
    assert response.status_code == 200
    return next(p for p in response.json() if p["provider_id"] == provider_id)


# --- API surface (criteria 1-5 over HTTP) -----------------------------------


@pytest.fixture()
def scope_app(tmp_path) -> tuple[TestClient, MockMA]:
    """Fresh-DB app (lifespan-run) with a mocked MA client (invariant 8)."""
    mock = MockMA()
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=mock.client())
    with TestClient(app) as test_client:
        yield test_client, mock


def test_first_start_seeds_all_active_providers_as_enabled(scope_app) -> None:
    """Criterion 1: fresh DB + first start -> one enabled row per active
    music provider (inactive and non-music providers are not tracked)."""
    client, _ = scope_app
    rows = _refresh(client)
    assert sorted(r["provider_id"] for r in rows) == [LOCAL, SPOTIFY]
    assert all(r["enabled"] is True for r in rows)
    assert all(r["updated_at"].endswith("Z") for r in rows)


def test_disable_provider_excludes_it_from_browse_and_search(scope_app) -> None:
    """Criterion 2: PUT enabled=false -> out of scope everywhere."""
    client, mock = scope_app
    response = client.put(f"/api/providers/{SPOTIFY}/config", json={"enabled": False})
    assert response.status_code == 200
    assert response.json()["provider_id"] == SPOTIFY
    assert response.json()["enabled"] is False

    # GET /api/providers marks it out of scope; the in-scope one stays in.
    assert _provider_by_id(client, SPOTIFY)["in_scope"] is False
    assert _provider_by_id(client, LOCAL)["in_scope"] is True

    # Browse of the disabled provider is refused (structured 404)...
    response = client.get(f"/api/providers/{SPOTIFY}/browse")
    assert response.status_code == 404
    assert response.json()["error"]["type"] == "provider_disabled"
    # ...and the in-scope provider still browses.
    assert client.get(f"/api/providers/{LOCAL}/browse").status_code == 200

    # Unfiltered search spans only in-scope providers...
    results = client.get("/api/search", params={"q": "midnight"}).json()
    assert {r["provider"] for r in results} == {LOCAL}
    # ...by passing the in-scope set to MA.
    _, body = mock.requests[-1]
    assert body["command"] == "music/search"
    assert body["args"]["providers"] == [LOCAL]

    # An explicit search for the disabled provider is refused too.
    response = client.get("/api/search", params={"q": "midnight", "provider": SPOTIFY})
    assert response.status_code == 404
    assert response.json()["error"]["type"] == "provider_disabled"


def test_enable_provider_reincludes_it(scope_app) -> None:
    """Criterion 3: PUT enabled=true after a disable -> in scope again."""
    client, mock = scope_app
    client.put(f"/api/providers/{SPOTIFY}/config", json={"enabled": False})
    response = client.put(f"/api/providers/{SPOTIFY}/config", json={"enabled": True})
    assert response.status_code == 200
    assert response.json()["enabled"] is True

    assert _provider_by_id(client, SPOTIFY)["in_scope"] is True
    assert client.get(f"/api/providers/{SPOTIFY}/browse").status_code == 200
    results = client.get("/api/search", params={"q": "midnight"}).json()
    assert {r["provider"] for r in results} == {LOCAL, SPOTIFY}
    _, body = mock.requests[-1]
    assert body["args"]["providers"] == [LOCAL, SPOTIFY]


def test_new_provider_is_seeded_enabled_on_startup_reconcile(tmp_path) -> None:
    """Criterion 4: a provider that appears in MA between starts is seeded
    as enabled by the startup reconcile."""
    db_path = tmp_path / "sonduit.db"
    with _start_app(db_path, MockMA()):
        pass
    with _start_app(db_path, MockMA(providers=list(PROVIDERS) + [QOBUZ_PROVIDER])) as client:
        rows = {r["provider_id"]: r for r in _refresh(client)}
        assert sorted(rows) == [LOCAL, QOBUZ, SPOTIFY]
        assert rows[QOBUZ]["enabled"] is True
        assert _provider_by_id(client, QOBUZ)["in_scope"] is True


def test_new_provider_is_seeded_enabled_on_manual_refresh(scope_app) -> None:
    """Criterion 4 (manual refresh endpoint): a changed MA provider list is
    picked up by POST /api/providers/refresh while the app runs."""
    client, mock = scope_app
    mock.providers = list(PROVIDERS) + [QOBUZ_PROVIDER]
    rows = {r["provider_id"]: r for r in _refresh(client)}
    assert rows[QOBUZ]["enabled"] is True
    assert _provider_by_id(client, QOBUZ)["in_scope"] is True


def test_removed_provider_row_is_dropped_on_reconcile(scope_app) -> None:
    """Reconcile removes rows for providers no longer active; the user's
    flag on the surviving row is kept."""
    client, mock = scope_app
    assert (
        client.put(f"/api/providers/{SPOTIFY}/config", json={"enabled": False}).status_code == 200
    )
    # MA now lists only the local music provider as active.
    mock.providers = [p for p in PROVIDERS if p.get("instance_id") == LOCAL]
    rows = _refresh(client)
    assert [(r["provider_id"], r["enabled"]) for r in rows] == [(LOCAL, True)]


def test_config_survives_app_restart(tmp_path) -> None:
    """Criterion 5: enable/disable flags persist across a full restart."""
    db_path = tmp_path / "sonduit.db"
    with _start_app(db_path, MockMA()) as client:
        assert (
            client.put(f"/api/providers/{SPOTIFY}/config", json={"enabled": False}).status_code
            == 200
        )
    with _start_app(db_path, MockMA()) as client:
        assert _provider_by_id(client, SPOTIFY)["in_scope"] is False
        assert _provider_by_id(client, LOCAL)["in_scope"] is True
        # The exclusion still applies after restart.
        assert client.get(f"/api/providers/{SPOTIFY}/browse").status_code == 404
        results = client.get("/api/search", params={"q": "midnight"}).json()
        assert {r["provider"] for r in results} == {LOCAL}


def test_search_returns_nothing_when_no_providers_in_scope(scope_app) -> None:
    """With every provider disabled, an unfiltered search returns [] and
    does not call MA search at all."""
    client, mock = scope_app
    client.put(f"/api/providers/{LOCAL}/config", json={"enabled": False})
    client.put(f"/api/providers/{SPOTIFY}/config", json={"enabled": False})
    response = client.get("/api/search", params={"q": "midnight"})
    assert response.status_code == 200
    assert response.json() == []
    assert all(body["command"] != "music/search" for _, body in mock.requests)


def test_scope_endpoints_work_while_ma_is_down(tmp_path) -> None:
    """MA unreachable at start (unit 03 criterion 6): the app still starts,
    GET /providers is 503, and scope config (local state) still works;
    unconfigured providers default to in scope."""
    mock = MockMA(fail="connect")
    with _start_app(tmp_path / "sonduit.db", mock) as client:
        assert client.get("/api/health").json() == {"status": "ok", "db": "ok"}
        assert client.get("/api/providers").status_code == 503
        response = client.put(f"/api/providers/{SPOTIFY}/config", json={"enabled": False})
        assert response.status_code == 200
        assert response.json()["enabled"] is False
        # No reconcile ever ran: local defaults to in scope, so its browse
        # attempt reaches MA (and fails there -> 503).
        assert client.get(f"/api/providers/{LOCAL}/browse").status_code == 503
        # Refresh also surfaces the MA outage (503), not a 500.
        assert client.post("/api/providers/refresh").status_code == 503


# --- scope service (criteria 1, 4, 5 at the persistence layer) -------------


async def test_reconcile_seeds_only_given_ids_as_enabled(db):
    """Criterion 1: reconcile seeds exactly the active ids, all enabled."""
    rows = await scope.reconcile(db, {"spotify--s", "local--1"})
    assert [(r["provider_id"], bool(r["enabled"])) for r in rows] == [
        ("local--1", True),
        ("spotify--s", True),
    ]
    assert all(r["updated_at"].endswith("Z") for r in rows)


async def test_reconcile_preserves_user_flags_and_drops_removed(db):
    """Criterion 4 (churn): new ids seeded enabled, removed ids dropped,
    surviving user flags preserved."""
    await scope.reconcile(db, {"local--1", "spotify--s"})
    await scope.set_enabled(db, "local--1", False)
    rows = await scope.reconcile(db, {"local--1", "qobuz--q"})
    assert [(r["provider_id"], bool(r["enabled"])) for r in rows] == [
        ("local--1", False),
        ("qobuz--q", True),
    ]


async def test_reconcile_empty_set_clears_table(db):
    await scope.reconcile(db, {"local--1"})
    rows = await scope.reconcile(db, set())
    assert rows == []


async def test_set_enabled_upserts_and_missing_row_defaults_in_scope(db):
    """US-01 default: no row means in scope until the user disables."""
    assert await scope.get_enabled(db, "spotify--s") is None
    assert await scope.is_in_scope(db, "spotify--s") is True

    row = await scope.set_enabled(db, "spotify--s", False)
    assert (row["provider_id"], bool(row["enabled"])) == ("spotify--s", False)
    assert await scope.is_in_scope(db, "spotify--s") is False

    row = await scope.set_enabled(db, "spotify--s", True)
    assert bool(row["enabled"]) is True
    assert await scope.is_in_scope(db, "spotify--s") is True


async def test_in_scope_provider_ids_filters_on_active_and_enabled(db):
    from app.ma.models import ProviderInfo

    await scope.reconcile(db, {"local--1", "spotify--s"})
    await scope.set_enabled(db, "spotify--s", False)
    providers = [
        ProviderInfo(
            provider_id="local--1", domain="filesystem", name="Local", type="music", active=True
        ),
        ProviderInfo(
            provider_id="spotify--s", domain="spotify", name="Spotify", type="music", active=True
        ),
        ProviderInfo(
            provider_id="tidal--t", domain="tidal", name="Tidal", type="music", active=False
        ),
    ]
    assert await scope.in_scope_provider_ids(db, providers) == ["local--1"]


async def test_provider_config_status_shape():
    status = ProviderConfigStatus(
        provider_id="local--1", enabled=True, updated_at="2026-10-13T00:00:00.000000Z"
    )
    assert status.model_dump() == {
        "provider_id": "local--1",
        "enabled": True,
        "updated_at": "2026-10-13T00:00:00.000000Z",
    }
