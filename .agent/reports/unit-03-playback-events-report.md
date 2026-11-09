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

## Step 2 — wiring + option + e2e

UNIT 03 STEP 2 (wiring + option + scrub): COMPLETE

- files:      backend/app/main.py (modified: _playback_events_enabled
              helper + sink construction in the ha.enabled block),
              backend/tests/test_telemetry_events.py (extended: 7 new
              wiring tests; the 7 S1 pipeline-sink tests untouched),
              backend/tests/test_ha_options.py (appended 1 case),
              backend/tests/conftest.py (SONDUIT_HA_PLAYBACK_EVENTS added
              to _HA_ENV_VARS only)
- commit:     pending (orchestrator)

GO/NO-GO CHECK
  What it was:        the main.py half of the frozen contract — the
                      SONDUIT_HA_PLAYBACK_EVENTS option + a sink over
                      listener.call wired into TelemetryPipeline, observed
                      end-to-end: inject state_changed via MockHA ->
                      fired_events shows enriched sonduit_playback frames.
  Did you run it:     YES
  What you observed:  new-file runs 23 passed 3× consecutively; full suite
                      1156 passed / 3 skipped (baseline 1148/3 + 8 new);
                      ruff check + format clean (106 files).

OBSERVED — actions you took and results you saw (tests)
  - Criterion 1 (e2e): create_app + HAConfig vs MockHAServer; injected
    state_changed (old None, playing spotify://track/abc123 +
    title/artist/album) -> /api/telemetry plays:1 (counter parity) and
    MockHA fired_events grew EXACTLY one frame: type fire_event,
    event_type sonduit_playback, event_data == {kind "play", entity_id
    media_player.tv, provider "spotify", provider_item_id "abc123",
    track_id <row id>, title "Song", artist "Artist Name", album "Album
    Name"} — byte-equal to the just-written tracks row queried from
    app.state.db (payload built FROM the row; dict equality pins the
    absence of a user field, D4). (test_e2e_play_fires_one_playback_event_
    matching_the_row)
  - Criterion 2 (e2e): same content, next transition skip -> frame kinds
    ["play","skip","play"]; the skip frame carries kind "skip" with the
    skipped content's identity + row fields (byte-equal to the row); the
    attribute tick (media_position 0->10, same content) added a delivery
    (media_player_events) and ZERO frames. (test_e2e_skip_fires_kind_skip_
    and_ticks_fire_nothing)
  - Criterion 5 (matrix, one parametrised test drives identical
    play+tick+skip sequences): option "false" => zero sonduit_playback
    frames AND app.state.telemetry._event_sink is None, while the counter
    block == the "true" run byte-for-byte ({events_received 3,
    media_player_events 3, plays 2, skips 1, unresolvable 0, dropped 0,
    errors 0}); "true"/"banana" => the three frames flow; "banana" also
    produced exactly one WARNING from logger app.main naming "banana",
    while "true"/"false" logged nothing. Unset => frames flow (both e2e
    tests run with the conftest-scrubbed env). Tokenless boot (HA_WS_URL
    at a live MockHA, no token) => app.state.telemetry is None,
    app.state.ha_listener is None, connection_count 0, fired_events [].
    (test_option_gates_playback_frames, test_unset_option_and_tokenless_
    boot)
  - Criterion 5 (helper half): _playback_events_enabled over
    {unset (bare call, scrubbed os.environ), {}, "", "true", "TRUE ",
    "false", "False", "banana"} -> True/True/True/True/True/False/False/
    True with exactly one WARNING naming "banana". (test_playback_events_
    _enabled_parses_like_the_other_bool_options)
  - Criterion 7 (gates): backend trio green (above); frontend N/A.
  - Harness control (negative-result discipline): the "false" zero-frame
    result sits in the same parametrised test whose "true"/"banana"
    branches prove the harness sees known-present sonduit_playback frames
    on the identical code path, so the absence claim is about the option,
    not the observation.
  - Settle signals: all frame assertions wait on media_player_events (the
    worker's finally, which runs AFTER the dispatch awaits the sink under
    the bounded wait) or on listener.call having returned (fired_events
    is server-recorded before the result frame arrives), so no sleep-based
    flakiness; the one counter-first wait (plays==1) is followed by an
    explicit frame wait. New-file suite 3x-stable.
  - Options bridge (test_ha_options.py append): options.json
    {"SONDUIT_HA_PLAYBACK_EVENTS": "false"} -> apply_options_file returns
    it and environ["SONDUIT_HA_PLAYBACK_EVENTS"] == "false" (the generic
    name->env mapping pinned for the new key; existing lines untouched).

ASSUMPTIONS
  - listener.call raising HACommandError while disconnected is left to
    propagate into the pipeline's existing swallow (brief: the pipeline
    logs; the sink itself logs nothing). Not exercised directly at the
    wiring layer here (the pipeline-level swallow is pinned by S1's
    raising-sink test).
  - "row is always non-None at the call sites" taken from the frozen
    contract (both no-row paths fire nothing) — the sink dereferences
    row["id"] without a guard, matching the brief's snippet.
  - Seed-vs-feed both fire (D4): the e2e play uses the old_state-None
    seed marker; the skip run feeds live deliveries — frames flow on both.

DEVIATIONS
  - None. main.py diff is the helper + the sink block inside the existing
    if ha.enabled: (U2 bridge wiring untouched, minimal diff); the
    _HA_ENV_VARS scrub list grew one entry (multi-line tuple for
    line-length); test files were appended, S1's 7 tests and all existing
    test_ha_options lines byte-identical. No new dependencies.

