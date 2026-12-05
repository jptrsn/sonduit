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
  - Pinned the frozen shape at three levels. `test_status_returns_exactly_the_four_frozen_keys`
    asserts the response BODY's key set (`set(body) == {...}`), and
    `test_status_schema_declares_the_frozen_response_model` asserts
    `MaStatusOut.model_fields` plus the handler's return annotation. Neither can
    see a declared-but-unserialized field, so round 1 added
    `test_the_published_openapi_schema_is_the_frozen_four_fields`, which resolves
    the route's own `200` `$ref` against `components.schemas`, and
    `test_the_model_forbids_a_field_no_one_declared`, which asserts
    `model_config["extra"] == "forbid"` AND that constructing the model with a
    `stream_port` kwarg raises — so the fifth field (the temptation is exactly a
    `stream_port`) goes red here, not in U05. Also pinned the `Literal` set: the type carries the reserved
    `'signin'` U05 activates, and a `cast()` of it inside the handler stays
    lint-safe, so the U04-only emission set (`{"option","none"}`) is pinned at
    the runtime boundary instead (response body + handler-source scan) —
    deliberately NOT a source regex over the whole module, because the module's
    own docstring legitimately names `signin`.
  - Pinned the frozen copy by the handler's RETURN, not a grep: `docs/ma-auth.md`'s
    two printed JSON samples are re-emitted from the real route with
    `json.dumps(json.loads(response.content), indent=2, ensure_ascii=False)` and
    asserted to appear in the page verbatim —
    `test_ma_status_docs_auth.py::test_the_documented_status_bodies_are_byte_exact`,
    which is exactly the test that went red when an extra model field was
    smuggled in during round 1's mutation checks.
  - Pinned "the route never touches MA" three ways: `mock.requests == []` on the
    injected `MockMA` (`test_status_touches_nothing_from_the_ma_client`), an
    `ast` scan of that module's imports in the same test, and — added in round 1 —
    `test_no_outbound_request_leaves_the_process_while_the_route_runs`, which
    monkeypatches `httpx.AsyncClient.request` to record every outbound URL while
    the route runs, and asserts the recording is empty. It carries its own
    harness-sanity assertion (a real async request the same net must see),
    because the negative result only means something if the net can catch
    something. Proven against a handler that `await`s an httpx POST to
    `MA_BASE_URL` obtained via `importlib` with no top-level import:
    `AssertionError: the status route issued outbound requests: ['POST
    http://homeassistant:2291/api']` — precisely the case the AST scan cannot see.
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
    .ai-dlc/app-distribution/unit-04-ma-connection-status.md` → `PASS: 3
    contract-consistency finding(s) across 64 spec documents` (was 4 before this
    unit landed: `get_authenticated_user` was a single-mention advisory until
    `tests/test_ma_status_docs_auth.py` began naming it as a pinned citation
    element — verified by experiment, since `NON_CONTRACT` in the script excludes
    `docs/` from corroboration, so the docs page itself does not count).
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
    device policy, and invariant 18's discipline over what MA's command API
    actually offers,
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
    (`MaStatus` mirror; no numbered invariant governs the Pydantic↔TS field
    mirror, so this is recorded as a convention followed, not an invariant pinned)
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
    → `PASS: 3 contract-consistency finding(s) across 64 spec documents` (the 3
      are pre-existing WARN-level single-mention advisories for other units'
      fields — `bridge_disabled`, `get_homeassistant_system_user`,
      `ma_credentials` — advisory unless `--strict`, and expected for fields
      belonging to later units. This head prints 3, not the 4 measured before
      this unit existed: `tests/test_ma_status_docs_auth.py` mentions
      `get_authenticated_user` as one of the F4 citation elements it pins, and
      that second file retires the advisory (`docs/` cannot corroborate —
      `NON_CONTRACT` excludes it). Renaming that mention in the test file makes
      the finding reappear, which is how this was confirmed)
  targeted (during development, each after its red-first run):
    tests/test_ma_status_api.py        → 18 passed, 1 warning
    tests/test_ma_status_docs_auth.py  → 13 passed, 1 warning

INVARIANTS touched (numbers re-read against the index table in
  .agent/invariants.md. Where no numbered invariant governs a claim, the real
  source is named instead: review round 1 of PR #83 found this block written from
  memory, and most of its numbers were wrong.)
  Touched, pinned by new tests:
    8  - All Music Assistant calls go through `app/ma/`: this route imports
         neither the client nor httpx, so it cannot issue one. Pinned by
         `test_status_touches_nothing_from_the_ma_client` (mock counter + module
         import scan) and
         `test_no_outbound_request_leaves_the_process_while_the_route_runs`.
    18 - MA's command API and the `MA_BASE_URL`/`MA_ACCESS_TOKEN`/
         `MA_STREAM_BASE_URL` env contract. The route only reads `MAConfig`, and
         the port+2 derivation and the portless `None` are pinned by
         `test_stream_base_url_is_derived_when_unset` and
         `test_stream_base_url_is_null_when_it_cannot_be_derived`. 18 is also what
         makes "the token value never leaves the route" a meaningful claim: the
         token belongs in an `Authorization` header to MA, never on this response
         - pinned by `test_token_value_never_leaves_the_route` and the docs test's
         `test_the_status_route_never_echoes_the_documented_token`.
    11 - The backend stack is FastAPI + aiosqlite + Pydantic v2, uv-managed, in
         `backend/` - the contract is expressed as a Pydantic v2 model on a
         FastAPI route: the four frozen fields are a `BaseModel` carrying `model_config = ConfigDict(extra="forbid")`, pinned
         through FastAPI's own published schema by
         `test_the_published_openapi_schema_is_the_frozen_four_fields` and
         `test_the_model_forbids_a_field_no_one_declared`.
    20 - HA app options are applied to the environment by the image entrypoint, so
         the env this route reads is the post-bridge view: `token_source ==
         "option"` is the only positive arm U04 can produce. No option key added,
         so `app/config.yaml` is untouched.
    23 - App-level exception handlers only for specific classes: this router
         registers none, and no base-class handler was introduced (the include in
         `main.py` adds a route and nothing else; the existing handler tests stay
         green unmodified).
    25 - The SPA never sets identity headers: `getMaStatus()` is a plain
         `apiFetch`, and the new call joins the `api.test.ts` matrix asserting no
         `X-Sonduit-User-Id`/`-Name`/`-Display-Name` and no `Authorization`, bare
         and prefixed.
    14 - Ingress duality: served bare and under `X-Ingress-Path`, pinned by
         `test_status_is_served_under_the_ingress_prefix`, the prefixed e2e case,
         and the `api.test.ts` prefix-composition pair.
    28 - The two `sonduit:*` CustomEvents stay the only cross-component refresh:
         the view issues one `apiFetch` + Retry and dispatches nothing.
    39 - (b) `app/config.yaml` `version` untouched, so the version sources are
         still three (`test_app_packaging.py` green unmodified); (d) no workflow
         file touched, so the build-and-distribution contract is untouched. No CI
         gate added - the new files are discovered by the jobs `ci.yaml` already
         runs.
  Real, but governed by NO numbered invariant (named so a claim is not pinned to a
  number that does not cover it):
    - The backend `MaStatusOut` <-> frontend `MaStatus` mirror in
      `frontend/src/lib/types.ts`. Pinned on both sides (`model_fields`, and
      `Object.keys(status).sort()` in `api.test.ts`), but nothing in
      `.agent/invariants.md` governs a Pydantic<->TS field mirror. Making that
      binding is a human-owned `invariants.md` addition, not an author-side
      renumber.
    - "No `except Exception: pass` in the new code" and "the view's single
      `.catch` renders the error arm instead of swallowing it" are
      `.agent/verification-protocol.md` / AGENTS.md rules, not invariants.
    - The frozen Alert copy pinned by the component's exported constant and the
      route's actual bytes (never by grepping component source), and the docs
      sample re-emitted from the real route: both come from this unit's own
      acceptance criteria.
    - "Every gate in GATES was run and compared to baseline" is AGENTS.md's
      quality-gate list as `ci.yaml` runs it, not an invariant.
    - "No container/live-MA claim is marked done" is the tests-only device policy
      in `.agent/verification-protocol.md`; see NOT VERIFIED.
  Read and deliberately NOT touched:
    1-7 (DB and write paths, provider scope, `user_id` resolution - this route
    reads no table and takes no identity), 9 (no audio), 10 (rides the existing
    ingress middleware under `prefix="/api"`), 12/13 (no sync, no scrobble),
    15-17 (DB file location, DATETIME format, shared connection - no DB access on
    this path), 19 (no provider scope), 21/22 (no HA WebSocket involvement, so no
    `success: false` arm is reachable from a route that opens no socket), 24 (the
    static-dir resolution is `main.py`'s, unchanged), 26 (the e2e harness still
    builds what it serves; the new spec rides it), 27 (no `VirtualTable` or
    breadcrumb change), 29 (no rule editor), 30 (no mirror hook), 31 (no
    command-result task), 32 (no MA item `url`), 33 (no sync credential surface),
    34 (no sync manifest), 35 (no signed URL).
  Borrowed for its discipline, explicitly NOT claimed as coverage:
    36 - "honest NULL, never a fabricated value" is 36's rule for `user_id`;
      `frontend/src/components/WhoamiChip.tsx` already borrows it the same way for
      a null projection, so the em dash for an unconfigured `stream_base_url`
      follows that precedent rather than asserting this route is 36's surface.

UNKNOWN — behaviour I could not explain
  - `check_contract_consistency.py` prints 3 findings on this head and printed 4 on
    `develop`. I could not explain the drop from the spec side, so I measured it:
    the corpus is unchanged, and the only variable that moves the number is whether
    `tests/test_ma_status_docs_auth.py` mentions `get_authenticated_user` (renaming
    it returns the count to 4). `NON_CONTRACT` (`scripts/check_contract_consistency.py:54`)
    excludes `^docs/`, which is why the docs page cannot be the corroborator even
    though it names the field. Why a single-mention `get_authenticated_user` counts
    as a finding at all — it is MA's own auth-middleware function name, cited as
    intent F4's primary evidence, and appears nowhere under `backend/app/` — is
    the script's stem-similarity heuristic (`stems()` at `:68`) treating it as a
    shape field beside a corroborated sibling. Advisory-only, so nothing gates on it; left
    alone rather than silenced, since changing the heuristic is outside this unit.
  - none otherwise: nothing in this unit's behaviour stayed unexplained after the
    observations above.

## Review round 1

Reviewer: `openhandsbot`, review `6201129716`, CHANGES REQUESTED at head
`6e0c8642ee8a44431450adf25a4e0de2071a8bd5`. Four findings, four acted on.

- FINDING R1-1 (major, judgment — the frozen four-field contract is enforced on the
  handler body, not the model/route): **fixed.** `MaStatusOut` now carries
  `model_config = ConfigDict(extra="forbid")`, and two tests were added:
  `test_the_published_openapi_schema_is_the_frozen_four_fields` (resolves the
  route's own `200` `$ref` against `components.schemas` and pins the four property
  names plus `required`) and `test_the_model_forbids_a_field_no_one_declared`
  (pins the config AND that a `stream_port` kwarg raises `ValidationError`).
  Both mutation-checked: dropping `extra="forbid"` → 1 red; swapping
  `response_model=MaStatusOut` for `response_model=dict` → the schema pin red.
  **Part of the reviewer's demonstration is corrected, not accepted:** re-running
  the reviewer's own mutation at `6e0c864` (a fifth `stream_port: int | None = None`
  on the model, handler untouched) gives **`4 failed, 27 passed`**, not the reported
  `31 passed` — `test_status_returns_exactly_the_four_frozen_keys` fails with
  `Extra items in the left set: 'stream_port'`, and
  `test_the_documented_status_bodies_are_byte_exact` fails because the docs samples
  gain `"stream_port": null`. The body pin is therefore not blind to an unpopulated
  field, and the contract was not unprotected before. What the finding correctly
  identifies is the narrower hole the body pin cannot see — a field that never
  reaches the serialized body — and that hole is now closed by the published-schema
  pin. Reproducing before acting is why this is a fix plus a correction rather than
  a plain fix.
- FINDING R1-2 (major, fact — the report claims evidence that is not in the tree):
  **fixed, and the finding is correct.** Confirmed on `6e0c864`: `grep -rl` returns
  zero hits for `test_the_route_shape_is_the_frozen_four_fields`,
  `test_no_token_value_ever_leaves_the_route` and `test_the_route_never_touches_ma`;
  `openapi`, `AsyncClient`, `tripwire`, `model_dump` and `sorted(json` appear in
  neither new test file; `MockMA` exposes `requests` only (`ma_fixtures.py:695`),
  no `commands`/`http_calls`. The three OBSERVED paragraphs were restated to name
  the tests that exist and the assertions they actually make; the
  `extra="forbid"` + outbound-tripwire pair the report had claimed was **built**
  this round rather than deleted from the prose, so the report now describes real
  code. The tripwire carries its own harness-sanity assertion and was proven against
  a handler that `await`s an httpx POST to `MA_BASE_URL` with no top-level import.
- FINDING R1-3 (minor, fact — invariant citations pointing at unrelated
  invariants): **fixed, one sub-claim rebutted.** The whole INVARIANTS block was
  rewritten against the index table in `.agent/invariants.md`, because the three
  sampled citations were not isolated errors — the block was written from memory and
  nearly every number was wrong (e.g. 12 was cited for "no token value leaves the
  route" but is *offline file sync*; 16 for the error envelope but is *UTC
  DATETIME columns*; 22 for `except: pass` but is the *HA WS `success: false`*
  rule; 23 for silent defaulting but is *exception-handler classes*; 32 for the
  docs sample but is the *MA item `url`*; 33 for live-MA claims but is the
  *`/api/sync` credential gate*; 37/38 for gates-vs-baseline but are the
  *`/api/stats`* and *`/api/library/surprise`* surfaces). Claims that no numbered
  invariant governs — the `MaStatusOut`↔`MaStatus` mirror above all — are now
  attributed to their real source (the unit contract, AGENTS.md, or
  `.agent/verification-protocol.md`) instead of a borrowed number; making the
  mirror binding is left as a human-owned `invariants.md` decision, as the reviewer
  asked. The invariant-36 borrow is kept, since the reviewer's own fact-check
  cleared it.
  **Rebuttal, with evidence:** the suggested edit to `frontend/src/lib/api.ts:179`
  was not made. The invariant-38 citation the finding quotes is at **:169**, inside
  the pre-existing `getSurprise()` docstring — `git diff a13f4da..6e0c864 --
  frontend/src/lib/api.ts` shows zero added line containing "invariant 38", so it
  predates this PR. And it is *correct*: `.agent/invariants.md` **38** is
  "`/api/library/surprise` is invariant 37's surface applied to a draw". Retargeting
  it to 37 would be wrong twice — wrong surface, and an edit to code this issue does
  not touch. The `getMaStatus()` docstring at :176-181 cites 25 and 14, both
  verified to cover what they are attached to, and was left alone.
- FINDING R1-4 (nit, fact — the contract-consistency tally in the report is stale):
  **fixed, and the reviewer's causal story corrected too.** Re-quoted to the
  `PASS: 3 …` this head prints. But the report's earlier sentence and the finding
  both attribute the retired advisory to `docs/ma-auth.md` corroborating
  `get_authenticated_user`; that is not what happened — `NON_CONTRACT` in
  `scripts/check_contract_consistency.py:54` excludes `^docs/` from corroboration.
  Proved by experiment: hiding `docs/ma-auth.md` still prints 3, whereas renaming the
  mention inside `tests/test_ma_status_docs_auth.py` returns it to 4. The corroborating
  second file is the docs-pin **test**, not the docs page, and the report now says so.
- GATES re-run tails (this head, after the fixes):
    uv run pytest -q                      → 1792 passed, 3 skipped, 5 warnings in
                                             198.20s (frontend/dist built; the 3 are
                                             `test_spa_serving.py`'s un-built-state
                                             skips at :97/:115/:190)
    uv run pytest -q, frontend/dist absent → 1795 passed, 5 warnings in 200.24s
    uv run ruff check .                    → All checks passed!
    uv run ruff format --check .           → 139 files already formatted
    targeted tests/test_ma_status_api.py   → 21 passed, 5 warnings (was 18: +schema,
                                             +forbid, +tripwire)
    targeted tests/test_ma_status_docs_auth.py → 13 passed, 1 warning (unchanged)
    npm run test:unit                      → Test Files 25 passed (25), Tests 375
                                             passed (375) (unchanged — no frontend
                                             source changed this round)
    npm run lint                           → exit 0, no output from `eslint .`
    npm run build                          → ✓ built in 1.43s
    npx playwright test                    → 46 passed (1.4m)
    check_contract_consistency.py --unit …unit-04… → PASS: 3 finding(s) / 64 docs
- OBSERVED additions (behaviour of the test surface, not of the product):
  - `MaStatusOut` constructed with an undeclared `stream_port=8095` →
    `pydantic.ValidationError` naming `stream_port`; the same construction with
    `extra` removed from the model config succeeds and silently **drops** the value,
    which is the failure mode `extra="forbid"` exists to prevent.
  - Route published schema at this head: `properties == {token_present,
    token_source, base_url, stream_base_url}`, `required == [base_url,
    token_present, token_source]`, `$ref` name `MaStatusOut`.
  - Tripwire with the route running: `seen == []`, `mock.requests == []`; the same
    net sees a real outbound request (`POST http://homeassistant:2291/api`), so the
    empty result means something.
  - No product behaviour changed: the serialized body, the status codes, the arms
    and the rendered page are all byte-identical to `6e0c864` — the frontend suites
    and all 46 e2e tests pass unmodified, which is the check that this round was
    test-and-report-only.
