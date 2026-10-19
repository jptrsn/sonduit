# Phase report — unit-03-telemetry-pipeline

## Step 1 — Pipeline data flow: ingest, dispatch, transitions → DB

Status: STEP COMPLETE (gates green, committed + pushed, tree clean).
Code commit: 720f214 (report committed separately; see ledger).

Files created/modified:
- created `backend/app/telemetry/pipeline.py` — `TelemetryPipeline`:
  bounded `asyncio.Queue` (default maxsize 1000, constructor-injectable),
  single worker task, dispatch (bootstrap `old_state is None` →
  reset + `seed`; anything else → `feed`), play → `get_or_insert_track`
  (lazy insertion, D5) → `update_playback_stats(row_id, "played")`,
  skip → `get_track` → `update_playback_stats(row_id, "skipped")` (a
  missing row on the skip path is an `errors` case with a log line, never
  an insert), all seven D10 counters declared (this step increments
  `events_received`, `media_player_events`, `plays`, `skips`,
  `unresolvable`, `errors`; `dropped` stays 0 for step 2), cancel-safe
  `start()`/`stop()`, `counters` property keyed exactly like the D10 API
  shape, and `ingest()` matching the listener's `StateCallback` contract.
- modified `backend/app/db/repositories.py` — one new read-only helper
  `get_track(db, provider, provider_item_id) -> dict | None` (plain SELECT
  on the existing `_TRACKS_BY_KEY`, exported in `__all__`); no new write
  paths — invariant 2 untouched.
- created `backend/tests/test_pipeline.py` — 10 pipeline-level tests
  against the repositories via the `conftest.db` temp-DB fixture (states
  built with `tests.ha_ws_mock.make_state`).
- modified `backend/app/telemetry/__init__.py` — export
  `TelemetryPipeline`; module docstring updated (pipeline.py is the async
  I/O glue; resolve.py/sessions.py stay pure).
- not touched: `app/main.py`, `app/api/` (step 3); no MA client calls
  (invariant 8 untouched); no scrobble endpoint (invariant 13); no schema
  changes.

OBSERVED — actions taken and results seen (unit-03 completion criteria in
parentheses):
- Ran `tests/test_pipeline.py::test_bootstrap_play_creates_row_with_metadata_and_date_added`
  (start pipeline; ingest a bootstrap — `old_state is None` — `playing`
  state with resolvable `spotify://track/abc123` URI + full attributes) →
  `tracks` gained exactly one row: provider/item match the URI,
  title/artist/album/duration/artwork_url taken from the event metadata,
  `play_count = 1`, `last_played` set (Z-suffixed), `date_added` matches
  the invariant-16 UTC ISO-8601 shape exactly
  (`\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}.\d{6}Z`), skip columns
  0/NULL; counters `plays: 1`, `events_received: 1`,
  `media_player_events: 1` (criterion 1, pipeline-level slice — the
  mock-WS-transport and `/api/telemetry`-visibility halves are step 3's
  surface).
- Ran `test_second_play_after_idle_gap_keeps_date_added_byte_identical`
  (play A at bootstrap → idle gap → play A again, fresh session) →
  `play_count = 2`, `date_added` byte-identical to the value stored at
  first play, title/artist/album/duration unchanged, still exactly one
  row (criterion 2, invariant 3).
- Ran `test_early_content_change_skips_old_row_and_plays_new` (play A,
  then a content change to B with `old_state` position 10 / duration 200,
  early per D3) → old row `skip_count = 1` + `last_skipped` set with
  `play_count = 1` intact; new row `play_count = 1`, `last_skipped`
  NULL, title from the new state; counters `skips: 1`, `plays: 2`
  (criterion 3).
- Ran `test_attribute_tick_burst_changes_no_counters_and_no_rows`
  (bootstrap play, then 11 attribute-tick `state_changed` events for the
  same active content: position ticks, buffering, paused→resumed, an
  extra-attribute churn tick) → counters unchanged from the single play
  (`plays 1, skips 0, unresolvable 0, errors 0`) and DB row unchanged
  (`play_count = 1`, `skip_count = 0`, one row) (criterion 4).
- Ran `test_active_unresolvable_content_creates_no_row_and_counts`
  (active state with non-MA `media_content_id`
  `http://radio.example.com/live`) → no row created, `unresolvable == 1`,
  no play/skip/error counted; an attribute tick within the same content
  run does not re-count (`unresolvable` stays 1 after the second
  delivery) (criterion 5).
