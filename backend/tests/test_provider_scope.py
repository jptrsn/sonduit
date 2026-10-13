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

from app.providers import scope
from app.providers.scope import ProviderConfigStatus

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
