---
status: completed
workflow: default
depends_on: [unit-02-playback-sessions]
discipline: backend
---

# Unit 03: Telemetry Pipeline & Wiring (lazy insertion + metrics + API)

Closes the loop: wires the listener (unit-01) and session tracker (unit-02)
into the app, and applies transitions to the DB through the intent-1
primitives — the (c) lazy-insertion trigger of invariant 2/FR-2.2 in
production, with `GET /api/telemetry` as the observable surface (intent
D6/D10).

## Scope

- `backend/app/telemetry/pipeline.py` — `TelemetryPipeline`:
  - An `asyncio.Queue` (maxsize 1000) fed by the listener callback
    (bootstrap states and live `state_changed` deliveries, both through the
    same queue).
  - One worker task: a delivery with `old_state is None` (the unit-01
    bootstrap marker) means (re)connect — `reset()` the tracker and `seed`
    the tracker from that state; any other delivery is `feed(entity_id,
    old_state, new_state)`. For each resulting transition:
    `play` → `get_or_insert_track(provider, item_id, fields)` (lazy
    insertion, D5) → `update_playback_stats(row_id, "played")`;
    `skip` → resolve the row by key (the play was counted before the skip
    can exist, so the row is expected to exist) →
    `update_playback_stats(row_id, "skipped")`; a missing row on the skip
    path is counted as an `errors` case with a log line, not an insert.
  - Per-event error isolation: any exception in handling one event is
    caught, logged, counted (`errors`), and the worker continues.
  - Queue full → drop the **oldest** queued event, count it (`dropped`);
    the WS reader is never blocked (intent D6).
  - Counters (plain ints, single-writer): `events_received`,
    `media_player_events`, `plays`, `skips`, `unresolvable`, `dropped`,
    `errors`. `media_player_events` counts queue deliveries;
    `unresolvable` counts active-state content that failed
    `parse_ma_uri`/track-type filter.
  - `start()` / `stop()` (stop: drain or cancel the worker, cancel-safe).
- `backend/app/db/repositories.py` — one new **read-only** helper
  `get_track(db, provider, provider_item_id) -> dict | None` (plain SELECT
  by the unique key, for the skip path; no new write paths — invariant 2
  untouched).
- `backend/app/api/telemetry.py` — `GET /api/telemetry` →
  `{enabled: bool, connected: bool, counters: {...}}`; registered under the
  `/api` prefix like the other routers (Ingress handling is the existing
  middleware — no per-route work).
- `backend/app/main.py` — `create_app` wiring: build `HAConfig` from env;
  when enabled, construct listener + pipeline + tracker, start both in the
  lifespan **after** `database.open()`/`migrate()` (DB must be ready before
  the worker can write) and stop them in `finally` (before
  `database.close()`); when disabled, register the router with
  `enabled: false` and start nothing. `create_app` gains an optional
  injection seam (e.g. `ha_listener=None` / prebuilt pipeline) so tests can
  point the listener at the mock HA WS server — follow the existing
  `ma_client=None` pattern.
- No schema changes. No MA client calls (invariant 8 untouched). No scrobble
  endpoint of any kind (invariant 13).

## Build steps

(The overnight pipeline builds one step per subagent, gates green after
each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — Pipeline data flow: ingest, dispatch, transitions → DB**
  (`app/telemetry/pipeline.py`, `app/db/repositories.py` — add the
  read-only `get_track` helper only, `tests/test_pipeline.py`):
  `TelemetryPipeline` per Scope — queue, single worker, dispatch
  (bootstrap `old_state is None` → `reset()` + `seed`; anything else →
  `feed`), play → `get_or_insert_track` (lazy insertion, D5) →
  `update_playback_stats(row_id, "played")`, skip → `get_track` →
  `update_playback_stats(row_id, "skipped")` (a missing row on the skip
  path is an `errors` case with a log line, not an insert), all seven
  counters declared (this step increments the ones it exercises),
  cancel-safe `start()`/`stop()`. Tested at pipeline level against the
  repositories (temp DB). Covers criteria 1–5 (first play incl. the
  `date_added` stamp, `date_added` exactly once, skip path, dedup,
  unresolvable).
- **Step 2 — Pipeline failure handling: error isolation + drop-oldest**
  (extend `app/telemetry/pipeline.py` + `tests/test_pipeline.py`):
  per-event error isolation (catch, log, count `errors`, worker
  continues), queue full → drop the **oldest** event + count `dropped`,
  the maxsize injection seam (a small maxsize for tests), and the
  fault-injected-DB test (a DB failure mid-worker does not stop the
  stream from continuing to apply). Covers criteria 6–7.
- **Step 3 — API + app wiring** (`app/api/telemetry.py`, `app/main.py`,
  `tests/test_telemetry_app.py`): `GET /api/telemetry` router, `create_app`
  lifespan wiring + the `ma_client`-style injection seam, and the
  TestClient tests. Covers criteria 8–11 (HA down at startup, no token,
  ingress, shutdown) plus an app-level end-to-end smoke of criterion 1.

(Split history: the original Step 1 (criteria 1–7) was split at the
data-flow / failure-handling boundary after two consecutive empty
build-step returns on it (2026-10-16, ledger). The split is a
blast-radius measure: empty returns are a stochastic per-turn model
failure (a reasoning turn that exhausts the output budget), observed at
both high and low context weights — a smaller step makes a retry cheap.

## Completion Criteria

- [ ] **End-to-end, first play of an unindexed track** (mock HA WS server
      seeds a `playing` state with a resolvable URI + full attributes →
      worker runs): `tracks` gains one row with the event metadata
      (title/artist/album/duration), `date_added` a UTC ISO-8601 stamp
      (invariant 16), `play_count = 1`, `last_played` set;
      `GET /api/telemetry` shows `plays: 1` and the connected state (test).
- [ ] **date_added stamped exactly once**: a second play of the same track
      (new session after an `idle` gap) increments `play_count` to 2 and
      leaves `date_added` and the metadata unchanged (invariant 3; test
      asserts the stored value is byte-identical).
- [ ] **Skip path end-to-end**: content change with early position →
      `skip_count = 1` + `last_skipped` on the old row, `play_count = 1` on
      the new row; `skips: 1` in the counters (test).
- [ ] **Dedup end-to-end**: a burst of attribute-tick `state_changed`
      events for the same active content changes no counters and no DB rows
      (test).
- [ ] **Unresolvable content**: an active state with a non-MA
      `media_content_id` creates no row and increments `unresolvable`
      (test).
- [ ] **Error isolation**: a poison event (e.g. a state that makes the
      tracker/pipeline raise) increments `errors`, subsequent good events
      still apply (test); a DB failure mid-worker does not stop the
      listener from continuing to receive (observable via counters after
      the failure is cleared, or via a fault-injected DB).
- [ ] **Queue drop policy**: filling the queue beyond maxsize drops the
      oldest event and counts it (test with a small maxsize via the
      injection seam).
- [ ] **HA down at startup**: with the listener pointed at a dead port,
      the app serves — `/api/health` 200, `/api/telemetry`
      `{enabled: true, connected: false}` (TestClient test).
- [ ] **No token** (env cleared): app serves, `/api/telemetry`
      `{enabled: false, connected: false}`, no WS connection attempt
      (assert the mock server received nothing).
- [ ] **Ingress**: `/api/telemetry` answers at the bare path and under an
      `X-Ingress-Path` prefix (invariant 14) (test).
- [ ] **Shutdown**: app shutdown cancels the worker and closes the WS
      without leaked tasks/connections (test teardown assertions).
- [ ] Quality gates pass: pytest, ruff check, ruff format.