- Ran `test_skip_without_row_counts_error_and_inserts_nothing` (a
  title-less bootstrap play — D5 drop: `fields=None`, warning log, no row,
  `plays` stays 0 — then an early exit to a resolvable track) →
  `errors == 1` with the "has no track row … not inserting" warning,
  `skips == 0`, and no row for the skipped track (the skip path did not
  insert); only the new track's row exists with `plays == 1` (the step's
  missing-row skip case: an `errors` case, not an insert).
- Ran `test_multi_entity_bootstrap_seeds_all_entities` (two entities
  seeded through successive `old_state is None` deliveries) → both
  bootstrap plays applied (`plays == 2`, two rows) and a later
  attribute tick on the first entity re-counts nothing (its `play_count`
  stays 1) — pins the dispatch reset assumption (ASSUMPTION 1 below).
- Ran `test_stop_before_start_and_double_stop_are_safe`,
  `test_start_is_idempotent`, `test_counters_block_has_all_seven_keys` →
  stop before start and double stop are error-free no-ops; double start
  does not double-process (one worker: the play applies exactly once,
  `play_count == 1`, `media_player_events == 1`); the `counters` block
  exposes exactly the seven D10 keys, all zero before any event (the
  step's "all seven counters declared" + cancel-safe `start()`/`stop()`
  scope lines).

ASSUMPTIONS:
1. **Reset once at the (re)connect boundary, not per delivery.** The
   step's literal "bootstrap `old_state is None` → `reset()` + `seed`"
   applied to *every* `old_state is None` delivery would wipe a sibling
   entity's session during a multi-entity `get_states` bootstrap, and the
   wiped session's next state change would re-count its play (D4: one
   play per session). Implemented: `reset()` on the first `old_state is
   None` delivery (a no-op on a fresh start), plain `seed()` for later
   ones (sibling bootstrap entities, live-added entities). A WS
   reconnect with a non-empty tracker seeds over stale per-entity
   sessions: `seed()` is safe there (same content dedupes; different
   content replaces the session without emitting a skip), and a content
   change during a lost window cannot produce a skip (no interrupting
   event carrying position data). Pinned by
   `test_multi_entity_bootstrap_seeds_all_entities`.
2. **Counter split**: `events_received` increments per `ingest()` call
   (received at the pipeline boundary); `media_player_events` increments
   after each fully-processed queue delivery (so it also serves as the
   exact settle signal the tests wait on). In step 1 they are equal
   (nothing is dropped); step 2 (drop-oldest) is where they diverge.
3. **`plays`/`skips` count transitions applied to the DB.** A D5
   title-less play (`fields=None`) is dropped with a warning log and is
   not counted in `plays` (nothing was written).
4. **`unresolvable` counts once per content run** — the first active
   (playing/buffering) delivery of a new non-empty `media_content_id`
   that fails the MA-URI/track-type filter; attribute ticks within the
   run do not re-count.
5. **Step-1 ingest uses `await queue.put`** (bounded, default 1000): a
   queue 1000 deep ahead of the worker would briefly hold the listener's
   callback; the D6 drop-oldest policy (non-blocking + `dropped` counter)
   arrives in step 2 with the small-maxsize test seam. Unreachable in
   step-1 tests or a dev run.
6. **`stop()` cancels the worker** (the spec allows "drain or cancel");
   queued-but-unprocessed deliveries are dropped with it — at app
   shutdown (step 3) the listener is stopped first, and a (re)connect
   re-bootstraps from `get_states`. A step-1 worker killed by an
   unhandled event error (isolation lands in step 2) is reaped by
   `stop()` without re-raising.
7. **Ledger filename**: the step text names
   `overnight-ledger-lazy-indexing-telemetry.md`; this run's actual
   ledger is `.agent/reports/overnight-ledger-lazy-indexing.md` (per
   `.agent/overnight-pipeline.md` run configuration; gitignored, never
   committed) — the entry is appended there (same mismatch already
   recorded in the unit-02 S3 ledger entry).

DEVIATIONS:
- Dispatch: `reset()` is called on the first `old_state is None`
  delivery only, not on every one — see ASSUMPTION 1 (the literal
  per-delivery reading double-counts plays in a multi-entity bootstrap,
  contradicting D4).
- Otherwise none: per-event error isolation and the drop-oldest queue
  policy are explicitly step 2; `app/main.py`/`app/api/` are step 3 and
  untouched.

