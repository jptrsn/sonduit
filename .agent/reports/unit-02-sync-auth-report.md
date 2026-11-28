# Unit 02 (sync-auth) — report

UNIT 02 (sync-auth): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of `.ai-dlc/local-file-sync/unit-02-sync-auth.md` —
    a credential gate over the existing `subsonic_credentials` table whose row is the
    ONLY identity (`request.state.sync_user_id`, never a header, intent-8 D1), two
    mechanisms only (`Authorization: Bearer <apiKey>` against the at-rest sha256 list,
    `Authorization: Basic base64(user:pass)` accepting clear or `enc:`-hex through the
    IMPORTED `app.subsonic.auth` helpers), one 401 shape for every failure arm, served by
    a handler registered for the `SyncUnauthorized` CLASS only (invariant 23), on a
    router carrying `prefix="/api/sync"` so the Ingress middleware gives bare+prefixed
    duality by construction (invariants 10/14).
  Did you run it: YES — the behaviour was observed through FastAPI `TestClient` against a
    real temp-file SQLite DB (mocked MA, no live services, per the tests-only policy).
  What you observed: `uv run pytest -q` → **1341 passed, 1 warning** (1292 inherited green
    unmodified + 49 new in `tests/test_sync_auth.py`). The 49 were **red before the
    modules existed** (collection error: `No module named 'app.sync.api'` — recorded
    below). Four source mutations each turned the intended subset red and nothing else
    broke, and each was reverted before the final gate pass: dropping the
    `include_router` line → 38 failed / 9 passed; replacing
    `@exception_handler(SyncUnauthorized)` with `@exception_handler(Exception)` → 8 failed;
    deleting the blank-secret refusal → exactly 1 failed
    (`test_blank_secret_row_never_authenticates_basic`); making the identity read
    `X-Remote-User-Id` first → exactly 2 failed
    (`test_spoofed_remote_user_header_changes_nothing`,
    `test_authenticate_sync_sets_state_and_never_reads_remote_user_headers`).
    The criterion that is NOT observable from here — container/live HA-MA smoke — is under
    NOT VERIFIED, and it is not the point of this unit, so the status is COMPLETE.

