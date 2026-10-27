# Phase report — unit-02-spa-serving

UNIT 02 (spa-serving): COMPLETE

Built on `ai-dlc/ingress-ui/unit-02-spa-serving` (main `a9df788`), committed
as `9ced066` (committed only after the user asked): `backend/app/main.py`
(`resolve_static_dir()` + its use at the mount site),
`backend/tests/test_spa_serving.py` (new, 6 tests), unit spec frontmatter,
one appended invariant. 547 tests pass (541 at branch base, +6 this unit);
ruff check and ruff format clean. A second commit (pre-PR, user-requested)
closes the host-export leak recorded in DEVIATIONS — see the amendment
section (548 tests, +1 pin).

Verification policy: tests-only. No container criterion in this unit (the
Dockerfile node stage is unit-03's, per the unit spec); no MA calls, so
docs-mcp `music-assistant` grounding was not needed. The one external fact
this unit leans on — `StaticFiles(html=True)` serves `index.html` for
directory URLs and file bytes directly, 404 otherwise — was checked against
the indexed **fastapi** docs (docs-mcp `reference/staticfiles` source) before
writing the parity tests, then observed live below.

## GO/NO-GO CHECK

What it was: the unit's 6 completion criteria (D2 resolution order incl. the
tree-left-clean requirement, D1 served-artifact duality at the static layer,
the unmodified `test_ingress_path.py` static tests, diff scope, quality gates)
— all observable through `TestClient` + temp dirs, the observation devices
AGENTS.md names for this repo.
Did you run it: YES
What you observed: every criterion → the OBSERVED entries that cover it:

| # | Criterion | Covered by (OBSERVED) |
|---|---|---|
| 1 | Resolution order (env marker served; temp repo-root `frontend/dist` beats placeholder; absent → placeholder "Sonduit" content; tree left clean) | `test_env_override_serves_its_index`, `test_env_override_relative_path_resolves_against_cwd`, `test_blank_or_missing_env_override_falls_through`, `test_repo_root_frontend_dist_preferred_over_placeholder`, `test_placeholder_served_when_no_build_present` |
| 2 | SPA shape identical in all serving shapes (bare, production-shape header, `/assets/…` bare, `/api/sonduit/assets/…` + header prefix-stripped; known-absent negative) | `test_spa_shape_serves_identically_in_all_ingress_shapes` |
| 3 | `test_ingress_path.py` static-panel tests pass unmodified | observed in the full-suite run (file untouched; `git diff` shows only `app/main.py` + the new test file) |
| 4 | Middleware unchanged: diff to `app/main.py` touches only static-dir resolution and its use | diff inspection (below); criterion-2 known-present/known-absent tests are the harness evidence |
| 5 | No route/middleware/Dockerfile/config change: diff scoped to `app/main.py` (static dir only) + new test file | `git diff --stat` (below) |
| 6 | Quality gates | GATES section |

## OBSERVED — actions you took and results you saw (tests, TestClient)

- `SONDUIT_STATIC_DIR` set to a temp dir whose `index.html` carries
  `ENV-MARKER` → `GET /` returned 200 with `ENV-MARKER` and without the
  placeholder's "Scaffold shell" marker, and `resolve_static_dir()` returned
  exactly that temp dir (`test_env_override_serves_its_index`).
- Same override with a CWD-relative value (`rel-spa` under a monkeypatched
  `chdir`) → `resolve_static_dir()` returned `Path("rel-spa")` and
  `GET /` served `REL-MARKER` — the env path resolves CWD-relative per the
  unit spec (`test_env_override_relative_path_resolves_against_cwd`).
- `SONDUIT_STATIC_DIR` blank (`"   "`) → resolver returned `STATIC_DIR`
  (the placeholder); a non-blank value pointing at a nonexistent dir → same
  fallback, and `GET /` returned 200 containing "Scaffold shell" — the
  placeholder's own committed content answers, the known-present control for
  the fallback claim (`test_blank_or_missing_env_override_falls_through`).
