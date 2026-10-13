# Phase report — unit-01-ha-app-scaffold

UNIT 01 (ha-app-scaffold): COMPLETE

## GO/NO-GO CHECK

- What it was: `docker compose up` builds the image and the app process stays
  up; logs show startup (unit-01 completion criterion 2).
- Did you run it: NO
- What you observed: n/a — excluded from this unattended run by the tests-only
  device policy (2026-10-12, pipeline adaptation 1); listed in NOT VERIFIED.
  The criterion is not the point of the task: the scaffold's behaviour is
  observed through the pytest suite and a live uvicorn run, and the exact
  Dockerfile CMD form (`uvicorn app.main:create_app --factory`) was verified
  directly on the host. The image build is therefore a packaging check left
  for the human, not a behaviour check.

## OBSERVED — actions you took and results you saw

- `test_health_returns_ok_with_db_unavailable` (TestClient `GET /api/health`)
  → 200, body exactly `{"status": "ok", "db": "unavailable"}`.
- `test_api_under_ingress_prefix_is_served` (TestClient
  `GET /api/sonduit/api/health` with `X-Ingress-Path: /api/sonduit`) → 200,
  same body — the unit's ingress criterion, verified by test.
- `test_api_without_header_is_served_at_bare_path` (TestClient
  `GET /api/health`, no header) → 200 (dev-direct shape).
- `test_static_panel_under_ingress_prefix_is_served` (TestClient
  `GET /api/sonduit/` with header) → 200, `text/html`, body contains
  "Sonduit" — static assets served under the prefix.
- `test_static_panel_at_bare_root_is_served` (TestClient `GET /`) → 200, body
  contains "Sonduit".
- `test_ingress_prefix_is_segment_aware` (TestClient
  `GET /api/sonduit-extra/api/health` with header `/api/sonduit`) → 404 —
  prefix matching is segment-aware, no over-stripping. Known-absent check,
  run alongside the known-present 200s above (harness sanity per the
  verification protocol).
- `test_header_without_leading_slash_is_normalized` (header value
  `api/sonduit`) → 200 — normalization path exercised.
- Live server in the Dockerfile's exact CMD form (`uv run uvicorn
  app.main:create_app --factory --host 127.0.0.1 --port 8199`, host run, no
  container) → `curl /api/health` → `HTTP 200 {"status":"ok","db":"unavailable"}`;
  `curl -H 'X-Ingress-Path: /api/sonduit' /api/sonduit/api/health` → HTTP 200
  same body; `curl -H 'X-Ingress-Path: /api/sonduit' /api/sonduit/` →
  `HTTP 200 text/html; charset=utf-8`.
- `uv lock` (clean tree, no prior lock) → "Resolved 27 packages";
  `uv sync --frozen` → installed the locked set (fastapi/starlette 1.7.0,
  pytest 9.1.1, pytest-asyncio 1.4.0, ruff 0.17.0, sonduit 1.0.0 editable).
  Criterion "uv sync succeeds from a clean checkout; uv.lock present" met;
  `uv.lock` committed in 5e7faeb.
- Parsed `app/config.yaml` and `docker-compose.yml` (`uv run --with pyyaml`,
  ephemeral env, no project dependency added) → valid YAML; asserted required
  keys (`name`, `version`, `slug`, `description`, `arch`) present,
  `ingress: true`, `homeassistant_api: true`, `startup: services`,
  `watchdog: http://[HOST]:[PORT:8099]/api/health`,
  `map: [{type: data, path: /data}]`, `arch: [amd64, aarch64]`,
  compose build context `.` / dockerfile `app/Dockerfile`.
- Inspection of `app/config.yaml` against the HA app schema in docs-mcp
  (`home-assistant-apps`, developers.home-assistant.io/docs/apps/configuration):
  every key used exists in the documented schema; all five required keys
  present; `version` "1.0.0" matches the image-tag convention for
  `image: ghcr.io/jptrsn/sonduit`; watchdog uses the documented
  `[HOST]`/`[PORT:nnnn]` form; the docs state "the data directory is always
  mapped and writable", so `map: [data]` is the correct writable-data-dir
  entry; `ingress_port: 8099` equals the documented default (set explicitly
  because the unit names 8099).
- Ingress semantics checked against docs-mcp (`home-assistant-apps`
  presentation → Ingress): the gateway adds `X-Ingress-Path` and the header
  "may be filtered to obtain the base URL"; the docs do not state whether
  the proxied path is rewritten. The dual-shape serving design (bare path +
  prefix with header) satisfies the unit's criterion under either proxy
  behaviour; recorded as invariant 14.

## NOT VERIFIED — implemented but not exercised, and why

- `docker build` / `docker compose up` (image build, container startup,
  Dockerfile `HEALTHCHECK`, non-root `/data` write under a real Supervisor
  mount): manual (human) verification per the tests-only device policy
  (2026-10-12). The image was not built in this run; the exact CMD form was
  verified on the host (see OBSERVED), which de-risks the image but the
  image itself is unexercised.
- Supervisor watchdog polling the real app: requires a Supervisor; the URL
  shape was verified against the docs only.
- Real HA Ingress proxy behaviour (production request shape with the header
  set and no prefix in the path): both shapes are covered by tests, but the
  proxy itself is unexercised.

## DEVIATIONS — anything not done as the unit specified

- None. The compose criterion was not *run* — it is excluded by this run's
  device policy and sits in NOT VERIFIED, which the unit spec itself
  annotates ("Manual (human) verification — excluded from unattended runs").

## GATES

`uv run pytest -q` (verbatim tail):

```
.......                                                                  [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/fastapi/testclient.py:1
  /Users/oblivious/Documents/sonduit/backend/.venv/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture/warnings.html
7 passed, 1 warning in 0.02s
```

