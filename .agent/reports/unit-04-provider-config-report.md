# Phase report — unit-04-provider-config

UNIT 04 (provider-config): COMPLETE

## GO/NO-GO CHECK

- What it was: the unit's MA-API verification — confirm the MA behaviour
  this unit relies on (the `providers` command with a `provider_type`
  filter, `music/search` with a `providers` list argument, and the
  ProviderInstance fields `instance_id`/`type`/`available`) against the
  music-assistant docs, per the AGENTS.md fixtures-drift trap.
- Did you run it: YES
- What you observed: unit 04 introduces **no new MA command or argument**
  — every MA call it makes is exactly what unit 03 verified from the
  MA 2.10.6 source and pinned in invariant 18 (`providers` with optional
  `provider_type`; `music/search` with the `providers` list arg;
  browse/preview untouched by this unit). docs-mcp `music-assistant`
  search returns only provider catalogue pages, not the command-API
  reference (the same indexing gap unit 03 hit and worked around by
  reading the MA source) — so no new MA claim needed verification; the
  fixtures this unit adds (a fifth music provider `qobuz--q` in
  `tests/ma_fixtures.py`) reuse the exact ProviderInstance shape the
  existing fixtures already pin. The one new external surface is the HA
  app options block in `app/config.yaml`, which was verified against the
  HA developer docs (docs-mcp `home-assistant`, "Options / Schema"
  section): `options` = dict of defaults, `schema` = dict of types
  (`str`, `password`, ...), and options are injected into the app's
  environment under their names — which is why the options are named
  exactly the env vars the backend reads.

## OBSERVED — actions you took and results you saw

Scope service (step 1, commit `4bc32c1`; worktree-verified at that
commit: 87 passed, ruff clean, 33 files formatted):

- `test_reconcile_seeds_only_given_ids_as_enabled` → `reconcile({"spotify--s",
  "local--1"})` → exactly two `provider_config` rows, both enabled,
  `updated_at` UTC-ISO-Z — criterion 1 (persistence layer).
- `test_reconcile_preserves_user_flags_and_drops_removed` → after
  disabling local, reconcile against `{local, qobuz}` → qobuz seeded
  enabled, the spotify row dropped, local's disabled flag preserved —
  criterion 4 (churn).
- `test_reconcile_empty_set_clears_table` → reconcile against the empty
  active set → table empty (a MA reporting zero active music providers
  can never leave stale scope rows).
- `test_set_enabled_upserts_and_missing_row_defaults_in_scope` → no row
  ⇒ in scope (US-01 default); upsert flips the flag both ways —
  criterion 2/3 (predicate).
- `test_in_scope_provider_ids_filters_on_active_and_enabled` → the
  search universe = active ∩ in-scope: an active-but-disabled provider
  and an inactive provider are both excluded.

API surface (step 2, commit `0a90cff`; gates green at that commit):

- `test_first_start_seeds_all_active_providers_as_enabled` → fresh DB,
  app start, `POST /api/providers/refresh` → exactly `[local--1,
  spotify--s]`, all enabled (inactive tidal and non-music chromecast not
  tracked) — criterion 1 over HTTP.
- `test_disable_provider_excludes_it_from_browse_and_search` →
  `PUT /api/providers/spotify--s/config {"enabled": false}` → 200;
  `GET /api/providers` marks it `in_scope: false` (local stays true);
  browse of spotify → **404** `{"error": {"type":
  "provider_disabled", ...}}`; browse of local still 200; unfiltered
  search returns only `{local--1}` results and the recorded MA call was
  `music/search` with `args.providers == ["local--1"]`; explicit
  `provider=spotify--s` search → 404 `provider_disabled` — criterion 2.
- `test_enable_provider_reincludes_it` → `PUT ... {"enabled": true}` →
  `in_scope: true`, browse 200, unfiltered search spans both providers
  and MA receives `providers == ["local--1", "spotify--s"]` — criterion
  3.
- `test_new_provider_is_seeded_enabled_on_startup_reconcile` → restart
  the app on the same DB with the mocked provider list extended by
  `qobuz--q` → rows `[local, qobuz, spotify]`, qobuz `enabled: true`
  and `in_scope: true` — criterion 4 (startup reconcile).
