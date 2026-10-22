# Sonduit — AI-DLC Intent Backlog

Sequencing for the v1 core, then post-v1 features. Mirrors §7 of `project_specification.md`.

## Next up (updated 2026-10-21)

Intent 3 `playlist-engine` is **done**: U1/U2/U3 merged as PRs #9/#10/#11
(2026-10-20; U1 `2e40b5b`, U2 `2d736f2`, U3 `f637a51`). The run started
under the per-build-step flow, stopped at U1/S1 on the immutable
output-budget blocker, and resumed with build steps in the main session
(adaptation 4, recorded in `.agent/overnight-pipeline.md`). The full run
record is `.agent/reports/overnight-ledger-playlist-engine.md` (ends
"ALL UNITS DONE") plus the three phase reports. main is at 525 tests
green. **One deferred manual item**: container verification (docker build
/ `docker compose up`) — in each phase report's NOT VERIFIED
(tests-only device policy).

What the merged surface gives intent 4: the D7 REST contract
(`GET/POST/PATCH/DELETE /playlists[/{id}[/items...]]`, `GET
/playlists/rule-fields`), the structured error model
(`{"error": {"type", "detail"}}` + standard pydantic 422s carrying the
failing rule node in `input`), the `rule-fields` catalog (the rule
editor's field list, verbatim from unit-01 constants), per-user
resolution via `X-Remote-User-Id`, and Ingress-prefix serving
(`X-Ingress-Path`). The frontend is the React + Vite + MUI SPA served by
FastAPI under the Ingress path (project_specification §1) — the static
panel mount in `app/main.py` is its placeholder today.

**Next: intent 4 `ingress-ui`** — React/MUI three-pane Ingress UI,
virtualized table, Material rule editor, context menus. It is
**elaborated** (2026-10-20): `.ai-dlc/ingress-ui/` holds `intent.md`
(US-01…US-08 + FR-1.x mapped; D1–D11 locked — `base: './'` +
pathname-derived API base + hash routing for the bare/prefixed duality,
static-dir resolver + Dockerfile node stage, three-pane layout, table
data sources, catalog-driven rule editor surfacing grammar 422s by
their `input` node, context-menu flows, SPA sends no identity headers,
the 8-package frontend dependency budget, vitest + Playwright-against-
the-real-stack test strategy; frontend gates pinned in the frontmatter)
plus **six** unit specs: U1 `unit-01-library-api` (backend gap found in
elaboration — no `GET /api/tracks` and no rating route exist in the
merged backend: the US-03/US-04 surface as a new router, D7 untouched),
U2 `unit-02-spa-serving` (backend static resolver + Ingress parity),
U3 `unit-03-spa-foundation` (scaffold/shell/api client/e2e harness/
Dockerfile stage/CI), U4 `unit-04-providers-browse` (virtualized
table, providers tree, search), U5 `unit-05-library-playlists`
(library, stars, static playlists, context menus), U6
`unit-06-smart-rule-editor` (TDD; catalog-driven modal). Elaboration
report: `.agent/reports/ingress-ui-elaboration-report.md`. The
pipeline's Run configuration (`.agent/overnight-pipeline.md`) was
**re-instantiated 2026-10-21** (commit `fc082e6`, from the intent's
"Pipeline re-instantiation notes"): the six-unit strict chain (U1–U2
backend, U3–U6 frontend, U6 TDD), the seven gates with per-unit
applicability (U1–U2 the backend trio; U3–U6 all seven, and CI gains the
`frontend`/`e2e` jobs in U3), fresh ledger
`.agent/reports/overnight-ledger-ingress-ui.md` (gitignored), and the
frontend review-grounding libraries pre-indexed in docs-mcp
(`@mui/material@7.3.11`, `@tanstack/react-virtual@3.14.21`,
`react-router-dom@7.18.4`, `vite@6.4.4`; vitest@3.2.4 and
playwright@1.56.1 already matched the D9 pins). **The run is ready to
start: paste the Kickoff message in `.agent/overnight-pipeline.md` as the
entire first message of a fresh session.**

## Prior runs

Intent 2 `lazy-indexing-telemetry` is **done**: U1/U2/U3 merged as PRs
#6/#7/#8 (2026-10-16) under the per-build-step flow. The full run record
is `.agent/reports/overnight-ledger-lazy-indexing.md` (ends PIPELINE
COMPLETE) plus the three phase reports.

Intent 3 `playlist-engine` was **elaborated** 2026-10-19.
`.ai-dlc/playlist-engine/` holds `intent.md` — US-07/US-08, FR-1.4,
FR-1.5 (backend half: grammar, validation, storage, evaluation — the
Material rule editor itself is intent 4), FR-2.2 trigger (a) (static
membership only — the smart-playlist half resolves by construction, see
D5), NFR-1/NFR-2 — plus three unit specs (U1 rule engine: grammar +
JSON→SQL compiler, TDD; U2 static playlist repos + lazy-insertion trigger
(a); U3 playlist API surface for `ingress-ui`). The intent pins the rule
grammar and its JSON→SQL compilation semantics (D1, D4), the
field×operator matrix against `tracks` columns incl. the per-owner rating
interpretation and the NULL rule (D2), the nesting/limit bounds and
limit-requires-sort determinism rule (D3), the trigger-(a) semantics
through `get_or_insert_track` (D5), the per-user CRUD surface with dense
positions (D6), and the API contract incl. `GET /playlists/rule-fields`
(D7). No "Verified external facts" section: the intent makes no MA/HA
calls, so there is no external behaviour to pin.

**No new runtime dependency, no schema delta** — `playlists`,
`playlist_items`, `idx_playlists_user` and `idx_smart_playlist_filter`
already exist from intent 1 (schema v2), verified during elaboration.

| # | Slug | Summary | Status |
|---|------|---------|--------|
| 1 | `backend-foundation` | FastAPI scaffold, HA app packaging, SQLite WAL schema, MA provider abstraction, provider config | **done** (PRs #1–#5 merged, 2026-10-13/14) |
| 2 | `lazy-indexing-telemetry` | HA playback event listener, metrics pipeline, lazy-insertion routine | **done** (PRs #6–#8 merged, 2026-10-16) |
| 3 | `playlist-engine` | Static playlist CRUD + smart playlist JSON→SQL rule compiler | **done** (PRs #9–#11 merged, 2026-10-20) |
| 4 | `ingress-ui` | React/MUI three-pane Ingress UI, virtualized table, rule editor, context menus | **ready** (elaborated 2026-10-20; run re-instantiated 2026-10-21 — kickoff pending) |
| 5 | `playback-plan-api` | Provider-agnostic playback plan + stream URL resolution, quality/source preferences | queued |
| 6 | `subsonic-api` | Full Subsonic-compatible API layer | queued |
| 7 | `ha-media-player-bridge` | Playlists as HA media sources, `play_playlist` service, playback events | queued |
| 8 | `local-file-sync` | Manifest-based offline sync of local-library files to clients | queued |
| 9 | `multi-user-ui-stats` | Per-user surfacing, affinity score + "Surprise me", listening stats | queued |

## Parked (explicitly out of v1 sequence)

- **External scrobble ingestion (inbound-only)** — pull Last.fm history, update metrics when external timestamp is newer. No outbound push. Mechanism TBD: Last.fm has no public webhook API → likely `recenttracks` polling; validate feasibility during elaboration.
- Read-only playlist share links
- M3U import/export
- Lyrics display (client)
- Scheduled playback (time-based playlist rotation, wake sequences)
- DB export/import (migration)
- Provider health / sync status page
