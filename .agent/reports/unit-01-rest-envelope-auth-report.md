# Unit 01 (rest-envelope-auth) — report

UNIT 01 (rest-envelope-auth): COMPLETE

GO/NO-GO CHECK
  What it was: The unit's point is that every `/rest/*` answer is a
    subsonic-response envelope and the D2 four-method auth matrix works
    end-to-end (success + every failure code) through the real app stack
    (middleware → dispatch → auth → envelope), bare and under Ingress.
  Did you run it: YES
  What you observed: `uv run pytest -q` → 726 passed / 3 skipped (all 62
    subsonic tests + 4 v4-migrate tests green; the pre-existing 660/3
    unaffected); plus a personal TestClient smoke (OBSERVED 9–13 below)
    that exercised each auth method and failure code directly. Nothing in
    this unit required a container (no Dockerfile/config-parse change is
    observable outside Supervisor — see NOT VERIFIED).

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA)
  - `uv run pytest -q` (orchestrator, every step + final) → red run at
    Step 1 was `4 failed, 660 passed, 3 skipped, 1 warning, 3 errors`
    (three files import-error on `app.subsonic.envelope` /
    `app.db.subsonic_credentials`, four migrate tests fail on
    `MIGRATIONS`/`SCHEMA_VERSION`) — the TDD red run precedes all
    implementation; the red set shrank only at Steps 3–4 to
    `726 passed, 3 skipped`.
  - `test_subsonic_auth.py` (29 tests) observed the full D2 matrix through
    `conftest.client`: `test_clear_text_password_ok` /
    `test_enc_hex_password_ok` (p clear + `enc:`-hex), `test_salt_token_ok`
    and `test_salt_token_uppercase_hex_ok` (t = md5(secret+s), case-
    insensitive), `test_api_key_without_username_ok`, wrong p/t → 40,
    unknown user → 40, `apiKey`+`u` → 43, unknown key → 44, `p`+`t/s` and
    `apiKey`+`p` → 43, none → 40, lone t / lone s → 40, missing v/c/u → 10
    — every failure asserted at HTTP 200 inside the failure envelope with
    the fact-3 fields (each negative runs a same-test `/rest/ping` ok
    control — two-claim rule).
  - `test_subsonic_system.py::test_get_user_exact_role_table` → the getUser
    payload equals the D3 role table (12 booleans + `username` + `email
    ""` + `folder [1]`); `test_get_user_foreign_username_50` → 50;
    `test_get_scan_status_counts_tracks` seeded 3 rows via
    `get_or_insert_track` and observed `{"scanning": false, "count": 3}`.
  - `test_subsonic_envelope.py::test_ping_success_envelope_exact_keys` →
    the success body carries exactly status/version "1.16.1"/type "sonduit"/
    serverVersion "1.0.0"/openSubsonic/serverUrl and NO payload key;
    `test_server_url_prefixed_path_is_duality` → identical body and
    serverUrl bare vs `X-Ingress-Path: /api/sonduit` + full prefixed path
    (invariant 14 both shapes, no trailing slash);
    `test_view_suffix_parity` → `/rest/ping` and `/rest/ping.view`
    byte-equal; `test_f_xml_rejected` → code 0 + "XML output not supported";
    `test_f_jsonp_wraps_callback` → body `cb(...)` parsing to the ok
    envelope; `test_form_post_urlencoded_body` → POST urlencoded args
    authenticate and dispatch; `test_params_merges_query_then_form_last_
    wins` → `getlist("id") == ["3","1","2"]` order-preserved;
    `test_unauthenticated_unknown_method_gets_auth_error` → 40 (not 404)
    for anonymous unknown methods.
  - Bootstrap (own TestClient + `MockMA(fail="connect")` for the MA-down
    shape): env set → one row for `default` with the recoverable secret +
    sha256-list keys; upsert re-run leaves one row; `SUBSONIC_API_KEYS`
    entries <32 chars skipped with the row still created (hash NULL);
    username-without-password → no row; env absent → zero rows AND every
    `/rest` call 40s; app starts with MA unreachable.
  - `test_db_migrate.py` (10/10) → MIGRATIONS ships only `(4, …)`; fresh
    migrate → version rows exactly `[4]` + `subsonic_credentials` with the
    frozen columns; second migrate row-identical; a v3-shaped file
    (rows `[3]`, no v4 table) upgrades to `[3, 4]` and stays row-identical
    on re-run.
  - Personal TestClient smoke (orchestrator, MockMA, repo-seeded creds,
    no committed file): p-clear ok; p-enc ok; UPPERCASE token ok; apiKey ok
    and tokenInfo returns `{"username": "alice"}`; wrong-p 40; apiKey+u 43;
    unknown-key 44; no-creds 40; multi p+t/s 43; missing v 10; unknown
    method HTTP 404 + `{"code": 0, "message": "Unknown OpenSubsonic API
    call"}` with `.view` byte-equal; duality serverUrl
    `http://testserver/api/sonduit`; f=xml → 0 + frozen message; f=jsonp →
    `cb(`-prefixed body, `application/javascript`; POST urlencoded ok;
    foreign getUser 50; getLicense exact fact-12 dict; extensions exactly
    `formPost`/`apiKeyAuthentication` each `versions: [1]`.
  - `uv run ruff check .` → `All checks passed!`;
    `uv run ruff format --check .` → `87 files already formatted`.
  - Invariant-23 regression pin `test_telemetry_counter_corruption_still_
    500s` stayed green throughout (the SubsonicError handler is registered
    for the specific class only).