- `test_new_provider_is_seeded_enabled_on_manual_refresh` → swapped the
  mocked provider list mid-run + `POST /api/providers/refresh` → qobuz
  seeded enabled — criterion 4 (manual refresh endpoint).
- `test_removed_provider_row_is_dropped_on_reconcile` → mocked list
  shrunk to local only + refresh → rows `[(local--1, enabled)]`; the
  disabled spotify row is gone.
- `test_config_survives_app_restart` → disable spotify, full app
  restart on the same DB file → `in_scope: false` persists, browse
  404s persist, unfiltered search stays local-only — criterion 5.
- `test_search_returns_nothing_when_no_providers_in_scope` → all active
  providers disabled → unfiltered search 200 `[]` with **no**
  `music/search` MA call recorded.
- `test_scope_endpoints_work_while_ma_is_down` → MA unreachable at
  start: the app still starts (`/api/health` `{"status": "ok", "db":
  "ok"}`), `GET /api/providers` → 503, `PUT .../config` → 200 (scope is
  local state), browse of the default-in-scope local → 503 (it reaches
  MA and fails there), `POST /api/providers/refresh` → 503 (not 500).
- Unit-03 tests updated to pin the new contract: `test_api_list_providers`
  now asserts `in_scope: true` in the `/api/providers` shape;
  `test_api_search_combined_and_filtered` now asserts the unfiltered
  search sends `providers == [local--1, spotify--s]` to MA (and the
  filtered one `[spotify--s]`); `test_api_browse_provider_top_level` /
  `test_api_stream_url` assert on the **last** recorded MA request
  because the startup reconcile issues a leading `providers` call.

## NOT VERIFIED — implemented but not exercised, and why

- `docker build` / `docker compose up` and the HA app options UI:
  manual (human) verification per the tests-only device policy
  (2026-10-12); the `options`/`schema` block is declarative packaging
  metadata that no test exercises.
- The image entrypoint running under a real Supervisor (`docker build` /
  `docker compose up` / app install executing the entrypoint CMD): manual
  (human) verification per the tests-only device policy (2026-10-12).
  CORRECTED in review round 1 (F1): the HA developer docs do **not**
  document Supervisor auto-injection of options into the environment —
  the app now consumes `/data/options.json` itself (`app/ha_options.py`,
  invariant 20); the pure bridge logic is covered by
  `tests/test_ha_options.py` and the CMD form by
  `tests/test_app_packaging.py`. The plain env path (invariants 15/18)
  remains the fallback.
- A real Music Assistant instance: every MA response in this run is
  fixture data shaped against the MA 2.10.6 source (invariant 18); no
  live MA was contacted. Fixture drift is the residual risk; the exact
  commands/args are asserted in the tests so drift fails loudly.
- MA search behaviour when some listed providers are down: the API only
  ever passes **active** provider ids (universe = active ∩ in-scope), so
  the API cannot produce that request shape.
- The Ingress UI (intent 4) calling `PUT /api/providers/{id}/config`:
  the endpoint contract is tested over HTTP; the UI does not exist yet.

## DEVIATIONS — anything not done as the unit specified

- The unit names the app-level setting "DATA_DIR"; the env var in use is
  `SONDUIT_DATA_DIR` (invariant 15, already set by the Dockerfile) — the
  HA app options are named exactly the env vars the backend reads
  (`MA_BASE_URL`, `MA_ACCESS_TOKEN`, `SONDUIT_DATA_DIR`) so the
  documented options→env mechanism lands on the existing config, no new
  env var name introduced. `MA_STREAM_BASE_URL` (unit 03) is also
  documented in `app/long_description.md` as the optional fourth.
- `client.search` changed from `provider: str | None` to
  `providers: list[str] | None`: the unit-04 search universe needs
  multiple providers. The MA wire shape (`args["providers"]` list) is
  unchanged and the API keeps its single `provider` query param; the one
  unit-03 test call site was updated.
