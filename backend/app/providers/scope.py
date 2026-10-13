"""Provider scope: which MA music providers sonduit pulls from (US-01).

The scope is user-configurable per install and enforced across browse and
search (unit 04):

- ``provider_config`` holds one row per tracked provider
  (provider_id, enabled, updated_at).
- ``reconcile`` makes the table match the set of *active* MA music
  providers: newly-active providers are added as enabled, rows for
  providers that are no longer active are removed, and user
  enable/disable choices on surviving rows are preserved. It runs at app
  start and on ``POST /api/providers/refresh``.
- A provider with no row is in scope: the default is all active providers
  (US-01). This covers the window before the first successful reconcile
  (e.g. first start while MA is unreachable).

Raw SQL (invariant 5); write paths use explicit transactions
(invariant 17); updated_at is stamped by ``now_utc()`` (invariant 16).
"""

from pydantic import BaseModel

from app.db.database import Database, now_utc
from app.ma.client import MusicAssistantClient
from app.ma.models import ProviderInfo


class ProviderDisabledError(Exception):
    """A browse/search was targeted at a provider that is out of scope."""

    def __init__(self, provider_id: str) -> None:
        super().__init__(f"provider {provider_id!r} is out of scope (disabled)")
        self.provider_id = provider_id


class ProviderConfigStatus(BaseModel):
    """One row of provider_config as the API reports it."""

    provider_id: str
    enabled: bool
    updated_at: str


class ProviderScopeInfo(ProviderInfo):
    """GET /api/providers entry: MA provider info plus the install's scope."""

    in_scope: bool = True


async def get_enabled(db: Database, provider_id: str) -> bool | None:
    """The user's enabled flag for a provider, or None when unconfigured."""
    value = await db.scalar(
        "SELECT enabled FROM provider_config WHERE provider_id = ?", (provider_id,)
    )
    return None if value is None else bool(value)


def in_scope(enabled: bool | None) -> bool:
    """A provider is in scope unless the user explicitly disabled it (US-01)."""
    return enabled is not False


async def is_in_scope(db: Database, provider_id: str) -> bool:
    """Whether a provider is currently in scope for this install."""
    return in_scope(await get_enabled(db, provider_id))


async def set_enabled(db: Database, provider_id: str, enabled: bool) -> dict:
    """Upsert the user's enabled flag; returns the stored row.

    Scope is local state: this works before the first successful reconcile
    and while MA is unreachable.
    """
    async with db.transaction():
        await db.execute(
            "INSERT INTO provider_config (provider_id, enabled, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT (provider_id) DO UPDATE SET enabled = excluded.enabled,"
            " updated_at = excluded.updated_at",
            (provider_id, 1 if enabled else 0, now_utc()),
        )
    row = await db.query(
        "SELECT provider_id, enabled, updated_at FROM provider_config WHERE provider_id = ?",
        (provider_id,),
    )
    return row[0]


async def list_config(db: Database) -> list[dict]:
    """All provider_config rows, ordered by provider_id."""
    return await db.query(
        "SELECT provider_id, enabled, updated_at FROM provider_config ORDER BY provider_id"
    )


async def reconcile(db: Database, active_provider_ids: set[str]) -> list[dict]:
    """Make provider_config match the set of active MA music providers.

    Newly-active providers are added as enabled; rows for providers that
    are no longer active are removed; user flags on surviving rows are
    kept. Returns the resulting rows.
    """
    async with db.transaction():
        if active_provider_ids:
            placeholders = ", ".join("?" for _ in active_provider_ids)
            await db.execute(
                f"DELETE FROM provider_config WHERE provider_id NOT IN ({placeholders})",
                tuple(active_provider_ids),
            )
            for provider_id in sorted(active_provider_ids):
                await db.execute(
                    "INSERT OR IGNORE INTO provider_config (provider_id, enabled, updated_at)"
                    " VALUES (?, 1, ?)",
                    (provider_id, now_utc()),
                )
        else:
            await db.execute("DELETE FROM provider_config")
    return await list_config(db)


async def reconcile_with_ma(db: Database, ma: MusicAssistantClient) -> list[dict]:
    """Reconcile against the live MA provider list (music, active only).

    Raises MAError when MA cannot be reached; the caller (app startup)
    decides how to degrade.
    """
    providers = await ma.list_providers(provider_type="music")
    return await reconcile(db, {p.provider_id for p in providers if p.active})


async def in_scope_provider_ids(db: Database, providers: list[ProviderInfo]) -> list[str]:
    """The active, in-scope provider ids, in the given order.

    This is the universe an unfiltered search spans (unit 04: browse/search
    only serve in-scope providers).
    """
    flags = {row["provider_id"]: bool(row["enabled"]) for row in await list_config(db)}
    return [
        provider.provider_id
        for provider in providers
        if provider.active and flags.get(provider.provider_id, True)
    ]
