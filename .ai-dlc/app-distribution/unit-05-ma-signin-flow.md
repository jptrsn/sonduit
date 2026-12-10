---
status: completed
workflow: default
depends_on: [unit-04-ma-connection-status]
discipline: frontend
---

# Unit 05: Music Assistant Sign-In — Self-Service Credential (Invariant 18 Fork)

Operator-provided long-lived tokens are the only MA auth today (intent
F1-F5: no app-mode token handoff exists for third-party apps). This unit
implements the implementable equivalent of the user's belief: MA's own
login flow — the exact flow HA Core uses for non-app servers (F6). The
user clicks "Connect to Music Assistant", signs in at MA in their browser
(once), and sonduit mints and stores its own long-lived token via MA
`auth/token/create`. No shell, no profile-page token copying.

**Human-approved spec fork (2026-12-03, intent D3):** invariant 18 and the
AGENTS.md "MA base URL and access token come from environment" sentence are
amended. This unit's PR carries both edits verbatim (below); reviewer
checks them against this spec. If the reviewer finds the fork re-opened,
that is a `needs-human`, not a rewrite.

## Frozen contract

- **Invariant/spec text (PR must contain exactly this, wording):**
  - `.agent/invariants.md` row 18 becomes: "MA is reached only through its
    command API; config `MA_BASE_URL`/`MA_ACCESS_TOKEN`/`MA_STREAM_BASE_URL`
    from the environment, with `MA_ACCESS_TOKEN` overridable by the
    app-DB-stored sign-in credential (app-distribution D3, 2026-12-03)" —
    column shape preserved.
  - `AGENTS.md`: "The app's MA base URL and access token come from
    environment with sane defaults" → "…come from environment with sane
    defaults, or from the Music Assistant sign-in credential stored in the
    app DB (intent 10 / app-distribution D3)".
  - `.agent/invariants.md` row 30 WHY gains the D5 qualification sentence
    verbatim: "The MA-write-surface claim scopes library/playlist
    mutations; `auth/token/create` is a credential-creation write on the
    auth surface, reachable only from the sign-in callback (app-
    distribution D5)." No other invariant text changes.
