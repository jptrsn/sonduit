# Sonduit — AI-DLC Intent Backlog

Sequencing for the v1 core, then post-v1 features. Mirrors §7 of `project_specification.md`.

## Next up (updated 2026-10-30)

Intent 4 `ingress-ui` is **in flight**: U1 `library-api`, U2 `spa-serving`,
U3 `spa-foundation` (incl. the CI e2e-harness fix) merged as PRs #12–#15;
**U4 `providers-browse` is BUILT in the working tree, uncommitted** —
branch `ai-dlc/ingress-ui/unit-04-providers-browse` at HEAD of main
(`1518ac2`) with all seven gates green (546 backend tests; 63 frontend
unit tests; lint/format/build clean; Playwright 14 passed on both Ingress
shapes; report `.agent/reports/unit-04-providers-browse-report.md`). Built
attended with build steps delegated to fresh-context subagents (user
decision 2026-10-30, following the overnight-pipeline per-build-step
shape). Left for the human: review → commit/PR → merge (the standing
pipeline flow), then the unit frontmatter `pending → completed` sync.

What the merged/built surface gives U5: the D4 `VirtualTable`
(`src/components/VirtualTable.tsx` — fixed 56 px rows, overscan 10, spacer
rows, `onApproachBottom` fires once per `rows.length` value when the
visible window's last index is within 10 of the end: the exact contract
the Library's incremental 200-row pages build on; `columns` adapter +
`getRowKey` per view) and the `Artwork` component (D8), the frozen API
shapes (`src/lib/types.ts`), the app-bar search-field/search-overlay
pattern (App.tsx), the drawer tree, and the e2e SHAPES pattern +
`workers: 1` (the harness DB is shared across specs — any spec mutating
provider scope must restore it). U5 (US-03…US-07: Library view over
`GET /api/tracks` + pages + server-side `q`, stars via
`PUT /api/tracks/{id}/rating`, static playlists, context-menu flows) is
**next: pending**. U6 (rule editor, TDD) follows.

Earlier context, still true: the D7 REST contract (`GET/POST/PATCH/DELETE
/playlists[/{id}[/items...]]`, `GET /playlists/rule-fields`), the
structured error model (`{"error": {"type", "detail"}}` + standard
pydantic 422s carrying the failing rule node in `input`), the `rule-fields`
catalog, per-user resolution via `X-Remote-User-Id` (the SPA sends no
identity headers — invariant 25), and Ingress-prefix serving
(`X-Ingress-Path`, invariants 10/14). U1's `GET /api/tracks` +
`PUT /api/tracks/{id}/rating` are merged (PR #12). Container verification
(docker build / `docker compose up`) remains the standing manual (human)
item (tests-only device policy).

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
| 4 | `ingress-ui` | React/MUI three-pane Ingress UI, virtualized table, rule editor, context menus | **in flight** (U1–U3 merged PRs #12–#15; U4 built in the working tree, awaiting review/PR; U5 next) |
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
