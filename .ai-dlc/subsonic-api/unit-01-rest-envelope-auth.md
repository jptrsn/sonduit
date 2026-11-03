---
status: completed
workflow: tdd
depends_on: []
discipline: backend
---

# Unit 01: Subsonic Envelope, Auth, Credentials, System Endpoints

Intent D1/D2/D3/D9/D10 + facts 1–5, 12 are normative; the sub-agent briefs
quote the frozen shapes below verbatim. TDD: record the red run in the
report before implementation (the intent-4-U6 / intent-5-U1 precedent) —
these envelope/auth tests are the contract U2–U5 build against.

## Frozen contract

- Routes on one parent `APIRouter` (`app/subsonic/router.py`), paths
  literally `/rest/{method}`; the `.view` suffix is accepted by stripping a
  trailing `.view` before dispatch (both spellings hit one handler).
- Common params (fact 1): `u`, `v`, `c` required → error 10 when missing
  (auth-param errors per D2); `f` ∈ `{json, jsonp}` (+`callback`), absent →
  json, `xml` → error 0 `"XML output not supported"`. Query and
  `application/x-www-form-urlencoded` body params merge (formPost, fact 5);
  repeated keys keep list order.
- Envelope (fact 3): success
  `{"subsonic-response": {"status":"ok","version":"1.16.1","type":"sonduit",
  "serverVersion":"1.0.0","openSubsonic":true,"serverUrl":…,"<payloadKey>":…}}`;
  failure `{"subsonic-response": {"status":"failed","version":"1.16.1",
  "type":"sonduit","serverVersion":"1.0.0","openSubsonic":true,"serverUrl":…,
  "error":{"code":<int>,"message":<str>[,"helpUrl":<str>]}}}` at HTTP 200;
  unknown method → HTTP 404 + same failure body, message
  `"Unknown OpenSubsonic API call"`. `serverUrl` =
  `{scheme}://{host}{ingress_path}`, scheme from `X-Forwarded-Proto` else
  request URL, host from `X-Forwarded-Host` else `Host`, prefix from
  `request.state.ingress_path` (invariant 14), **no trailing slash**.
- Error codes: `0,10,40,41,42,43,44,50,70` (+30/20 defined, unreachable).
- Auth (D2/facts 2–4): `p` clear-text or `enc:`+hex-of-utf8; `t`+`s` with
  `t == md5(password_secret + s)` lowercase hex (compare case-insensitively,
  `hmac.compare_digest`); `apiKey` sha256-hex against `api_key_hash`,
  `u`-with-`apiKey` → 43, unknown key → 44; multi-mechanism → 43; none →
  40; wrong credentials → 40. `authenticate(request, db)` returns the row
  (dict with `user_id`, `username`) or raises `SubsonicError`.
- Schema v4 (`MIGRATIONS` version 4):
  `CREATE TABLE IF NOT EXISTS subsonic_credentials (user_id TEXT NOT NULL,
  username TEXT NOT NULL UNIQUE, password_secret TEXT NOT NULL, api_key_hash
  TEXT NULL, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)`.
  `Database.migrate()` applies each `MIGRATIONS` tuple
  `(version, statements)` only when its `schema_version` row is absent
  (base STATEMENTS keep running every start).