- Created `<repo-root>/frontend/dist` (the real repo root; created in the
  test, removed in a `finally` incl. the `frontend/` parent when the test
  created it) with `index.html` carrying `DIST-MARKER` → `GET /` returned
  200 with `DIST-MARKER` and **without** "Scaffold shell" (the D2
  `index.html` keeps the "Sonduit" title, so the title alone cannot
  distinguish build from placeholder); with the same `frontend/dist` on disk
  **plus** an env override, the env dir's `ENV-WINS-MARKER` was served and
  `DIST-MARKER` was not — full D2 precedence order observed
  (`test_repo_root_frontend_dist_preferred_over_placeholder`).
- After that test, the post-`finally` assert `not (REPO_ROOT/"frontend").exists()`
  passed, and a host-side `ls` showed `frontend/` absent; `git status --short`
  listed only `M backend/app/main.py` + the new test file — the tree is left
  clean (`test_repo_root_frontend_dist_preferred_over_placeholder` + GATES).
- Neither env nor `frontend/dist` → `GET /` returned 200 with "Sonduit" and
  "Scaffold shell" — byte-for-byte the old behaviour when no build exists
  (`test_placeholder_served_when_no_build_present`).
- A `base: './'`-shaped build in a temp dir (index.html containing "Sonduit",
  a `./assets/index-test.js` reference, and a matching `assets/` file):
  `GET /` 200 carrying the `./assets/index-test.js` reference; `GET /` with
  `X-Ingress-Path: /api/sonduit` (prefix not matching the path — the
  production shape) returned the **identical body** (`production.text ==
  bare.text`); `GET /assets/index-test.js` bare and
  `GET /api/sonduit/assets/index-test.js` with the header (prefix-stripped)
  both returned the exact asset bytes (`text == SPA_JS`); the same prefixed
  asset path **without** the header returned 404 — the known-absent half of
  the duality claim, with the bare-asset 200 as its known-present control in
  the same test (`test_spa_shape_serves_identically_in_all_ingress_shapes`).
- `tests/test_ingress_path.py` ran **unmodified** (6 tests, all pass, incl.
  `test_static_panel_under_ingress_prefix_is_served` and
  `test_static_panel_at_bare_root_is_served` on the placeholder path)
  — full-suite run.
- Negative-control (the AGENTS.md two-claim trap, done at the harness level):
  mutating `resolve_static_dir()` to ignore the env override → 4 failed /
  2 passed; mutating it to ignore `frontend/dist` → 1 failed / 5 passed;
  original restored, 6/6 pass again. The tests can see the behaviours they
  claim absent.
- Diff scope (criteria 4–5): `git diff` shows `app/main.py` +25/−2 —
  `import os`, the new `resolve_static_dir()` def, and the mount site
  (`static_dir = resolve_static_dir()` with the `is_dir()` guard kept);
  `normalize_ingress_path`, the `resolve_ingress_path` middleware, all router
  includes, and the `StaticFiles(..., html=True)` mount call are untouched;
  the only other change is the new test file. `app/api/`, `app/db/`,
  `app/playlists/`, `app/Dockerfile`, `app/config.yaml`, `frontend/` — no diff.
- StaticFiles `html=True` semantics (directory URL → `index.html`, file →
  bytes, miss → 404) confirmed against the docs-mcp indexed
  `fastapi` `reference/staticfiles` source (`get_response`) before the parity
  tests were written.

## NOT VERIFIED — implemented but not exercised, and why

- The unit-03 Dockerfile stage copying a real Vite build to
  `/app/frontend/dist`: out of this unit's scope (unit spec); container
  checks are manual (human) work (tests-only device policy). The
  `/app/backend/app/main.py` → `parents[2]` = `/app` claim in the resolver's
  docstring is reasoned from the documented image layout, not exercised in a
  container here.
