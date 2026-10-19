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