`uv run ruff check .` (verbatim tail):

```
All checks passed!
```

`uv run ruff format --check .` (verbatim tail):

```
7 files already formatted
```

## UNKNOWN — behaviour you could not explain

- none. (The pytest warning above is a third-party deprecation inside
  `fastapi/testclient.py` — httpx vs `httpx2` in starlette 1.7.0's
  TestClient import; it is not emitted by sonduit code and does not affect
  gate exit codes.)

## ASSUMPTIONS

- HA's Ingress proxy forwards production requests *without* the ingress
  prefix (docs do not document path rewriting). The app serves both the
  bare path and the prefixed path when the header is present, so the
  criterion holds under either behaviour. Recorded as invariant 14.
- `map: [data, path: /data]` is the unit's "writable `data` dir": docs state
  the `data` type is always mapped writable, default in-container path is
  `/` (must not be root), and `/data` is the app's documented persistent
  storage dir.
- `ingress_port: 8099` is set explicitly although it equals the schema
  default, because the unit names 8099 as the ingress port.
- The Python package lives in `backend/app/` (so invariant 8's `app/ma/`
  client module lands at `backend/app/ma/` in unit-03), distinct from the
  repo-root `app/` directory which holds HA packaging (config.yaml +
  Dockerfile) per the unit spec.
- `static/index.html` is a placeholder with no asset references so "serve
  static assets under the prefix" is testable before the ingress-ui intent;
  real asset URL rewriting is that intent's job.
- No source-IP restriction on 8099 (HA docs require allowlist-only
  172.30.32.2 for ingress apps): the unit spec does not call for it and it
  would break the dev/curl/compose loop; raised as blocker B1 with a
  disposition for a pre-submission security pass.
- The starlette TestClient deprecation warning (httpx2) is a library-internal
  notice; no sonduit action taken in U1.

## Review round 1

- FINDING F1 (major · fact — `app/Dockerfile:12`: no `.dockerignore`; a
  build host that has run `uv sync` ships `backend/.venv` (48 MB, host
  interpreter symlinks), `backend/tests/`, and tool caches into the image,
  overwriting the venv `uv sync --frozen --no-dev` created in-image):
  fixed (commit `fc8d80f`). Added repo-root `.dockerignore` (the compose
  build context): `.venv` + `backend/.venv`, `**/__pycache__/`,
  `**/.ruff_cache/`, `**/.pytest_cache/`, `backend/tests/`, plus
  `.git`, `.agent`, `.ai-dlc`, `docker-compose.yml` — everything the
  Dockerfile does not reference. `test_dockerignore_keeps_dev_host_state_out_of_the_build_context`
  pins the required entries so a future "tidy-up" cannot re-open the leak.
  `docker build` itself remains NOT VERIFIED (tests-only policy); the
  patterns were verified by inspection against the context layout (only
  `backend/pyproject.toml`, `backend/uv.lock`, and `backend/` are
  referenced by the Dockerfile).
- FINDING F2 (major · fact — `app/Dockerfile`: no `io.hass.*` labels; the
  HA app docs ("App Dockerfile", home-assistant-apps in docs-mcp) require
  `io.hass.version` / `io.hass.type="app"` / `io.hass.arch` on the
  Dockerfile when not built by the HA builder actions, and this repo has
  no builder actions — `ci.yaml` runs gates only — while the image's
  stated consumption is the Supervisor): fixed (commit `fc8d80f`). Added
  `ARG BUILD_VERSION=1.0.0` +
  `LABEL io.hass.version="$BUILD_VERSION" io.hass.type="app"
  io.hass.arch="aarch64|amd64"`. Deliberate deviation from the finding's
  suggested `ARG APP_VERSION`: the docs' build-args table names
  `BUILD_VERSION` as the arg the builder passes (read from
  `config.yaml`), so when a publish pipeline lands the label tracks the
  config version automatically; for manual builds the `1.0.0` default
  matches `app/config.yaml` `version`, as the docs require (config
  version must match the image tag). `test_dockerfile_carries_io_hass_labels`
  and `test_dockerfile_version_label_matches_config_version` pin the
  labels and the version agreement.
- GATES re-run tails:

  `uv run pytest -q`:

  ```
  ..........                                                               [100%]
  =============================== warnings summary ===============================
  .venv/lib/python3.12/site-packages/fastapi/testclient.py:1
    /Users/oblivious/Documents/sonduit/backend/.venv/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
      from starlette.testclient import TestClient as TestClient  # noqa

  -- Docs: https://docs.pytest.org/en/stable/how-to/capture/warnings.html
  10 passed, 1 warning in 0.03s
  ```

  `uv run ruff check .`:

  ```
  All checks passed!
  ```

  `uv run ruff format --check .`:

  ```
  8 files already formatted
  ```

- OBSERVED additions (behaviour changed: image packaging, pinned by tests):
  - `test_dockerfile_carries_io_hass_labels` (parses `app/Dockerfile` LABEL
    instructions) → `io.hass.type == "app"`, `io.hass.arch` covers
    `amd64` + `aarch64`, `io.hass.version` present → passed.
  - `test_dockerfile_version_label_matches_config_version` (resolves the
    label's `$BUILD_VERSION` reference to the `ARG` default and compares
    against `app/config.yaml` `version`) → `"1.0.0" == "1.0.0"` → passed.
  - `test_dockerignore_keeps_dev_host_state_out_of_the_build_context`
    (parses repo-root `.dockerignore` entries) → all required entries
    (`.venv`, `backend/.venv`, `**/__pycache__/`, `**/.ruff_cache/`,
    `**/.pytest_cache/`, `backend/tests/`) present → passed.
