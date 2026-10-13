---
status: completed
workflow: default
depends_on: [unit-03-ma-provider-client]
discipline: backend
---

# Unit 04: Provider Scope Configuration

Let the user define which MA providers sonduit pulls from (US-01): default to
all active providers, configurable per install, enforced across browse/search
and (later) playback.

## Scope

- Persist scope in SQLite (`provider_config` table: `provider_id`, `enabled`,
  `updated_at`) — seeded from `list_providers()` on first run (all active
  enabled); MA providers added/removed over time reconcile on app start and on
  a manual refresh endpoint.
- App-level config (HA app options / env): `MA_BASE_URL`, `MA_ACCESS_TOKEN`,
  `DATA_DIR` — read with sane defaults, documented in `app/long_description.md`.
- Filtering in the API layer: browse/search endpoints accept `provider` and
  only serve in-scope providers; `GET /api/providers` marks out-of-scope
  entries as disabled.
- `PUT /api/providers/{id}/config` (enable/disable) — the Ingress UI (intent 4)
  will call this.

## Completion Criteria

- [ ] First start seeds all active MA providers as enabled (mocked MA, fresh DB).
- [ ] Disabling a provider excludes it from browse/search results (test).
- [ ] Enabling a previously disabled provider re-includes it (test).
- [ ] New MA provider appearing later is auto-seeded as enabled on reconcile
      (mocked provider list change, test).
- [ ] Config survives app restart (SQLite persistence test).
- [ ] Quality gates pass: pytest, ruff check, ruff format.
