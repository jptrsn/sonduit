---
status: completed
workflow: default
depends_on: [unit-01-playback-history]
discipline: backend
---

# Unit 02: Sync History — Per-User Rows for Reconciled Offline Telemetry

Intent D2's third writer: the offline-sync batch (intent 8's
`app/sync/scrobbles.py`) gains the per-user half of what it applies
globally — an `applied` item records a history row inside its existing
per-item transaction (`source='sync'`). Counters stay global (invariant
6); history is the user-scoped sibling.

**Prerequisite (hard):** intent 8 must be merged — this unit edits its
file. If `app/sync/scrobbles.py` does not exist on the base, this unit is
**BLOCKED**, not improvise.

## Frozen contract

- `backend/app/sync/scrobbles.py` (extend — ONLY the applied arm): inside
  the per-item transaction that pairs `update_playback_stats` with the
  `sync_scrobble_events` insert, add
  `history.record(db, user_id, track_id, "play" if event=="played" else "skip",
  "sync")`. The `duplicated` and `rejected` arms write nothing new.
  `user_id` is the credential row's (`request.state.sync_user_id` — the
  U2-of-intent-8 identity, never a header).
- The response shape is UNCHANGED (`applied/duplicated/rejected` — the
  history write is invisible protocol-side).

## Scope

`app/sync/scrobbles.py` (one insert + the import),
`backend/tests/test_sync_scrobbles.py` (extend — existing intent-8 pins
UNMODIFIED, new assertions appended), no other file.

## Build steps

1. Test first: batch of `played`+`skipped` → two history rows with the
   cred user, kinds `play`/`skip`, `source='sync'`, `occurred_at` =
   `now_utc()`; replay the same batch → `duplicated`, history byte-
   identical; rejected `track_not_found` item → no row.
2. Transaction pin: force `history.record` to raise on item #2 →
   item #2's counter did NOT move and its `sync_scrobble_events` row is
   absent (all-or-nothing per item — the transaction already exists; the
   probe proves it), item #1 stays fully applied.
3. Cross-user: same `event_id` under a second credential → its own
   history row (per-user uniqueness, intent-8's pin extended to history).
4. Existing intent-8 scrobble tests green UNMODIFIED (the byte-compare
   pins must now list `playback_history` in the compared set for the
   duplicated/rejected arms — an extension of the assertion data, not a
   change to expectations).

## Completion Criteria

- Applied → exactly one history row per item, correct user/kind/source;
  duplicated/rejected → zero rows (byte-compare).
- Crash-probe proves counter+event-row+history are one atomic per-item
  unit.
- The (c)-trigger boundary holds: sync history is the sibling of the
  sanctioned `update_playback_stats`, not a second counter path
  (monkeypatch pin: `update_playback_stats` remains the only counter
  writer).
- Full backend suite green; ruff clean.
