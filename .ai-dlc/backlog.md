# Sonduit — AI-DLC Intent Backlog

Sequencing for the v1 core, then post-v1 features. Mirrors §7 of `project_specification.md`.

## Next up (updated 2026-10-30, U6 MERGED — intent 4 COMPLETE)

Intent 4 `ingress-ui` is **done**: U1–U6 merged as PRs #12–#18
(U6 `smart-rule-editor`: TDD honoured — red runs recorded; round-1 review
APPROVE + 3 minor findings fixed in `591660b`; report
`.agent/reports/unit-06-smart-rule-editor-report.md`). Final gates at
merge: backend 549/546-state trio clean; frontend 223 unit, lint, build,
e2e 32 passed fresh AND reused-server (both shapes). The three-pane SPA —
Library, Providers tree/table, Search, drawer (playlists + smart rule
editor), rule-driven smart playlists, D6 context menus — is shipped on
`main`. **The intent-4 manual (human) item is DONE: the U3
`node:24-slim AS frontend` container stage was verified 2026-10-30
(attended) — native+amd64 builds, compose healthy, SPA/API/catalog/
prefixed shapes served, non-root volume writes; addendum in
`.agent/reports/container-verification-report.md`.** Container checks of
FUTURE units stay manual (human) per the tests-only device policy.

**Nothing left is buildable unattended: intents 5 (`playback-plan-api`),
6, 7 are `queued` with NO elaborated specs under `.ai-dlc/` — the next
phase is ELABORATION (human-led design decisions + intent/unit files),
not construction.** The per-unit build loop (delegated serial steps,
orchestrator gates/commits/PR/review/merge, backlog resume playbook)
re-instantiates per intent once its spec exists.

**Resume playbook (fresh session, "continue the pipeline" — the flow the
user authorized 2026-10-30 for U4–U6, no further confirmations needed):**
branch `ai-dlc/ingress-ui/unit-06-smart-rule-editor` from `main`; read the
U6 spec + `intent.md` D1/D4/D5/D11 + `.agent/invariants.md` (esp. 25–28)
first; delegate build steps **serially** (pipeline invariant 1) to
fresh-context sub-agents with strict file-ownership lists and frozen
interface contracts in the brief (no question tool — unattended);
orchestrator owns contracts, integration fixes, gate re-runs (all seven,
personally), per-step commits (no sub-agent commits), `gh pr create`, the
fresh-agent review loop (`agentic-code-review` skill reviewer per round,
diff via `gh pr diff`, read-only to GitHub, `VERDICT:` line, round cap 3,
findings fixed by orchestrator + disposition posted via `gh pr comment`),
CI via `gh pr checks --watch`, merge `gh pr merge --merge`, then the
unit-frontmatter `pending→completed` sync commit + backlog + ledger
(`.agent/reports/overnight-ledger-ingress-ui.md`, gitignored, host-
persistent). Never: new dependencies / `package.json` edits (D9 closed),
commits outside this flow, work outside the repo dir (use tool `workdir`).
e2e gotchas that cost real time this unit: Playwright kills its own
webServer at run end, so a true reuse-server check needs
`node scripts/start-e2e.mjs` held across runs; all spec seeds use STABLE
track identities + stamped playlist names (invariant 28); MUI Rating
clear-clicks need explicit clientX/Y.

What the merged surface gives U6: the drawer's Smart Playlists section +
its disabled "New" placeholder (the rule-editor modal lands there —
dispatch `sonduit:playlists-changed` on create/save, invariant 28); the
playlist route `/playlists/:playlistId` with the read-only smart items
view + context menu gated via `allowAddTo` (edit affordance lands there);
`GET /playlists/rule-fields` frozen payload (types.ts `RuleFieldsCatalog`,
the D5 single source); the grammar-422 `input`-node shape (`api.ts`
`ValidationErrors` carries `detail[].input` verbatim — D5 addresses nodes
by deep equality); `SmartRules`/`RuleGroup`/`RuleLeaf` types (frozen D1
grammar); the Snackbar/Alert error conventions.

Standing: the D7 REST contract + structured error model, the browse/
search/scope API (U4 tree/table), Ingress duality (invariants 10/14),
SPA sends no identity headers (25), the e2e harness builds what it
serves (26), U4 table/route contracts (27), U5 event seams + star
mapping + paging + stable seeds (28). Container verification remains the
standing manual (human) item (tests-only device policy).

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
| 4 | `ingress-ui` | React/MUI three-pane Ingress UI, virtualized table, rule editor, context menus | **in flight** (U1–U4 merged PRs #12–#16; U5 built, awaiting review/PR; U6 pending) |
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
