---
status: completed
workflow: default
depends_on: []
discipline: backend
---

# Unit 01: Playback History — Schema v8, Attribution Threading, Two Writers (TDD)

Intent D1/D2 are normative: the §6.1 per-user history table, written by
telemetry (feed-origin only) and the Subsonic scrobble true-set, user ids
stored as-is with honest NULL (facts 1–2). This unit is **TDD**: the
`playback_history` shape + `app/db/history.py` are what U2–U4 read.

## Frozen contract

- `backend/app/db/schema.py`: `MIGRATIONS` gains version 8 (intent D1's
  verbatim DDL + the two indexes); `SCHEMA_VERSION = 8`; base STATEMENTS
  untouched (the R7 pin: base-only files never create the table).
- `backend/app/db/history.py` (new):
  ```python
  KINDS = ("play", "skip"); SOURCES = ("telemetry", "subsonic", "sync")
  async def record(db, user_id: str | None, track_id: int, kind: str,
                   source: str) -> None
      # ValueError on bad kind/source or missing track (the caller owns the
      # transaction; one INSERT; occurred_at = now_utc() — invariant 16)
  ```
  (the read helpers arrive with U3 — this unit ships `record` + nothing
  else; a test asserts no premature reads exist.)
- `backend/app/telemetry/sessions.py`: `Transition` gains
  `user_id: str | None` (last field, default `None` — existing
  constructions green); `SessionTracker.feed` populates it from the
  `new_state`/`old_state` dict that drove the transition
  (`(state or {}).get("context", {}).get("user_id")` — the delivered
  state dict shape of fact 1; malformed/missing context → `None`, never
  raises); `seed` transitions keep `user_id=None`.
- `backend/app/telemetry/pipeline.py`: `ingest`'s signature is **unchanged**
  (it is the listener's enqueue callback — `main.py`'s wiring untouched);
  the seed/feed split already exists in `_dispatch`, which branches on the
  `old_state is None` seed marker (pipeline.py:179 — seed branch →
  `self._tracker.seed(...)`, else `self._tracker.feed(...)`, and BOTH
  branches' transitions flow into the same `_apply_play`/`_apply_skip`
  loop at :196–200). Derive the origin from that existing branch and
  thread it into `_apply_play`/`_apply_skip` as a new keyword-only `seed:
  bool` argument (both call sites are that one loop; private methods — no
  default needed). The two `_apply_*` call
  `history.record(db, transition.user_id, row_id, "play"|"skip",
  "telemetry")` after the counter write inside the same
  `db.transaction()` frame only when NOT seed, wrapped
  `try/except Exception: log` (the `_fire_event_sink` failure shape —
  counters never move because of history). Seed transitions keep moving
  counters exactly as today (restart re-announce — existing pins
  untouched); they write no history. (Ratified 2026-11-24, triage #45 Q2:
  option (a) — no new `ingest` keyword, no new `main.py` call site.)
- `backend/app/subsonic/annotation_api.py`: the scrobble true-set branch
  (post-`update_playback_stats`, same transaction) calls
  `history.record(db, cred_user_id, track_id, "play", "subsonic")` —
  `submission=false` and unknown-id arms write nothing (existing pins).

## Scope

`schema.py` (v8 tuple), `app/db/history.py`, `sessions.py`,
`pipeline.py` (+ the seed call site), `annotation_api.py` (the one
insert), `backend/tests/test_history.py` (new), the conftest env
scrub untouched. NOT in scope: any route, `scrobbles.py`, read helpers.

## Build steps

1. `test_history.py` FIRST (red): schema v8 lands + second `migrate()`
   no-op + `PRAGMA` shape (columns, CHECK constraints, FK); `record`
   validates kind/source; the `record` INSERT stamps `now_utc()` (pin
   the format).
2. Telemetry attribution: a seeded harness feeds a `state_changed` whose
   new_state carries `context.user_id = "ha-user-1"` → play row with that
   user + `source='telemetry'`; context missing/None/non-dict → user_id
   NULL row; skip transition → `kind='skip'`; **seed pin**: the
   `_dispatch` `old_state is None` branch (restart/reconnect re-announce,
   as the existing tests drive it) moves counters as today, history
   byte-identical (zero rows).
3. Failure pin: force `history.record` to raise (monkeypatch) → plays/
   skips counters + `tracks` rows byte-identical to the passing run;
   the WARNING logged (caplog).
4. Subsonic: `scrobble id&submission=true` → cred-user history row
   (same transaction as the counter — pin: no history row without the
   counter move, via a crash-point probe or ordering assert);
   `submission=false` / unknown id → zero rows.
5. `tracks`-untouched regression: the invariant-6 pin — no new columns
   (PRAGMA table_info on `tracks` equals the pre-intent shape).

## Completion Criteria

- v8 applies once, idempotent rerun, base STATEMENTS never carry it (the
  test_db_migrate pattern extends cleanly).
- Attribution arms observed: real user, NULL-user (both arms: no context
  key; context present with user_id None), feed-vs-seed.
- Counter-integrity pin: history failure never moves counters or other
  tables (byte-compare), mirrors the event_sink discipline (cited).
- Subsonic fence: history only on the true-set (the U3-of-intent-6
  ambiguity rule — `submission` missing defaults true → row; explicit
  false → none; pin both).
- Existing telemetry/subsonic suites green UNMODIFIED; full backend
  suite + ruff clean.