NOT VERIFIED:
- Criterion 1's mock-HA-WS end-to-end half (listener → pipeline over the
  WS transport) and its `/api/telemetry` visibility half (`plays: 1` +
  connected state) — step 3's app-level surface.
- Criteria 6–7 (error isolation, queue drop policy) — step 2.
- Container verification — manual (human) work per repo policy; no
  criterion of this step requires it.

GATES (re-run at the final head):
  uv run pytest -q: 218 passed, 1 warning in 12.01s
  uv run ruff check .: All checks passed!
  uv run ruff format --check .: 50 files already formatted

invariants.md / blockers.md: unchanged — nothing this step established
that a future session must not undo beyond what the unit spec + intent
D3–D6 already pin (D-decision promotion is a unit-completion task); no
blocker raised.

## Step 2 — Pipeline failure handling: error isolation + drop-oldest

Status: STEP COMPLETE (gates green, committed + pushed, tree clean).
Code commit: d2e8648 (report committed separately; see ledger).

Files created/modified:
- modified `backend/app/telemetry/pipeline.py` —
  - `_worker()`: per-event error isolation — any exception from
    `_dispatch` is caught, logged with `logger.exception` (ERROR, with
    traceback), counted in `errors`, and the worker continues (D6,
    criterion 6). `media_player_events` is still incremented in the
    `finally` for error-isolated deliveries too (the worker consumed
    them; the settle signal counts consumed deliveries — it diverges
    from `events_received` only on drops, step 1 ASSUMPTION 2).
  - `ingest()`: the D6 queue-full policy replaces step 1's bounded
    `await put` — `put_nowait`; on `QueueFull`, `get_nowait` drops the
    **oldest** queued event, counts it in `dropped`, and enqueues the
    new event (the second put cannot raise: nothing between the get and
    the put yields the loop). The listener callback never blocks. The
    maxsize injection seam already existed from step 1
    (`TelemetryPipeline(db, maxsize=...)`); the drop tests use
    maxsize=2.
  - Docstrings updated (module header, class docstring, `stop()`,
    `ingest()`): the step-1 forward references to "step 2" are gone;
    with isolation in place, `stop()`'s cancellation is the normal
    shutdown path.
  - Step 1's dispatch, counter semantics, and the reset-on-first-
    bootstrap deviation are untouched.
- modified `backend/tests/test_pipeline.py` — 4 new tests (criteria
  6–7), module docstring updated:
  - `test_poison_event_counts_error_and_worker_continues` (criterion 6,
    first half): fault-injected at the tracker boundary (`feed` raises
    on one specific delivery) → `errors`, ERROR log record, worker
    continues, good events apply after the fault is removed.
  - `test_db_failure_mid_worker_does_not_stop_stream` (criterion 6,
    second half): fault-injected DB — `db.execute` raises
    `sqlite3.OperationalError` for a window; the mid-worker play fails,
    the failure is cleared, and subsequent good events apply (counters
    + rows).
  - `test_queue_full_drops_oldest_and_counts` (criterion 7): maxsize=2
    via the constructor seam, no worker running — the third ingest
    (guarded by a 5 s `wait_for` so a hypothetical blocking put fails
    loudly instead of hanging the suite) drops the oldest queued event
    and counts it; the survivors apply on start.
  - `test_queue_full_drops_oldest_while_worker_lags` (criterion 7):
    worker parked on a gated dispatch holding event A; the reader
    enqueues B, C (full), D — the oldest *queued* event (B) is dropped
    and counted, not the one in the worker's hands; A, C, D apply after
    release.

OBSERVED — actions taken and results seen (unit-03 completion criteria in
parentheses):
- Ran `test_poison_event_counts_error_and_worker_continues` (bootstrap
  play A; `feed` fault-injected to raise on the poison content-change
  delivery; fault removed; idle gap + fresh-session play) →
  `errors == 1` with an ERROR log record naming `media_player.tv`
  (caplog), the poison event applied nothing (`plays`/`skips` unchanged,
  row `play_count == 1`, `skip_count == 0`), `media_player_events` kept
  counting consumed deliveries, and the post-poison play applied
  (`plays == 2`, `play_count == 2`) — the worker continued after the
  per-event failure (criterion 6, first half: increments `errors`,
  subsequent good events still apply).
