---
workflow: default
git:
  change_strategy: intent
  auto_merge: true
  auto_squash: false
announcements: []
passes: [dev]
active_pass: "dev"
iterates_on: ""
created: 2026-12-03
status: approved
quality_gates:
  - name: backend-tests
    command: "cd backend && uv run pytest -q"
  - name: backend-lint
    command: "cd backend && uv run ruff check ."
  - name: backend-format
    command: "cd backend && uv run ruff format --check ."
  - name: frontend-tests
    command: "cd frontend && npm run test:unit"
  - name: frontend-lint
    command: "cd frontend && npm run lint"
  - name: frontend-build
    command: "cd frontend && npm run build"
  - name: frontend-e2e
    command: "cd frontend && npm run test:e2e"
---

# App Distribution: Store Layout, ghcr Image Pipeline, Config-UI Parity, MA Sign-In

## Problem

The repo is construction-complete for the v1 sequence (intents 1-9) but is
not installable on a real Home Assistant instance. Three verified gaps,
established by research on 2026-12-03 against primary sources (the HA app
docs, the Home Assistant Supervisor and Core sources, the Music Assistant
server/client sources, and the apps-example repository):

1. It is not an app repository: there is no `repository.yaml`, so the
   Supervisor cannot add it as a store source.
2. There is no image: `app/config.yaml` names
   `image: ghcr.io/jptrsn/sonduit`, but no image was ever built or pushed
   (GitHub Packages 404; ghcr token flow 403). No CI builds one —
   `.github/workflows/` holds only `ci.yaml` and `factory-gate.yaml`, and
   the docstring premise of `backend/tests/test_app_packaging.py` ("The
   builder does not exist in this repo") records that as a then-fact.
3. MA auth requires a manual long-lived token (`MA_ACCESS_TOKEN`) with no
   self-service path, and one operable setting (`MA_STREAM_BASE_URL`) is
   readable from the environment but missing from the app options/schema,
   so it cannot be set through the HA configuration UI.

## Decisions (D — settled by human-approved elaboration, 2026-12-03)

- **D1 — `app/` folder stays as the app folder.** The Supervisor finds apps
  at any depth in the repository (verified: the HA app repository guide,
  "The Supervisor finds apps at any depth", 2026-12-03); folder-name/slug
  alignment is convention, not a requirement. Moving `app/` would churn the
  frozen path constants of `test_app_packaging.py` for zero install
  benefit. `repository.yaml` is added at the root only.
- **D2 — CI builds and pushes the image with the official builder actions.**
  `.github/workflows/build-image.yaml` on `v*` tags (plus
  `workflow_dispatch`), modeled on `home-assistant/apps-example`
  `build-app.yaml` as of 2026-12-03: `home-assistant/actions/helpers/info`
  (pinned SHA) reads `./app`, `home-assistant/builder` 2026.09.0
  `prepare-multi-arch-matrix` → per-arch `build-image` →
  `publish-multi-arch-manifest`. Registry auth is `secrets.GITHUB_TOKEN`
  (the builder action documents this for GHCR); no PAT secret is added.
  A tag push must match `app/config.yaml` `version` (fail otherwise) —
  the `test_app_packaging.py` version-match pins and this guard keep the
  three version sources (config.yaml, io.hass.version label, image tag) at
  one value.
- **D3 — MA auth keeps `MA_ACCESS_TOKEN` as the explicit override and adds
  a self-service sign-in credential.** The belief that publishing as an app
  removes the need for a long-lived token is **half-true** (see Verified
  facts F1-F5): MA's token handoff exists only for HA Core via the
  Supervisor discovery system, which is closed to apps. There is no
  tokenless path for a third-party app today. The implementable equivalent
  is MA's own login flow (the one HA Core uses for non-app servers): the
  user signs in to MA in their browser; sonduit exchanges the returned
  session token for a long-lived token via MA's `auth/token/create` and
  stores it in the app DB. Resolution order: `MA_ACCESS_TOKEN` option →
  stored sign-in credential → none. **Spec fork approved 2026-12-03
  (human direction):** invariant 18 is amended to name the stored
  credential as a second token source; unit-05 carries the verbatim text.
- **D4 — sign-in callback security.** Single-use state nonce (600 s TTL,
  in-memory), session token and long-lived token never logged (a uvicorn
  access-log redaction filter on the callback path, pinned by test), never
  echoed into redirects or error bodies.
- **D5 — MA write surface qualification.** Invariant 30's "only MA-write
  surface" claim is about library/playlist mutations (intent 7 D5). The new
  `auth/token/create` call is a credential-creation write on the auth
  surface, reachable only from the callback route. Unit-05 carries the
  verbatim qualifying sentence for the invariant-30 WHY so the claim
  stays literally true without weakening the mirror pin.
- **D6 — config-UI parity is pinned, not aspirational.** Every environment
  variable the backend reads must be (a) present in `app/config.yaml`
  `options` + `schema` (the bridge exports option values under their own
  names — `app/ha_options.py` docstring), or (b) on a pinned dev-only
  allowlist: `HA_WS_URL`, `HA_BASE_URL`, `HA_ACCESS_TOKEN` (dev-host HA
  connection; the Supervisor injects `SUPERVISOR_TOKEN` instead —
  `app/ha/config.py`), `SUPERVISOR_TOKEN` (Supervisor-injected),
  `SONDUIT_STATIC_DIR` (dev static override — `app/main.py`). A new pinning
  test enforces (a) ∪ (b) for every `os.environ` read, so future env config
  cannot drift back UI-less.
- **D7 — no new manifest privileges.** `hassio_api` / `hassio_role` are not
  added: the Supervisor discovery read is HA-Core-only (verified, F2), so
  there is nothing on the Supervisor API for sonduit to use that the
  existing `homeassistant_api`-proxied session does not already provide.

## Verified external facts (primary sources, retrieved 2026-12-03)

- **F1** — MA announces itself to the Supervisor with the HA-integration
  token: `music-assistant/server` 2.10.13
  `music_assistant/controllers/discovery/controller.py`
  `_announce_to_homeassistant` POSTs `http://supervisor/discovery` with
  `{"service": "music_assistant", "config": {"host": $HOSTNAME, "port":
  INGRESS_SERVER_PORT (=8094, music_assistant/constants.py), "auth_token":
  <homeassistant system user token>}}`, re-announced every
  `HA_ANNOUNCE_INTERVAL = 86400` s.
- **F2** — The Supervisor discovery read is HA-Core-only:
  `home-assistant/supervisor` 2026.11.0 `supervisor/api/discovery.py`
  decorates `list_discovery` with `@require_home_assistant`, and
  `supervisor/api/utils.py` `require_home_assistant` raises
  `HTTPUnauthorized` unless the request originates from the Home Assistant
  container. No bus event accompanies discovery
  (`supervisor/discovery/__init__.py` only pushes to HA).
- **F3** — The token never leaves HA Core: HA Core 2026.11.3
  `homeassistant/components/music_assistant/config_flow.py` stores the
  discovery token in the config entry, and `homeassistant/config_entries.py`
  `as_json_fragment` omits `data` — the token is invisible over both the
  WS `config_entries/get` and the REST config-entry views.
- **F4** — The discovery token is a Bearer token, ingress-site-bound:
  MA 2.10.13 `controllers/webserver/helpers/auth_middleware.py`
  `get_authenticated_user` authenticates Bearer tokens via
  `authenticate_with_token` (MA JWT/legacy only) and **rejects the
  `homeassistant_system` user on the regular webserver**; that user
  (`get_homeassistant_system_user`, role SERVICE,
  `controllers/webserver/auth.py`) is accepted only on the internal ingress
  site (`is_request_from_ingress`, `INGRESS_SERVER_PORT = 8094`). The
  `X-Remote-User-*` trust path additionally requires the peer to be
  `HASSIO_SUPERVISOR_IP = 172.30.32.2` — unreachable by a non-Supervisor
  client.
- **F5** — MA documents the token requirement for its API: music-assistant.io
  "API" (docs-mcp index of 2026-11-24): "Every request needs an
  authentication token. Create a long lived access token in the MA UI via
  Settings → Profile." The HA integration "asks you to log in … when MA does
  not run as a Home Assistant App" (music-assistant.io "Installing the HA
  Integration") — i.e. the app-mode no-login is precisely the F1/F2/F3
  Supervisor handoff, not a general app trust.
- **F6** — Self-service token minting is MA's own flow: HA Core
  `async_step_auth` redirects the browser to `{url}/login?return_url=…&
  device_name=…`; `async_step_finish_auth` exchanges the returned code
  (a session token) with `create_long_lived_token`
  (`music-assistant/client` v1.8.1 `music_assistant_client/auth_helpers.py`),
  which calls WS command `auth/token/create`
  (`music_assistant_client/auth.py:26-40`: `name` required, `user_id`
  admin-only — any authenticated user can mint their own token).
- **F7** — App repository shape: `repository.yaml` at the repository root
  (`name` required; `url`; `maintainer`) plus one folder per app; the
  Supervisor finds apps at any depth and skips hidden/`rootfs` folders; the
  repository ID is the first 8 chars of SHA-1 of the source URL
  (contributors.home-assistant.io "Create and share a repository",
  2026-12-03).
- **F8** — Builder contract: `home-assistant/apps-example`
  `.github/workflows/build-app.yaml` (2026-12-03) uses
  `home-assistant/actions/helpers/info` (pinned `07f46fd2e19967768b5fd3000f91f857452b767c`,
  2026.11.0) and `home-assistant/builder` `2026.09.0`
  `build-image`/`publish-multi-arch-manifest`, with
  `container-registry-password: ${{ secrets.GITHUB_TOKEN }}` and job
  permissions `contents: read`, `id-token: write`, `packages: write`. The
  `build-image` action exposes `context` (default `.`) and `dockerfile`
  inputs (`actions/build-image/action.yml`, 2026.09.0), so the monorepo root
  context with `app/Dockerfile` is supported without moving anything.
- **F9** — MA add-on reachability from the app network: the HAOS
  Music Assistant add-on was reached as `d5369777_music_assistant:8095`
  during the live B3 amendment (`.agent/reports/
  pr53-b3-fork-a-amendment-proposal.md`, 2026-11-25); the existing
  `MA_BASE_URL` default is `http://homeassistant:2291`
  (`backend/app/ma/config.py`). The runbook must have the operator confirm
  which works on the target instance.
- **F10** — ghcr package visibility is independent of repository
  visibility and of the pushing workflow; a package created by a workflow
  run on a private repository is private until published
  (docs.github.com "Accessing and deleting packages" / package visibility).
  The Supervisor pulls without credentials, so both the repository (F7:
  the Supervisor clones it with git) and the package must be public —
  human duties, tracked in the distribution-duties issue.

## Non-goals

- Beta channel via `#branch` repository URLs; app icon/logo, translations,
  AppArmor profiles.
- MA-side token revocation UI (`auth/token/revoke` needs a token id we do
  not persist; revoke is documented as a manual MA Settings → Profile step
  instead).
- Token rotation / expiry pre-emption: MA's long-lived-token expiry is not
  specified in F1-F6; the sign-in banner reappears on auth failure (the
  needs-reauth state), which is the re-entry point.
- Any new dependency (backend or frontend).