- `GET /api/providers` response gained `in_scope: bool` (unit: "marks
  out-of-scope entries as disabled" — `active` already carries MA's
  availability, so the user's scope choice needed its own flag).
- Out-of-scope browse/search targets get a structured **404**
  (`provider_disabled`), not 403: a disabled provider is treated as
  absent to catalog consumers; the UI already sees it listed as
  disabled via `in_scope`.
- MockMA's `music/search` now filters results by the `providers` arg,
  mirroring MA — without that, API-level scope filtering was
  unobservable (the mock previously ignored the arg).
- `test_ma_api.py` request-recording assertions read the last recorded
  request instead of `[0]`: the startup reconcile issues a leading
  `providers` command before the endpoint's own call.

## GATES

`uv run pytest -q` (verbatim tail, final tree):

```
........................                                                 [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/fastapi/testclient.py:1
  /Users/oblivious/Documents/sonduit/backend/.venv/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture/warnings.html
96 passed, 1 warning in 0.53s
```

`uv run ruff check .` (verbatim tail):

```
All checks passed!
```

`uv run ruff format --check .` (verbatim tail):

```
34 files already formatted
```

## UNKNOWN — behaviour you could not explain

- none. (The single pytest warning is the pre-existing starlette
  TestClient deprecation inside `fastapi/testclient.py`, unchanged from
  U1–U3.)

## ASSUMPTIONS

- "A manual refresh endpoint" → `POST /api/providers/refresh` (the unit
  does not name a method/path); it returns the reconciled
  `provider_config` rows.
- Reconcile **deletes** `provider_config` rows for providers that are
  no longer active in MA (the unit says added/removed providers
  "reconcile"; deletion is the symmetric removal, keeping the table
  exactly the active music provider set).
- Unfiltered search is restricted to the active in-scope providers
  (US-01 "searchable catalog scope"), not only the `provider`-filtered
  path.
- `PUT /api/providers/{id}/config` is an upsert (no 404 for unknown
  provider ids): scope is local state and must work before the first
  reconcile and while MA is unreachable; the UI only lists real
  providers anyway.
- HA app options use the env-var names as option names so the
  options→environment mechanism lands on exactly what the backend reads.
- Schema version bumped to 2 (new table); migrate() remains
  run-all-statements idempotent DDL, so pre-existing dev DBs pick up
  `provider_config` on next start with no data migration.

## BLOCKERS

- none new. B1 (ingress source-IP filtering) and B2 (queue-flow
  stream URLs) remain open and untouched.

## Commits (all pushed)

- `4bc32c1` feat(db): provider scope persistence for US-01
  (worktree-verified at that commit: 87 passed, ruff clean)
- `0a90cff` feat(api): enforce provider scope across browse/search +
  config endpoints (gates green at that commit: 96 passed, ruff clean)
- `c4a1ac6` docs(app): long_description documenting the app's
  environment config
- `6d67705` feat(app): expose MA base URL, access token, data dir as HA
  app options

No dependency change: `backend/pyproject.toml` and `uv.lock` untouched.

## Review round 1

- FINDING F1 (major, fact — "options are injected into the app's
  environment under its name" in `app/config.yaml:22-25` and
  `app/long_description.md:18-19`, with no consumer in the repo):
  **fixed** (commit `20ae289`). Implemented the bridge the HA developer
  docs actually document (developers.home-assistant.io/docs/apps/
  configuration, "App script": "/data/options.json contains the user
  configuration... You can use Bashio to parse this data"; tutorial
  "Bonus: Working with app options": the app's own run script consumes
  the file) rather than the claimed Supervisor-side auto-injection.
  New `backend/app/ha_options.py`: `apply_options_file()` (pure — only
  non-blank string option values are exported to the environment under
  their own name; an absent or malformed file, a non-object payload, and
  empty/blank/non-string values leave the environment untouched) plus a
  `main()` entrypoint that applies `/data/options.json` to `os.environ`
  (logs option names only — the token value is never logged) and
  `execv`s uvicorn in the exact form the image was verified with
  (unit 01: `uvicorn app.main:create_app --factory --host 0.0.0.0
  --port 8099`). `app/Dockerfile` CMD is now
  `["uv", "run", "--frozen", "python", "-m", "app.ha_options"]`
  (HEALTHCHECK, EXPOSE, and the `sonduit` non-root USER untouched);
  both doc claims now describe the actual mechanism. Packaging pins
  added so a CMD "simplification" cannot silently drop the consumer:
  `test_dockerfile_cmd_runs_the_options_bridge_entrypoint` and
  `test_entrypoint_execs_the_verified_uvicorn_form`
  (`tests/test_app_packaging.py`). Invariant 20 records the mechanism
  and the WHY. Dev-host behaviour is unchanged: no `/data/options.json`
  → no-op → plain env vars (invariants 15/18). Container verification
  of the new CMD remains manual (tests-only policy); the bridge logic
  and the exec chain are observed below.
- GATES re-run tails (final tree at `20ae289`):
  - `uv run pytest -q`:
    ```
    ..................................                                       [100%]
    =============================== warnings summary ===============================
    .venv/lib/python3.12/site-packages/fastapi/testclient.py:1
      /Users/oblivious/Documents/sonduit/backend/.venv/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
        from starlette.testclient import TestClient as TestClient  # noqa

    -- Docs: https://docs.pytest.org/en/stable/how-to/capture/warnings.html
    106 passed, 1 warning in 0.55s
    ```
  - `uv run ruff check .`:
    ```
    All checks passed!
    ```
  - `uv run ruff format --check .`:
    ```
    36 files already formatted
    ```
  (The single pytest warning is the pre-existing starlette TestClient
  deprecation, unchanged from U1–U4.)
- OBSERVED additions (behaviour changed — the image entrypoint is new):
  - `test_missing_options_file_leaves_environment_untouched` → options
    file absent (the dev-host shape: the host has no `/data`) → applied
    mapping `{}` and the environment byte-identical — the bridge is a
    no-op without `/data/options.json`.
  - `test_non_blank_options_override_existing_environment` → file with
    `MA_BASE_URL`/`MA_ACCESS_TOKEN`/`SONDUIT_DATA_DIR` → all three
    exported under their own names and the pre-set `MA_BASE_URL` env
    value overridden — the finding's failure scenario (options UI sets
    `MA_BASE_URL`/token → backend actually sees it) is closed.
  - `test_empty_option_leaves_existing_environment_untouched` +
    `test_blank_option_leaves_existing_environment_untouched` → `""`
    and `"   "` option values → the existing env value is preserved
    (clearing an option in the UI falls back to the env default).
  - `test_non_string_option_values_are_skipped` → a numeric option
    value is not coerced onto the environment; the string sibling is
    still applied.
  - `test_malformed_json_leaves_environment_untouched` +
    `test_non_object_json_leaves_environment_untouched` → `"not json {"`
    and a top-level JSON array → no exception, environment untouched
    (a corrupt options file never blocks app start — unit 03
    criterion 6 shape).
  - `test_main_applies_options_then_execs_the_verified_uvicorn_form` →
    `main(tmp options file)` applies the file to `os.environ` and calls
    `execv(sys.executable, [sys.executable, "-m", "uvicorn",
    "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port",
    "8099"])` — the unit-01-verified form, unchanged.
  - Live host run of the new CMD form (`SONDUIT_DATA_DIR=<tmpdir> uv
    run --frozen python -m app.ha_options`, dev host has no `/data`):
    the entrypoint exec'd uvicorn; `GET /api/health` →
    `{"status":"ok","db":"ok"}` on both the bare and the
    `X-Ingress-Path: /sonduit`-prefixed path (invariants 10/14 still
    hold under the new entrypoint); the startup log shows the expected
    `provider scope reconcile failed at startup: could not reach MA`
    (no live MA on the dev host) with the app still serving.
  - `test_dockerfile_cmd_runs_the_options_bridge_entrypoint` → the
    Dockerfile CMD parses to exactly
    `["uv", "run", "--frozen", "python", "-m", "app.ha_options"]`;
    `test_entrypoint_execs_the_verified_uvicorn_form` →
    `UVICORN_ARGS` equals the unit-01-verified uvicorn form.