- Ran `test_db_failure_mid_worker_does_not_stop_stream` (bootstrap play
  A; fault window where `db.execute` raises
  `sqlite3.OperationalError`; the mid-worker play hits it; window
  cleared; idle gap + play) → `errors == 1`, the failed play neither
  counted nor applied (`plays == 1`, row `play_count == 1`; the
  in-flight transaction rolled back — DB left consistent), and after
  the failure was cleared the stream continued applying
  (`plays == 2`, `play_count == 2`, `media_player_events == 5`)
  (criterion 6, second half: a DB failure mid-worker does not stop the
  stream, observable via counters after the failure is cleared, via a
  fault-injected DB).
- Ran `test_queue_full_drops_oldest_and_counts` (maxsize=2 via the
  constructor seam; queue filled to full with no worker running; third
  ingest under a 5 s timeout guard) → the ingest returned immediately
  (no blocking — a blocking put would have timed out), `dropped == 1`,
  `events_received == 3`, and after `start()` the survivors applied in
  order (rows def456 + ghi789, `plays == 2`) while the oldest
  (abc123) was dropped (criterion 7).
- Ran `test_queue_full_drops_oldest_while_worker_lags` (maxsize=2;
  worker parked on a gated dispatch holding event A; reader enqueues
  B, C, D) → the queue-full condition dropped the OLDEST QUEUED event
  (B) — not the one in the worker's hands — `dropped == 1`, the reader
  never blocked, and after release A, C, D applied (`plays == 3`, rows
  abc123/ghi789/jkl012, no def456) (criterion 7, lagging-worker
  variant).

ASSUMPTIONS:
1. **`media_player_events` counts consumed deliveries, including
   error-isolated ones.** Step 1 ASSUMPTION 2 defines it as the settle
   signal for fully-processed queue deliveries; an error-isolated
   delivery is consumed by the worker (handled to completion, just not
   applied), so the `finally` increment stands — otherwise waiting on
   `media_player_events == N` after an error event would hang. It
   diverges from `events_received` only on drops, as step 1 predicted.
2. **`dropped` is written by the producer (the `ingest` task), not the
   worker** — the only counter besides `events_received` the worker
   does not write (step 1's class docstring already reserved this
   split); both are single-producer writes on the listener's side.
3. **The poison-event fault is injected at the tracker boundary**
   (monkeypatched `feed` raising on one specific delivery), because the
   unit-02 tracker is defensive and no well-formed state dict raises
   naturally; the criterion's example ("a state that makes the
   tracker/pipeline raise") is satisfied by the delivery making its
   handling raise — the isolation under test is the worker's, around
   the full `_dispatch` path (tracker + unresolvable count + DB writes).
4. **The DB fault hits `Database.execute` (the write statements) with
   the raw connection left healthy** — the failure is a classic write
   failure: the in-flight `BEGIN IMMEDIATE` transaction rolls back
   cleanly and the DB stays consistent; the fault window is
   test-controlled ("the failure is cleared").
5. **Ledger filename** (carried from step 1 ASSUMPTION 7): this run's
   actual ledger is `.agent/reports/overnight-ledger-lazy-indexing.md`.

DEVIATIONS:
- None. Step 1's behaviour and its pinned deviation
  (reset-on-first-bootstrap) are unchanged; `app/main.py`, `app/api/`,
  `app/db/` untouched; step 1's tests unchanged.

NOT VERIFIED:
- The live-WS half of "the listener keeps receiving" (real backpressure
  through the WS reader) — the observable slice here is the pipeline's
  non-blocking `ingest` (both drop tests; the no-worker variant would
  hang on a blocking put, so test completion is the non-blocking proof)
  plus the worker's survival after per-event failures. The app-level
  surface is step 3's.
- Container verification — manual (human) work per repo policy; no
  criterion of this step requires it.

GATES (re-run at the final head):
  uv run pytest -q: 222 passed, 1 warning in 12.57s
  uv run ruff check .: All checks passed!
  uv run ruff format --check .: 50 files already formatted

invariants.md / blockers.md: unchanged — intent D6 already pins the
drop-oldest + per-event-isolation contract (D-decision promotion is a
unit-completion task); no blocker raised.

## Step 3 — API + app wiring

Status: STEP COMPLETE (gates green, committed + pushed, tree clean).
Code commit: f37684a (report committed separately; see ledger).

Files created/modified:
- created `backend/app/api/telemetry.py` — `GET /api/telemetry` router:
  `TelemetryResponse {enabled: bool, connected: bool, counters:
  TelemetryCounters}` with exactly the seven D10 counter keys
  (`events_received`, `media_player_events`, `plays`, `skips`,
  `unresolvable`, `dropped`, `errors`); `connected` mirrors the
  listener's live-session flag (invariant 22 semantics), `counters`
  comes from the pipeline's `counters` property; when the app built no
  loop (no token) it answers `enabled: false`, `connected: false`, all
  counters zero. Registered under the `/api` prefix like its siblings;
  Ingress is the existing middleware (invariant 14) — no per-route work.
