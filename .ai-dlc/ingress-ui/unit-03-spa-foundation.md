---
status: completed
workflow: default
depends_on: [unit-02-spa-serving]
discipline: frontend
---

# Unit 03: SPA Scaffold (toolchain, shell, api client, e2e harness, packaging)

The foundation of the SPA: the Vite 6 + React 19 + TypeScript + MUI 7
scaffold with the D9 dependency budget pinned, the three-pane shell
(FR-1.1) with placeholder views, the typed API client (D1's URL
derivation + the frozen error model), the Playwright e2e harness
(D10: real uvicorn + mock MA, both Ingress shapes), the Dockerfile
frontend stage (D2 — landing here, not unit-02, because it references
`frontend/`), and the CI jobs for the new gates.

The intent's D1 (base './' + pathname API base + hash routing), D3
(shell shape), D4 (row shapes), D7 (no identity headers), D9
(dependency budget + pins), D10 (test strategy) pin everything in this
unit; do not re-derive them. Versions: pin the D9 majors in
`package.json` exactly as the scaffold step describes; `npm install`
once, commit `package-lock.json`, `npm ci` thereafter (it becomes the
reproducibility anchor for CI and the pipeline).

## Scope

- `frontend/` scaffold (created by this unit):
  - `package.json` — name `sonduit-frontend`; scripts: `dev`
    (`vite`), `build` (`tsc -b && vite build`), `preview` (`vite
    preview`), `test:unit` (`vitest run`), `lint` (`eslint .`),
    `test:e2e` (`playwright test`). Runtime deps (D9, pinned majors):
    react ^19.3.1, react-dom ^19.3.1, @mui/material ^7.3.11,
    @mui/icons-material ^7.3.11, @emotion/react ^11.14.0,
    @emotion/styled ^11.14.0, @tanstack/react-virtual ^3.14.0,
    react-router-dom ^7.18.0. Dev deps (D9): vite ^6.4.4,
    @vitejs/plugin-react ^4.7.0, typescript ~5.9.3, vitest ^3.2.4,
    jsdom ^26.1.0, @testing-library/react ^16.3.0,
    @testing-library/jest-dom ^6.10.0, @testing-library/user-event
    ^14.6.0, eslint ^9.39.5, typescript-eslint ^8.72.0,
    eslint-plugin-react-hooks ^5.2.0, @playwright/test ~1.56.1,
    @types/react ^19.3.0, @types/react-dom ^19.3.0. **Nothing else**
    (D9's exclusions are binding — no state library, no http client, no
    date library).
  - `tsconfig.json` (+ `tsconfig.app.json`/`tsconfig.node.json` per the
    standard Vite React-TS layout, `strict: true`).
  - `vite.config.ts` — `base: './'` (D1 — load-bearing: one build serves
    bare and prefixed paths), `plugins: [react()]`, `build.outDir:
    'dist'`, and the vitest `test` block: `environment: 'jsdom'`,
    `setupFiles: 'src/test/setup.ts'` (jest-dom matchers). The config
    object is **exported** (e.g. `export const config = defineConfig(
    { base: BASE, … })` with `export const BASE = './'`) so the first
    vitest test can pin D1's base directly.
  - `eslint.config.js` — flat config: typescript-eslint recommended +
    react-hooks recommended; no stylistic rules beyond those (the gate
    must be deterministic for unattended builds).
  - `index.html` — `<title>Sonduit</title>` (the placeholder-parity
    test in `tests/test_ingress_path.py` asserts this string in the
    served HTML — keep it), `<div id="root">`, module script to
    `/src/main.tsx`.
  - `src/main.tsx` — MUI `ThemeProvider` (default theme) + `CssBaseline`
    + `RouterProvider(createHashRouter([...]))` (D1: **hash** router —
    no server catch-all exists or is wanted).
  - `src/App.tsx` — the shell (D3): MUI `Box` three-pane layout —
    permanent `Drawer` (≥ md; `temporary` below) with the four section
    headers/placeholder content (Library, Providers, Smart Playlists,
    Static Playlists), `AppBar` with the current view's title, central
    `<main>` with `<Outlet/>`. Routes (placeholder views, one file
    `src/views/` per view is fine): `/` → redirect to `/library`;
    `/library`, `/providers`, `/playlists/smart`, `/playlists/static`.
  - `src/lib/api.ts` — D1/D4 client core:
    `deriveApiBase(pathname: string): string` (strip trailing slashes;
    hash is never in `pathname`), `apiFetch(path, init)` →
    `apiBase + '/api' + path`, JSON in/out, and error parsing:
    `ApiError { type, detail }` for structured
    `{"error": {…}}` bodies (502/503/404/400), `ValidationErrors {
    detail: [{type, loc, msg, input}] }` for 422s (the frozen D7 shape —
    including grammar entries whose `input` carries the failing rule
    node, verified in `backend/tests/test_playlists_api.py`). No
    identity headers are ever set (D7).
    `src/lib/types.ts` — the frozen shapes as TS types: `PlaylistOut`,
    `PlaylistDetailOut` (+`rules`), `TrackRow` (D4 = D7 item shape
    minus `position`), `BrowseRow`, `SearchRow`, `RuleFieldsCatalog`
    (`fields[] {field, value_kind, operators[], sort}`, `sort_fields[]`,
    `logics[]`, `bounds {max_depth, max_group_children, max_leaves,
    min_limit, max_limit, rating_min, rating_max}`), `ProviderInfo`
    (+`in_scope`), `ProviderConfigStatus`.
  - `src/test/setup.ts` + `src/test/` helpers (msw-free: fetch is
    stubbed per-test with `vi.stubGlobal` — no extra dependency, D9).
