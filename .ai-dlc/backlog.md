# Sonduit — AI-DLC Intent Backlog

Sequencing for the v1 core, then post-v1 features. Mirrors §7 of `project_specification.md`.

## Next up (updated 2026-10-14)

Intent 2 `lazy-indexing-telemetry` is next but is **not yet elaborated** — it
has no `intent.md` or unit specs, and the overnight build pipeline
(`.agent/overnight-pipeline.md`) can only build spec'd units. A session
asked to "pick up the next work" does this:

1. **Elaborate intent 2** from `project_specification.md`: US-06 (lazy
   insertion moment, UTC `date_added`), US-09 (passive HA playback event
   monitoring → `play_count`/`skip_count`/`last_played`/`last_skipped`),
   FR-2.2 (insertion triggers), FR-2.3 (UTC stamping), NFR-1, §5 guidance
   steps. FR-2.4 (external scrobble ingestion) stays **PARKED** (invariant
   13). Format modeled on `.ai-dlc/backend-foundation/` (intent.md with
   quality gates + `unit-NN-*.md` with completion criteria).
2. Build on what intent 1 already ships — the metrics primitives exist:
   `get_or_insert_track` (lazy-insertion, invariant 3), `update_playback_stats`,
   `resolve_user_id` (`backend/app/db/repositories.py`), the MA client
   (invariant 18) and provider scope (invariant 19). The new intent adds the
   HA playback event listener + async metrics pipeline on top of those, not
   the primitives.
3. **Re-instantiate the next overnight run**: update the Run configuration in
   `.agent/overnight-pipeline.md` (units, prior state, fresh gitignored
   ledger path — the `overnight-ledger*.md` pattern is already ignored),
   commit + push, then start a fresh opencode session with the Kickoff
   message in that document.

| # | Slug | Summary | Status |
|---|------|---------|--------|
| 1 | `backend-foundation` | FastAPI scaffold, HA app packaging, SQLite WAL schema, MA provider abstraction, provider config | **done** (PRs #1–#5 merged, 2026-10-13/14) |
| 2 | `lazy-indexing-telemetry` | HA playback event listener, metrics pipeline, lazy-insertion routine | queued |
| 3 | `playlist-engine` | Static playlist CRUD + smart playlist JSON→SQL rule compiler | queued |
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
