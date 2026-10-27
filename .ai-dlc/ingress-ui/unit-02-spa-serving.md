---
status: completed
workflow: default
depends_on: [unit-01-library-api]
discipline: backend
---

# Unit 02: SPA Static Serving (resolver + Ingress parity)

The serving mechanics of intent D1/D2, part 1: make FastAPI serve the
*built* SPA (`frontend/dist`) when present, fall back to the committed
placeholder otherwise. No routing/middleware change — invariants 10/14
hold for the SPA by construction, and this unit proves it with the
served-artifact tests.

The intent's D2 pins the resolution order; D1 pins what the build output
will look like (`base: './'` — relative asset URLs, hash routing). The
`frontend/` directory itself and the Dockerfile frontend stage are
unit-03's (the stage must land in the same unit that creates
`frontend/`, or the image recipe references a missing directory) — this
unit only handles *serving*, so `frontend/dist` does not need to exist
for any criterion (tests create it in temp locations).

## Scope

- `backend/app/main.py` — `resolve_static_dir() -> Path`:
  1. `SONDUIT_STATIC_DIR` env var (non-blank) → that path (absolute or
     CWD-relative), if it is a directory;
  2. else `<repo-root>/frontend/dist` where root =
     `Path(__file__).resolve().parents[2]`, if it is a directory;
  3. else the existing `backend/app/static` (the committed placeholder).
  `create_app` uses it exactly where `STATIC_DIR` is used today (the
  `is_dir()` guard stays). The Ingress middleware and the `StaticFiles`
  mount at `/` are unchanged.
- Tests: `backend/tests/test_spa_serving.py`:
  - Resolution: env override wins (a temp dir with a marker
    `index.html` is served); no env + a temp `frontend/dist` created
    under the real repo root (created + removed by the test) is served
    in preference to the placeholder; neither present → the placeholder
    (its "Sonduit" content) is served. (Use `monkeypatch` for the env;
    create/remove the temp `frontend/dist` carefully — the test cleans
    up in a `finally` so the tree is left clean.)
  - Served-artifact parity: for a temp `index.html` carrying a
    `./assets/index-test.js`-shaped reference plus a matching `assets/`
    file: served at `/` (bare) and under the Ingress shapes, and the
    asset URL shapes the browser would request — `/assets/index-test.js`
    bare and `/api/sonduit/assets/index-test.js` with header
    `X-Ingress-Path: /api/sonduit` — each resolve to the asset bytes
    (this is the D1 duality at the serving layer, mirroring
    `tests/test_ingress_path.py`'s known-present/known-absent style).
- No changes to `app/api/`, `app/db/`, `app/playlists/`,
  `app/Dockerfile`, `app/config.yaml`. No schema changes. No new
  dependencies.

## Build steps

(The overnight pipeline builds one step per build step, gates green
after each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — `resolve_static_dir()` + resolution tests**
  (`app/main.py`, `tests/test_spa_serving.py`): the three-way resolution
  order. Covers criteria 1, 3.
- **Step 2 — Served-artifact Ingress parity tests**
  (extend `tests/test_spa_serving.py`): the SPA-shape parity matrix —
  this step adds tests only (no app change expected; if the matrix
  exposes a resolver bug, fix `app/main.py` and record it). Covers
  criteria 2, 4.

## Completion Criteria

- [ ] Resolution order: `SONDUIT_STATIC_DIR` set (temp dir with a marker
      `index.html`) → the marker is served at `/`; unset, and a temp
      `frontend/dist` present under the repo root → its marker (not the
      placeholder) is served; unset and absent → the placeholder's
      "Sonduit" content is served (tests; the tree is left clean).
- [ ] The SPA shape serves identically in all shapes: a temp `index.html`
      (containing "Sonduit" and a `./assets/…` reference) + `assets/`
      file is served at `/` bare, at `/` with an `X-Ingress-Path` header
      whose prefix does not match the path (production shape), and the
      asset is reachable both at `/assets/…` bare and at
      `/api/sonduit/assets/…` with `X-Ingress-Path: /api/sonduit`
      (prefix-stripped) (tests — D1's duality at the serving layer).
- [ ] The existing `tests/test_ingress_path.py` static-panel tests still
      pass unmodified (the placeholder path is byte-for-byte the old
      behaviour when no build exists) (tests).
- [ ] The Ingress middleware itself is unchanged: the diff to
      `app/main.py` touches only the static-dir resolution (and its
      use), not `normalize_ingress_path`/`resolve_ingress_path` (review
      check on the diff; the known-present/known-absent ingress tests
      from criterion 2 are the harness evidence).
- [ ] No route, middleware, Dockerfile, or `config.yaml` change:
      `git diff` scoped to `app/main.py` (static dir only) and the new
      test file (review check).
- [ ] Quality gates pass: pytest, ruff check, ruff format.