- e2e harness (D10):
  - `backend/tests/mock_ma_server.py` — standalone ASGI app (FastAPI —
    already a backend dependency, nothing new): one `POST /api` route
    dispatching `providers` / `music/browse` / `music/search` /
    `music/tracks/preview` against the **existing** `tests/ma_fixtures.py`
    data (import it; do not duplicate the fixture constants); CLI:
    `python -m tests.mock_ma_server --port N` from `backend/` (namespace
    package — no `__init__.py` added).
  - `frontend/scripts/start-e2e.mjs` — spawns (from `backend/`) the mock
    MA (`uv run python -m tests.mock_ma_server --port 12291`) then
    uvicorn (`uv run uvicorn app.main:create_app --factory --host
    127.0.0.1 --port 18099`) with env: `MA_BASE_URL=http://127.0.0.1:12291`,
    `MA_ACCESS_TOKEN=""`, `SONDUIT_DATA_DIR=<repo>/frontend/.e2e-data`
    (wiped on start), `SUPERVISOR_TOKEN=""`, `HA_ACCESS_TOKEN=""`,
    `HA_WS_URL=""`, `HA_BASE_URL=""` (→ `HAConfig.enabled = False`, no
    listener — `backend/app/ha/config.py`); polls
    `http://127.0.0.1:18099/api/health` until ok (30 s budget); tears
    both down on exit.
  - `frontend/playwright.config.ts` — `testDir: './e2e'`,
    `baseURL: 'http://127.0.0.1:18099'`, `webServer: { command:
    'node scripts/start-e2e.mjs', url: 'http://127.0.0.1:18099/api/health',
    timeout: 60_000, reuseExistingServer: !process.env.CI }`, chromium
    only.
  - `frontend/e2e/app-shell.spec.ts` — the first live e2e: **both
    ingress shapes** (a helper returning the base path `` + no header
    for bare; `/api/sonduit` + `context` extraHTTPHeaders
    `{"X-Ingress-Path": "/api/sonduit"}` for prefixed — D10): the panel
    loads (title "Sonduit"), the drawer shows all four sections, the
    Providers section lists the mock MA's music providers (Local Files,
    Spotify, Tidal — Tidal disabled/inactive state), and the central
    pane shows the Library placeholder. This test is the live proof of
    invariant 14 for the SPA (the API-level proof lives in
    `tests/test_ingress_path.py`).