- modified `backend/app/main.py` — `create_app` gains `ha_config:
  HAConfig | None = None` (the `ma_client`-style injection seam;
  production resolves `HAConfig.from_env()` per invariant 21/D8, tests
  point it at the mock HA WS server). When `ha.enabled`: builds
  `TelemetryPipeline(database)` (tracker constructed inside) +
  `HAEventListener(ha, pipeline.ingest)` at factory time; the lifespan
  starts both AFTER `database.open()`/`migrate()` (worker first, then
  listener) and stops both in `finally` BEFORE `database.close()`
  (listener first, so no events arrive after the worker is gone). When
  disabled: nothing is built or started; the router still serves with
  `enabled: false`. State: `app.state.telemetry`, `app.state.ha_listener`.
  No MA client calls (invariant 8 untouched), no scrobble endpoint
  (invariant 13), no schema changes, `app/ha/` and `app/telemetry/`
  untouched.
- created `backend/tests/test_telemetry_app.py` — 5 TestClient tests
  (mock HA WS server / BlackHoleServer + the `ha_config` seam; temp DB,
  MockMA): e2e smoke of criterion 1, and criteria 8–11.

OBSERVED — actions taken and results seen (unit-03 completion criteria in
parentheses):
- Ran `test_bootstrapped_play_appears_in_db_and_telemetry_api` (mock HA
  WS server seeded with a `playing` bootstrap state: resolvable
  `spotify://track/abc123` + full attributes; app with
  `ha_config` pointed at it) → the listener connected and bootstrapped,
  the worker applied the play: `GET /api/telemetry` settled to
  `enabled: true`, `connected: true`, `plays: 1`, and `tracks` held
  exactly one row — spotify/abc123, title/artist/album/duration from the
  event metadata, `play_count = 1`, `last_played` set, `date_added`
  matching the invariant-16 ISO-8601 shape, skip columns 0/NULL
  (criterion 1, app-level end-to-end: the mock-WS-transport half AND the
  `/api/telemetry`-visibility half — both of the halves step 1 left as
  "step 3's surface" are now covered).
- Ran `test_ha_down_at_startup_app_serves_with_connected_false`
  (`ha_config` pointed at a BlackHoleServer — accepts TCP and closes,
  the dead-port shape) → app startup never blocked (D7: `start()` only
  spawns the retry loop), `/api/health` 200, `/api/telemetry` →
  `{enabled: true, connected: false, counters: all zero}` (criterion 8).
- Ran `test_no_token_serves_disabled_and_makes_no_ws_attempt`
  (`HA_WS_URL` pointed at a LIVE mock server, `SUPERVISOR_TOKEN` /
  `HA_ACCESS_TOKEN` cleared via monkeypatch, no `ha_config` — the
  env-resolved path) → app serves, `/api/telemetry` →
  `{enabled: false, connected: false, counters: all zero}`, and after a
  0.2 s window the mock server's `connection_count == 0` — the disabled
  listener made no WS connection attempt (criterion 9, the
  "assert the mock server received nothing" half included).
- Ran `test_telemetry_served_at_bare_path_and_under_ingress_prefix` →
  `/api/telemetry` answered at the bare path AND under
  `X-Ingress-Path: /api/sonduit` (`/api/sonduit/api/telemetry`) with the
  identical body — the new route rides the existing prefix-stripping
  middleware (criterion 10, invariant 14).
- Ran `test_shutdown_cancels_worker_and_closes_ws_without_leaks` (e2e
  play applied first as the known-present control: `plays == 1` before
  exit; then TestClient exit ran the lifespan `finally`) →
  `ha_listener.connected is False`, `pipeline.running is False` (worker
  task cancelled and reaped), `db.is_open is False` (shutdown ran to
  the end — close is last), and the mock server's `subscribed_count`
  settled to 0 (the WS close was seen server-side) (criterion 11).