- A real `npm run build` `frontend/dist` being served: no `frontend/` exists
  until U3; tests build SPA-shaped temp dirs instead (unit spec: "tests
  create it in temp locations").
- Real HA Ingress header injection / proxy path forwarding: simulated by
  request headers, as every prior unit (invariant 14's pinned middleware
  tests).
- `404.html`-style error pages and trailing-slash redirect behaviour of
  `StaticFiles(html=True)`: not a criterion; the docs-mcp source shows
  directory-URL redirects, which hash routing (D1) never triggers.

## DEVIATIONS — anything not done as the unit specified

- none. (Two observations raised rather than "fixed":
  1. The repo-root `frontend/dist` and placeholder tests `pytest.skip` when a
     real build exists on disk — the honest un-built-state guard; on today's
     tree they run (observed above), and U3 will see them skip only if
     `npm run build` is run locally.
  2. If a dev host exports `SONDUIT_STATIC_DIR`, the conftest `client`-fixture
     tests (incl. `test_ingress_path.py`'s static panel tests) would serve the
     override instead of the placeholder — a hermeticity hazard of the same
     class conftest scrubs for HA env vars (review PR 8, F1). The conftest is
     out of this unit's diff scope (criterion 5), so it is reported, not
     changed.)

## GATES

uv run pytest -q:
  `547 passed, 1 warning in 33.92s` (the warning is the pre-existing
  `StarletteDeprecationWarning: Using httpx with starlette.testclient`
  from fastapi's testclient import — present at branch base, not from a
  new file)
uv run ruff check .:
  `All checks passed!`
uv run ruff format --check .:
  `66 files already formatted`

## UNKNOWN — behaviour you could not explain

- none

## Pre-PR amendment — host-export leak (DEVIATIONS item 2) resolved

Raised as a finding (reported, not fixed) in the initial report; fixed on
user request before opening the PR, in a second commit. The fix touches
`backend/tests/conftest.py`, which is outside the unit spec's diff scope
(criterion 5: "app/main.py + the new test file") — a deliberate,
user-directed deviation for the PR, made together with its regression pin.

- Hazard demonstrated first (the two-claim trap: show it can fail):
  `SONDUIT_STATIC_DIR=<existing dir without index.html> uv run pytest
  tests/test_ingress_path.py tests/test_tracks_api.py -q` →
  `2 failed, 20 passed` — `test_static_panel_at_bare_root_is_served` and the
  prefixed static-panel test serve the host dir instead of the placeholder
  (StaticFiles html=True, no index → 404, matching the docs-mcp
  `get_response` source).
- Fix: conftest gains an autouse `_static_env_scrubbed` fixture
  (`monkeypatch.delenv("SONDUIT_STATIC_DIR", raising=False)`), the same
  mechanism as `_ha_env_scrubbed` (PR-8 F1 precedent). Grounded in the
  docs-mcp indexed **pytest** docs: "Autouse fixtures are executed first
  within their scope" (so the scrub runs before the `client` fixture calls
  `create_app` → `resolve_static_dir()` reads the env) and "All
  modifications will be undone after the requesting test function or
  fixture has finished" (`monkeypatch.delenv` restores the host value after
  each test; `raising=False` tolerates absence).
- Regression pin:
  `test_spa_serving.py::test_host_exported_static_dir_cannot_break_the_panel`
  — the host can only set process env, so the pin simulates it with a real
  process-level export in a nested `subprocess` pytest run of
  `tests/test_ingress_path.py` (override = existing dir, no `index.html`);
  asserts exit 0. Negative control: neutering the scrub fixture body → the
  pin fails (`1 failed`); restored → passes.
- Post-fix observations: `tests/test_spa_serving.py` → `7 passed`; full
  suite with the host export set → `548 passed, 1 warning in 35.11s`
  (the two static-panel failures above are gone); clean-env gates re-run:
  `548 passed, 1 warning in 34.98s` / `All checks passed!` /
  `66 files already formatted`.
- DEVIATIONS item 2 above stands as the original state; this section
  supersedes it (the conftest scrub is now part of the PR diff).

## Review round 1

