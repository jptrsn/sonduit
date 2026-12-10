---
status: completed
workflow: default
depends_on: [unit-03-ghcr-image-pipeline]
discipline: frontend
---

# Unit 04: MA Connection Truth — Status Endpoint + SPA Warning, Grounded Docs

A supervised install with no `MA_ACCESS_TOKEN` currently fails opaquely:
every MA command surfaces as a generic `ma_error` (docs/ha-bridge.md
troubleshooting row). And the community belief that "an app doesn't need
the token" is false (intent F1-F5: MA's app-mode no-login is the
Supervisor discovery handoff, which is HA-Core-only — verified with
sources). This unit makes the truth visible before the sign-in flow (U05)
replaces the warning: an honest status surface in the backend and the SPA,
plus `docs/ma-auth.md` recording the verified facts so this question never
re-opens in a support thread.

## Frozen contract

- Backend `GET /api/ma/status` (new route module or the existing health
  module's pattern; same `/api` mount + ingress guard as every other SPA
  API route). Response, exactly:
  - `token_present`: boolean — non-blank `MA_ACCESS_TOKEN` after the
    options bridge.
  - `token_source`: `"option"` | `"signin"` | `"none"` — `"option"` iff
    the env option is non-blank; `"signin"` is reserved for U05's stored
    credential and MUST NOT be emitted by this unit (frozen so U05 adds a
    branch, not a shape change); else `"none"`.
  - `base_url`: the effective `MAConfig.base_url`.
  - `stream_base_url`: effective `MAConfig.stream_base_url` or `null`.
  No MA network call in this route (it must answer when MA is down).
- SPA: new **Status** item in the permanent/temporary nav drawer
  (`frontend/src/App.tsx` nav list, `frontend/src/router.tsx` route) →
  `frontend/src/views/StatusView.tsx`: a card reading the endpoint via the
  `apiUrl()` helper (ingress prefix — invariant 14; both shapes tested like
  `lib/api.test.ts` does), showing token state, `base_url`,
  `stream_base_url`; when `token_source == "none"` an MUI Alert:
  "Music Assistant is not connected — set MA_ACCESS_TOKEN (MA Settings →
  Profile → Long-lived access token)" linking `docs/ma-auth.md`. The U05
  version swaps this Alert for the Connect button — keep the Alert in its
  own component so U05 changes one file.
- New `docs/ma-auth.md`: the verified facts (intent F1-F6, cited with the
  same primary-source citations — MA server 2.10.13 files, supervisor
  2026.11.0 `require_home_assistant`, HA Core 2026.11.3 `as_json_fragment`,
  music-assistant.io API page), the conclusion ("apps need a token; the
  HA-integration no-login is not available to apps"), and the two ways to
  provide one (option; sign-in after U05). `docs/ha-bridge.md`'s
  `ma_error` troubleshooting row gains a pointer to it.

## Scope

Backend: the new status route + its tests (TestClient; mocked env; no MA
call). Frontend: `StatusView`, nav item, route, `lib/api.ts` addition,
tests (vitest; e2e spec for the warning state like existing journeys).
Docs: `docs/ma-auth.md` (new), `docs/ha-bridge.md` (one row pointer).
No `app/config.yaml` change (U01 owns options).

## Build steps

1. Backend red-test-first: shape of `/api/ma/status` under
   token-set/token-empty environments.
2. SPA: StatusView + nav + route, tests for loading/success/no-token
   states; both ingress shapes for the apiUrl call.
3. Docs.
4. Full frontend quartet + backend trio (frontend discipline).

## Completion Criteria

- [ ] `/api/ma/status` returns the frozen shape; makes no MA request (a
      test with an unreachable `MA_BASE_URL` still gets 200).
- [ ] `token_source` is `"option"`/`"none"` only in this unit; the
      `"signin"` literal is not emitted (pin test asserts the emitted set).
- [ ] SPA Status page shows the state; the no-token Alert renders when
      `token_source == "none"` and links the docs; drawer + route work in
      both ingress shapes (e2e evidence in report).
- [ ] `docs/ma-auth.md` records the verified auth facts with primary-source
      citations and the "no app trust" conclusion; ha-bridge row points to
      it.
- [ ] All seven gates green.
- [ ] Phase report in `.agent/reports/` (sonduit-phase-report skill).
- NOT VERIFIED (human): rendering inside real HA ingress (U06 smoke).