ASSUMPTIONS:
1. **The injection seam is `ha_config: HAConfig | None`, not a
   prebuilt `ha_listener`.** The spec's "e.g. `ha_listener=None` /
   prebuilt pipeline" is exemplary. A prebuilt listener would have to
   carry the app's pipeline's `ingest` as its callback, and that
   pipeline does not exist before `create_app` builds it against the
   app's own `Database` — a prebuilt-listener seam would force the test
   to reach into `app.state` and rewire, or to build two pipelines.
   `ha_config` follows the `ma_client` pattern (production resolves
   from env, tests override) and achieves the stated purpose — "tests
   point the listener at the mock HA WS server" — by passing
   `HAConfig(ws_url=mock.uri, token=..., enabled=True)`; the app wires
   `HAEventListener(config, pipeline.ingest)` internally.
2. **Start order: pipeline worker before listener; stop order: listener
   before pipeline, both before `database.close()`.** Worker-first
   start leaves no window in which a bootstrap burst could pile up
   ahead of a consumer; listener-first stop stops the event source
   before the consumer goes (step-1 ASSUMPTION 6). The spec mandates
   "start both after `open()`/`migrate()`" and "stop in `finally`
   (before `database.close()`)" but leaves the mutual order free.
3. **"No leaked tasks/connections" is observed through state, not
   `asyncio.all_tasks()`.** TestClient runs the app on its own portal
   event loop, which the test's loop cannot enumerate. The test asserts
   the exact observable effects of a clean stop: `connected is False`
   (session closed), `running is False` (worker reaped),
   `db.is_open is False` (shutdown completed — close last), and the
   mock server's `subscribed_count` settling to 0 (the close reached
   the server side). A missing `listener.stop()` or `pipeline.stop()`
   would each fail a distinct assertion.
4. **The ingress test uses the conftest `client` fixture** (HA
   env-driven, disabled on a clean host): invariant 14 requires the new
   route to go through the existing prefix-stripping middleware;
   bare-vs-prefixed body equality is asserted, independent of the
   enabled state.
5. **Ledger filename** (carried from step 1 ASSUMPTION 7 / step 2
   ASSUMPTION 5): this run's actual ledger is
   `.agent/reports/overnight-ledger-lazy-indexing.md` (gitignored,
   never committed).

DEVIATIONS:
- Seam name/shape: `ha_config` instead of the exemplified
  `ha_listener=None` — see ASSUMPTION 1 (the spec's "e.g." grants the
  latitude; the purpose — pointing the listener at the mock WS server —
  is met, and the env-resolution path is exercised by criterion 9's
  test).
- Otherwise none: steps 1–2 behaviour (incl. the pinned
  reset-on-first-bootstrap deviation) untouched; `app/ha/`,
  `app/telemetry/`, `app/db/` untouched; no new dependencies.

NOT VERIFIED:
- Container verification — manual (human) work per repo policy; no
  criterion of this step requires it.
- A live (non-mock) HA WebSocket connection — tests-only verification
  policy; the in-test mock HA WS server is the observation device.

GATES (re-run at the final head):
  uv run pytest -q: 227 passed, 1 warning in 32.51s
  uv run ruff check .: All checks passed!
  uv run ruff format --check .: 52 files already formatted

invariants.md / blockers.md: unchanged — invariants 14 (ingress) and 21
(D8 config resolution, seed marker) were exercised by this step, not
changed; the D10 API shape is pinned by the unit spec (D-decision
promotion is a unit-completion task); no blocker raised.

---

UNIT 03 (telemetry-pipeline): COMPLETE

(Finalized by the orchestrator from the step sections above; the step
sections are the evidence, this section is the consolidated mandatory
fields.)

GO/NO-GO CHECK (each completion criterion → the OBSERVED evidence that
covers it):
- Criterion 1 (e2e first play of an unindexed track): GO — Step 1
  (pipeline-level: one row with event metadata, invariant-16
  `date_added` shape, `play_count = 1`, `last_played` set, `plays: 1`) +
  Step 3 (app-level: mock HA WS server seeds a `playing` bootstrap → row
  in `tracks` and `GET /api/telemetry` settles to `enabled: true`,
  `connected: true`, `plays: 1`).
- Criterion 2 (`date_added` exactly once): GO — Step 1: second play after
  an `idle` gap → `play_count = 2`, `date_added` byte-identical, metadata
  unchanged, still one row (invariant 3).
- Criterion 3 (skip path e2e): GO — Step 1: early content change → old
  row `skip_count = 1` + `last_skipped` with `play_count = 1` intact, new
  row `play_count = 1`, `skips: 1`.
- Criterion 4 (dedup e2e): GO — Step 1: 11 attribute-tick events on the
  same active content → no counter or DB-row changes.
- Criterion 5 (unresolvable): GO — Step 1: active non-MA content → no
  row, `unresolvable = 1`, ticks within the run do not re-count.
