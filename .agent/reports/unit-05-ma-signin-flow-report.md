# Phase report — unit-05 `ma-signin-flow` (app-distribution, 2026-12-05)

UNIT 05 (app-distribution: Music Assistant Sign-In — Self-Service Credential,
Invariant 18 Fork): COMPLETE

Issue #77. Spec: `.ai-dlc/app-distribution/unit-05-ma-signin-flow.md` (intent
`.ai-dlc/app-distribution/intent.md`, F6 + the 2026-12-03 D3/D5 fork + the
non-goals). Discipline: **full-stack** (the frozen contract spans the DB, the MA
client, four routes, the resolution helper, the Status surface and the SPA).
Base `develop` @ `7e944b0` (U04 / #76 merged — the unit depends on its Alert
component file, its reserved `"signin"` Literal member and its docs page).

GO/NO-GO CHECK
  What it was: the unit's frozen contract — (a) `ma_credentials` as a
  single-row table arriving through `MIGRATIONS` (never the base `STATEMENTS`),
  `token TEXT NOT NULL` + `created_at` from `now_utc()`, token never returned by
  a GET / logged / in a URL; (b) ONE resolution helper for
  `MA_ACCESS_TOKEN` (post bridge) → stored row → none, used at the
  `create_app`/`ma_client=` seam; (c) exactly one new MA command
  `auth/token/create` `{"name": name}` pinned to `music-assistant/client` v1.8.1
  `music_assistant_client/auth.py:26-40`, name fixed to `"sonduit"`; (d) four
  routes on the `/api` mount in both ingress shapes — login (single-use
  `secrets.token_urlsafe(32)` state, TTL 600 s, 302 to
  `{base}/login?return_url=…&device_name=sonduit` with the callback URL built
  from the request), callback (bad/expired/reused state → 400 with no token
  material; mint → replace the row → 302 to the SPA root; MA failure → 302 with
  `?ma_auth=error`, DB untouched), disconnect (delete → `{"disconnected": true}`,
  no MA command), plus the uvicorn access-log filter that drops the callback's
  query; (e) `needs_reauth` on `/api/ma/status` and the SPA's three states in
  the one file U04 reserved; (f) the invariant-18 row, the invariant-30 WHY
  sentence and the AGENTS.md sentence **verbatim**; (g) all seven gates.
  Did you run it:        YES — each new backend file was written test-first and
  every harness was re-run after every edit (AGENTS.md rule 5), including the
  mutation harness below.
  What you observed: `tests/test_ma_credentials.py` ran red first
  (`ImportError: cannot import name 'ma_credentials'` / `table ma_credentials
  does not exist`); `tests/test_ma_auth_api.py` ran red with
  `404 Not Found` on all four routes and `assert SCHEMA_VERSION == 9` failing;
  `MaConnectAlert.test.tsx` ran red with `Unable to find an element with the
  data-testid: ma-connected-alert`; `e2e/ma-auth.spec.ts` ran red on
  `expect(locator).toBeVisible() failed / element(s) not found` for
  `ma-connected-alert`. After implementing, all green (tails in GATES).
  **The mutation harness found two real gaps in my own tests, both fixed and
  re-proved** (see MUTATION EVIDENCE): the component test pinned its copy
  against constants imported *from the component* (retyping a sentence there
  kept it green — 0 red), and the callback's live-client re-point was invisible
  (deleting the `apply_ma_token(..., force=True)` line changed nothing — 0 red).
  Both now fail on the mutation. Tree restored byte-identical after every
  mutation (cmp against a copy taken before the first edit; one file —
  `app/db/schema.py` — was restored from git and rebuilt from this report's own
  diff because I mutated it without backing it up first, declared in
  DEVIATIONS).

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - Migration, red-first: `uv run pytest tests/test_ma_credentials.py -q` on the
    un-implemented schema → errors (`no such table: ma_credentials`), and
    `test_migrations_ships_the_v4_through_v9_tuples` failed on
    `[4, 5, 6, 7, 8] != [4, 5, 6, 7, 8, 9]`. After adding the v9 tuple →
    green. The version-bump duty was honoured in all four pinning files at once
    (`test_db_migrate.py`, `test_history.py`, `test_sync_file_meta.py`,
    `test_sync_scrobbles.py`) plus `test_repo_priorities.py`'s
    `[4, 5, 6, 7, 8, SCHEMA_VERSION]` list.
  - `test_the_single_row_is_pinned_by_a_constraint` inserts `id = 2` and sees
    `sqlite3.IntegrityError` — the single-row semantics are the CHECK, not
    convention; `test_store_replaces_rather_than_adds` signs in twice and reads
    `COUNT(*) == 1` with `created_at` re-stamped (a replacement is a NEW token).
  - Resolution order pinned at the helper AND at the route: with
    `MA_ACCESS_TOKEN=option-token` + a stored row, `resolve_ma_token` returns
    `MaToken("option-token", "option")`; with the option `""`/`"   "`/absent it
    returns the row as `("…", "signin")`; with neither it returns
    `("", "none")` and `test_apply_ma_token_leaves_a_tokenless_client_tokenless`
    asserts `"authorization" not in headers` — the pre-U05 request bytes,
    unchanged. `test_the_resolution_helper_is_the_single_source` is the
    harness-sanity half: it asserts the route, the factory and the client all
    reach this one function rather than re-deriving the order.
  - `create_token` pinned at the WIRE, not the mock:
    `test_create_token_issues_the_pinned_command` asserts `request.url.path == "/api"`,
    `set(body) == {"message_id", "command", "args"}`,
    `body["command"] == "auth/token/create"` and `body["args"] == {"name":
    "sonduit"}` as a WHOLE object, against the v1.8.1 source quoted in
    `app/ma/client.py`'s docstring (read at the tag on 2026-12-05: `name`
    required, `user_id` **admin-only**). `test_create_token_signature_has_no_user_id`
    pins `inspect.signature(...) == ["self", "name"]`, and
    `test_the_client_command_set_gained_exactly_auth_token_create` diffs the
    client's whole command vocabulary against the frozen pre-U05 set.
  - Login redirect, both ingress shapes + the X-Forwarded-Prefix arm the spec
    names: `test_login_return_url_carries_the_ingress_prefix` reads
    `return_url=http://testserver/api/sonduit/api/ma/auth/callback?state=…` from
    the 302's Location under `X-Ingress-Path: /api/sonduit`;
    `test_login_return_url_honours_x_forwarded_prefix` proves the fallback for a
    plain reverse proxy; `test_login_return_url_follows_forwarded_headers` pins
    `X-Forwarded-Proto`/`X-Forwarded-Host`; `test_login_is_reachable_under_both_ingress_shapes`
    hits the route by bare path AND prefix. The frozen query is asserted as
    `set(params) == {"return_url", "device_name"}` with
    `device_name == "sonduit"` — no extra parameter can sneak in.
  - State store on a fake clock: `test_an_expired_state_is_a_400` advances the
    clock past `STATE_TTL_SECONDS` and sees 400; `test_a_state_is_single_use`
    redeems a state, replays it, and the second callback is the 400 — the entry
    is popped on the FIRST attempt, so a callback whose MA exchange then failed
    cannot be replayed for a second mint. `test_a_pending_state_is_not_persisted`
    opens the app's DB file and asserts no state table exists, and
    `test_a_restart_loses_pending_states_but_not_the_credential` proves the
    other half: a new process cannot redeem the old nonce but still carries the
    token (`test_the_boot_time_client_adopts_a_stored_credential` asserts
    `authorization == "Bearer ma-long-lived-minted-token-0f2a3b4c"` on the first
    command after restart).
  - Callback happy path: `auth/token/create` went out under
    `Bearer ma-session-token` (MA's SESSION token, on a sibling client built by
    `with_access_token`, which shares the transport so a test's `MockTransport`
    still sees it), the row holds `MINTED_TOKEN`, the Location is
    `http://testserver/` with no token material, and — added after the B5
    mutation proved it unpinned — the **next** MA command carries
    `Bearer <minted>`, so the panel works without a restart.
  - Callback failure arms keep the row: with `mock.fail = "http500"` and a
    pre-stored `pre-existing-token`, the callback 302s to
    `http://testserver/?ma_auth=error` and `get_credential` still returns
    `pre-existing-token` — a broken MA does not log the user out. Same arm for
    `fail = "connect"` (MA not up yet, the common first-run state) and for
    `mock.mint = ""` (an empty mint is never stored as a blank credential).
  - No token material in an error: `test_the_session_token_never_appears_in_a_response`
    searches every response body/header for both the session token and the
    minted token across the good and bad callbacks; the unknown-state 400 is the
    app's structured shape with a FIXED string
    (`"sign-in state is invalid, expired, or already used"`) — one answer for
    unknown/expired/reused, no hint which.
  - Log redaction pinned twice, at both layers. `test_the_access_log_filter_strips_the_callback_query`
    / `…_survives_the_ingress_prefix` hand the filter the exact tuple uvicorn
    builds (path + "?" + query, prefix included) and assert the rewrite keeps the
    line and drops the query. `test_the_callback_request_is_logged_without_its_token`
    drives a real callback through a real `uvicorn.access` logger with a caplog
    handler and asserts neither token string appears in ANY captured record.
    `test_install_is_idempotent` proves `create_app` (called by hundreds of
    tests) leaves exactly one filter, not a stack.
  - `needs_reauth` driven from MA's side, not by setting the flag:
    `MockMA(reject_token=True)` refuses every command with MA's plain-text 401
    EXCEPT `auth/token/create`, so `test_needs_reauth_tracks_the_stored_credential`
    watches `/api/ma/status` flip to `needs_reauth: true` after a real refused
    command, and back to `false` after a real successful one.
    `test_the_option_credential_never_raises_the_flag` and
    `test_needs_reauth_is_false_when_the_live_source_changed` pin the honest half:
    an operator-managed option token never raises it and a stale flag cannot
    survive a source change (the Connect button must not be offered where it
    cannot help). `test_the_flag_clears_on_success_signin_and_disconnect` and
    `test_attaching_a_credential_never_clears_the_flag` pin the flag's evidence
    rules.
  - Disconnect issues no MA command at all: `test_disconnect_issues_no_ma_command_and_is_idempotent`
    asserts `mock.requests == []` across TWO disconnects (the frozen
    no-`auth/token/revoke` Non-goal), and
    `test_disconnect_drops_the_authorization_header` proves the LIVE client
    stops sending the header entirely (invariant 18's "header omitted when the
    token is empty"), while `test_the_option_token_still_wins_after_a_disconnect`
    proves the flow cannot strip an operator's option token.
  - The credential route keeps the secrecy rule: `created_at` is the
    `now_utc()` stamp, `connected: true`, and the token value appears nowhere in
    the body — asserted by searching for it.
  - SPA states (vitest, 15 in `MaConnectAlert.test.tsx`): the Connect arm renders
    the frozen U04 sentence + the button and issues NO credential request (the
    Status page still makes exactly one status call); clicking asserts the
    component chose `/api/ma/auth/login`; the option arm renders an empty
    container (harness sanity: the same queries prove the arms are render-gated,
    not always mounted); Connected shows the stamp from
    `GET /api/ma/auth/credential` and Disconnect POSTs
    `/api/ma/auth/disconnect`; a failing stamp route shows an em dash rather than
    flipping the state; a failing disconnect shows the error instead of
    pretending. `StatusView.test.tsx` pins the refetch-after-disconnect
    (`onDisconnected` bumps the same retry tick, so the new state is read back).
  - e2e (`e2e/ma-auth.spec.ts`, 6 tests, both ingress shapes, real uvicorn +
    the standalone mock MA): the Connect button really navigates the browser to
    `127.0.0.1:12291/login?`; the redirect's `return_url` carries the ingress
    prefix INTO the callback path and the state matches
    `/^[A-Za-z0-9_-]{20,}$/`; a completed sign-in renders Connected with the
    `created_at` stamp and `present (signin)`, and Disconnect returns the page to
    Connect / `not set (none)`; an unknown state 400s with neither token string
    in the body. `credentialRequests` is asserted as the prefixed pathname — the
    harness-sanity half proving the stamp came from the frozen route.
  - MA primary sources read for the redirect's viability (the part no test can
    prove): `music_assistant/helpers/redirect_validation.py`
    (`is_allowed_redirect_url`) returns `("trusted", …)` for a same-origin,
    localhost, RFC-1918 or configured-`base_url`/`external_url` return target and
    `("external", …)` otherwise — i.e. sonduit's absolute callback URL is
    auto-accepted on the normal HA/LAN install and costs one consent click on a
    genuinely external one; `build_code_redirect_url` is what appends `code=` to
    `return_url`, which is why the state must ride INSIDE `return_url` (MA
    appends only `code`, and `helpers/resources/login.html:174-212` forwards
    `return_url` to the authorize endpoint verbatim). `controllers/webserver/helpers/login_flow.py`
    (`PendingLoginStore`, TTL 600 s, `pop()` = use-once) is the same
    single-use/TTL shape the contract fixes for sonduit's own nonce.
  - Mutation harness, re-run after every edit (AGENTS.md rule 5). Each row is a
    source edit followed by the targeted suite; the tree was restored with `cmp`
    proof after each.

