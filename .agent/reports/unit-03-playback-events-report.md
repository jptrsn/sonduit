# Unit 03 (playback-events) — report

## Step 1 — pipeline sink

UNIT 03 STEP 1 (pipeline sink): COMPLETE

- files:      backend/app/telemetry/pipeline.py (modified),
              backend/tests/test_telemetry_events.py (NEW, 7 tests)
- commit:     pending (orchestrator)

GO/NO-GO CHECK
  What it was:        the pipeline half of the frozen contract observed at
                      pipeline level — sink fired exactly at the two
                      post-write/post-increment points, silent on the two
                      no-row paths, swallowed + bounded, counters/rows
                      untouched; test_pipeline.py green UNMODIFIED.
  Did you run it:     YES
  What you observed:  7/7 new tests green; test_pipeline.py 14 passed
                      unmodified; full suite 1148 passed / 3 skipped
                      (baseline 1141 + 7 new); ruff check + format clean.

OBSERVED — actions you took and results you saw (tests)
  - test_play_fires_sink_once_with_transition_entity_and_row: seeded
    bootstrap play (make_state playing spotify://track/abc123) → recording
    sink got EXACTLY one (transition, entity_id, row) tuple: kind "play",
    provider "spotify", item_id "abc123", entity_id "media_player.tv", row
    title/artist/album/provider_item_id byte-equal to the seed (criterion 1
    pipeline half).
  - test_skip_fires_once_with_kind_skip_and_ticks_fire_nothing: early
    content change → call sequence exactly ["play","skip","play"], the skip
    carrying kind "skip" with the same (provider, item_id) identity and the
    skipped row; 5 attribute-tick deliveries (position/volume churn) added
    ZERO sink calls (counter-parity observation; criterion 2 pipeline half).
  - test_no_row_paths_fire_nothing_and_keep_log_and_counter_behaviour:
    title-less play → sink calls == [] and the D5 "no usable media_title"
    WARNING still logged; skip-without-row → sink calls stay [], errors==1
    with the "no track row" WARNING; full 7-key counters block asserted
    byte-equal (criterion 3).
  - test_sink_raising_logs_once_and_leaves_counters_and_rows_untouched:
    control run (no event_sink kwarg, disjoint content, same DB) then the
    same scenario with a sink raising RuntimeError → exactly ONE ERROR log
    line per failed call (caplog, 3 then 4), counters dict == control,
    projected rows == control, worker kept ingesting (plays 3 after the
    failures) (criterion 4).
  - test_sink_timeout_logs_once_and_leaves_counters_and_rows_untouched:
    monkeypatched _EVENT_SINK_TIMEOUT_SECONDS=0.05, sink awaits
    asyncio.sleep(10) → scenario completed, exactly one timeout ERROR per
    call (wait_for raises TimeoutError, caught by the same swallow),
    counters + projected rows == control, worker kept ingesting
    (criterion 4).
  - test_sink_absent_behaves_identically_to_a_never_called_sink: zero-
    transition stream (unresolvable radio, tick, idle, title-less drop,
    skip-without-row) run twice on one DB — pipeline without the kwarg vs
    pipeline with a recording sink → recorder never called, counters equal,
    rows equal (both []) (criterion 6 addition; test_pipeline.py itself
    untouched and green).
  - test_sink_observes_stat_write_already_applied: sink does a fresh
    db.query of play_count/skip_count on row["id"] inside the call →
    observed sequence [("play",1,0), ("skip",1,1), ("play",1,0)] — the
    increment is committed and visible BEFORE the sink runs (frozen
    contract "after the DB write").
  - Stress: new file run 5× consecutively → 7 passed each time (the two
    failure tests wait on their own log line as the settle signal, since
    the counter moves before the bounded sink wait — fixed a race found on
    first run, see DEVIATIONS).

NOT VERIFIED — implemented but not exercised, and why
  - The fired frame (fire_event of PLAYBACK_EVENT via listener.call) and
    the SONDUIT_HA_PLAYBACK_EVENTS option/main.py wiring — step 2's scope
    by the unit's build-step split; this step only invokes the injected
    sink.
  - Live event arrival in a real HA automation — U5's manual (human)
    smoke list per the tests-only device policy.

DEVIATIONS — anything not done as the unit specified
  - Ordering-pin test: the brief suggested the sink reads "via a side
    connection"; used a fresh db.query on the shared Database instead
    (invariant 17 keeps one connection; a post-commit read on it observes
    the write — same ordering proof without a second sqlite handle).
  - Sink-failure control comparison (raising + timeout tests): ran the
    control on the SAME temp DB over disjoint track content and compared
    counters + a stable row projection (content/counter columns + stamp
    presence, excluding id/date_added/last_played/last_skipped) —
    now_utc() stamps differ between runs by construction, so full-dict
    byte comparison across two runs is impossible; a moved counter or
    content column cannot pass the projection.
  - First run of the timeout test raced (predicate on plays==3 observed
    before the 4th timeout log, since plays += 1 precedes the bounded
    wait): both failure tests now wait for their own log line as the
    settle signal. Test adjustment only; pipeline code unchanged by it.
  - None otherwise: constructor signature, constant name/value
    (_EVENT_SINK_TIMEOUT_SECONDS = 5.0), the two call-site positions
    (after stats write + counter increment), entity_id threading, and the
    single-helper swallow discipline (logger.exception, one line per
    failure, TimeoutError caught by the same except Exception) follow the
    frozen contract verbatim. No new dependencies. test_pipeline.py and
    every other file untouched.

GATES
  uv run pytest -q tests/test_telemetry_events.py:
    7 passed, 1 warning in 0.56s
  uv run pytest -q tests/test_pipeline.py (unmodified):
    14 passed, 1 warning in 0.40s
  uv run pytest -q:
    1148 passed, 3 skipped, 1 warning in 61.90s (0:01:01)
    (baseline 1141/3 + the 7 new; warning is the pre-existing
    fastapi/testclient StarletteDeprecationWarning, present in every
    suite run incl. the baseline)
  uv run ruff check .:
    All checks passed!
  uv run ruff format --check .:
    106 files already formatted

UNKNOWN — behaviour you could not explain
  - none