- Criterion 6 (error isolation): GO — Step 2: poison event → `errors = 1`
  + ERROR log, nothing applied, worker continues, post-poison play
  applies; fault-injected DB window → failed play isolated (transaction
  rolled back, DB consistent), stream keeps applying after the failure is
  cleared.
- Criterion 7 (queue drop policy): GO — Step 2: maxsize=2 via the
  constructor seam → third ingest non-blocking, `dropped = 1`, oldest
  event dropped; lagging-worker variant drops the oldest *queued* event,
  never the in-hand one.
- Criterion 8 (HA down at startup): GO — Step 3: dead-port shape → app
  serves, `/api/health` 200, `/api/telemetry` `{enabled: true,
  connected: false, counters: all zero}`.
- Criterion 9 (no token): GO — Step 3: token env cleared, `HA_WS_URL`
  pointed at a live mock → `{enabled: false, connected: false}`, mock
  `connection_count == 0` (no WS attempt).
- Criterion 10 (ingress): GO — Step 3: `/api/telemetry` answers at the
  bare path and under `X-Ingress-Path` with identical bodies (invariant
  14).
- Criterion 11 (shutdown): GO — Step 3: after a known-present `plays ==
  1` control, TestClient exit → `connected is False`, `pipeline.running
  is False`, `db.is_open is False`, server-side `subscribed_count`
  settles 0.
- Criterion 12 (quality gates): GO — orchestrator's final runs, GATES
  below (19 new tests this unit: 10 + 4 + 5; suite 208 → 227).

OBSERVED — see the three step sections above (each entry cites the
criterion it covers).

NOT VERIFIED — implemented but not exercised, and why:
- Container verification — manual (human) work per repo policy (tests-only
  device policy, 2026-10-12); no criterion of this unit requires a
  container.
- A live (non-mock) HA WebSocket connection — tests-only verification
  policy; the in-test mock HA WS server is the observation device (the
  listener itself was verified against the same mock in unit 01).

DEVIATIONS — anything not done as the unit specified:
- Dispatch: `reset()` on the FIRST `old_state is None` delivery of a
  bootstrap, not on every one — a literal per-delivery reset would wipe a
  sibling entity's session in a multi-entity `get_states` bootstrap and
  re-count its play, contradicting intent D4. Pinned by
  `test_multi_entity_bootstrap_seeds_all_entities` (Step 1).
- Injection seam: `ha_config: HAConfig | None` instead of the spec's
  exemplified `ha_listener=None` — the spec's "e.g." grants the latitude;
  a prebuilt listener would have to carry a callback to a pipeline that
  does not exist before `create_app`. The seam follows the existing
  `ma_client` pattern and meets the stated purpose (Step 3).