- **DB:** new single-row table `ma_credentials` via the existing
  `MIGRATIONS` mechanism (`backend/app/db/schema.py` + `MIGRATIONS`),
  schema version bump per the file's rules: columns `id INTEGER PRIMARY
  KEY` constrained to a single row (follow the `subsonic_credentials`
  single/bootstrap style in this repo), `token TEXT NOT NULL`,
  `created_at TEXT NOT NULL` (`now_utc()`, invariant 16). Token is never
  returned by any GET, never logged, never in a URL.
- **Resolution order** (one helper, used wherever the MA client is
  constructed in the `create_app` factory seam — trace the `ma_client=`
  kwarg in `backend/app/main.py` / conftest pattern):
  `MA_ACCESS_TOKEN` env (after options bridge, non-blank) → stored
  `ma_credentials.token` → none (existing unauthenticated behaviour
  preserved, invariant 18 override semantics).
- **MA client:** one new command method `create_token(name: str) -> str`
  sending MA WS command `auth/token/create` with `{"name": name}`
  (`music-assistant/client` v1.8.1 `music_assistant_client/auth.py:26-40`
  is the shape source; follow the provider-client method pattern; the
  name is the fixed literal `"sonduit"` — no user-configurable token
  name). No other new MA commands (invariant 2/D5 — pin asserts the
  client's command set gains exactly this one name).
- **Routes** (same `/api` mount + ingress guard as the rest; both ingress
  shapes):
  - `GET /api/ma/auth/login`: generate `secrets.token_urlsafe(32)` state,
    store single-use in memory (TTL 600 s, consumed on callback), 302 to
    `{MAConfig.base_url}/login?{urlencode({"return_url": <callback URL>,
    "device_name": "sonduit"})}` (F6). The callback URL is built from the
    request (X-Forwarded-Prefix aware — same ingress-prefix logic the SPA
    static resolver uses, invariant 14) so HA ingress returns the browser
    correctly.
  - `GET /api/ma/auth/callback`: query `state` + `code`. Unknown/expired/
    reused state → 400, body without any token material. Otherwise:
    authenticate to MA with the session token (`code`), call
    `create_token("sonduit")`, replace the `ma_credentials` row, 302 to
    the SPA root. Failure → 302 to the SPA root (query `?ma_auth=error`
    allowed, never carrying token material).
  - `POST /api/ma/auth/disconnect`: delete the row → `200 {"disconnected":
    true}`. MA-side revocation is documented as a manual MA Settings →
    Profile step (F6 note; no `auth/token/revoke` — no token id persisted,
    intent Non-goals).
  - **Log redaction (D4):** a logging filter on the uvicorn access logger
    rewrites the request line of the callback path to drop the query
    string. Pinned: a test drives the callback through the access-log
    path and asserts the session token and long-lived token strings do
    not appear in any captured log record.
- **Needs-reauth:** when any MA command fails with an authentication
  error and the credential came from `ma_credentials` (not the option),
  set an in-process `needs_reauth` flag surfaced by
  `/api/ma/status` (new field `needs_reauth: boolean`, `token_source:
  "signin"` now reachable — U04's reserved value activates). The flag
  clears on a successful MA call or a completed sign-in.
- **SPA:** the U04 StatusView Alert component becomes, when
  `token_source == "none"` or `needs_reauth`, a **Connect to Music
  Assistant** button → `window.location = apiUrl('/ma/auth/login')`; a
  Connected state shows `created_at` and the Disconnect action. One
  component file changes; tests for the three states.
- **MockMA** (`backend/tests/mock_ma_server.py` / `ma_fixtures.py`):
  accept any Bearer for `auth/token/create` returning a deterministic
  token; add an auth-failure mode (401 response) driving `needs_reauth`
  tests. MockMA responses stay fixture data — the client command shape is
  pinned against the cited client source, not the mock.

## Scope

`backend/app/db/` (migration + repo functions), `backend/app/ma/` (client
method + resolution helper), new `backend/app/ma_auth.py` (routes module),
`backend/app/main.py` (wiring + access-log filter), `backend/tests/`
(migration, resolution order, login redirect both shapes incl.
X-Forwarded-Prefix, callback happy/expired/reused/failure, disconnect,
log redaction, needs-reauth, MA command-set pin), `frontend/src/`
(StatusView button states + api lib + e2e spec), invariant/AGENTS text
edits verbatim, `docs/ma-auth.md` (sign-in section replaces "set option"
as the primary path; option remains documented as the override),
README/long_description MA_ACCESS_TOKEN rows updated to "optional — or use
Connect in the app".

## Build steps

1. Migration + resolution helper, red-test-first.
2. Client `create_token` + MockMA extension; command-set pin.
3. Routes + state store + log filter; red-test-first each state.
4. needs-reauth plumbing + status field.
5. SPA states.
6. Docs + invariant/AGENTS edits (last, so a rebase re-checks them).
7. All seven gates.

## Completion Criteria

- [ ] `ma_credentials` migration lands via `MIGRATIONS` (fresh and
      upgraded DBs; `test_db_migrate.py` pattern); single-row semantics
      pinned.
- [ ] Resolution order pinned: option beats DB; DB used when option
      blank; neither → current unauthenticated path unchanged (invariant
      18 as amended in this unit's diff).
- [ ] Login redirect: correct `{base}/login` URL with `return_url` +
      `device_name=sonduit`, in both ingress shapes (X-Forwarded-Prefix
      evidence); state single-use and TTL tested (fake clock).
- [ ] Callback: mints via `auth/token/create` (pinned to the client
      source shape), persists, redirects with no token material anywhere;
      bad/expired/reused state → 400; MA failure → error redirect, DB
      untouched on failure.
- [ ] Access-log redaction pin passes (no token string in captured
      records for the callback request).
- [ ] `needs_reauth` flows: auth-fail (from DB credential) sets it and
      the Status page offers Connect again; success clears it; option
      credential never sets it.
- [ ] MA client command set gained exactly `auth/token/create` (pin).
- [ ] Invariant 18 row, invariant 30 WHY sentence, and AGENTS.md sentence
      match this spec verbatim (`git diff` quoted in the report).
- [ ] All seven gates green; phase report per sonduit-phase-report.
- NOT VERIFIED (human, U06 + distribution-duties issue): real MA round
  trip — browser sign-in, token visible in MA Settings → Profile,
  `auth/me`-equivalent identity is the signing-in user; MA session-token
  TTL and long-lived expiry behaviour (intent Non-goal: the needs-reauth
  banner is the re-entry).