NOT VERIFIED — implemented but not exercised, and why
  - Real-client conformance (Symfonium / Ultrasonic / DSub / feishin
    against a live sonduit) — optional manual (human) follow-up per the
    intent's verification policy; never claimed here.
  - The `app/config.yaml` SUBSONIC_* options are Supervisor-parsed config:
    the container/Supervisor parse (and the invariant-20 entrypoint
    applying them to env) is manual (human) per the tests-only device
    policy — no Dockerfile change was made (N/A expected). The env→row
    path itself IS covered (bootstrap tests drive `os.environ` directly).
  - `serverUrl` host fidelity behind a real reverse proxy (X-Forwarded-*
    only as good as the proxy's headers) — untestable in-process.
  - `getScanStatus.count` against a live MA-populated library — only the
    seeded-lazy-rows path is exercised (by design; catalog is the lazy
    subset, D5).

DEVIATIONS — anything not done as the unit specified
  - `backend/tests/test_repo_priorities.py` (OUTSIDE the unit's file-
    ownership list): its two bookkeeping tests hardcoded a fresh migrate()
    landing on version `[3]` — an artifact of the pre-MIGRATIONS
    `migrate()`, unsatisfiable alongside the frozen `SCHEMA_VERSION = 4` +
    MIGRATIONS contract (`test_db_migrate` pins fresh → `[4]`). The frozen
    contract governs; repointed both to SCHEMA_VERSION-relative assertions
    (current version recorded exactly once; row-identical re-runs; commit
    1105a34). A failing test adjusted to the spec-mandated change — said
    here explicitly, per the verification protocol.
  - Unit-spec Step 2 says "duality + serverUrl tests green" at that step,
    but those tests need ping to authenticate (no auth exemptions) and the
    tests import the Step-3 credentials repo at module top — unachievable
    inside Step 2's own scope. Ruled A3 before briefing: per-step gates
    checked for no-regression (red set never grows), real green at Steps
    3–4. Process adaptation, not a behaviour change.
  - Step-4 brief froze router.py to "import + ONE merge line, no auth
    import" while R3 (ledger ruling, pinned by Step-1 test
    `test_unauthenticated_unknown_method_gets_auth_error`) requires auth
    before the unknown-method 404. The ruling governs: dispatch authenticates
    ONLY in the handler-miss branch after the common-param checks
    (router.py, commit eeeb6f7). The brief sentence was the orchestrator's
    error; behaviour matches R3 exactly (anonymous unknown → 40, never 404).
  - `envelope.ok()` decides JSONP from query params only (sync signature
    per A2): a formPost POST asking `f=jsonp` in the BODY gets plain JSON.
    jsonp is a browser-GET technique; no named client combines the two.
    Recorded rather than widened the frozen signature for.

GATES
  uv run pytest -q:
    `726 passed, 3 skipped, 1 warning in 36.50s`
    (Step-1 red run, recorded before implementation:
    `4 failed, 660 passed, 3 skipped, 1 warning, 3 errors`)
  uv run ruff check .:
    `All checks passed!`
  uv run ruff format --check .:
    `87 files already formatted`
  (frontend gates: N/A — no frontend/ file touched in any step; the four
  frontend gates run once at intent close.)

UNKNOWN — behaviour you could not explain
  - none. (Process note, not behaviour: the Step-2 sub-agent's first
    session died with zero writes; resumed via task_id and delivered.
    Logged in the run ledger.)
