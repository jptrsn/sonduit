# Phase report — unit-03-spa-foundation

UNIT 03 (spa-foundation): COMPLETE

Built on `ai-dlc/ingress-ui/unit-03-spa-foundation` (main `6b4de2f`, U2's
merge), uncommitted working tree as instructed. New `frontend/` (toolchain
+ D3 shell + D1/D7 client + vitest suite + e2e harness), new test-only
`backend/tests/mock_ma_server.py`, `app/Dockerfile` frontend stage, CI
`frontend`/`e2e` jobs, `.gitignore` (+`frontend/.e2e-data/`). No backend
behaviour change: `app/api/`, `app/db/`, `app/ma/`, `app/ha/`, `app/main.py`,
the Ingress middleware and `config.yaml` have no diff (`git status` shows
only `app/Dockerfile`, `ci.yaml`, `.gitignore`, `.dockerignore` modified +
the new `mock_ma_server.py` and `frontend/`).

Verification policy: tests-only (vitest + Playwright against uvicorn +
standalone mock MA; pytest for the backend half). Container verification
of the new Dockerfile stage is manual (human) work — NOT VERIFIED below.
External grounding: docs-mcp indexed `@mui/material@7.3.11` (Drawer
permanent/temporary pattern, ListItem `disabled` removal → ListItemButton,
`slotProps.root.keepMounted`, ThemeProvider `theme` required in v7),
`react-router-dom@7.18.4`, `vite@6.4.4`, `playwright@1.56.1`
(test-configuration page for `use.baseURL` / `webServer`), `vitest@3.2.4`.
The frozen D7 bodies used as vitest fixtures (`src/test/fixtures.ts`) were
**captured verbatim** by driving the merged backend with FastAPI TestClient
(the same client that runs `test_playlists_api.py`), not hand-written.

## GO/NO-GO CHECK

What it was: the unit's 10 completion criteria — scaffold/D9 budget/lockfile
+ D1 base pin, shell (4 sections, `#/` redirect, hash routing), `deriveApiBase`
table + composition + no-identity-headers, frozen error/422 parsing, the
`PlaylistOut[]` round-trip, the both-shapes e2e, the mock MA's four commands,
the Dockerfile stage with the CMD pin staying green, CI yaml parse + pinned
gate scripts, all seven gates.
Did you run it: YES
What you observed: every criterion → the OBSERVED entries that cover it:

| # | Criterion | Covered by (OBSERVED) |
|---|---|---|
| 1 | build/lint/test:unit green; exported vite config `base === './'`, `outDir === 'dist'`; exactly the 8 D9 runtime deps; lockfile committed | `vite-config.test.ts`, built `index.html` `./assets/…` grep, package.json exact-set check, GATES |
| 2 | drawer 4 sections + AppBar + central pane; `#/`→`#/library`; no `createBrowserRouter` | `App.test.tsx` (4 tests) + grep-level check |
| 3 | `deriveApiBase` table (5 rows); `apiFetch` composition; never sets an identity header | `api.test.ts` (it.each table + composition + headers tests) |
| 4 | 404/503 → typed `ApiError`; 422 → `ValidationErrors` with `input` verbatim (rule-node shape) | `api.test.ts` error-parsing tests on captured bodies |
| 5 | `apiFetch('/playlists')` round-trips the captured `PlaylistOut[]` | `api.test.ts` happy-path test |
| 6 | e2e both ingress shapes: title, 4 sections, mock MA providers (Tidal inactive), Library placeholder | `app-shell.spec.ts` 2/2 passed, live stack |
| 7 | mock MA answers the four commands from fixture data; no app-runtime imports | curl session against `python -m tests.mock_ma_server` |
| 8 | Dockerfile stage present; `test_app_packaging.py` stays green; container build NOT VERIFIED | packaging test run + diff inspection |
| 9 | CI yaml parses; both jobs reference the pinned gate scripts | `yaml.safe_load` structural output |
| 10 | all seven gates (backend trio in both dist states) | GATES |

## OBSERVED — actions you took and results you saw (tests, live stack, curl)

