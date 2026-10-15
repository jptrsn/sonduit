# Sonduit — AI-DLC Intent Backlog

Sequencing for the v1 core, then post-v1 features. Mirrors §7 of `project_specification.md`.

## Next up (updated 2026-10-15)

Intent 2 `lazy-indexing-telemetry` is **elaborated** (2026-10-15).
`.ai-dlc/lazy-indexing-telemetry/` holds `intent.md` — US-06/US-09,
FR-2.2/FR-2.3, NFR-1/NFR-2, §5 step 2 (the scrobble-webhook sentence stays
**PARKED** per invariant 13) — plus three unit specs (U1 HA event listener,
U2 playback session tracker, U3 telemetry pipeline & wiring). The intent
pins the verified external facts (HA WS proxy for apps, the MA
`media_content_id`/URI shape) and the settled play/skip semantics
(D1–D10, incl. the position rule for skips).

The overnight pipeline's Run configuration (`.agent/overnight-pipeline.md`)
has been **re-instantiated** for this run: units U1–U3 on
`ai-dlc/lazy-indexing-telemetry/unit-*` branches, prior state = intent 1
merged, fresh ledger `.agent/reports/overnight-ledger-lazy-indexing.md`
(gitignored pattern), `websockets` added to the review-grounding libraries
(indexed in docs-mcp).

**New runtime dependency introduced by the elaboration:** `websockets`
(asyncio WS client) — the HA WebSocket API is the only push channel an HA
app has for passive event monitoring, and the stack has no WS client
(`websockets` is flagged in `intent.md` and the run configuration; U1 adds
it to `backend/pyproject.toml`).

Remaining to start the run: **commit + push the elaboration, then start a
fresh opencode session with the Kickoff message** in
`.agent/overnight-pipeline.md`. The run builds on what intent 1 already
ships — the metrics primitives (`get_or_insert_track`,
`update_playback_stats`, `resolve_user_id` in `backend/app/db/`), the MA
client (invariant 18) and provider scope (invariant 19); intent 2 adds the
HA playback event listener + session tracker + async metrics pipeline on
top of those, not the primitives.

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
