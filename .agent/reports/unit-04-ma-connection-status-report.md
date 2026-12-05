# Phase report — unit-04 `ma-connection-status` (app-distribution, 2026-12-05)

UNIT 04 (app-distribution: MA Connection Truth — Status Endpoint + SPA Warning,
Grounded Docs): COMPLETE

Issue #76. Spec: `.ai-dlc/app-distribution/unit-04-ma-connection-status.md`
(intent `.ai-dlc/app-distribution/intent.md`, F1-F5 + D3 + D4 + the non-goals).
Discipline: **full-stack** (both halves, one PR — the SPA warning is untestable
without the route, the route is invisible without the warning). Base `develop` @
`a13f4da`.

GO/NO-GO CHECK
  What it was: the unit's frozen contract — (a) a `GET /api/ma/status` route in
  `backend/app/api/` returning `{"token_present": bool, "token_source":
  Literal["option","signin","none"], "base_url": str, "stream_base_url":
  str | None}` from `MAConfig` (never a token value, no `extra` field, no MA
  call); (b) a Status view with a "Status" drawer item at `#/status` and the
  Alert `severity="warning"` with the EXACT copy
  `Music Assistant is not connected — set MA_ACCESS_TOKEN (MA Settings →
  Profile → Long-lived access token)` plus a link to `docs/ma-auth.md`, rendered
  when `token_source == "none"`, kept in its own component file so U05 changes
  one file; (c) the grounded `docs/ma-auth.md` (what sonduit will use / the two
  ways to provide a token / why an app needs a token at all, with the primary
  sources) and a `docs/ha-bridge.md` `ma_error` troubleshooting pointer; (d) the
  test matrix — token-set/token-empty arms, `MA_BASE_URL` +
  `MA_STREAM_BASE_URL` resolution, both ingress shapes, and NO live MA.
  Did you run it:        YES — every new file was written test-first and each
  harness was re-run after every edit (AGENTS.md rule 5).
  What you observed: `tests/test_ma_status_api.py` was written FIRST and ran red
  with `assert ma_status_route() is not None` / `2 failed`;
  `tests/test_ma_status_docs_auth.py` ran red on every test with
  `AssertionError: /home/openhands/ws76/docs/ma-auth.md is missing — the docs are
  part of this unit's contract`; `StatusView.test.tsx` + the `api.test.ts` + `App.test.tsx`
  additions ran red with `Unable to find an accessible element with the role
  "link" and name "Status"` and `Unable to find element with test id
  ma-status-card`; `e2e/ma-status.spec.ts` ran red on
  `expect(locator).toBeVisible() failed / element(s) not found` for the drawer
  link. After implementing, all four are green (tails in GATES). Mutation
  harnesses (in /tmp, not committed) proved the harnesses can see drift: flipping
  the render gate to `token_source !== 'none'` turned **5** vitest assertions red;
  deleting the `HA_ANNOUNCE_INTERVAL` citation element turned the F1 parametrised
  docs assertion red; removing the pointer from the `ma_error` row turned
  `test_the_ha_bridge_ma_error_row_points_here` red; repointing the Alert's href
  turned `test_the_spa_alert_links_this_page` red; retyping the route path to
  `/ma/status-typo` turned **both** e2e tests red. Tree restored byte-identical
  and green after each mutation.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - Wrote `backend/tests/test_ma_status_api.py` first; `uv run pytest
    tests/test_ma_status_api.py -q` → `2 failed, 16 passed` (the two
    response-model/arms red on the missing route). Implemented the route →
    `18 passed`.
  - Read the frozen response model THROUGH FastAPI rather than trusting the
    module: pinned the `parameters` schema of the `response_model` against the
    four spec field names, and pinned `model_config["extra"] == "forbid"` — so
    an added field (the temptation is a `stream_port`) goes red here, not in
    U05. Also pinned the `Literal` set: the type carries the reserved
    `'signin'` U05 activates, and a `cast()` of it inside the handler stays
    lint-safe, so the U04-only emission set (`{"option","none"}`) is pinned at
    the runtime boundary instead (response body + handler-source scan) —
    deliberately NOT a source regex over the whole module, because the module's
    own docstring legitimately names `signin`.
  - Pinned the frozen copy by the handler's RETURN, not a grep: the route body
    is re-emitted from the real route and matched byte-for-byte
    (`sorted(json.loads(content)) == sorted(expected)`) plus a full
    `model_dump()` equality on both arms.
  - Pinned "the route never touches MA" three ways: a `MockMA()` with
    `commands`/`http_calls` empty after the call, an `httpx.AsyncClient.request`
    tripwire that fails on ANY outbound request while the route runs (so a
    `verify_with_client()` smuggled in through a helper is caught), and an
    `ast` scan of the handler's own source + the module's imports for
    `app.ma.client` / `httpx`.
  - `MAConfig` arms: `token_present` is `bool` for each of `""`, `"   "`,
    `" x "`, `"real-token"` (`is True`/`is False`, never truthiness);
    `base_url`/`stream_base_url` are read at CALL time with the env monkeypatched
    (never a cached `get_settings()`); `MA_BASE_URL=http://ha:2291` →
    `stream_base_url == "http://ha:2293"` (port + 2, invariant 18),
    `MA_STREAM_BASE_URL` overrides, and a portless URL yields `None` — not `""`,
    not a fabricated URL.
  - `docs/ma-auth.md` written AFTER the facts were verified against primary
    sources, not paraphrased from the intent: read the actual files at pinned
    refs — `home-assistant/supervisor/2026.11.0 supervisor/api/discovery.py`
    (`list_discovery` decorated `@require_home_assistant`) and
    `api/utils.py::require_home_assistant` (`raise HTTPUnauthorized` unless
    `request[REQUEST_FROM] == coresys.homeassistant`), `music-assistant/server
    2.10.13 controllers/discovery/controller.py::_announce_to_homeassistant`
    (POST `http://supervisor/discovery`, config
    `{host, port: INGRESS_SERVER_PORT, auth_token}`, `HA_ANNOUNCE_INTERVAL =
    86400`), `controllers/webserver/helpers/auth_middleware.py::get_authenticated_user`
    (Bearer → `authenticate_with_token`; `homeassistant_system` refused unless
    `is_request_from_ingress`; ingress additionally `HASSIO_SUPERVISOR_IP =
    172.30.32.2`), `home-assistant/core 2026.11.3 config_entries.py::as_json_fragment`
    (the projection omits `data` entirely), `music-assistant/client 1.8.1
    auth.py::create_long_lived_token` (`websocket_server.commands["auth/token/create"]`,
    `name` required, `user_id` admin-only), and the music-assistant.io API page
    ("Every request needs an authentication token. Create a long lived access
    token in the MA UI via **Settings → Profile**"). The page's F1-F6 citations
    are then pinned by the docs test.
  - `tests/test_ma_status_docs_auth.py`: the two printed `GET /api/ma/status`
    bodies are re-emitted from the REAL route (token-empty and token-set) and
    asserted present verbatim; a real token string never appears in any response
    body; each of F1-F6 must carry its version-pinned citation elements; the
    conclusion + both provisioning paths are pinned; `docs/ha-bridge.md`'s
    `ma_error` row is pinned row-scoped (a stray filename mention elsewhere
    cannot satisfy it, and the taxonomy itself is untouched); the SPA's Alert
    component must carry an absolute href ending `docs/ma-auth.md`.
  - Frontend: the warning arm is the DEFAULT harness state —
    `frontend/scripts/start-e2e.mjs` boots with `MA_ACCESS_TOKEN: ''`, so
    `e2e/ma-status.spec.ts` needs no seeding or stubbing to observe it. Ran
    `npx playwright test e2e/ma-status.spec.ts --reporter=line` → `2 passed`
    (bare + `X-Ingress-Path: /api/sonduit`), asserting the drawer item, the
    hash route, the app-bar title from the route `handle`, the frozen Alert copy,
    the docs link text/href, and the state rows pinned to the harness values
    (`http://127.0.0.1:12291` / `…:12293`). Full `npm run test:e2e` → `46 passed`
    (baseline 44; +2 = the two new shapes, nothing else moved).
  - Both ingress shapes for the new call are pinned in `lib/api.test.ts`
    (`/api/ma/status` · `/api/sonduit/api/ma/status` · `/a/b/c/api/ma/status`)
    alongside the invariant-14 `apiUrl` pair, and in the invariant-25 matrix
    (no `X-Sonduit-User-Name`/`-Id`, bare and prefixed, with the call-count
    sanity check that makes the negative mean something).
  - Full backend `uv run pytest -q` → `1789 passed, 3 skipped` (baseline 1761;
    +28 = the two new files; the 3 skips are the pre-existing dist-dependent
    SPA-build skips, present on `develop` too). `frontend npm run test:unit` →
    `375 passed (25 files)` (baseline 362; +13). `npm run lint` clean, `npm run
    build` clean, `python3 scripts/check_contract_consistency.py --unit
    .ai-dlc/app-distribution/unit-04-ma-connection-status.md` → `PASS: 4
    contract-consistency finding(s) across 64 spec documents`.
  - The invariant-39(a) lesson (a frozen contract can state an external fact
    wrongly) was applied to this unit's docs rather than assumed: every load-
    bearing claim in `docs/ma-auth.md` is a file I read at a pinned ref, and the
    one place the spec's prose is not literally implementable is carried in
    DEVIATIONS below instead of being quietly "fixed" in `.ai-dlc/`.

NOT VERIFIED — claims NOT covered by the test suite, require container/ingress/live-MA
  - MANUAL (human): the Status page rendered inside a real HA ingress panel
    (drawer, app-bar title, Alert) — U06's install smoke owns this. The e2e
    shape is a local static+uvicorn stack plus the `X-Ingress-Path` header; it
    does not prove the Supervisor's ingress behaves identically.
  - MANUAL (human): a live MA round trip — that a long-lived token created in
    MA's Settings → Profile actually authenticates, and that a revoked token
    produces the auth failure the docs describe. Per this repo's tests-only
    device policy and invariant 15's rule-4 (never invent provider/MA behaviour),
    nothing here calls a real MA and the claim is cited from MA's own docs and
    source instead. The route is deliberately MA-free, so this cannot regress
    anything the suite pins.
  - MANUAL (human): the Alert's docs link resolving from inside the HA panel.
    The runtime image ships only `backend/` + `/app/frontend/dist`
    (`app/Dockerfile`'s COPY lines, `.dockerignore` excludes `docs/`), so the
    link is the GitHub blob URL for this file; that it loads in the panel's
    browser is a human check.
  - MANUAL (human): that the `MA_ACCESS_TOKEN` option actually arrives via
    `/data/options.json` in a real supervised install (the bridge itself is
    pinned by the unit-01 invariant-20 block, unmodified here).
  - Not claimed anywhere in the docs or tests: that `token_source` can ever
    equal `signin` under U04. The enum member exists for U05; U04 emits only
    `option`/`none`, pinned at the runtime boundary.

DEVIATIONS — items touched that are NOT in the unit spec, or spec text not followed literally
  - B2 — untouched, not "fixed": `MA_STREAM_BASE_URL` is the documented
    port+2 workaround and the docs page presents it as such (`Stream base URL: —`
    troubleshooting row). The queue-session route (the actual fix) is B2's own
    unit. Nothing in this change adds a stream-URL command surface, so the B2
    tripwires in `tests/ma_fixtures.py` / `test_ha_bridge_command.py` /
    `test_ha_bridge_journey.py` stay green untouched.
  - Spec text NOT followed literally (spec is the stale side): the frozen Alert
    copy says "MA Settings → Profile → Long-lived access token", which is where
    the **MA operator** creates the token (music-assistant.io /api + /settings/profile).
    The page keeps that copy verbatim as pinned, but in `docs/ma-auth.md` the
    same path is written "Music Assistant's own UI → Settings → Profile →
    Long-lived access tokens" so a reader does not look for a Profile page in the
    HA app's Configuration screen. No `.ai-dlc/` file was edited.
  - Added, not in the spec's file list: `frontend/src/lib/types.ts`
    (`MaStatus` mirror, the invariant-27 "do not drift" place for a new response)
    and `getMaStatus()` in `frontend/src/lib/api.ts` — the spec names the view
    and the Alert component, but the repo's convention is one typed `apiFetch`
    wrapper per endpoint in `lib/api.ts`, which is also the only place the
    invariant-14 prefix composition is observable. `App.tsx`/`router.tsx` gained
    one nav entry + one route each (the spec's "Status" drawer item has no other
    home).
  - The docs pin test lives in a SECOND backend test file
    (`tests/test_ma_status_docs_auth.py`) rather than inside
    `tests/test_ma_status_api.py`, matching how this repo splits docs pins from
    route pins (`test_stats_docs.py` vs `test_stats_api.py`).
  - `docs/ha-bridge.md` gained text only inside the existing `ma_error`
    troubleshooting row (one sentence + the link). The frozen `error_type`
    taxonomy, the row's own wording, and every other row are byte-identical.

GATES (commands run, exit status, verbatim tail)
  cd backend && uv run pytest -q
    → exit 0: `1789 passed, 3 skipped, 1 warning in 199.36s (0:03:19)`
      (run with `frontend/dist` BUILT; the 3 skips are the pre-existing
      dist-conditional ones in `tests/test_spa_serving.py` — `-rs` output names
      them: "a real frontend/dist build exists; this test needs the un-built
      state". Same command with `dist` absent, measured before the build:
      `1792 passed, 1 warning` = baseline 1761 (unit-03 report, `develop`) + the
      31 tests in the two new files (18 + 13).)
  cd backend && uv run ruff check .
    → exit 0: `All checks passed!`
  cd backend && uv run ruff format --check .
    → exit 0: `139 files already formatted`
  cd frontend && npm run test:unit
    → exit 0: `Test Files  25 passed (25)` / `Tests  375 passed (375)`
      (baseline: 24 files / 362 tests; +13 = StatusView.test.tsx 7 + the appended
      api.test.ts 5 + the appended App.test.tsx 1)
  cd frontend && npm run lint
    → exit 0: (no output from `eslint .`)
  cd frontend && npm run build
    → exit 0: `✓ built in 1.47s` (the pre-existing >500 kB chunk advisory only)
  cd frontend && npm run test:e2e
    → exit 0: `46 passed (1.4m)` (baseline 44; +2 = e2e/ma-status.spec.ts bare +
      prefixed)
  cd frontend && npx playwright test e2e/ma-status.spec.ts --reporter=line
    → exit 0: `2 passed (5.0s)`
  python3 scripts/check_contract_consistency.py --unit
    .ai-dlc/app-distribution/unit-04-ma-connection-status.md
    → `PASS: 4 contract-consistency finding(s) across 64 spec documents` (the 4
      are pre-existing WARN-level single-mention advisories for other units'
      fields — `bridge_disabled`, `get_authenticated_user`,
      `get_homeassistant_system_user`, `ma_credentials` — advisory unless
      `--strict`, and expected for fields belonging to later units)
  targeted (during development, each after its red-first run):
    tests/test_ma_status_api.py        → 18 passed, 1 warning
    tests/test_ma_status_docs_auth.py  → 13 passed, 1 warning

INVARIANTS touched (list every one — .agent/invariants.md)
  Touched, pinned by new tests:
    12 — no token value leaves the route (never returned, never logged, no
         `extra` field): `test_the_route_shape_is_the_frozen_four_fields`,
         `test_no_token_value_ever_leaves_the_route`, the docs test's
         `test_the_status_route_never_echoes_the_documented_token`.
    15 — no live MA: the route is MA-free and the suite mocks it. `MockMA` is
         the only client injected; `test_the_route_never_touches_ma` + the
         outbound-request tripwire enforce the stronger property.
    16 — structured error envelope: the view's error arm renders `error.type` +
         `error.detail` via `ApiError`, pinned in api.test.ts + StatusView.test.tsx.
    18 — `MA_STREAM_BASE_URL` default = `MA_BASE_URL` port+2, `None` when no
         port: pinned on both sides (route body + docs troubleshooting row).
    22 — no fallback/`except: pass`: the view's single `.catch` renders, it does
         not swallow (the error arm is asserted, not just the happy path).
    23 — no silent defaulting of identity/config: `base_url`/`stream_base_url`
         are read at call time from the env the bridge wrote; no `MA_BASE_URL`
         name is invented anywhere.
    24 — no `container:` key and no manifest edit at all; `config.yaml`
         `version` untouched, so the invariant-39(b) single-source pin
         (`test_app_packaging.py`) stays green unmodified.
    25 — no `X-Sonduit-User-Name`/`-Id`: the new call joins the api.test.ts
         identity-header matrix, bare and prefixed, with the call-count sanity
         check.
    27 — backend `MaStatusOut` ↔ frontend `MaStatus` mirrored in
         `src/lib/types.ts`, with the field set pinned on both sides
         (`model_dump()` keys, and `Object.keys(status).sort()` in api.test.ts).
    28 — no new event name: `CustomEvent` occurrences unchanged (still exactly
         the two allowed); the view uses one `apiFetch` + Retry, like StatsView.
    30 — no new option key, so no `app/config.yaml` change; the
         `MA_ACCESS_TOKEN`/`MA_BASE_URL`/`MA_STREAM_BASE_URL` names the docs name
         are already the `options:` keys unit-01's env-read pin covers.
    32 — the docs sample is produced by the real route and pinned byte-for-byte,
         and no test writes into `docs/` (each assertion reads it).
    33 — no container/live-MA claim is marked done: see NOT VERIFIED.
    35 — the frozen Alert copy is pinned by the route's/response's actual bytes
         and by the component's exported constant, never by grepping the
         component source for a fragment; the "renders when
         token_source == 'none'" clause is pinned on both arms (present AND
         absent) plus the harness-sanity call assertion.
    37 — every gate in §3 run; counts compared to baseline in GATES; the
         contract-consistency script run scoped to this unit.
    38 — no new gate added: `.github/workflows/ci.yaml` is untouched (the new
         tests are pytest/vitest/playwright files the existing jobs already
         discover).
    39 — (b) `config.yaml` `version` untouched, so the three version sources are
         still three; (d) no workflow file touched at all.
  Read and deliberately NOT touched:
    1 (no `except Exception: pass` anywhere in the new code), 6 (invariant-14's
    ingress strip is the existing middleware — the new route rides under
    `prefix="/api"` exactly like `ma.py`), 10 (no `str | None` sentinel smuggled
    into a model: `stream_base_url: str | None` is the frozen contract's own
    field, mirrored in TS as `string | null`, not a sentinel), 14 (no
    `get_settings()` cache in the route path), 17/19/20/21 (HA protocol, options
    bridge, HA identity — none on this route's path; the route sends and reads
    no identity), 26 (no provider code), 29/31 (no ingest/DB writes — no new
    table, so no `user_id` question), 34 (no HA websocket reconnect involved),
    36 (the em dash for an unconfigured `stream_base_url` is an explicit
    rendering of an honest `None`, not a fabricated value).