Independent sub-agent review (review-only), commits `9ced066` + `e3c8935`,
all eight code-review-guide dimensions, docs-mcp grounded.
Verdict: request-changes — 1 major, 2 minor, 2 nit.

- FINDING F1 (major, fact, `tests/test_spa_serving.py` — incomplete
  un-built-state discipline: (a) the final `assert not (REPO_ROOT /
  "frontend").exists()` fired even when `frontend/` pre-existed (the U3
  checkout shape); (b) `test_blank_or_missing_env_override_falls_through`
  asserted the placeholder fallback with no skip guard — reviewer
  reproduced both red on sandbox states): fixed (this commit). (a) is now
  conditional on `created_frontend`; (b) carries the same skip guard as the
  other fallback tests. Verified on this checkout in the reviewer's two
  states: `frontend/` exists without `dist` → `7 passed`; `frontend/dist`
  built → `4 passed, 3 skipped`; clean tree → `7 passed` (tree left clean).
- FINDING F2 (minor, judgment, `app/main.py` — no record of which static
  dir won; empty-but-valid dir 404s `/` silently): fixed —
  `logger.info("serving static from %s", static_dir)` at the mount site.
- FINDING F3 (minor, fact — `conftest.py` is outside criterion 5's diff
  scope): accepted-and-recorded, no change — reviewer independently
  re-grounded the autouse-before-`client` ordering (pytest docs), the
  `monkeypatch.delenv` restoration, and the pin's non-vacuity (neutering
  the scrub → pin fails, leak reproduces verbatim).
- FINDING F4 (nit, judgment, `app/main.py:57-58` — blank-check used the
  stripped value but `Path(override)` the unstripped, so a padded path
  silently fell through): fixed — the env value is stripped once; covered
  by a padded-override assertion in `test_env_override_serves_its_index`
  (resolves to the dir and serves it).
- FINDING F5 (nit, fact, `tests/test_spa_serving.py:197` — pin failure
  message dropped stderr): fixed — `(result.stdout + result.stderr)
  [-2000:]`.