- **D1 base pin (criterion 1)** — `src/vite-config.test.ts` imports the
  **exported** `config`/`BASE` from `vite.config.ts` and asserts
  `BASE === './'`, `config.base === './'`, `config.build?.outDir === 'dist'`
  → 2 passed. `npm run build` output grep: built `index.html` carries
  `src="./assets/index-DmhgkrdD.js"` (relative — the property the prefixed
  e2e then proves live) and `<title>Sonduit</title>`.
- **D9 budget (criterion 1)** — `node -e` on package.json: runtime deps
  `react react-dom @mui/material @mui/icons-material @emotion/react
  @emotion/styled @tanstack/react-virtual react-router-dom` — count 8,
  exact-set match `true`; 14 named dev deps; `package-lock.json` generated
  by the single `npm install` and committed-to-be (every later run was
  `npm ci`-free but read-only: `audit --dry-run` only).
- **Shell (criterion 2)** — `App.test.tsx` (jsdom + testing-library):
  `renders the drawer with all four sections, the app bar, and the central
  pane` found `navigation[name="Sonduit sections"]` with links Library /
  Providers / Smart Playlists / Static Playlists plus `banner` and `main`;
  `titles the app bar with the current view` found `heading h1 "Library"`;
  `redirects #/ to #/library…` asserted `window.location.hash ===
  '#/library'` **and** `window.location.pathname === '/'` (hash routing);
  `navigates from the drawer…` user-event-clicked Providers and found the
  provider list with Tidal's `aria-disabled="true"` button carrying
  "inactive", on a stubbed `fetch` whose captured init had no
  `x-remote-user-id`. Grep-level check: `rg createBrowserRouter` across
  `src/ e2e/ scripts/` → none; `createHashRouter` present in `router.tsx`.
- **Client (criteria 3–5)** — `api.test.ts`: the `it.each` table matched
  all five D1 rows (`/`→``, `/library`→``, `/api/sonduit`→`/api/sonduit`,
  `/api/sonduit/`→`/api/sonduit`, `/a/b/c/`→`/a/b/c`); composition asserted
  the captured `fetch` URL for bare (`/api/providers`), prefixed
  (`/api/sonduit/api/providers`) and deep (`/a/b/c/api/playlists`) via
  `history.pushState` pathname changes; identity-header test inspected the
  captured init on three shapes × GET/POST → no
  `X-Remote-User-Id/-Name/-Display-Name/Authorization`; the captured
  backend bodies parsed into typed `ApiError` (`playlist_not_found` with
  both fields, `ma_unavailable`, `ma_error`, `static_playlist_no_rules`)
  and `ValidationErrors` preserving `input === {field:"title",op:"badop",
  value:"x"}` verbatim; the captured `GET /api/playlists` body round-tripped
  `toEqual` the full `PlaylistOut` object (15 tests passed).
- **Mock MA (criterion 7)** — `uv run python -m tests.mock_ma_server
  --port 12291` from `backend/` answered: `providers`(music) →
  `[('Local Files', True), ('Spotify', True), ('Tidal', False)]`;
  `music/browse spotify--s://` → `['..','Artists','Albums','Tracks',
  'Playlists']`; `music/browse local--1://Music` → `['..','Midnight City']`;
  `music/search` restricted to `providers:["spotify--s"]` → Daft Punk /
  RAM / Get Lucky / Liked Songs (provider filter live);
  `music/tracks/preview` → `"/preview?token=eyJ-preview.abc123"`; unknown
  command and unknown browse path → 400. The file imports only
  `argparse/httpx/uvicorn/fastapi` + `tests.ma_fixtures` (dispatch reuses
  `MockMA.handler` — no fixture constants duplicated, no `app.*` import of
  its own; `ma_fixtures` itself keeps its pre-existing
  `app.ma.config`/`app.ma.client` imports).