GATES (orchestrator's own final runs at head `c824a32`, verbatim tails):
  uv run pytest -q:            227 passed, 1 warning in 32.51s
  uv run ruff check .:         All checks passed!
  uv run ruff format --check .: 52 files already formatted
(the 1 warning is the pre-existing StarletteDeprecationWarning from
fastapi.testclient, present on main before this unit)

ASSUMPTIONS (consolidated from the step sections):
1. Reset once at the (re)connect boundary, not per delivery (Step 1; the
   unit's only dispatch DEVIATION — see above).
2. Counter split: `events_received` per `ingest()` call;
   `media_player_events` after each fully-processed (consumed) queue
   delivery, including error-isolated ones — the settle signal; diverges
   from `events_received` only on drops (Steps 1–2).
3. `plays`/`skips` count transitions applied to the DB; a D5 title-less
   play (`fields=None`) is dropped with a warning log and not counted
   (Step 1 — unit-02 ASSUMPTION 8's D5 job, now exercised).
4. `unresolvable` counts once per content run (first active delivery of a
   new non-empty content failing the MA-URI/track-type filter), not per
   tick (Step 1).
5. `stop()` cancels the worker (the spec allows "drain or cancel");
   queued-but-unprocessed deliveries drop with it — a (re)connect
   re-bootstraps from `get_states` (Step 1).
6. `dropped` is written by the producer (`ingest`), not the worker — the
   only counters the worker does not write are `events_received`-adjacent
   producer-side ones (Step 2).
7. The poison-event fault is injected at the tracker boundary
   (monkeypatched `feed`), because the unit-02 tracker is defensive and
   no well-formed state raises naturally; the isolation under test is the
   worker's, around the full dispatch path (Step 2).
8. The DB fault hits `Database.execute` (write statements) with the raw
   connection healthy; the in-flight transaction rolls back cleanly and
   the fault window is test-controlled (Step 2).
9. The injection seam is `ha_config` (Step 3; the unit's second
   DEVIATION — see above).
10. Start order: pipeline worker before listener; stop order: listener
    before pipeline, both in `finally` before `database.close()` (Step 3;
    the spec leaves the mutual order free).
11. "No leaked tasks/connections" (criterion 11) is observed through
    state — `connected`/`running`/`is_open`/server `subscribed_count` —
    not `asyncio.all_tasks()`: TestClient's portal loop is not
    enumerable from the test loop (Step 3).
12. The ingress test uses the conftest `client` fixture (HA disabled via
    env); bare-vs-prefixed body equality is independent of enabled state
    (Step 3).
13. The known `tests/ha_ws_mock.py` cosmetic note (a `"state_changed"`
    key where HA state objects carry `last_updated`/`last_reported`, from
    the unit-02 review) was left untouched — no code in this repo reads
    those keys; a unit-04/future-cleanup candidate.

UNKNOWN — behaviour I could not explain:
- none.

BLOCKERS:
- none.

## Review round 1
- Reviewer: independent subagent (agentic-code-review skill, worktree at PR
  head `f4b9df9`); full report posted as PR #8 comment. Verdict: APPROVE
  (1 minor, 2 nits — no blocker/major). Both documented deviations
  assessed: reset-on-first-bootstrap ACCEPTED ("the literal spec text is
  the bug" — a per-delivery reset re-counts sibling plays, contradicting
  D4; pinned by test), ha_config seam ACCEPTED (the spec's "e.g." is
  exemplary and not implementable as written; the ma_client pattern is
  followed).
- FINDING F1 (minor): test hermeticity — `create_app` resolves
  `HAConfig.from_env()` whenever `ha_config` is not injected, and 8
  existing test call sites build apps without it; on a host with
  `SUPERVISOR_TOKEN`/`HA_ACCESS_TOKEN` exported, the suite would silently
  enable the telemetry loop and spawn listeners dialing real WS URLs.
  FIXED (this commit): autouse `_ha_env_scrubbed` fixture in
  `tests/conftest.py` clearing `HA_WS_URL`/`HA_BASE_URL`/`SUPERVISOR_TOKEN`/
  `HA_ACCESS_TOKEN` before every test (tests that need a value
  monkeypatch it in the test body, after the fixture runs).
- FINDING F2 (nit): the dispatch comment overstated reset behaviour
  ("(re)connect boundary" implied resets on later reconnects; the
  `_bootstrapped` flag is process-lifetime). FIXED (this commit): comment
  reworded — reset runs exactly once on the process's first
  `old_state is None` delivery; reconnect safety comes from `seed()`
  itself (at most one play, never a skip).
- FINDING F3 (nit): the D10 counter key set was hardcoded in both the
  `TelemetryCounters` model and the `pipeline.counters` property, in sync
  by convention. FIXED (this commit): the enabled path now builds the
  response via `TelemetryCounters.model_validate(pipeline.counters)`,
  making the model the single source of truth (a drifted key set 500s
  instead of silently dropping); the property side stays pinned by
  `test_counters_block_has_all_seven_keys` (exact dict equality).
- Orchestration note: reviewer found nothing rising to major; orchestrator
  fixed all three pre-merge (same call as PR 7 r1 — recorded in the
  ledger as a deviation from "APPROVE → exit loop").
- Out of scope (reviewer, not a PR-8 finding): `HAEventListener.stop()`
  awaits `ws.close()`, which can stall lifespan shutdown up to
  `close_timeout` (~10 s) if the peer is alive-but-unresponsive at stop —
  unit-01 code, flagged for future container-stop-timeout relevance.
- GATES re-run tails (post-fix, full suite):
  - `uv run pytest -q`: `227 passed, 1 warning in 32.50s` (pre-existing
    StarletteDeprecationWarning, present on main)
  - `uv run ruff check .`: `All checks passed!`
  - `uv run ruff format --check .`: `52 files already formatted`
- OBSERVED additions: the suite is now hermetic by construction — the
  autouse fixture clears the four HA env vars before every test, so no
  host-exported token can enable the telemetry loop in tests (F1); the
  full 227-test suite passes with the fixes, including every test that
  monkeypatches its own HA env values (the fixture runs before the
  test's monkeypatch, so test-level overrides still win).