- GATES re-run tails: `548 passed, 1 warning in 34.74s` (pre-existing
  StarletteDeprecationWarning) / `All checks passed!` /
  `66 files already formatted`. (Reviewer's own gate run: same results.)
- OBSERVED additions: the state matrix above (created/removed in a
  controlled pass); padded `SONDUIT_STATIC_DIR` → resolver returns the dir
  and `/` serves it (new assertions in `test_env_override_serves_its_index`).
- DEVIATIONS addition: the initial report's "Two serving tests skip…"
  undercounted — three tests embed the un-built assumption; the corrected
  count is the `4 passed, 3 skipped` state-2 run above.

## Review round 2

Independent sub-agent review (review-only), head `fda5074`, all eight
dimensions, docs-mcp grounded. Verdict: approve-with-nits — all five
round-1 fixes verified independently (state matrix reproduced: `7 passed`
clean, `7 passed` with pre-existing `frontend/`, `4 passed 3 skipped`
built; pin non-vacuity re-verified; gates re-run green by the reviewer).

- FINDING G1 (minor, judgment, `tests/test_spa_serving.py` — skip guards
  created a coverage cliff: in a built tree the env-beats-dist precedence
  skipped with the rest and D2 precedence went fully untested while the
  run read green): fixed (this commit) — extracted
  `test_env_override_wins_over_repo_root_frontend_dist`, which runs in
  BOTH states (un-built: dist created/removed by the test; built: real
  dist used read-only, asserted intact after the run) and covers
  env-beats-dist plus the state-agnostic half of step 2 (dist serves, not
  the placeholder — the real index never carries the placeholder marker).
  Residual, inherent: with a real build on disk the placeholder-fallback
  step cannot be observed in that tree; full matrix requires the clean
  tree (noted for U3's CI wiring).
- FINDING G2 (nit, judgment — pin's `subprocess.run` had no timeout):
  fixed — `timeout=120` + `pytest.fail` on `TimeoutExpired`.
- FINDING G3 (nit, judgment — test name said "missing" but the body only
  exercised blank/non-directory values): fixed — renamed to
  `test_blank_or_non_directory_env_override_falls_through`.
- GATES re-run tails: `549 passed, 1 warning in 34.64s` (pre-existing
  StarletteDeprecationWarning; +1 test this round) /
  `All checks passed!` / `66 files already formatted`.
- OBSERVED additions (state matrix on this checkout, controlled
  create/remove, tree left clean): un-built `frontend/` → `8 passed`;
  built `frontend/dist` → `5 passed, 3 skipped` with the new precedence
  test running and the real `index.html` verified intact afterwards;
  clean tree → `8 passed`.

## Review round 3

Independent sub-agent review (review-only), head `0fa36c0`, all eight
dimensions, docs-mcp grounded. Verdict: approve-with-nits — rounds 1–2
fix claims all re-verified, not rubber-stamped (real-build sha256-identical
after the always-on test; pin non-vacuity re-confirmed; gates re-run
green). Two new findings.

- FINDING H1 (minor, fact, `tests/test_spa_serving.py` — a stale/empty
  `frontend/dist` (exists, no `index.html`, e.g. interrupted build) turned
  both state-agnostic tests red: the always-on precedence test asserts
  `200` on `/` while D2 legitimately prefers the unservable dist → 404
  (starlette `get_response`, indexed docs), and the pin's nested output
  then reproduced the scrub-regression signature verbatim — a
  misattribution trap): fixed (this commit) — shared skip guard at the top
  of `test_env_override_wins_over_repo_root_frontend_dist` and
  `test_host_exported_static_dir_cannot_break_the_panel`:
  `dist.exists() and not (dist / "index.html").is_file()` → skip.
  State matrix re-run on this checkout (controlled create/remove, tree
  left clean): clean → `8 passed`; `frontend/` pre-existing → `8 passed`;
  built dist → `5 passed, 3 skipped` (real dist intact); stale empty dist
  → `3 passed, 5 skipped` (was `2 failed, 3 passed, 3 skipped` — the
  reviewer's repro).
- FINDING H2 (nit, fact — PR body stale at head: "7 tests", "548 passed",
  "Two serving tests skip"): fixed (this commit) — body refreshed via
  `gh pr edit` (8 tests / 549 passed / guard counts as observed, review
  history recorded).
- GATES re-run tails: `549 passed, 1 warning in 34.63s` (pre-existing
  StarletteDeprecationWarning) / `All checks passed!` /
  `66 files already formatted`.

## Review round 4

Independent sub-agent review (review-only), head `bf63f31`, all eight
dimensions, docs-mcp grounded. Verdict: approve-with-nits — round-3 H1/H2
fixes verified by independent reproduction; no masking (guard removed in a
scratch copy → the exact H1 2-failure repro returns); mutation controls
(env-ignored, dist-ignored, scrub-neutered, order-flipped) all bite;
state matrix reproduced independently (clean `8 passed`, un-built
`frontend/` `8 passed`, built `5 passed, 3 skipped` real index
sha256-intact, stale empty dist `3 passed, 5 skipped`); body claims
verified; gates re-run green by the reviewer.

- FINDING J1 (nit, judgment, `tests/test_spa_serving.py` — the pin's
  built-state branch additionally depends on a real build's `index.html`
  containing "Sonduit" (via the nested `test_ingress_path.py` content
  asserts); a U3 title change would fail the pin with a scrub-intact run):
  no change this PR — optional per the reviewer; the "Sonduit"-title
  requirement is already pinned by intent D2 ("the SPA's `index.html`
  keeps the 'Sonduit' title"), and F5's stderr capture makes the
  signature distinguishable (200-missing-string vs the scrub's 404).
  Carried as a U3 watch item.
- GATES re-run tails: `549 passed, 1 warning in 34.45s` (pre-existing
  StarletteDeprecationWarning) / `All checks passed!` /
  `66 files already formatted`.

Merge: approved by the maintainer on the round-4 approve-with-nits
verdict.