- **e2e both shapes (criterion 6, the live invariant-14 proof)** —
  `npm run test:e2e` spawned the real stack via `webServer` (log showed
  uvicorn on `:12291` and `:18099`, "Application startup complete");
  `app-shell.spec.ts` **bare** (`/`, no header) and **prefixed**
  (`/api/sonduit/` + `extraHTTPHeaders {"X-Ingress-Path": "/api/sonduit"}`)
  each observed: `toHaveTitle('Sonduit')`; drawer links for all four
  sections; Library placeholder text + `banner` heading "Library"; URL
  contains `#/library`; clicking Providers → heading "Providers", `list
  "music providers"` with `Local Files`/`Spotify` (exact), Tidal's listitem
  `toContainText('inactive')` and `aria-disabled="true"` → **2 passed**.
  The prefixed shape also observes D1's `base: './'` in its **positive**
  direction: the document at `/api/sonduit/` resolved `./assets/…` through
  the prefix-stripping middleware. The negative direction of the base flip
  (`base: '/'` → the browser requests `/assets/…` at the *host* root, which
  the HA proxy never routes to the app) is a proxy-boundary effect the
  direct-addressed harness cannot observe — it is NOT VERIFIED here; the
  local guard against a base flip is the exported-config pin in
  `vite-config.test.ts` (review round 1, F2). The stack env scrub
  held: no HA listener spawned (empty tokens → `HAConfig.enabled=False`)
  and startup reconcile ran against the mock (data dir wiped per start).