GATES
  uv run pytest -q tests/test_telemetry_events.py tests/test_ha_options.py:
    23 passed, 1 warning in 51.23s (3 consecutive runs identical)
  uv run pytest -q:
    1156 passed, 3 skipped, 1 warning in 113.01s (baseline 1148/3 + 8 new;
    warning is the pre-existing fastapi/testclient StarletteDeprecationWarning)
  uv run ruff check .:
    All checks passed!
  uv run ruff format --check .:
    106 files already formatted

UNKNOWN — behaviour you could not explain
  - none

---

STATUS: BUILD COMPLETE (Steps 1–2 landed; gates green; awaiting review)

GO/NO-GO CHECK — every unit-03 Completion Criterion → the OBSERVED entry:
  - Criterion 1 (seeded play ⇒ exactly one sonduit_playback, kind play,
    identity + title/artist/album byte-equal to the row): S2 e2E
    (send_state_changed ⇒ MockHA fired_events, frame vs queried tracks row)
    + S1 sink-call contract tests; counter parity via /api/telemetry.
  - Criterion 2 (skip ⇒ kind skip, ticks add nothing): S2 e2E skip kinds
    [play, skip, play] + S1 tick-observation (zero extra sink calls).
  - Criterion 3 (title-less drop / skip-without-row fire nothing): S1
    dedicated tests (zero sink calls, D5 drop/error logs + errors counter
    preserved).
  - Criterion 4 (sink raise / timeout ⇒ one log each, counters+rows
    byte-identical to control, worker keeps ingesting): S1 raising-sink +
    monkeypatched-timeout hanging-sink tests (projected-row equality +
    counter equality).
  - Criterion 5 (option matrix + no-listener): S2 wiring matrix ("false"
    zero frames + sink None + counter block identical; "true"/unset flow;
    "banana" flow + one WARNING naming the value; tokenless ⇒ no
    pipeline/listener/frames) + helper unit table.
  - Criterion 6 (sink=None ⇒ intent-3 byte-identical): test_pipeline.py
    green UNMODIFIED + S1's never-called-recorder equivalence test.
  - Gates: backend trio below; no frontend/ paths.

NOT VERIFIED — and why
  - Live event arrival in a real HA automation (criterion 8) —
    mock-verified via MockHAServer fired_events only; U5's manual (human)
    smoke checklist covers the real HA side (tests-only device policy).
  - Production HACommandError path when HA wedges mid-fire (worker-safety
    is structural: pipeline bounded wait_for + swallow, S1-pinned with a
    hanging sink; the real HAConnectionError/timeout flavour beyond the
    monkeypatched hang is not observable here).

UNKNOWN — none

GATES (orchestrator's own final verbatim runs)
  uv run pytest -q:              `1156 passed, 3 skipped, 1 warning in 112.53s`
  uv run ruff check .:           `All checks passed!`
  uv run ruff format --check .:  `106 files already formatted`
  Commits: 0c2728d (S1), d710c8e (S2); pushed. frontend quartet N/A.

DEVIATIONS (unit-level, consolidated)
  - _apply_play/_apply_skip gained a positional entity_id (private methods;
    entity_id is in scope in _dispatch; frozen public sink signature
    unaffected).
  - Sink exception propagation: the sink itself logs nothing; HACommandError
    from listener.call propagates into the pipeline's S1 swallow (single
    log site, the pipeline's).
  - Test-side (S1 report): row-projection comparison instead of raw
    byte-equality (now_utc stamps differ across runs); fresh db.query
    instead of a second sqlite handle; settle via the sink's own log line.

---

## Review round 1 — REQUEST_CHANGES → fixed (orchestrator-posted; fixes in 731407d)

Independent reviewer (worktree @ d710c8e, gates re-run green 1159,
test_pipeline.py diff empty, HA fire_event frame docs-mcp-grounded, MockHA
recording non-vacuous, shutdown cancellation-bounded). 13 mutation probes:
10 caught by the existing suite; 3 survived → 1 Major + 2 Minors (+2 Nits):
  - Major (M7): omit-when-NULL branch unpinned (row.get() mutation, which
    emits artist:null, passed the whole suite). Fixed: new e2e seeds blank
    artist/album ⇒ NULL row (anti-vacuous control) ⇒ payload omits the keys
    (dict equality rejects null-valued keys).
  - Minor 2 (M4): post-increment placement claimed but only post-DB-write
    was observable. Fixed: peek sink reads pipeline.plays/skips too.
  - Minor 3 (M13): no-sink log-silence unpinned (guard deletion swallowed a
    TypeError at green gates). Fixed: no-sink test asserts zero ERROR records
    from app.telemetry.pipeline across a real applied play.
  - Nit 4: padded " false " → False (options.json applies values verbatim).
  - Nit 5: sink row annotation widened to the contract's `dict | None` +
    raising non-None guard.
All test-only + one defensive raise; no contract change. Reviewer stated
these closures convert to APPROVE. Gates after fixes: 1157 passed/3 skip,
ruff clean, format 106. STATUS below updated.

## Review round 2 — APPROVE

Closure verified by executed mutations (each round-1 fix's mutation flips
the suite red: null-valued keys / pre-increment fire / guard deletion);
fix-commit scope = tests + defensive raise only; test_pipeline.py still
unmodified; gates 1160 passed / ruff clean / format 106. STATUS: BUILD +
REVIEW COMPLETE (2 rounds: r1 REQUEST_CHANGES closed, r2 APPROVE).
