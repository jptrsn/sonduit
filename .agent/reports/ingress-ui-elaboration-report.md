# Report — intent 4 `ingress-ui` elaboration (2026-10-20)

UNIT ingress-ui (elaboration): COMPLETE

GO/NO-GO CHECK
  What it was: produce `.ai-dlc/ingress-ui/intent.md` + unit specs
  covering every decision the task named — Vite serving under the
  Ingress prefix (base path, asset URLs, bare-vs-prefixed duality);
  three-pane layout; virtualized-table data sources; rule editor model
  (catalog-driven, grammar 422s by `input` node); context-menu flows;
  user identity; frontend dependency budget; test strategy; frontend
  gate definitions; backend gaps recorded explicitly, not silently
  absorbed.
  Did you run it:        YES
  What you observed:
  - All named decisions are locked D-decisions with WHYs in
    `.ai-dlc/ingress-ui/intent.md`: D1 (base './' + pathname API base +
    hash routing — the duality), D2 (static resolver + Dockerfile
    stage), D3 (three-pane layout), D4 (table data sources), D5 (rule
    editor model + 422 `input`-node surfacing), D6 (context-menu
    flows), D7 (identity — SPA sends nothing), D8 (artwork), D9
    (dependency budget, 8 runtime packages + exclusions), D10 (vitest
    + Playwright against the real stack), D11 (scope guards); the CI /
    frontend-gate definitions live in the frontmatter `quality_gates`
    + the "Pipeline re-instantiation notes" section.
  - Backend gap found and recorded as a separate backend unit: no
    `GET /api/tracks` and no rating route exist in the merged backend
    (verified below) → `unit-01-library-api`; the D7 playlist contract
    is untouched.
  - Frontend gates pinned in the intent frontmatter (five commands:
    test:unit / lint / build / test:e2e, alongside the three backend
    gates) with per-unit applicability (U1–U2 backend gates only;
    U3–U6 all seven) for the run-configuration re-instantiation.

OBSERVED — actions I took and results I saw
  - Read `backend/app/main.py` (router set + Ingress middleware) and
    grepped every `@router` in `backend/app/api/`: the full route
    surface is health, ma (providers/browse/search/stream-url),
    playlists (the D7 set incl. `GET /playlists/rule-fields`),
    providers (config/refresh), telemetry. **No tracks route, no
    rating route** — the US-03/US-04 gap is real, not a misread.
  - Read `backend/app/db/repositories.py`: `list_tracks(db, user_id,
    search, limit, offset)` (returns rows + total, owner's rating
    COALESCE-joined) and `set_user_rating` exist unexposed — unit-01's
    two routes are thin wrappers, no new repository code needed.
  - Read `backend/app/playlists/rules.py` in full: the frozen grammar
    (D1 shape, `extra="forbid"`, `_iso_8601` canonicalisation,
    `validate_rules`' manual parse, `rule_fields_catalog()` payload —
    11 fields, `sort_fields`, `logics`, the seven bounds). unit-06's
    client mirror and its test fixture are pinned to this exact
    payload.
  - Read `backend/tests/test_playlists_api.py:107-123`:
    `test_create_invalid_rules_422_naming_condition` asserts the 422
    `detail` entry carries `input == {"field": "title", "op": "badop",
    "value": "x"}` — the D5 "surface grammar 422s by their `input`
    node" contract is verified against the merged backend, not
    assumed.
  - Read `backend/app/ha/config.py`: `from_env()` with
    `SUPERVISOR_TOKEN`/`HA_ACCESS_TOKEN` both blank → `enabled=False`
    → no listener — the e2e env scrub (D10) is grounded in the actual
    resolution order, matching `conftest.py`'s `_HA_ENV_VARS`.
  - Read `backend/tests/ma_fixtures.py` (MockMA + fixture data:
    providers incl. inactive Tidal, browse levels incl. the `..` rows,
    search results): unit-03's standalone mock-MA server reuses this
    data; unit-04/05/06 e2e criteria cite the fixture items by name
    (Midnight City/M83, Daft Punk, Random Access Memories).
  - docs-mcp `home-assistant` (verified 2026-10-20):
    developers.home-assistant.io/docs/apps/presentation — "Ingress adds
    a request header `X-Ingress-Path` which may be filtered to obtain
    the base URL" (path rewriting undocumented — grounds D1's
    document-URL anchoring and invariant 14's double-serving).
    developers.home-assistant.io/docs/apps/security — the supervisor
    "adds some headers identifying the user to every request:
    X-Remote-User-Id, X-Remote-User-Name, X-Remote-User-Display-Name"
    — grounds D7 (SPA sends nothing).
  - docs-mcp `home-assistant-apps` configuration page: `ingress`,
    `ingress_port`, `ingress_entry` (default `/`), `panel_icon`,
    `panel_title` options confirmed; `app/config.yaml` already declares
    ingress/panel — no config.yaml change needed (fact 3).
  - npm registry checks (2026-10-20) for every D9 pin: react 19.3.1;
    vite latest 8.3.4 with `previous` stable tag 6.4.4 (hence the 6.4.x
    pin — vite's own stable line); @vitejs/plugin-react 4.7.0 (vite-6
    line); typescript latest 7.0.2 with 5.9.3 as the last 5.x (hence
    ~5.9.3 — TS 7 as `latest` is not ecosystem-safe for
    typescript-eslint yet); @mui/material latest 9.5.0 with v7 line
    7.3.11 (hence ^7.3.11 — known API surface for review grounding);
    @tanstack/react-virtual 3.14.21; react-router-dom 7.18.4; vitest
    latest 5.0.5 with 3.2.x line (hence ^3.2.4 — matches the docs-mcp
    pre-indexed vitest@3.2.4); @playwright/test latest 1.64.1 with the
    1.56.x line (hence ~1.56.1 — matches the pre-indexed
    playwright@1.56.1); jsdom 26.1.0; testing-library trio
    16.3.3/6.10.0/14.6.8; eslint 9.39.5; typescript-eslint 8.72.0;
    eslint-plugin-react-hooks latest 7.1.1 (pinned ^5.2.0 instead —
    the 5.x flat-config export shape is the known one; recorded under
    UNKNOWN as the reason for the deliberate non-latest pin).
  - `cd backend && uv run pytest -q` (below, verbatim): 525 passed —
    the tree is green at elaboration time; no code was touched.