MUTATION EVIDENCE — the harness's own evidence (all confirmed load-bearing)
  - Resolution order inverted (DB before option) + `needs_reauth()`'s second
    condition dropped → **3 red**
    (`test_option_beats_the_stored_credential`,
    `test_needs_reauth_is_false_when_the_live_source_changed`,
    `test_apply_ma_token_points_the_live_client_and_adopts_the_source`).
  - Login/callback/log six ways (state peeked instead of popped; ingress prefix
    dropped from `_origin`; the `code` echoed into the 400 detail; the access-log
    filter matching no path; the client never re-pointed; the row written before
    MA answered) → **10 red**, including
    `test_a_state_is_single_use`, the three ingress-return-URL pins,
    `test_a_blank_code_is_a_400` (the leak), all three access-log pins, and
    `test_a_pending_state_is_not_persisted`.
  - `needs_reauth` hardcoded `False` + the blank-token guard removed → **5 red**
    (`test_needs_reauth_tracks_the_stored_credential`,
    `test_signing_in_again_clears_the_banner`, the three
    `test_a_blank_token_is_refused[…]` params).
  - MA-surface three ways (an extra `auth/token/list` command; the 401 branch
    no longer raising the flag; `user_id` creeping into the mint) → **16 red**;
    the extra command alone fails the command-set pin and every callback test.
  - The 401 branch alone (flag never raised) → **1 red**
    (`test_a_command_through_the_client_raises_and_clears_the_flag`) — the banner
    cannot silently stop working.
  - v9 tuple unregistered / `SCHEMA_VERSION = 8` → the whole credential file red
    (`no such table`) plus `test_migrations_ships_the_v4_through_v9_tuples`,
    `test_v9_lands_on_a_fresh_database`,
    `test_base_statements_alone_never_create_the_table`,
    `test_a_v8_database_upgrades_to_v9` and the four cross-file version pins.
  - **Gap 1 (found, fixed, re-proved):** retyping all three Alert sentences +
    the Connect label in `MaConnectAlert.tsx` left the component suite at
    `15 passed` — the assertions compared rendered text against constants
    imported FROM that component, which is circular. Fixed by pinning the
    literals in the test AND asserting each exported constant equals the same
    literal. Re-run: **3 red** (states 1, 2 and 3). The U04-frozen sentence is
    additionally pinned in `e2e/ma-status.spec.ts` against the browser text, so
    the two halves cannot drift apart.
  - **Gap 2 (found, fixed, re-proved):** deleting
    `apply_ma_token(db, ma, state, force=True)` from the callback changed
    nothing (the status body reads the DB through the resolution helper, so a
    live client left pointing at the old token was unobservable). Fixed by
    clearing `mock.requests` after the callback and asserting the next command
    carries `Bearer <minted>`. Re-run: **1 red**
    (`test_a_completed_sign_in_mints_stores_and_lands_on_the_panel`).
  - Harness sanity for every negative: each of those files also has the
    positive assertion in the same test (e.g. the log-redaction test asserts the
    line IS still recorded, the option-arm test asserts the Connect button IS
    present in the sibling arm), so a green negative is not an artifact of
    nothing having run.