STEPS (the unit's four build steps, in order)
  - Step 1 `tests/test_sync_auth.py` written FIRST → red at collection:
    `ModuleNotFoundError: No module named 'app.sync.api'` (reproduced by moving both new
    modules out of the tree and re-running the file — with the wiring already present it
    surfaces through `conftest.py:5 → app/main.py:39: from app.sync.api import ...`, and on
    a tree where `main.py` is still unwired it comes from the test file's own import). No
    `app/` file existed yet; the file is the specification.
  - Step 2 `app/sync/auth.py` (gate, constant-time, silent) → the direct-`authenticate_sync`
    arms (state writes, header-lookup spy, no-stale-state) and every failure arm went green.
  - Step 3 `app/sync/api.py` (router + probe + specific-class handler) + the two `main.py`
    wiring lines (`register_sync_error_handlers`, `include_router(sync_router)` with **no**
    prefix argument, since the router already carries `/api/sync`) → the HTTP arms, the
    exact-body pins, the 200-control and the invariant-23 canary went green.
  - Step 4 ingress duality (identical status+body bare and under
    `X-Ingress-Path: /api/sonduit`, accepted AND refused arms) + the segment-aware
    foreign-prefix 404 → green; `app/ingress_guard.py` and the middleware untouched.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - `GET /api/sync/ping` with `Authorization: Bearer <KEY_A>` against a row whose
    `api_key_hash` is the sha256 hexdigest of that key → 200 with body exactly
    `{"ok": true, "user_id": "usr-alpha"}` (the row's user_id, read back off
    `request.state.sync_user_id` in the route).
  - The same route with `Authorization: Basic base64(alice:sesame)` → 200,
    `{"ok": true, "user_id": "usr-alpha"}`; with `alice:enc:<hex-of-sesame>` → 200 as
    well (so the `enc:`-hex arm really decodes before comparing, and it runs through the
    IMPORTED helpers — the test asserts `app.sync.auth._check_password is
    app.subsonic.auth._check_password`, and greps the module source for a local
    `def _check_password` / `def _password_from_param` so a copy cannot pass).
  - Second credential row (`bob` / `usr-beta`, distinct username because `username` is
    UNIQUE) → `Bearer <KEY_B>` and `Basic bob:sesame-b` both answer `user_id: "usr-beta"`
    while `alice`'s arms still answer `usr-alpha` in the same client — the identity follows
    the row, four arms in one test.
  - A row inserted by raw SQL with `api_key_hash = hashlib.sha256(key).hexdigest()` →
    200 for that key (build-step-1's "row with `api_key_hash` = sha256 of the presented
    key" verified at the DB level, not assumed from the repo helper).
  - Each refusal arm answered **401 with the byte-exact body**
    `{"error": {"type": "sync_unauthorized", "detail": "Valid sync credentials are required"}}`
    and **no 500**: no header at all; `Bearer`; `Bearer `; `Bearer extra spaces`;
    `Bearer Bearer`; `Basic`; `Basic @@@@`; `Basic Y` (bad base64 length); a base64 blob
    with no `:`; a non-UTF8 blob; `Basic` of `":"` (blank user AND password); non-ASCII
    Bearer and Basic payloads (sent as raw bytes — httpx refuses non-ASCII header values,
    so the latin-1 wire form is what reaches the gate); `Digest username=alice`;
    `Negotiate`; an empty header value; unknown key; wrong password (clear and `enc:`-hex);
    unknown user; and the blank-`password_secret` row under Basic (blank, `"anything"`,
    and `enc:`-of-empty).
  - The blank-secret arm is pinned at BOTH ends: `Basic blankuser:` and
    `Basic blankuser:anything` are refused, and `Bearer <BLANK_KEY>` on the same row
    answers 200 — the trap is secret-reading, not the row being unusable (same shape as
    `test_subsonic_auth.py`'s G4 test). Deleting the refusal from the source turns exactly
    that one test red, so the pin is live, not decorative.
  - `base64.b64decode(credential, validate=True)` is load-bearing: `Basic YWxpY2U6 c2VzYW1l`
    and its newline-folded twin are refused at 401, while the same strings decoded WITHOUT
    `validate=True` (verified directly in the interpreter) yield `b'alice:sesame'` — i.e.
    the permissive default would silently authenticate a mangled header as alice.
  - Header spoofing: the identical request carrying `X-Remote-User-Id: victim` and
    `X-Remote-User-Name: victim` still returns the credential row's `user_id`, for both
    mechanisms; `X-Remote-User-Id` ALONE answers 401. Beyond the response pin,
    `test_authenticate_sync_sets_state_and_never_reads_remote_user_headers` drives
    `authenticate_sync` directly on a real `Request` whose `headers` is a recording
    subclass of `starlette.datastructures.Headers` (not a mock — real header parsing, just
    observed) and asserts the list of looked-up names contains NO `x-remote-user-*`, while
    `Authorization` and `X-Forwarded-For` are present to prove the spy does record reads.
    Making the gate read the header first turns this test AND the response test red.
  - A refused request leaves NOTHING on `request.state`: for four failure arms,
    `authenticate_sync` raised `SyncUnauthorized` and `hasattr(request.state,
    'sync_user_id')` / `'sync_auth_method'` were both False afterwards.
  - Invariant 23, three ways: (a) `register_sync_error_handlers` on a fresh `FastAPI()`
    adds EXACTLY `{SyncUnauthorized}` to `exception_handlers` — `Exception`,
    `ValueError`, `TypeError`, `RuntimeError`, `KeyError` are all absent; (b) the
    telemetry canary (corrupt counters, six of seven D10 keys) still answers **500** with
    no `sync_unauthorized` in the body, i.e. the new handler did not become a catch-all;
    (c) a `ValueError` raised on an unrelated route of a bare app carrying the sync
    handler still answers 500, not the sync 401 body.
  - Ingress duality: `GET /api/sync/ping` bare, the bare path carrying
    `X-Ingress-Path: /api/sonduit`, and `/api/sonduit/api/sync/ping` carrying the same
    header all return the same status AND the same JSON for two accepted arms and three
    refused arms; and `/api/sonduit-extra/api/sync/ping` under the same header still 404s
    (the middleware's segment-awareness is untouched).
  - Two-claim control (the 401s are gate behaviour, not a 404 shadow): the same client
    answers 200 for a good credential on the SAME path, while an unregistered
    `/api/sync/nope` under a valid credential answers 404 — so acceptance is route-specific
    and refusal is credential-specific. The route table itself is pinned to exactly
    `{"/api/sync/ping"}` with `prefix == "/api/sync"` and `tags == ["sync"]`.
  - D2's "off until configured": with no rows in `subsonic_credentials` (the conftest
    scrubs `SUBSONIC_*`), `GET /api/sync/ping` with a valid-looking key answers 401 with
    the structured body — then, after seeding a row in the same client, 200 (the harness
    canary that the 401 was not a missing route).
  - Credentials are header-only: `GET /api/sync/ping?apiKey=<KEY_A>&u=alice&p=sesame`
    with no `Authorization` answers 401 — the Subsonic query-param carrier is not a sync
    credential (it would put secrets in URLs and access logs).
  - The scheme match is exact: `bearer <KEY_A>` and `basic <blob>` are refused 401 while
    `Bearer ` / `Basic ` are accepted (documented under ASSUMPTIONS).
  - Log silence, with its own harness canary: after eight requests carrying real keys and
    passwords, no app-level log record contains any of `KEY_A`/`KEY_B`/`BLANK_KEY`,
    the wrong key, `PASS_A`/`PASS_B`, `not-sesame`, the sha256 digest, or the base64 blob;
    and a secret logged deliberately on the `app.sync.auth` logger immediately BEFORE the
    assertions does show up, so the absence above is a claim rather than an empty capture.
  - Fresh-factory wiring: `create_app(db_path=…, ma_client=MockMA().client())` has
    `SyncUnauthorized` in `app.exception_handlers`, 401s before any row exists and 200s
    after a repo insert — the two `main.py` lines are what makes that true (deleting the
    `include_router` line turns 38 of the 49 tests red).

NOT VERIFIED — implemented but not exercised, and why
  - `docker build` / `docker compose up` for the new surface — manual (human) work under
    this repo's tests-only device policy (2026-10-12). Not the point of this unit.
  - Live Home Assistant / Music Assistant smoke (a real sync client against a real
    install, and the real `SUBSONIC_*` bootstrap row from `/data/options.json` through the
    invariant-20 options bridge) — no live services reachable from here; the env-bootstrap
    path itself is inherited behaviour already pinned by `test_subsonic_auth.py`, and this
    unit adds no bootstrap code.
  - Real third-party sync-client interop (which `Authorization` spellings a given client
    emits) — no client available; only the two spellings the frozen contract names are
    accepted, so an interop surprise would be a 401 rather than a security issue.
  - Behaviour behind the B1 source-IP allowlist (`SONDUIT_INGRESS_ALLOWLIST` set): the
    conftest scrubs it, and the gate runs outermost BEFORE routing, so a foreign peer
    would see the plain 403 rather than the sync 401. Not exercised here; the middleware
    is untouched by this unit.

DEVIATIONS — anything not done as the unit specified
  - The `Authorization` scheme match is EXACT (`Bearer` / `Basic`), not RFC 9110's
    case-insensitive one, and `Bearer a b` (more than two space-separated parts) is
    malformed. The frozen contract names the two schemes literally and refuses "any
    other … Authorization header", so refusing what it does not name is the fail-closed
    reading; the alternative (accepting `bearer`/`bAsIc`) widens the accepted credential
    surface beyond the contract, which a builder must not do unilaterally. Pinned by
    `test_authorization_scheme_is_matched_exactly` so the choice is visible and one line to
    change if the reviewer prefers the RFC reading.
  - `tests/test_sync_auth.py` adds no fixture to `conftest.py` and does not extend the
    autouse env-scrub lists: `SUBSONIC_*` (the credential bootstrap) and
    `SONDUIT_MA_LOCAL_PATH` are already scrubbed by existing autouse fixtures, and this
    unit's rows come from direct repo inserts, so there is nothing new to scrub.
  - No new dependency, no `pyproject.toml`/`uv.lock` change (stdlib `base64`/`binascii`
    only), no schema change, no `.ai-dlc/` edit.

GATES
  `cd backend && uv run pytest -q`:
    -- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
    1341 passed, 1 warning in 167.67s (0:02:47)
    (the warning is the pre-existing `StarletteDeprecationWarning: Using httpx with
    starlette.testclient is deprecated` from `fastapi/testclient.py`; baseline on develop,
    before this unit's files, was `1292 passed, 1 warning in 165.16s`)
  `cd backend && uv run pytest -q tests/test_sync_auth.py`:
    49 passed, 1 warning in 2.06s
  `cd backend && uv run ruff check .`:
    All checks passed!
  `cd backend && uv run ruff format --check .`:
    116 files already formatted
  Frontend quartet: not applicable (the unit's Discipline is `backend`; no `frontend/`
    file and no surface the SPA consumes changed — the sync router is a new prefix, the
    Ingress middleware and static serving are untouched).

UNKNOWN — behaviour you could not explain
  - None outstanding. One thing worth a reviewer's eye: `Headers.__getitem__`/`get`
    both land in the recording spy's `accessed` list, so a single logical read can appear
    twice; the pin asserts an empty `x-remote-user-*` subset, where duplicates are harmless.

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - `GET /api/sync/ping` → `{"ok": true, "user_id": <cred row>}`: `<cred row>` is read as
    the row's `user_id` (the contract's own phrasing elsewhere names
    `request.state.sync_user_id = row['user_id']`, and the acceptance criterion says the
    state value is "observed in the ping response"). The route reads it off
    `request.state`, so a response can only be produced by a row the gate verified.
  - 401 (not 401 + `WWW-Authenticate`): the frozen body and status are pinned exactly and
    the contract names no challenge header; adding one is a surface change, so it was not.
  - `X-Ingress-Path: /api/sonduit` with the prefix-stripped path (build step 4) is sent as
    the full prefixed path on the wire (`/api/sync/ping` + the header), matching the
    existing duality pattern in `test_ingress_path.py` / `test_playlists_api.py`, where the
    middleware strips the prefix before routing.
  - Two `Authorization` headers on one request: verified in the interpreter that
    `Headers.get`/`__getitem__` return the FIRST raw pair, so the gate authenticates
    against the first only and a second header cannot override it. Left as the framework's
    behaviour (no bespoke duplicate handling); the unit's arms cover a single header.
  - `authenticate_sync` takes `db` as a parameter (frozen) while the route obtains it from
    `request.app.state.db` via the local `_db` helper — the siblings' convention.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - B1 (ingress source-IP gate): untouched, and its operator duty (ship the option set at
    store submission) is unchanged. This unit does not weaken it: the allowlist middleware
    still runs outermost, before routing and before the sync gate.
  - B2 (per-item stream URLs need the queue flow): untouched; no stream URL appears here.
  - B3 (path source): closed 2026-11-25 via the approved amendment; this unit reads no file
    path at all — the credential gate and the probe route touch no eligibility code.

FINDINGS (not fixed)
  - `aiosqlite`'s own DEBUG logger reprs every statement's bound parameters, so at DEBUG
    level the recoverable `subsonic_credentials.password_secret` lands in the application
    log via `upsert_bootstrap`. Pre-existing DB-layer behaviour (the subsonic bootstrap has
    always written it), out of this unit's scope, and the reason the log-silence pin is
    scoped to the `app*` loggers rather than the whole capture. Worth a look in the same
    pass that closes B1's operator duty (a `logging` level floor, or filtering parameters in
    the aiosqlite logger).
  - `app/sync/eligibility.py`'s docstring is the only other file in the package; nothing in
    this unit consumes or contradicts it.
  - The unit spec's frontmatter still says `status: pending`; syncing it to `completed` is
    the human's post-merge step (`.ai-dlc/` is off-limits to builders).

INVARIANTS APPENDED
  - `.agent/invariants.md`: **33** — the `/api/sync` surface is gated by
    `authenticate_sync`, its identity is the credential row and never an
    `X-Remote-User-*` header, its 401 handler is registered for `SyncUnauthorized` alone,
    and the credential matrix may not be forked to read query params or a second secret
    store. WHY recorded there (forgeable header identity outside the proxy trust domain;
    two gates over one table drifting toward the permissive definition of a valid secret;
    secrets in URLs). Reviewer: this is the one non-code file in the diff besides the
    report.