NOT VERIFIED — implemented but not exercised, and why
  - Production HA Ingress proxy path-forwarding behaviour: the docs do
    not document it (fact 1); the app's double-serving (invariant 14)
    makes both behaviours work, and the e2e (unit-03+) exercises the
    prefixed+header and bare shapes directly against the app — but a
    real Supervisor proxy is never run here (tests-only device policy;
    container verification is manual (human) work).
  - The Dockerfile frontend build stage (unit-03 step 5): file-shape
    check only; `docker build` is manual (human) work — the unit spec
    says so and the run's NOT VERIFIED must carry it.
  - Real-browser behaviour under the HA panel (framing, trailing-slash
    URL form): e2e uses Playwright chromium against the direct port in
    both ingress shapes; the no-trailing-slash asset edge (D1's known
    edge) is accepted, not tested — HA's panel link is
    slash-terminated, and verifying that in a live HA is manual work.
  - Artwork reachability against a real MA imageproxy (D8): the e2e
    mock does not serve images, so only the *fallback* path is
    observed; the reachable-image path is untested by design (no live
    MA, AGENTS.md).

DEVIATIONS — anything not done as the spec'd
  - None against the task's deliverables. One internal ordering
    decision, recorded in both unit specs: the Dockerfile frontend
    stage landed in unit-03 (not unit-02) because the stage references
    `frontend/`, which unit-03 creates — a unit-02-only change would
    leave the image recipe referencing a missing directory between U2
    and U3.

GATES
  uv run pytest -q:
    525 passed, 1 warning in 33.80s
  uv run ruff check .:
    All checks passed!
  uv run ruff format --check .:
    63 files already formatted
  (Frontend gates: n/a at elaboration time — `frontend/` does not
  exist yet; they become runnable from unit-03 onward per the intent's
  frontmatter applicability note.)

UNKNOWN — behaviour you could not explain
  - eslint-plugin-react-hooks 7.x's flat-config export shape (the 5.x
    shape `reactHooks.configs.recommended` is known and is what D9
    pins; the 7.x docs were not consulted — the pin avoids the
    question for the unattended build).
  - Whether HA's panel menu link is always trailing-slash-terminated
    in every HA version: observed as the standard Ingress panel URL
    form, not verified against a live HA instance (D1's known edge
    records the consequence if not).

## Notes for the future run (per the elaboration task — NOT written to
## `.agent/overnight-pipeline.md`, which is re-instantiated separately)

- **Adaptation 4 is now permanent.** Build steps execute in the main
  session (the per-build-step plan in each unit spec is the step
  checklist); reviews and fix rounds remain fresh subagents. The
  re-instantiation should state this as standing process, not as a
  supersession note — the 2026-10-19 playlist-engine run confirmed
  the main-session build flow end-to-end (U1/U2/U3 merged, PRs
  #9/#10/#11).
- Run-configuration inputs (all in the intent's "Pipeline
  re-instantiation notes" section): the strict six-unit chain with
  slugs/branches/spec paths; gate applicability (U1–U2 backend trio
  only, U3–U6 all seven); no external deps (e2e uses the standalone
  mock MA); review-grounding additions for docs-mcp
  (@mui/material@7.3.11, @tanstack/react-virtual@3.14.21,
  react-router-dom@7.18.4, vite@6.4.4; vitest@3.2.4 and
  playwright@1.56.1 already indexed and matching the D9 pins); prior
  state (intents 1–3 merged, PRs #1–#11, main green at 525 tests).
