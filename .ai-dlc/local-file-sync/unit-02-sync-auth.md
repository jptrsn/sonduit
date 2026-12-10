---
status: completed
workflow: default
depends_on: [unit-01-file-source-of-truth]
discipline: backend
---

# Unit 02: Sync Auth — Credential Gate + Router Skeleton

Intent D1 (human fork) is normative: sync identity is the credential, never
a header (invariant 25 generalized), over the existing `subsonic_credentials`
table (same user_id namespace as invariant 7). D2: the `/api/sync` surface
is credential-gated, Ingress-dual, and answers 401 until credentials are
bootstrapped (the "off until configured" shape).

## Frozen contract

- `backend/app/sync/auth.py` (new):
  ```python
  class SyncUnauthorized(Exception):
      """401; answered by the router's specific-class handler (invariant 23)."""

  async def authenticate_sync(request: Request, db: Database) -> dict:
      """Authorization: Bearer <apiKey>   -> get_by_api_key (sha256 hexdigest)
         Authorization: Basic base64(user:pass) -> get_by_username +
             password check accepting clear or 'enc:'-hex (intent-6 D2's
             p-semantics; reuse app/subsonic/auth.py's _password_from_param
             and _check_password — import them, do not copy).
      Any other/missing/malformed Authorization header, unknown user/key,
      wrong secret, blank-secret row -> SyncUnauthorized. All secret
      compares through hmac.compare_digest. Sets
      request.state.sync_user_id = row['user_id'] and
      request.state.sync_auth_method ('apiKey' | 'basic'). Never reads
      any X-Remote-User-* header (pin)."""
  ```
- `backend/app/sync/api.py` (new): `router = APIRouter(prefix="/api/sync",
  tags=["sync"])` + `register_sync_error_handlers(app)` registering the
  handler for the **specific class** `SyncUnauthorized` →
  `JSONResponse(401, {"error": {"type": "sync_unauthorized",
  "detail": "Valid sync credentials are required"}})`. One probe route for
  this unit: `GET /api/sync/ping` → `{"ok": true, "user_id": <cred row>}`
  (the U3–U6 route modules attach here later).
- `backend/app/main.py` (extend): `include_router` for the sync router +
  the handler registration, beside the existing surfaces (invariants 10/14
  hold by the middleware's construction — no middleware change).
- No schema change; the credential rows come from the existing env-bootstrap
  (SUBSONIC_* options) or direct repo inserts in tests.

## Scope

`app/sync/auth.py`, `app/sync/api.py`, the `main.py` wiring lines,
`backend/tests/test_sync_auth.py`. NOT in scope: manifest/file/scrobbles
routes, config.yaml, schema.

## Build steps

1. `test_sync_auth.py`: Bearer apiKey (row with `api_key_hash` = sha256 of
   the presented key — auth method `apiKey`); Basic with clear password;
   Basic with `enc:<hex>` password; wrong key → 401; unknown user → 401;
   blank-`password_secret` row + Basic → 401 (the intent-6 blank-secret
   trap, same shape); header present-but-malformed (`Bearer`, `Basic
   @@@@`, `Bearer extra spaces`, unsupported scheme `Digest …`) → 401;
   NO Authorization header → 401; the SAME request with
   `X-Remote-User-Id: spoofed` present changes nothing (the identity is the
   row's user_id — invariant 25's pin generalized).
2. Implement `auth.py` (constant-time; never log secrets).
3. `api.py` + handler + `main.py` wiring: 401 body exact-match pins; the
   two-claim negative control — a registered route answers 200 under auth
   (so the 401s are real gate behavior, not 404-shadow).
4. Ingress duality: `GET /api/sync/ping` identical bare and with
   `X-Ingress-Path: /api/sonduit` (prefix-stripped path) — the existing
   duality-test pattern.

## Completion Criteria

- Both mechanisms authenticate to the correct row's `user_id`
  (`request.state.sync_user_id` observed in the ping response); method
  recorded on request.state.
- Every failure arm above is 401 with the exact structured body; no 500
  anywhere (malformed base64 included); the handler is registered for the
  specific class only (invariant 23 — a `telemetry`-canary-style test shows
  an unrelated route's error semantics are untouched).
- Identity pins: inserting a second credential row for `user_b` and
  authenticating as it yields `user_b`; the header never wins
  (spoofed-header test).
- Duality pins (invariants 10/14); full backend suite green; ruff clean.
