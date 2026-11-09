---
status: completed
workflow: default
depends_on: [unit-02-play-playlist-service]
discipline: backend
---

# Unit 03: sonduit_playback Events — Fire-and-Forget Sink on the Telemetry Transitions

Intent D4 is normative: playback events are the **same transitions that
drive the counters** (pipeline `_apply_play`/`_apply_skip`,
pipeline.py:177-231), fired **after** the DB write, via a new optional
`event_sink`; failures never touch the worker or the counters (invariants
6/13 pinned here). Option-gated (`SONDUIT_HA_PLAYBACK_EVENTS`, default
`"true"`) through the existing options bridge (invariant 20). No fire
logic in the listener or bridge beyond U1's `call()`.

## Frozen contract

- `TelemetryPipeline.__init__` gains keyword-only
  `event_sink: Callable[[Transition, str, dict[str, Any] | None],
  Awaitable[None]] | None = None`
  (`(transition, entity_id, row)` — `row` is the `tracks` row just
  written/found, the enrichment source; `Transition` from
  `app/telemetry/sessions.py:23`: `kind` "play"|"skip", `provider`,
  `item_id`, `fields`).
- Call sites, exactly two, each **after** the existing counter write:
  `_apply_play` after `update_playback_stats(..., "played")` with the
  inserted row; `_apply_skip` after `update_playback_stats(...,
  "skipped")` with the found row. A title-less dropped play (fields
  `None`) and a skip with no track row (the errors case, pipeline.py:
  224-233) fire **nothing** — no row, no event. Sink exceptions are
  caught + logged inside the pipeline (same swallow discipline as
  `_safe_call`); the worker loop, `plays`/`skips`/`errors` counters are
  **untouched** by the sink's existence or failure.
- Sink payload (`PLAYBACK_EVENT` from `app/ha/events.py`, U1), fired as
  one `fire_event` via `listener.call`:
  `{kind, entity_id, provider, provider_item_id, track_id?, title?,
  artist?, album?}` — `kind` from `transition.kind`;
  `provider_item_id = transition.item_id`; `track_id = row["id"]`;
  title/artist/album from the row when present. **No user field** (D4:
  telemetry is user-less by design; the field is omitted, not guessed).
- Event firing is **best-effort with a bounded wait**:
  `await asyncio.wait_for(listener.call(...), timeout=<5 s, module
  const>)` — a wedged HA connection must not stall the single worker
  indefinitely (timeout → log + continue, counters intact). Both feed
  and seed transitions fire (D4 symmetry — reconnect re-announces a
  still-playing item; automations key on `time_fired`).
- Option: `SONDUIT_HA_PLAYBACK_EVENTS` — parsed like the existing
  boolean-ish options in `app/ha_options.py`'s consumers (values `"true"`/
  `"false"`, default `"true"`; read in `main.py` at pipeline
  construction; anything unparseable → default + log). Sink wired **only**
  when enabled and the listener exists; disabled ⇒ zero `fire_event`
  frames of `sonduit_playback` (MockHA observation is the criterion).
- `backend/tests/conftest.py`: add `SONDUIT_HA_PLAYBACK_EVENTS` to the
  HA env-scrub fixture (same leak-class pattern as `_ha_env_scrubbed`).

## Scope

- `backend/app/telemetry/pipeline.py` (constructor param + two call sites
  + swallow)
- `backend/app/main.py` (option read + sink construction passing the
  listener; no listener ⇒ no sink)
- Tests: `backend/tests/test_telemetry_events.py` (new);
  `test_pipeline.py` extension (sink absent = today's behaviour,
  byte-identical counters); `test_ha_options.py` extension (new key);
  conftest scrub

## Build steps

(one fresh sub-agent session per step; gates after each)

- **Step 1 — pipeline sink** (`pipeline.py`, `test_telemetry_events.py`):
  both call sites, no-fire on the two no-row paths, swallow + counter
  invariance (sink raising, sink hanging past the timeout — monkeypatched
  short), payload shape from seeded rows.
- **Step 2 — wiring + option + scrub** (`main.py`, option + conftest):
  enabled/disabled/unparseable option × listener present/absent matrix;
  end-to-end: inject `state_changed` (MockHA `send_state_changed`) →
  MockHA `fired_events` shows one `sonduit_playback` with enriched data;
  skip transition yields `kind: "skip"`.

## Completion Criteria

- [ ] Seeded play transition ⇒ exactly one `fire_event` of
      `sonduit_playback` with `kind: "play"`, the entity_id, provider,
      provider_item_id, `track_id` == the seeded row's id, and
      title/artist/album byte-equal to the row (tests; D4, invariant 23).
- [ ] Skip of the same content ⇒ `kind: "skip"`, same identity fields;
      attribute ticks within the run fire nothing extra (counter-parity
      observation) (tests).
- [ ] Title-less play (dropped) and skip-without-row fire **nothing** and
      keep the existing log/counter behaviour (tests; the pipeline's
      title-less-drop (lazy-indexing-telemetry D5) preserved).
- [ ] Sink raising, and sink exceeding the (monkeypatched) timeout ⇒ one
      log line each; `plays`/`skips`/`errors` and the `tracks` rows are
      byte-identical to the sink-less control run; the worker keeps
      ingesting (tests; invariants 6/13).
- [ ] `SONDUIT_HA_PLAYBACK_EVENTS="false"` ⇒ zero playback frames;
      `"true"`/unset ⇒ frames flow; garbage value ⇒ default + log; no
      listener ⇒ no sink, zero frames (wiring matrix) (tests; invariant
      20).
- [ ] `event_sink=None` (existing call sites) ⇒ pipeline byte-identical
      to intent-3 behaviour — `test_telemetry_pipeline.py` green
      unmodified except the explicit no-sink additions (regression).
- [ ] Gates: backend trio; frontend untouched (N/A).
- [ ] NOT VERIFIED: live event arrival in a real HA automation (U5's
      manual smoke list).