GATES (commands run, exit status, verbatim tail)
  cd backend && uv run pytest -q
    → exit 0: `1864 passed, 3 skipped, 5 warnings in 205.09s (0:03:25)`
      (run with `frontend/dist` BUILT; the 3 skips are the pre-existing
      dist-conditional ones in `tests/test_spa_serving.py` — `-rs` names them:
      "a real frontend/dist build exists; this test needs the un-built state".
      Same command with `dist` absent, measured before this session's build:
      `1867 passed, 5 warnings` — the same total, the 3 dist-conditional
      ones simply not skipped. Baseline `develop` @ 7e944b0 was `1789 passed,
      3 skipped`, so this unit adds 75: 34 in `tests/test_ma_credentials.py`,
      38 in `tests/test_ma_auth_api.py`, and +3 in `tests/test_ma_status_api.py`
      (18 → 21 — the re-typed shape pins plus the `needs_reauth` arm).
      `tests/test_ma_status_docs_auth.py` is still 13.)
  cd backend && uv run ruff check .
    → exit 0: `All checks passed!`
  cd backend && uv run ruff format --check .
    → exit 0: `144 files already formatted`
  cd frontend && npm run test:unit
    → exit 0: `Test Files  26 passed (26)` / `Tests  387 passed (387)`
      (baseline: 25 files / 375 tests; +12 = the 8 tests in the rewritten
      `MaConnectAlert.test.tsx` plus +4 net in `api.test.ts` (38 → 42 — four new
      MA sign-in calls, and the one pre-existing MA status case retyped for the
      fifth field). `StatusView.test.tsx` keeps its 7 tests, retyped for the new
      props: no test was deleted, and its `it(` count is identical to HEAD's.)
  cd frontend && npm run lint
    → exit 0: (no output from `eslint .`)
  cd frontend && npm run build
    → exit 0: `✓ built in 1.49s` (`tsc -b` clean; the pre-existing >500 kB chunk
      advisory only)
  cd frontend && npm run test:e2e
    → exit 0: `52 passed (1.4m)` (baseline 46; +6 = e2e/ma-auth.spec.ts,
      3 tests × 2 ingress shapes)
  cd frontend && npx playwright test e2e/ma-auth.spec.ts e2e/ma-status.spec.ts
    → exit 0: `8 passed (6.6s)` (run together ON PURPOSE: ma-auth.spec.ts mutates
      the shared credential row, so this proves it returns the harness to the
      `token_source: "none"` arm that ma-status.spec.ts asserts)
  cd frontend && npx tsc -b --pretty false
    → exit 0 (no emit errors — catches what vitest's transform does not)
  python3 scripts/test_factory_gate.py
    → exit 0: `ALL PASS`
  python3 scripts/test_build_workflow.py
    → exit 0: `ALL PASS`
  python3 scripts/check_contract_consistency.py
    → exit 0, no FAIL/ERROR lines. Two WARN-level single-mention advisories
      remain (`bridge_disabled`, `get_homeassistant_system_user`) — both
      pre-existing, both for fields belonging to OTHER units, advisory unless
      `--strict`. `ma_credentials` no longer appears as a WARN: it is now named
      by backend code and tests, which is what the check asks for.
  targeted (during development, each after its red-first run):
    tests/test_ma_credentials.py   → 34 passed
    tests/test_ma_auth_api.py      → 38 passed
    tests/test_ma_status_api.py    → 21 passed
    tests/test_ma_status_docs_auth.py → 13 passed
    the four MA files + test_db_migrate.py → 120 passed
    tests/test_db_migrate.py       → green with [4, 5, 6, 7, 8, 9]
    npx vitest run src/components/MaConnectAlert.test.tsx src/views/StatusView.test.tsx
                                   → 15 passed

DEVIATIONS — items touched that are NOT in the unit spec, or spec text not followed literally
  - **`GET /api/ma/auth/credential` is a route the frozen contract does not
    list.** The contract requires the Connected state to show `created_at`, and
    U04's published-schema pin (`test_the_published_openapi_schema_is_the_frozen_fields`)
    forbids a sixth field on `/api/ma/status` without a declared, pinned change.
    A separate read-only route keeps U04's shape intact; it answers
    `{"connected", "created_at"}` and never the token. If the reviewer prefers
    the fifth status field instead, that is a one-file swap plus re-typing
    U04's four shape pins — I chose not to edit another unit's frozen pins.
  - **The state rides INSIDE `return_url`, not beside it.** The contract fixes
    the login query to exactly `{return_url, device_name}` and the callback's
    query to `state` + `code`. MA appends only `code=` to `return_url`
    (`build_code_redirect_url`, read on 2026-12-05) and forwards no unknown
    parameter, so an beside-it state would be dropped by MA. Composing the state
    into the callback URL satisfies both literals ("query `state` + `code`" at
    the callback) without assuming MA echoes anything. Pinned:
    `[…returnUrl.searchParams.keys()] == ["state"]` in e2e and the
    `set(params) == {"return_url", "device_name"}` login pin.
  - The spec names `backend/tests/mock_ma_server.py` / `ma_fixtures.py` for the
    MockMA extension; only `ma_fixtures.py` exists, so `MINTED_TOKEN`,
    `auth/token/create`, `mint=` and `reject_token=` went there.
  - The e2e spec does NOT drive the `needs_reauth` arm. It needs MA to refuse a
    token it previously accepted; the standalone e2e mock MA is one shared
    default instance and putting it into that mode would flip the MA-dependent
    assertions in the other five specs. The arm is pinned in vitest (component)
    and at the route boundary in `test_ma_auth_api.py`, and the reason is
    written in the spec file's header comment.
  - `.ai-dlc/app-distribution/unit-05-ma-signin-flow.md` frontmatter stays
    `status: pending` and its checkboxes unchecked. Per AGENTS.md's human-duties
    list ("sync unit `status: pending → completed` + the backlog") and the
    precedent in `git log` — every flip is a separate human commit
    (`a04b7f6 docs(ai-dlc): mark unit-04-media-source-mirror completed`), and
    `unit-04-ma-connection-status.md` is still `pending` on develop even though
    U04 merged as #83. Flipping it in the unit's own PR would preempt the
    acceptance step.
  - `SignInStateStore._purge` is a comprehension over `(state, expires_at)`
    rather than the tuple-unpacking loop ruff first flagged (B007). Behaviour is
    identical; the pinned arms (TTL expiry, purge-on-issue) are green.
  - Process slip, disclosed: I mutated `backend/app/db/schema.py` in the
    harness before backing it up, recovered it with `git checkout` and rebuilt
    the v9 tuple from this unit's own diff, then verified with
    `test_migrations_ships_the_v4_through_v9_tuples`,
    `test_v9_lands_on_a_fresh_database` and the four cross-file version pins.
    Every other mutated file was restored from a pre-mutation copy and
    `cmp`-verified.
  - `PROBE_PATH = "/ma/auth/state"` was left in `app/ma_auth.py` as a dead
    constant by an earlier iteration; `grep -rn PROBE_PATH app/ tests/` showed
    no consumer, so it was deleted (no route registers it).
  - Docs beyond the spec's list: `docs/ma-auth.md`'s troubleshooting table
    gained the reauth row and the sign-in rows (the spec asks for the sign-in
    section); the F1–F6 citation blocks U04 froze were left untouched.
    `tests/test_ma_status_docs_auth.py` re-emits the docs' JSON samples from the
    REAL route, so the two samples that changed (`token_source: "signin"`,
    `needs_reauth`) were regenerated from the handler rather than typed — the
    test still compares against what the route actually answers.

INVARIANTS touched (numbers re-read against the index table in
  .agent/invariants.md — every row below was opened and read, not recalled)
  EDITED (the unit's frozen contract requires exactly these, and only these):
    18 - index row now reads "MA is reached only through its command API;
         config `MA_BASE_URL`/`MA_ACCESS_TOKEN`/`MA_STREAM_BASE_URL` from the
         environment, with `MA_ACCESS_TOKEN` overridable by the app-DB-stored
         sign-in credential (app-distribution D3, 2026-12-03)". Verified
         character-for-character against the spec's quoted text; the two
         surrounding `|`-columns preserved. The body paragraph (lines 161-180)
         is UNCHANGED — the spec says "row 18", and the body's MA-2.10.x
         findings are still true.
    30 - WHY block gained the D5 qualification sentence verbatim ("The
         MA-write-surface claim scopes library/playlist mutations;
         `auth/token/create` is a credential-creation write on the auth surface,
         reachable only from the sign-in callback (app-distribution D5)."). No
         other invariant text changed; nothing renumbered.
    AGENTS.md - "…come from environment with sane defaults, or from the Music
         Assistant sign-in credential stored in the app DB (intent 10 /
         app-distribution D3)." Verified verbatim (whitespace-normalised).
    What a test CAN pin of that vocabulary:
    `test_the_credential_grammar_is_the_frozen_vocabulary` asserts the code's
    `TOKEN_SOURCES` is exactly `{"option", "signin", "none"}` (and
    `test_ma_status_api.py` pins the published `Literal` to the same set), so
    the three words row 18 names are the words the code speaks. Nothing reads
    `.agent/invariants.md`, so the sentences themselves are verified by reading
    them against the spec's quotes (done, above) and by the reviewer's diff —
    not by a test, and the report does not claim one does.
  Touched, pinned by new tests (not edited):
    5  - Raw SQL via aiosqlite, no ORM: `app/db/ma_credentials.py` is three
         parameterised statements and imports nothing but `Database`/`now_utc`.
    16 - `created_at` is UTC ISO-8601 TEXT from `now_utc()`:
         `test_created_at_is_now_utc_format` matches the stamp against the same
         `STAMP` regex the other repos use, and the replace path re-stamps.
    17 - The single shared connection is the writer: `store_credential` and
         `delete_credential` each run inside one `db.transaction()` — the
         replace-then-read cannot interleave with another writer.
    8  - Every MA call goes through `app/ma/`: the new `create_token` is a
         client method, the callback's throwaway client is a sibling of the
         app's own (`with_access_token`, same transport), and the disconnect
         route provably issues NOTHING (`mock.requests == []`).
    14 - Bare path + `X-Ingress-Path` prefix honoured: the four routes are on
         the `/api` mount behind the same middleware, and the absolute URLs they
         emit (return_url, the success redirect) are composed from
         `request.state.ingress_path` with the `X-Forwarded-Prefix` fallback —
         the same composition `app/subsonic/envelope.py` uses. Three pins, plus
         the e2e prefixed shape asserting the prefix inside `return_url`.
    10 - Same claim from the API/static side; the credential and status routes
         answer under the prefix (asserted by pathname in e2e).
    23 - No base-class exception handler: `app/ma_auth.py` registers NONE (its
         routes answer their own failure arms) and the module is included with
         the same `include_router(..., prefix="/api")` pattern as its siblings.
         Pinned by `test_the_routes_are_on_the_api_mount_and_need_no_credential`
         and `test_the_callback_is_get_only` (405, not a fallthrough).
    25 - The SPA sets no identity header: `getMaCredential`/`postMaDisconnect`
         are plain `apiFetch` calls like every other (api.test.ts pins the URL
         composition through `apiUrl`, including the prefix).
    26 - The e2e harness builds `frontend/dist` itself; this spec asserts the
         Connected/Connect states rather than the U2 placeholder, so it cannot
         pass against a stale build.
    20 - Options bridge: the resolution helper reads the environment AT CALL
         TIME through `MAConfig.from_env()`, which is the bridge's exported
         post-bridge view, and reuses the bridge's own blank rule — the reason
         `MA_ACCESS_TOKEN="   "` is the same arm as absent
         (`test_stored_credential_used_when_the_option_is_blank` both params).
  NOT touched, deliberately: 1-4, 6-7, 9, 11-13, 15, 19, 21-22, 24, 27-29,
    31-39. This unit adds no track/favourites/playback/mirror/subsonic/sync/
    stats surface, no new image or workflow surface, and no new HA client. It
    does NOT re-open 30's write-surface claim (see the D5 sentence above) and
    does NOT touch 33's credential matrix — the MA credential is a different
    credential with a different reader (the MA client), not the sync matrix.

UNKNOWN — behaviour I could not explain
  - none for the implementation. One open question for U06/human: whether MA's
    login page renders the `device_name` hint (sonduit passes `sonduit`) or
    whether the name only appears on the minted token in MA's token list. The
    docs claim the latter (which the pinned client source supports) and make no
    claim about the former.

NOT VERIFIED — implemented but not exercised, and why
  - **The real Music Assistant round trip** (the spec's own NOT VERIFIED list,
    deferred to U06 + the distribution-duties issue): a browser completing
    MA's login page, the `sonduit` token appearing in MA Settings → Profile, and
    the minting identity being the signing-in user. The e2e drives every route
    sonduit owns but stops at MA's login page, which the standalone mock does
    not serve — its observable is the redirect URL, not MA's UI.
  - **MA's consent step for a cross-origin `return_url`.**
    `is_allowed_redirect_url` returns `"external"` (user consent) for a return
    target that is not same-origin/localhost/RFC-1918/configured. On the
    documented HA install (private network) it is `"trusted"`, which is what the
    docs describe; the consent-click path cannot be exercised without a real MA
    on a public URL.
  - **MA's session-token TTL and the long-lived token's expiry** — intent
    Non-goal: the needs-reauth banner is the re-entry rather than a pre-emptive
    refresh. `needs_reauth` is verified only against a mock that refuses.
  - **Container/ingress verification** (`docker build`, `docker compose up`,
    HA ingress for real): manual (human) work under the tests-only device
    policy (2026-10-12). The ingress behaviour is verified at the HTTP layer in
    both shapes, not through a real proxy.
  - **Multi-worker / multi-process state**: the pending-state store is
    in-process by design (documented in `SignInStateStore`'s docstring); a
    deployment with more than one uvicorn worker would need sticky sessions. Not
    exercised — sonduit ships one worker in `app/Dockerfile`.
  - **Concurrent sign-ins** (two browsers signing in at once): the store keys on
    the nonce so they cannot collide, but only sequential sign-ins are tested.
  - `app/long_description.md`'s rendering inside the HA store UI (docs text;
    the container/store install is human work).