- Packaging + CI (D2/D10):
  - `app/Dockerfile` — the `node:24-slim AS frontend` stage (D2:
    `npm ci` against the committed lockfile, `npm run build`, copy
    output to `/app/frontend/dist` in the final stage; uv layer order
    and `CMD` unchanged — invariant 20's pinning test must stay green).
  - `.github/workflows/ci.yaml` — keep the existing `gates` job; add
    `frontend` (node 24, `npm ci`, `test:unit`, `lint`, `build`) and
    `e2e` (node 24 + setup-uv/python 3.12 + `uv sync --frozen`, `npm
    ci`, `npx playwright install --with-deps chromium`, `test:e2e`)
    jobs, both `needs: gates` (or independent — the re-instantiator
    picks, but both must run on PRs).
  - `.gitignore` — add `frontend/.e2e-data/`.
- No backend behaviour changes beyond the new test-only
  `mock_ma_server.py` (no app code, no schema, no dependencies —
  FastAPI/uvicorn are already present).

## Build steps

(The overnight pipeline builds one step per build step, gates green
after each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — Toolchain config**
  (`frontend/package.json`, `tsconfig*.json`, `vite.config.ts`,
  `eslint.config.js`, `frontend/index.html`, `src/main.tsx` (trivial
  mount placeholder — Step 2 rewrites it), `src/test/setup.ts`,
  `src/vite-config.test.ts`): scaffold + first green `npm run build` +
  `npm run lint` + `npm run test:unit`; `package-lock.json` committed.
  Covers criterion 1. **Scaffold boilerplate note**: this step is ~8
  small files (configs + one real test); the pipeline's per-step
  ~4-file norm is a guideline with a documented split mechanism — if
  the build session splits it, the split boundary is (config files |
  `index.html` + `main.tsx` + the test), and the gates must be green
  after each part. The first test is a *real* pin (criterion 1's base
  assertion), which is what keeps `vitest run` green from this step
  onward — do not add `passWithNoTests`.
- **Step 2 — Shell + routes**
  (`src/main.tsx`, `src/App.tsx`, `src/views/*` placeholders,
  `src/test/setup.ts`, `src/App.test.tsx`): the D3 three-pane shell,
  hash-routed; vitest smoke (drawer sections, title, route redirect).
  Covers criteria 2, 3.
- **Step 3 — API client**
  (`src/lib/api.ts`, `src/lib/types.ts`, `src/lib/api.test.ts`): D1
  derivation table + error/422 parsing against the captured backend
  shapes. Covers criteria 4, 5.
- **Step 4 — e2e harness**
  (`backend/tests/mock_ma_server.py`, `frontend/scripts/start-e2e.mjs`,
  `frontend/playwright.config.ts`, `frontend/e2e/app-shell.spec.ts`):
  the real-stack harness + the first both-shapes spec. Covers criteria
  6, 7.
- **Step 5 — Packaging + CI**
  (`app/Dockerfile`, `.github/workflows/ci.yaml`, `.gitignore`): the
  node stage + the new CI jobs. Covers criteria 8, 9 (the container
  build itself is NOT VERIFIED — manual).

## Completion Criteria

- [ ] Scaffold: `npm run build` (`tsc -b && vite build`), `npm run
      lint`, and `npm run test:unit` all exit 0 on the committed tree;
      the first test pins D1 directly: the exported vite config has
      `base === './'` and `build.outDir === 'dist'` (vitest; the built
      output's relative `./assets/…` references are then proven live by
      criterion 6's prefixed e2e — with `base: '/'` the assets would
      404 under the prefix and the panel would not load);
      `package.json` contains exactly the D9 runtime set (8 packages —
      no state library, no http client, no date library);
      `package-lock.json` is committed (gate runs + a file-shape check
      on package.json).
- [ ] Shell (vitest, jsdom + testing-library): the rendered app has the
      drawer with all four sections (Library, Providers, Smart
      Playlists, Static Playlists), the AppBar, and the central pane;
      `#/` redirects to `#/library`; the URL is hash-routed (no
      `createBrowserRouter` import anywhere — grep-level check).
- [ ] `deriveApiBase` (vitest, table-driven): `"/"` → `""`,
      `"/library"` (hash never in pathname) → `""`,
      `"/api/sonduit"` → `"/api/sonduit"`, `"/api/sonduit/"` →
      `"/api/sonduit"`, `"/a/b/c/"` → `"/a/b/c"`; `apiFetch` composes
      `apiBase + '/api' + path` and **never** sets an identity header
      (D7 — assert on the captured `fetch` init across a few shapes).
- [ ] Error parsing (vitest, captured shapes from the merged backend):
      a 404 `{"error": {"type": "playlist_not_found", "detail": …}}`
      body → typed `ApiError` with both fields; a 503 `ma_unavailable`
      → typed; a 422 with entries `{type, loc, msg, input}` →
      `ValidationErrors` preserving each entry's `input` verbatim
      (including a rule-node `input` like `{"field": "title", "op":
      "badop", "value": "x"}` — the D5 422-surfacing contract) (tests).
- [ ] `GET /api/tracks`-style happy path is **not** required here (unit-
      01's) — but the client's `apiFetch('/playlists')` shape parses
      against the D7 `PlaylistOut[]` type (type-level, via one vitest
      round-trip of a captured fixture body) (tests).
- [ ] e2e (Playwright, real stack): `app-shell.spec.ts` passes for
      **both** ingress shapes (bare `http://127.0.0.1:18099/` and
      `http://127.0.0.1:18099/api/sonduit/` + `X-Ingress-Path`
      extraHeaders): title "Sonduit", drawer's four sections, and the
      Providers section lists Local Files / Spotify / Tidal from the
      mock MA (Tidal in its inactive state) — the SPA's live invariant-
      14 proof (e2e observation).
- [ ] Mock MA server: `python -m tests.mock_ma_server --port 12291`
      answers the four commands from the fixture data (a vitest-free
      sanity check is fine — the e2e spec's provider listing is the
      OBSERVED evidence; the server must not import app runtime code,
      only `tests.ma_fixtures`).
- [ ] Dockerfile: the frontend stage is present and the existing
      `tests/test_app_packaging.py` CMD pinning still passes (gate);
      **the container build with the new stage is manual (human) work —
      NOT VERIFIED in the report** (file-shape check on the diff).
- [ ] CI: the workflow YAML parses (a `python -c "import yaml,sys;
      yaml.safe_load(open('.github/workflows/ci.yaml'))"`-style check or
      the PR's own CI run once available) and both new jobs reference
      the pinned gate scripts (file-shape check).
- [ ] All quality gates pass: the backend trio (the new
      `mock_ma_server.py` must be ruff-clean — it is a backend file) +
      the frontend quartet (from this unit onward, `frontend/` exists).
