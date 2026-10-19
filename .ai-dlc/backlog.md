# Sonduit — AI-DLC Intent Backlog

Sequencing for the v1 core, then post-v1 features. Mirrors §7 of `project_specification.md`.

## Next up (updated 2026-10-19)

Intent 2 `lazy-indexing-telemetry` is **done**: U1/U2/U3 merged as PRs
#6/#7/#8 (2026-10-16) under the per-build-step flow. The full run record
is `.agent/reports/overnight-ledger-lazy-indexing.md` (ends PIPELINE
COMPLETE) plus the three phase reports.

Intent 3 `playlist-engine` is **elaborated** (2026-10-19).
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

The overnight pipeline's Run configuration (`.agent/overnight-pipeline.md`)
has been **re-instantiated** for this run: units U1–U3 on
`ai-dlc/playlist-engine/unit-*` branches, prior state = intent 2 merged
(227 tests green), fresh ledger
`.agent/reports/overnight-ledger-playlist-engine.md` (gitignored
pattern), review-grounding libraries as-is (no new ones needed).

**No new runtime dependency, no schema delta** — `playlists`,
`playlist_items`, `idx_playlists_user` and `idx_smart_playlist_filter`
already exist from intent 1 (schema v2), verified during elaboration.

Remaining to start the run: **start a fresh opencode session with the
Kickoff message** in `.agent/overnight-pipeline.md` (the elaboration is
committed + pushed with this update). The run builds on what intents 1–2
already ship — the schema, the lazy-indexing primitives
(`get_or_insert_track` and friends in `backend/app/db/repositories.py`),
the `Database`/`now_utc()`/`Database.transaction` seams,
`resolve_user_id`, and the TestClient/temp-file-DB test patterns; intent 3
adds the rule engine + playlist repositories + API on top, with no MA
involvement at all.

| # | Slug | Summary | Status |
|---|------|---------|--------|
| 1 | `backend-foundation` | FastAPI scaffold, HA app packaging, SQLite WAL schema, MA provider abstraction, provider config | **done** (PRs #1–#5 merged, 2026-10-13/14) |
| 2 | `lazy-indexing-telemetry` | HA playback event listener, metrics pipeline, lazy-insertion routine | **done** (PRs #6–#8 merged, 2026-10-16) |
| 3 | `playlist-engine` | Static playlist CRUD + smart playlist JSON→SQL rule compiler | **elaborated** (2026-10-19; run ready) |
| 4 | `ingress-ui` | React/MUI three-pane Ingress UI, virtualized table, rule editor, context menus | queued |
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