- **Backend trio in both dist states (U2's state matrix, criterion 10)** —
  un-built (`frontend/dist` removed): `549 passed, 1 warning` (the
  pre-existing `StarletteDeprecationWarning`), `All checks passed!`,
  `67 files already formatted` (66 at U2 + `mock_ma_server.py`). Built
  (`npm run build` first): `546 passed, 3 skipped` with
  `tests/test_spa_serving.py` → `5 passed, 3 skipped` — exactly the U2
  recorded matrix; the static-panel tests served the **built** dist whose
  `index.html` still contains "Sonduit" (the U2 round-4 watch item,
  verified here). `tests/test_app_packaging.py` → `5 passed` (CMD + uv-layer
  + labels + dockerignore pins green with the new stage).
- **CI (criterion 9)** — `uv run --with pyyaml python -c "yaml.safe_load(…)"`
  → jobs `['e2e', 'frontend', 'gates']`; frontend steps reference `npm ci`,
  `npm run test:unit`, `npm run lint`, `npm run build`; e2e steps reference
  `uv sync --frozen`, `npm ci`, `npx playwright install --with-deps
  chromium`, `npm run test:e2e`; `gates` unchanged (still `needs:`-root,
  both new jobs `needs: gates`).
- **Harness sanity (the two-claim trap)** — the e2e's negative control is
  the same-run negative behaviour: prefixed asset paths **without** the
  header are 404 (`test_spa_serving.py`'s pinned half of the duality) and
  the vite-config test failing on a mutated base was demonstrated by
  construction (the assertion targets the exported object directly).

## NOT VERIFIED — implemented but not exercised, and why

- **The container build of the new `node:24-slim AS frontend` stage**
  (docker build / compose): manual (human) work per the tests-only device
  policy — never "observed" here. Evidence is file-shape only (stage text +
  the `COPY --from=frontend /build/dist /app/frontend/dist` placement after
  `COPY backend/ ./`, uv layers and `CMD` byte-identical, packaging pins
  green).
- Real HA Ingress header injection / proxy path forwarding: simulated by
  request headers exactly as every prior unit (the live proof here is
  sonduit-side serving + SPA URL derivation under both shapes, not the HA
  proxy itself).
- Playwright in CI (fresh runner, default browser cache, `--with-deps`):
  not exercised here; the local run used the same `playwright.config.ts`
  and `@playwright/test ~1.56.1` from the committed lockfile (browser path
  deviation in DEVIATIONS 2).
- `npm run dev` / `vite preview` (not gates); Providers tree *expansion*
  (lazy browse levels), search, scope toggles — U4's scope; the U3 Providers
  view lists the fixture providers, which is what criterion 6 names.

## DEVIATIONS — anything not done as the unit specified

1. **`.dockerignore` +`frontend/node_modules/` +`frontend/dist/`** — outside
   the unit's named changed-file set (Dockerfile/CI/gitignore). Required
   for the spec-named stage to work at all: `COPY frontend/ ./` would
   otherwise ship the host's darwin `node_modules` into the image and
   overwrite the linux tree `npm ci` built (platform-specific esbuild
   binaries break `npm run build`), plus the host `dist`. Same class as the
   existing `.dockerignore` backend entries (`test_dockerignore_…` still
   green — the check is an inclusion test). Raised rather than silently
   kept: if the reviewer prefers the stage untouched by context hygiene,
   the alternative is a file-by-file COPY list (worse).
2. **Playwright browsers on this dev host** — the default cache
   (`~/Library/Caches/ms-playwright`) is off-limits to the agent this
   session and its `npx playwright install` stalls in playwright 1.56's
   parent↔child IPC after the checksum-verified download (both processes
   idle; reproduced 4×, also left a corrupt `chromium-1194`). Workaround:
   `PLAYWRIGHT_BROWSERS_PATH=<temp>` + `ditto -x -k` of the zip playwright
   itself downloaded (its checksum validation had already passed before the
   stall), and `channel: 'chromium'` in the config (new-headless on the
   full build; the headless-shell artifact and ffmpeg — video off by
   default — are unnecessary). The gate command and the committed config
   are unchanged for CI, which installs via
   `npx playwright install --with-deps chromium` on a fresh runner.
3. **ProvidersView is a real (minimal) view, not a placeholder** — criterion
   6/e2e require the Providers section to list the mock MA's providers live
   (Local Files/Spotify/Tidal, Tidal inactive), so `/providers` fetches
   `GET /api/providers` through `apiFetch` and renders the disabled state;
   the drawer stays the navigation pane (tree levels, scope switches and
   Refresh remain U4, per the mapping table).
4. **Toolchain adaptations (test infra, not behaviour):** per-file
   `// @vitest-environment node` on `vite-config.test.ts` (importing the
   vite config into jsdom trips esbuild's realm invariant);
   `src/test/setup.ts` installs a lenient `Request` stand-in (React Router
   7's data router constructs `new Request(…, {signal})` with jsdom-realm
   signals that node undici rejects — pinned in a comment; real fetch is
   covered by `api.test.ts` + the live e2e); vitest `exclude: ['e2e/**']`
   (vitest's default include glob otherwise swallows the Playwright specs);
   `response_model=None` on the mock MA route (FastAPI cannot build a
   response model from a `Response`-union annotation).
5. **`baseURL` placement** — spec words it top-level; the 1.56 API places
   it in `use` (docs-mcp test-configuration confirms), which is where it
   is. Likewise artifacts (`outputDir`) point at `.e2e-data/test-results`
   so Playwright artifacts stay inside the sanctioned gitignore line
   instead of adding another one.
6. **Raised, not fixed — npm advisories:** `npm audit` reports 3 advisories
   under the D9 pins (critical ×2 `tinypool` ≤2.1.1 via vitest, moderate
   `@vitest/mocker` path-traversal/mock-registration). The only "fix" is
   `vitest@5.0.5` — a major, explicitly against D9's 3.2.x pin (docs-mcp
   review grounding). Kept the pins; dev-toolchain-time surface only (test
   runner; nothing shipped in the image). Worth a D9 decision at the next
   intent boundary.

## GATES

uv run pytest -q (backend, **un-built state** — `frontend/dist` removed):
  `549 passed, 1 warning in 34.36s` (pre-existing `StarletteDeprecationWarning`)
uv run ruff check .:
  `All checks passed!`
uv run ruff format --check .:
  `67 files already formatted`
uv run pytest -q (backend, **built state** — `npm run build` first):
  `546 passed, 3 skipped, 1 warning in 34.45s` (skips = the three
  `test_spa_serving.py` un-built-state guards, per U2's matrix; file alone:
  `5 passed, 3 skipped in 0.53s`)
uv run ruff check . / uv run ruff format --check . (built state re-run):
  `All checks passed!` / `67 files already formatted`
npm run test:unit:
  `Test Files 3 passed (3)` / `Tests 21 passed (21)`
npm run lint:
  (clean, exit 0)
npm run build:
  `dist/index.html 0.48 kB` / `dist/assets/index-DmhgkrdD.js 492.46 kB` /
  `✓ built in 1.13s` (tsc -b clean)
npm run test:e2e:
  `✓ 1 … Ingress shape: bare … (405ms)` /
  `✓ 2 … Ingress shape: prefixed … (332ms)` / `2 passed (1.8s)` (chromium)

## UNKNOWN — behaviour you could not explain

- The playwright 1.56.1 / node 24 install stall (OBSERVED: parent and
  download child both idle in kevent after the download's sha1-verified
  zip and partial extraction, 4/4 attempts, independent of the browsers
  path so **not** the stale-dir-lock hypothesis) was not root-caused to a
  known upstream issue — the manual-unzip workaround produced the
  registry's expected layout (`Chromium.app` reports
  `Chromium 141.0.7390.37`, matching build 1194). A fresh CI runner is
  expected unaffected; if it reproduces there, it is an environment finding
  for this host's toolchain, not a code one.

## Review round 1

Independent sub-agent review (review-only), uncommitted working tree on
main@6b4de2f, all dimensions, docs-mcp grounded (MUI 7.3.11,
react-router-dom 7.18.4, vite 6.4.4, playwright 1.56 line). Verdict:
approve-with-nits. All ten gates independently re-run — every tail
MATCHED the builder's claims (built `546 passed, 3 skipped`, un-built
`549 passed`, ruff clean ×2 states, `67 files already formatted`,
packaging `5 passed`, unit `21 passed`, lint clean, build identical asset
hash `index-DmhgkrdD.js`, e2e `2 passed` both shapes). Key claims audited
confirmed: fixtures faithful to the merged backend's actual response
shapes (quoted against `playlists.py`/`ma.py`/`models.py` and
`test_playlists_api.py`), mock MA's four commands live, no `app.*` import
in `mock_ma_server.py`, `tests/__init__.py` absent, Dockerfile diff
pure-additions with correct COPY placement, CI append-only, invariant 25's
pin non-vacuous, container build correctly parked in NOT VERIFIED.
Mutation controls M1–M5 (base flip, segment-count flip, spoofed identity
header, 422→423, dropped drawer section) all bit; N1 (prefixed asset
without header → 404) confirmed; N2/N3 as below. Three findings.

- FINDING F1 (minor, fact, `frontend/package-lock.json`): the committed
  lock carried an undeclared top-level `node_modules/yaml@2.9.1` marked
  `"extraneous": true` (`npm ls` → `yaml@2.9.1 extraneous`) —
  install-residue that would ship through `npm ci` in CI and the Docker
  node stage, breaking the lock's own "reproducibility anchor" property
  (criterion 1's check had only been run against package.json): fixed
  (working tree) — `npm prune` removed the entry from the tree and the
  lock (0 `extraneous` entries remain; nested legitimate
  `cosmiconfig/yaml@1.10.3` untouched), re-verified with `npm ci` + the
  full frontend quartet re-run (tails below).
- FINDING F2 (minor, fact, report OBSERVED + `e2e/app-shell.spec.ts`
  header comment): the claim "with `base:'/'` the prefixed e2e's assets
  would 404" was stated about the local harness — empirically false there:
  the reviewer's direct probe `GET :18099/assets/index-DmhgkrdD.js` →
  **200** (the app serves the bare path by invariant 14's duality). The
  404 is a *proxy-boundary* effect (with a root-absolute reference the
  browser asks the HA host root, and the proxy never routes `/assets/…`
  to the app) and belongs in NOT VERIFIED like the real proxy itself;
  the local guard against a base flip is the exported-config pin, which
  the reviewer confirmed bites (M1): fixed — report OBSERVED and the
  spec-file comment now state only the positive direction as observed
  (`./assets/…` resolving through the prefix-stripping middleware) and
  park the proxy-boundary half explicitly. (The unit spec's own
  criterion-1 parenthetical has the same wording; spec text is frozen —
  noted, not edited.)
- FINDING F3 (nit, judgment, `.dockerignore`): the declared-deviation
  block listed `frontend/node_modules/` + `frontend/dist/` but not
  `frontend/.e2e-data/` — the other disposable host-state dir (temp DB +
  Playwright artifacts); it cannot reach the final image (only
  `/build/dist` is copied) but churns the node stage's context hash and
  invalidates the `npm run build` layer: fixed — entry added.
- DEVIATIONS additions: (a) DEVIATIONS 2's browser-path workaround now also
  covers the post-review `npm ci` re-verification; (b) `npm prune` is an
  alignment of the lockfile to the declared manifest — not a second
  `npm install` (the single-install rule's intent, an anchor generated
  from the committed manifest, is restored rather than violated).
- REVIEWER-DISPASSED, recorded to avoid re-report churn: transitive
  `app.ma.*` load via `tests.ma_fixtures` (forced by the spec's own
  "import the fixtures" + frozen fixture module, disclosed); the
  `RouterCompatibleRequest` test stand-in (loader-less routes only; real
  semantics pinned by `api.test.ts` + live e2e); SIGTERM teardown race
  (observed clean); B1/B2, the Playwright-path deviation, `use.baseURL`
  placement, ProvidersView-as-real-view, the kept vitest advisories —
  all declared deviations or locked D-decisions.
- GATES re-run tails (reviewer, independent): backend built
  `546 passed, 3 skipped, 1 warning in 34.55s`; backend un-built
  `549 passed, 1 warning in 34.59s`; `All checks passed!` /
  `67 files already formatted`; packaging `5 passed, 1 warning in 0.01s`;
  spa-serving (built) `5 passed, 3 skipped, 1 warning in 0.59s`; unit
  `3 files / 21 tests passed`; lint clean; build
  `dist/assets/index-DmhgkrdD.js 492.46 kB` (identical hash); e2e
  `2 passed (3.0s)`. Post-fix re-run (this session, after `npm prune` +
  `npm ci` + comment rewording): unit `Tests 21 passed (21)`, lint clean,
  build `✓ built in 1.15s` (same hash), e2e `2 passed (3.0s)`;
  lockfile `grep -c '"extraneous": true'` → 0.
- OBSERVED additions (review round 1): `npm prune` → `npm ci` from the
  pruned lock installs a tree where `npm ls --depth=0` is clean and all
  four frontend gates pass (lock↔manifest parity restored); N1 re-observed
  (prefixed asset without header → 404); M1 (base flip breaks the config
  pin) and M3 (identity-header injection breaks BOTH `api.test.ts` and
  `App.test.tsx`) re-confirm the D1/D7 pins non-vacuously.

## CI round 1 (post-merge, first real runner)

PR #14 merged on the maintainer's explicit instruction without waiting
for checks. On the runner: `gates` **pass** (40 s), `frontend` **pass**,
`e2e` **FAIL** — both shapes, `app-shell.spec.ts:44`,
`getByRole('navigation', …).getByRole('link', { name: 'Library' })` →
`element(s) not found` — while the `toHaveTitle('Sonduit')` on the line
above had passed.

- FINDING C1 (major, fact, `frontend/scripts/start-e2e.mjs` +
  `.github/workflows/ci.yaml`): the `e2e` job served the **U2
  placeholder**, not the SPA. CI checkouts have no `frontend/dist`;
  invariant 24's fallback serves `backend/app/static/index.html`, whose
  `<title>` is also `Sonduit` — so the spec's title assertion passed on
  the placeholder and every assertion after it failed with no build step
  anywhere in the e2e path (`test:e2e` → `playwright test` →
  webServer → `start-e2e.mjs`: none build). The builder's and reviewer's
  `e2e 2 passed` claims were true of their trees (a `build` gate run had
  left a `dist` behind) but the harness never observed a fresh checkout —
  precisely AGENTS.md's two-claim trap: the negative result was a claim
  about the feature AND a leftover artifact. Reproduced exactly on this
  host: `rm -rf frontend/dist && npm run test:e2e` → same 2 failed, same
  signature: fixed (this commit) — `start-e2e.mjs` now runs `npm run
  build` (fail-fast) before spawning anything, so the served bundle is
  always current with the tree in any state, local or CI; the spec gains
  a harness-sanity guard (`expect(getByText('Scaffold shell'))
  .toHaveCount(0)`) that fails loudly at the placeholder instead of
  misattributing to the app.
- OBSERVED (fix verification, this host): dist-less tree → `npm run
  test:e2e` builds via the harness → `2 passed`; dist-present reuse run →
  `2 passed`; `lint` clean. Mutation control on the new pieces: neuter
  the harness build (`['run','--if-present','nonexistent']`) + no dist →
  the guard bites (`toHaveCount` on 'Scaffold shell' fails, spec:45) —
  restored from backup with matching sha1; the guard is non-vacuous and
  the build is load-bearing.
- GATES: backend trio unaffected (no backend delta in this fix); the
  CI `gates`/`frontend` jobs already passed on the runner. Fix re-merged
  only after the runner's `e2e` job goes green — the mistake this round
  was merging before the first real run of a maiden job.
- Governance: invariant 26 added (harness builds what it serves +
  placeholder guard, with the misattribution WHY), so a future "speed-up"
  that drops the build step or the guard is a fact-check, not a style
  opinion.
