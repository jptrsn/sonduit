# Sonduit — AI-DLC Intent Backlog

Sequencing for the v1 core, then post-v1 features. Mirrors §7 of `project_specification.md`.

## Next up (updated 2026-10-31, intent 5 ELABORATED — construction of U1→U5 is next)

Intent 5 `playback-plan-api` is **elaborated** (human-attended design
session 2026-10-31; report `.agent/reports/playback-plan-api-elaboration-report.md`).
`.ai-dlc/playback-plan-api/` holds `intent.md` — spec §6.3 (LOCKED) honoured,
B2's disposition executed, §7's "quality/source preferences" line discharged
with quality recorded as MA-owned by design — plus five unit specs.
**Decisive verified fact (MA 2.10.6 source, cited in `intent.md` "Verified
external facts"):** full-track queue-session stream URLs are **never
exposed to MA's API clients** (`PlayerQueue` has no session field;
`StreamDetails.path`/`queue_session_id` are `serialize="omit"`; no
stream-start event) — so the plan seam resolves full playback by
**delegating to MA's queue** (`player_queues/play_media`, option `replace`
fixed) on an explicitly requested player, while `stream_url` carries only
the 60 s preview (null in plan items; lazily resolved). Do not "improve"
this back into per-item full-track URL assumptions — that is invariant 18 /
blocker B2 territory (B2's disposition updates at U2's merge report; the
blockers file is pipeline-updated, not elaboration-updated).
Unit chain (strict serial, sized so **one build step = one fresh
flash-class sub-agent session**): U1 `unit-01-ma-queue-seam` (tdd — its
tests are the intent's contract; red runs recorded) → U2
`unit-02-playback-plan-api` (`app/playback/` + the six routes; intent 7
reuses `app/playback/session.start_playback`) → U3
`unit-03-provider-priority` (schema v3 + the single re-rank consumer;
`track_id` pins and playlist rows are NEVER re-ranked) → U4
`unit-04-playback-launch-ui` ("Play on…" + picker; context menu keeps BOTH
U6 actions — invariant 29) → U5 `unit-05-now-playing-bar` (5 s poll + the
three whitelisted commands — the whitelist IS the control surface).

**Resume playbook (fresh session, "continue the pipeline" — the flow the
user authorized 2026-10-30 for intent 4, re-instantiated per intent):**
branch `ai-dlc/playback-plan-api/unit-01-ma-queue-seam` from `main`; read
the U1 spec + `intent.md` (D1–D9 **and the "Verified external facts"
citations** — MA behaviour is grounded there, not in fixtures) +
`.agent/invariants.md` (esp. 2, 4, 8, 9, 18, 19, 23, 25, 28, 29) first;
delegate build steps **serially** (pipeline invariant 1) to fresh-context
sub-agents — **one unit-spec step per agent**, strict file-ownership lists
and the frozen interfaces (models, command names, fixture ids) quoted
verbatim in the brief (no question tool — unattended); if a step needs two
modules' design decisions at once it was mis-specified — stop, don't split
mid-flight. Orchestrator owns contracts, integration fixes, gate re-runs
(personally: backend trio for U1–U3, all seven for U4–U5), per-step commits
(no sub-agent commits), `gh pr create`, the fresh-agent review loop
(`agentic-code-review` skill reviewer per round, diff via `gh pr diff`,
read-only to GitHub, `VERDICT:` line, round cap 3, findings fixed by
orchestrator + disposition posted via `gh pr comment`), CI via
`gh pr checks --watch`, merge `gh pr merge --merge`, then the
unit-frontmatter `pending→completed` sync commit + backlog + ledger
(`.agent/reports/overnight-ledger-playback-plan-api.md`, gitignored, host-
persistent). Never: new dependencies (D8.6 — none planned; `package.json`
edits forbidden), commits outside this flow, work outside the repo dir (use
tool `workdir`), container checks of build units (manual (human) per the
tests-only device policy — N/A expected anyway, no Dockerfile change).
e2e gotchas that cost real time in intent 4 (still true): Playwright kills
its own webServer at run end, so a true reuse-server check needs
`node scripts/start-e2e.mjs` held across runs; all spec seeds use STABLE
track identities + stamped playlist names (invariant 28); MUI Rating
clear-clicks need explicit clientX/Y.

What the merged surface gives U1: `app/ma/client.py`'s `_command` transport
+ typed error taxonomy, the `MockMA` + track/provider fixtures in
`tests/ma_fixtures.py` (U1 **extends** — existing commands' behaviour is a
regression criterion), `tests/mock_ma_server.py` (standalone e2e server,
must gain command parity), the httpx-`MockTransport` test pattern in
`test_ma_client.py`, `conftest.client` (temp DB + mocked MA + HA scrub).
U4/U5 build on U2/U3's frozen D6 routes + intent-4 surfaces: `api.ts`
(`apiFetch`, invariant 25), `TrackContextMenu` (invariant 29), the
Snackbar/Alert conventions, the `VirtualTable`/`PlaylistView` seams.

What the merged surface gives the whole intent: the D7 REST contract +
structured error model (`playlist_not_found` reuse), the browse/search/scope
API (invariant 19 — priority/re-rank is in-scope-only), lazy insertion
(invariant 2 — plan reads never write `tracks`; un-indexed play indexes via
the telemetry (c)-trigger only), Ingress duality (10/14), the SPA rules
(25/26/27/28/29), the D7 playlist + rule-compiler surface (smart plan
membership flows through `get_items`). Standing: container verification
remains the manual (human) item.

## Prior runs

Intent 4 `ingress-ui` was **done**: U1–U6 merged as PRs #12–#18
(2026-10-30) under the per-build-step flow (ledger
`.agent/reports/overnight-ledger-ingress-ui.md`); final gates at merge:
backend 546/3-skip trio clean, frontend 223 unit + lint + build + 32 e2e
(both shapes, fresh + reused-server). The manual (human) U3
`node:24-slim AS frontend` container-stage check completed attended
2026-10-30 — addendum in `.agent/reports/container-verification-report.md`.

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
| 4 | `ingress-ui` | React/MUI three-pane Ingress UI, virtualized table, rule editor, context menus | **done** (PRs #12–#18 merged, 2026-10-30; manual container item closed) |
| 5 | `playback-plan-api` | Provider-agnostic playback plan + MA queue delegation (stream-URL resolution), per-user source preference | **elaborated** (D1–D9 + U1–U5, 2026-10-31) — construction next |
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