- System payloads (fact 12 + subsonic.org): `ping` → no payload key;
  `getLicense` → `{"license":{"valid":true,"email":"sonduit@localhost",
  "licenseExpires":"2099-01-01T00:00:00Z","allowedDownloads":500}}`;
  `getOpenSubsonicExtensions` → `{"openSubsonicExtensions":[{"name":
  "formPost","versions":[1]},{"name":"apiKeyAuthentication","versions":[1]}]}`;
  `tokenInfo` → `{"tokenInfo":{"username":…}}` (API-key requests);
  `getUser(username)` → `{"user":{username, email:"", folder:[1],
  scrobblingEnabled:true, adminRole:false, settingsRole:true,
  downloadRole:true, uploadRole:false, playlistRole:true, coverArtRole:
  false, commentRole:true, podcastRole:false, streamRole:true,
  jukeboxRole:false, shareRole:false}}` — foreign `username` (≠ the
  credential's) → 50; `getScanStatus` → `{"scanStatus":{"scanning":false,
  "count":<SELECT COUNT(*) FROM tracks>}}`; `startScan`/`getAvatar` → 0/70.
- Credential bootstrap (D2): `SUBSONIC_USERNAME`/`SUBSONIC_PASSWORD`/
  `SUBSONIC_API_KEYS` env (comma-separated ≥32-char keys) upsert one row
  for `DEFAULT_USER_ID` at lifespan startup after `migrate()`; absent/blank
  → no row; every failure logged, never raised (start must not block —
  the unit-03-criterion-6 shape). `app/config.yaml`: add options + schema
  `SUBSONIC_USERNAME: str`, `SUBSONIC_PASSWORD: password`,
  `SUBSONIC_API_KEYS: password` (entrypoint needs no change, invariant 20).

## Scope

- `backend/app/subsonic/__init__.py`, `envelope.py`, `auth.py`,
  `router.py` (parent + catch-all registered **last**), `system.py`
- `backend/app/db/subsonic_credentials.py` (repo: `upsert_bootstrap`,
  `get_by_username` NOCASE, `get_by_api_key`, `create_api_key_hash`);
  `app/db/__init__.py` exports
- `backend/app/db/schema.py` (`SCHEMA_VERSION = 4`, `MIGRATIONS`),
  `backend/app/db/database.py` (`migrate()` applies `MIGRATIONS`)
- `backend/app/main.py` — `include_subsonic(application)` +
  `register_subsonic_error_handlers(application)` (the specific
  `SubsonicError` class only — invariant 23) + bootstrap call in lifespan
- `app/config.yaml` (options above)
- Tests: `backend/tests/test_subsonic_envelope.py` (params/envelope/
  formats/serverUrl/duality/unknown-method + two-claim controls),
  `test_subsonic_auth.py` (the full D2 matrix),
  `test_subsonic_system.py` (the eight endpoints + roles + count),
  `test_db_migrate.py` extension (v4 applies once, second run no-op,
  v3→v4 upgrade from a pre-existing DB)

## Build steps

(one fresh sub-agent session per step; gates after each)

- **Step 1 — red tests** (`test_subsonic_envelope.py`,
  `test_subsonic_auth.py`, `test_subsonic_system.py`,
  `test_db_migrate.py` additions): write every completion-criterion test
  against the frozen shapes above; record the red run.
- **Step 2 — envelope + params + router + error handler** (`envelope.py`,
  `router.py`, `main.py`): ok/fail/jsonp/param-merge/require; catch-all →
  404 error 0; `SubsonicError` handler; duality + `serverUrl` tests green
  (invariants 10/14).
- **Step 3 — schema v4 + credentials repo + bootstrap** (`schema.py`,
  `database.py`, `subsonic_credentials.py`, `app/db/__init__.py`,
  `main.py` lifespan, `app/config.yaml`): MIGRATIONS + no-op second run +
  bootstrap idempotence tests green.
- **Step 4 — auth dependency + system routes** (`auth.py`, `system.py`,
  `router.py` include line): the D2 matrix, role table, count, 50/70/0
  answers all green.

## Completion Criteria

- [ ] Auth matrix observed end-to-end via `conftest.client`: all four
      methods pass, wrong password/token → 40 envelope, `u`+`apiKey` → 43,
      unknown key → 44, `p`+`t/s` together → 43, none → 40, missing
      `v`/`c`/`u` → 10 — envelope-shaped at HTTP 200 (tests; D2).
- [ ] `f=xml` → error 0; `f=jsonp&callback=cb` wraps as `cb(…)`; absent
      `f` → json (recorded deviation from the spec's xml default) (tests).
- [ ] Every response — success and failure — carries the fact-3 envelope
      fields; `serverUrl` correct bare and under `X-Ingress-Path:
      /api/sonduit` **and** when the path itself is prefixed (invariant 14
      both shapes) with no trailing slash (tests).
- [ ] `GET /rest/nope` and D9-exemplar calls (`jukeboxControl`,
      `getPodcasts`, `createUser`, `getLyrics`, `startScan`) yield the
      envelope (404/0) — **and** the same harness observes a registered
      route (`ping`) in the same test module (two-claim rule) (tests).
- [ ] `.view` suffix parity: `/rest/ping` and `/rest/ping.view` byte-equal
      bodies (tests).
- [ ] POST urlencoded body carries `u`/`p`/args (formPost observed);
      repeated keys preserved in order (tests; fact 5).
- [ ] `getUser` returns exactly the D3 role table; foreign `username` →
      50; `getScanStatus.count` equals seeded `tracks` count (tests).
- [ ] Bootstrap: env set → row for `default` user (upsert re-run leaves
      one row); env absent → zero rows → every `/rest` call 40s; app still
      starts with an unreachable MA (existing client fixture) (tests).
- [ ] `migrate()` on a v3 DB lands v4; running twice is a no-op
      (row-identical `schema_version`) (test_db_migrate.py).
- [ ] No app-level base-class exception handler added; the `SubsonicError`
      registration is the specific class (invariant 23) — the existing
      canary `test_telemetry_counter_corruption_still_500s` stays green.
- [ ] Gates: `cd backend && uv run pytest -q`, `uv run ruff check .`,
      `uv run ruff format --check .` (frontend untouched — N/A).
