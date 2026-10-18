# Phase report — unit-02-playback-sessions

## Step 1 — MA URI + state-field resolution

Status: STEP VERIFIED (gates green, committed + pushed, tree clean).

Files created/modified:
- created `backend/app/telemetry/__init__.py` (module docstring + re-exports of
  `MARef`, `parse_ma_uri`, `track_fields_from_state`; `sessions.py` exports to be
  added in step 2)
- created `backend/app/telemetry/resolve.py` (`MARef` frozen dataclass;
  `parse_ma_uri`; `track_fields_from_state`)
- created `backend/tests/test_resolve.py` (33 table-driven tests, criteria 1–2)
- modified: none (no earlier-unit files touched)

OBSERVED — actions taken and results seen (unit-02 completion criteria in
parentheses):
- Ran `tests/test_resolve.py::test_parse_ma_uri_accepts` (4 rows:
  `spotify://track/abc123`, instance-id provider `spotify--s://track/xyz`,
  `local://track/track-001`, non-track media type `tidal://album/999`) → all
  parsed to the exact `MARef(provider, media_type, item_id)`, no valid shape
  rejected (criterion 1, accept side).
- Ran `tests/test_resolve.py::test_parse_ma_uri_rejects` (14 rows: all 7 Scope
  shapes `http://a/b/c`, `media-source://x`, `party`, `now_playing/p1`,
  `spotify://track`, `://track/x`, `spotify://track/x/extra`, plus
  empty-segment `spotify://track/` / `spotify:///x`, single-colon
  `spotify:track/x`, double-scheme `a://b://c`, `""`, `None`, non-string `42`)
  → all returned `None` (criterion 1, reject side).
- Ran `test_full_attributes_produce_complete_track_fields` (state built with
  unit-01's `make_state`, full attribute set incl. extras) → result exactly
  `{"title", "artist", "album", "duration": 214, "artwork_url"}`, key set ⊆
  `TRACK_FIELDS` (criterion 2, "full attributes → complete dict").
- Ran `test_full_fields_pass_repository_validation` → repo's own
  `_validate_track_fields("spotify", "abc123", fields)` accepted the mapped
  dict without raising (criterion 2, "no other keys (the repo validates
  against TRACK_FIELDS)").
- Ran `test_missing_or_blank_media_title_returns_none` (rows `None`, `""`,
  `"   "`) → whole result `None` in all three (criterion 2, "missing
  media_title → None").
- Ran `test_relative_or_empty_entity_picture_omitted` (rows `/local/cover.jpg`,
  `/api/media_source/abc`, `""`) → `artwork_url` absent, title still mapped;
  the full-attributes row keeps `artwork_url` only for the absolute
  `https://` picture (criterion 2, "relative/non-URL entity_picture omitted").
- Ran `test_unknown_attributes_are_ignored` → `media_content_id`,
  `media_content_type`, `media_position`, `friendly_name`, `volume_level` all
  absent from the result (criterion 2, "unknown/extra attributes ignored").
- Ran `test_missing_optional_attributes_omitted` (4 rows) → absent
  `media_artist`/`media_album_name`/`media_duration`/`entity_picture` omits
  the mapped key, title still present (criterion 2).
- Ran `test_media_duration_is_coerced_to_int` → `media_duration=214.0` maps to
  `duration: 214` (criterion 2, "int seconds").
- Ran full suite `uv run pytest -q` → 159 passed (33 new), no regressions in
  unit-01's HA listener/config tests.

ASSUMPTIONS:
1. `parse_ma_uri` is shape-only: it accepts any well-formed
   `<provider>://<media_type>/<item_id>` (test row `tidal://album/999` pins
   this). D2's "only `media_type == 'track'` is indexable" is applied
   downstream by the session tracker (step 2) — its skip rule requires
   "unresolvable" to mean "not a track row", and the unit Scope defines
   acceptance purely by the three-segment shape.
2. "Non-empty segments" read literally (no strip); exactly one `://`
   separator (`a://b://c` rejected); non-string input (`None`, `42`) → `None`.
3. Blank (whitespace-only) `media_artist`/`media_album_name` are omitted,
   mirroring title's None/blank treatment (the DB would otherwise store
   empty strings); values are stored raw, not stripped. Non-numeric
   `media_duration` omitted; numeric `media_duration` coerced to `int`.
4. "Complete TRACK_FIELDS dict" (criterion 2) = the 5 derivable keys
   {title, artist, album, duration, artwork_url}; `mb_*` fields are never
   derived from events (D5: "MB ids stay NULL").

DEVIATIONS: none — no earlier-unit files touched, no spec changes.

invariants.md / blockers.md: unchanged by this step. (The shape-only-parser
boundary is pinned in `resolve.py`'s docstring + this report's ASSUMPTIONS 1;
D3/D4 session semantics + the resolution contract are the natural invariant
candidates for unit completion, not step 1.)

GATES (verbatim tails):
- `uv run pytest -q`: `159 passed, 1 warning in 11.98s` (the 1 warning is the
  pre-existing StarletteDeprecationWarning from fastapi.testclient, present on
  main)
- `uv run ruff check .`: `All checks passed!`
- `uv run ruff format --check .`: `45 files already formatted`

Commit: `d04fd92` (pushed to
`origin/ai-dlc/lazy-indexing-telemetry/unit-02-playback-sessions`).

## Step 2 — Session tracker: session model

Status: STEP VERIFIED (gates green, committed + pushed, tree clean).

Files created/modified:
- created `backend/app/telemetry/sessions.py` (`Transition` frozen
  dataclass; `SessionTracker` with `seed`/`feed`/`reset` implementing the
  FULL normative semantics — session model, D3 skip rule, D4 dedup,
  stop/unavailable-no-skip; `ACTIVE_STATES`/`SESSION_BREAK_STATES`)
- created `backend/tests/test_sessions_core.py` (19 tests, criteria
  3, 4, 7, 8, 9 + the radio-skip / no-title-free play pins)
- modified `backend/app/telemetry/__init__.py` (exports `SessionTracker`,
  `Transition`; docstring no longer "will live in sessions.py")
- modified: nothing else (`resolve.py` unchanged — this step required no
  refactor; `app/ha/`, `app/main.py`, DB untouched per Scope)

OBSERVED — actions taken and results seen (unit-02 completion criteria in
parentheses):
- Ran `test_seed_active_resolvable_emits_exactly_one_play` +
  `test_seed_buffering_counts_as_active` (seed `spotify://track/abc123` in
  `playing` and `buffering` with full attributes) → exactly one `play`
  each, with `provider="spotify"`, `item_id="abc123"` and the complete
  `TRACK_FIELDS` dict (criterion 3, "active resolvable state → exactly
  one play").
- Ran `test_seed_paused_emits_nothing` → `[]` (criterion 3, "paused seed
  → none").
- Ran `test_seed_unresolvable_emits_nothing` (5 rows: `party`,
  `now_playing/p1`, non-track URI `http://radio.example.com/live`, album
  URI `tidal://album/999`, absent `media_content_id`) → all `[]`
  (criterion 3, "unresolvable seed → none").
- Ran `test_double_seed_same_entity_content_emits_still_one_play` (second
  seed same entity/content with `media_position=10`) → first seed one
  play, second seed `[]` (criterion 3, "double seed → still one").
- Ran `test_dedup_attribute_ticks_emit_exactly_one_play` (12 feed events,
  same content: position ticks 0→50, play→buffering→play, a
  `volume_level` change, pause→resume) → exactly one `play` total, zero
  skips (criterion 4, "N ≥ 10 ticks → exactly one play"; N = 12).
- Ran `test_same_uri_after_gap_counts_fresh_play` (parametrized `idle` /
  `off`: seed A → gap state → A again) → the resume feed emits a fresh
  `play` (criterion 7, "same URI after an idle gap → second play").
- Ran `test_same_uri_refired_without_gap_emits_nothing` (identical
  `playing` A state re-fired, the repeat-one shape of intent D4) → `[]`
  (criterion 7, "same URI re-fired without a gap → no second play").
- Ran `test_unavailable_mid_session_ends_session_without_transition`
  (seed A → `unavailable` → A again) → `unavailable` event returns `[]`
  and the resume emits a fresh `play` (criterion 7, "`unavailable`
  mid-session → no transition but the session ends").
- Ran `test_single_interrupting_event_yields_skip_then_play` (seed A; one
  feed event, old A `media_position=10`/`media_duration=200` → new B) →
  the single call returned `[skip(spotify/abc123, fields=None),
  play(spotify/def456, full fields)]` in that order (criterion 8).
- Ran `test_exit_to_unresolvable_radio_is_skip_without_play` (seed A;
  early content change to the non-track radio URI) → `[skip(A)]` only —
  no `play` for the radio (normative bullets "unresolvable content never
  yields a play" / "resolvable → radio = skip"; pins D2's track-only
  filter being applied in the tracker per step-1 ASSUMPTIONS 1).
- Ran `test_seed_unresolvable_then_content_change_emits_no_skip` (seed
  radio; early change to track B) → `["play"]` only — a session with no
  counted play never skips (skip rule's "only if its play was counted").
- Ran `test_reset_allows_fresh_play_of_same_content` (seed A → `reset()`
  → feed A again) → fresh `play` after reset (criterion 9, "after
  `reset()`, the next active event emits a fresh `play`").
- Ran `test_reset_clears_skip_eligibility` (seed A → `reset()` → feed an
  early A→B change) → `["play"]` only, no skip (criterion 9, "`reset()`
  clears state").
- Ran full suite `uv run pytest -q` → 178 passed (19 new), no
  regressions in unit-01 or step-1 tests.

ASSUMPTIONS:
1. "Resolvable" = `parse_ma_uri` returns a ref AND `media_type ==
   "track"` — intent D2's track-only filter is applied by the tracker
   (step 1's parser is shape-only by design; its ASSUMPTIONS 1 assigned
   this to step 2). Test rows pin both rejections: `tidal://album/999`
   (parses, non-track) and `party`/`now_playing/p1` (don't parse).
2. A session is established on the first seed/event presenting a
   non-empty `media_content_id` for the entity, even when that state is
   non-active (`paused`) or unresolvable — so "play = first event (or
   seed) in which the entity is active with a resolvable track" works
   uniformly, and a paused/unresolvable seed can later yield at most one
   play / one skip. Re-seeding the same (entity, content) emits nothing
   and leaves `play_counted` untouched.
3. `seed` with a different pre-existing content ends that session without
   a skip ("never emit skip on seeding").
4. A play for a resolvable track whose state lacks a usable
   `media_title` is still emitted and counted (`fields=None`); dropping
   the no-title play is the pipeline's job (D5), not the tracker's.
5. Position rule: non-numeric `media_position`/`media_duration` are
   treated as absent; `media_duration <= 0` is treated as absent (the
   ratio is undefined → falls back to `pos < 30`); `old_state is None` →
   no position data → no skip.
6. `feed` consumes `old_state` only for the position rule; session
   continuity is the tracker's internal per-entity state (Scope defines
   the tracker as the state machine; the stream is assumed consistent —
   the listener is single-writer, invariant 21).
7. `idle`/`off`/`unavailable` (or a malformed new_state lacking a `state`
   string) end the session without a skip and take precedence over a
   simultaneous content change in the same event ("stop is not a skip").

DEVIATIONS: none — no spec-required refactor of `resolve.py`; no changes
to `app/ha/`, `app/main.py`, or the DB.

invariants.md / blockers.md: unchanged by this step. (The D3/D4
session semantics + the D2 track-only resolution boundary are the
invariant candidates at unit completion — same call as the step-1
report; the exhaustive skip matrix of criterion 5 is step 3's
verification surface.)

GATES (verbatim tails):
- `uv run pytest -q`: `178 passed, 1 warning in 11.80s` (the 1 warning is
  the pre-existing StarletteDeprecationWarning from fastapi.testclient,
  present on main)
- `uv run ruff check .`: `All checks passed!`
- `uv run ruff format --check .`: `47 files already formatted`

Commit: `25132c5` (pushed to
`origin/ai-dlc/lazy-indexing-telemetry/unit-02-playback-sessions`).

## Step 3 — Skip-rule matrix (exhaustive)

Status: STEP VERIFIED (gates green, committed + pushed, tree clean).

Files created/modified:
- created `backend/tests/test_sessions_skip.py` (27-row table-driven
  matrix — every row a raw event stream replayed on a fresh
  `SessionTracker`; 22 rows for criterion 5, 5 rows for criterion 6)
- modified: none. `sessions.py` required NO fix — every matrix row
  passed against the step-2 implementation unchanged (see DEVIATIONS).

OBSERVED — actions taken and results seen (unit-02 completion criteria in
parentheses). Every expected sequence includes the seed's own play
(`SEED_A` is an active resolvable state), so each row pins the whole
stream:
- Ran `test_skip_rule_matrix[early-exit-under-50pct-skip-plus-play]`
  (seed A; one feed event, old A `media_position=10`/`media_duration=200`
  → new B) → `[play(A), skip(A), play(B)]` (criterion 5, "early exit
  (< 50 %) → skip + play(new)").
- Ran `[late-exit-over-50pct-play-only]` (old A `pos=150`/`dur=200` → B)
  → `[play(A), play(B)]` (criterion 5, "late exit (≥ 50 %) → play(new)
  only").
- Ran `[no-duration-pos-under-30-skip]` (old A `pos=20`, no
  `media_duration` → B) → `[play(A), skip(A), play(B)]` (criterion 5,
  "dur absent with pos < 30 → skip").
- Ran `[no-duration-pos-over-30-no-skip]` (old A `pos=60`, no duration →
  B) → `[play(A), play(B)]` (criterion 5, "dur absent with pos ≥ 30 → no
  skip").
- Ran `[no-position-no-skip]` (old A `dur=200`, no `media_position` → B)
  → `[play(A), play(B)]` (criterion 5, "pos absent → no skip").
- Ran `[early-exit-to-unresolvable-radio-skip-only]` (old A `pos=10`/
  `dur=200` → radio URI, non-track) → `[play(A), skip(A)]` — skip without
  a play for the radio (criterion 5, "exit to an unresolvable item (radio)
  early → skip").
- Ran `[exit-after-pause-early-skip]` (seed A; pause event at
  `pos=10`; feed old A *paused* `pos=10`/`dur=200` → B) → `[play(A),
  skip(A), play(B)]` (criterion 5, "exit after pause (play was counted,
  position early) → skip").
- Ran `[exactly-50pct-no-skip]` (old A `pos=100`/`dur=200` → B) →
  `[play(A), play(B)]` (boundary: the ratio comparison is strict `<`, so
  exactly 50 % is a late exit).
- Ran `[just-under-50pct-skip]` (`pos=99`/`dur=200` → B) → skip emitted
  (boundary pin).
- Ran `[zero-position-skip]` (`pos=0`/`dur=200` → B) → skip emitted.
- Ran `[no-duration-pos-exactly-30-no-skip]` (`pos=30`, no duration → B)
  → no skip (boundary: `pos < 30` is strict).
- Ran `[no-duration-pos-just-under-30-skip]` (`pos=29`, no duration → B)
  → skip emitted (boundary pin).
- Ran `[no-position-no-duration-no-skip]` (old A with neither
  `media_position` nor `media_duration` → B) → `[play(A), play(B)]`
  (undercount over wrong skips, D3's WHY).
- Ran `[non-numeric-position-taken-as-absent-no-skip]` (`pos="10"`
  string, `dur=200` → B) → no skip (pins step-2 ASSUMPTIONS 5).
- Ran `[non-numeric-duration-falls-back-to-30s-skip]` (`pos=20`,
  `dur="200"` string → B) → skip (pins step-2 ASSUMPTIONS 5: non-numeric
  duration is absent → `pos < 30` fallback).
- Ran `[zero-duration-falls-back-under-30-skip]` (`pos=10`, `dur=0` → B)
  → skip (pins step-2 ASSUMPTIONS 5: `dur <= 0` is absent).
- Ran `[zero-duration-falls-back-over-30-no-skip]` (`pos=45`, `dur=0` →
  B) → no skip (pins step-2 ASSUMPTIONS 5).
- Ran `[play-never-counted-no-skip]` (seed A while *paused* — session
  exists, play never counted; early exit → B) → `[play(B)]` only (skip
  rule's "only if its play was counted").
- Ran `[unresolvable-session-never-skips]` (seed radio; old radio
  `pos=10`/`dur=200` → B) → `[play(B)]` only — position data present but
  the gate is the counted play, not the data (normative "skip … for the
  session's track, only if its play was counted").
- Ran `[change-to-paused-new-content-skip-only-then-play]` (old A
  `pos=10`/`dur=200` → B *paused*; then B paused → B playing) →
  `[play(A), skip(A), play(B)]` — the skip decision is independent of the
  new state's activity, and B's play waits for its first active moment.
- Ran `[unresolvable-to-unresolvable-no-transition]` (radio session via
  feed; radio → different radio URI, early position) → `[]` (no counted
  play, no resolvable new content).
- Ran `[skip-at-most-one-per-session]` (old A `pos=10`/`dur=200` → B;
  then a B position tick) → `[play(A), skip(A), play(B)]` — the tick
  re-emits nothing (skip max one per session).
- Ran `[stop-content-cleared-no-skip]` (old A `pos=10`/`dur=200` → state
  with `media_content_id` absent) → `[play(A)]` and nothing after
  (criterion 6, "active → content cleared → no skip").
- Ran `[stop-content-cleared-empty-string-no-skip]` (→
  `media_content_id=""`) → no skip (criterion 6; "cleared" covers empty
  as well as absent).
- Ran `[stop-to-off-no-skip]` (old A early → `off`) → no skip (criterion
  6, "active → off → no skip").
- Ran `[stop-to-idle-no-skip]` (old A early → `idle`) → no skip
  (normative stop semantics name `idle`/`off`; criterion 6 names `off`).
- Ran `[stop-to-off-with-content-change-no-skip]` (old A `pos=10`/
  `dur=200` → `off` carrying `media_content_id` = B) → no skip (pins
  step-2 ASSUMPTIONS 7: a break state takes precedence over a
  simultaneous content change).
- Ran full suite `uv run pytest -q` → 205 passed (27 new), no
  regressions in unit-01 or step-1/step-2 tests.

Note (test-side correction, not a code finding): the first matrix run
failed 24/27 rows because the expected sequences omitted the seed's own
`play` (I asserted only the interrupting event's output). The
implementation was right, the expectations were incomplete — corrected
the test expectations, re-ran, 27/27 green. No `sessions.py` change was
ever required.

sessions.py fix: none (no matrix row proved a deviation).

ASSUMPTIONS:
1. "Exhaustive" = the 7 criterion-5 rows + boundary pins for the strict
   comparisons (ratio exactly 0.5, ratio just under, `pos` exactly 30 /
   29, `pos` 0) + missing/malformed-data rows (both absent, non-numeric
   pos/dur, `dur` 0) + the "only if its play was counted" gate (paused
   start, unresolvable session) + new-state independence (exit to paused
   B; unresolvable→unresolvable) + at-most-one-per-session. Each row is a
   raw event stream; expected sequences assert the whole stream
   (including seed transitions), so "no skip" rows pin "nothing after the
   play", not "no skip among other noise".
2. Criterion 6 names `off`; the normative stop semantics name
   `idle`/`off`, so the stop block pins both (`stop-to-idle-no-skip`)
   plus the `off`-with-content-change precedence row (step-2 ASSUMPTIONS
   7).
3. The data-shape rows pin step 2's ASSUMPTIONS 5 as contract, per the
   step's instruction ("the matrix must test the actual contract,
   including those interpretations").
4. The step text names `overnight-ledger-lazy-indexing-telemetry.md`; the
   ledger this run has actually used (all U2 S1/S2 entries) is
   `overnight-ledger-lazy-indexing.md`. Appended the Step-3 ledger entry
   there to keep a single ledger — the named file does not exist.

DEVIATIONS: none — no `sessions.py` change (the matrix exposed no bug),
no `resolve.py`/`app/ha/`/`app/main.py`/DB touch, no spec change.

invariants.md / blockers.md: unchanged by this step — same call as steps
1–2. The exhaustive matrix confirms (does not alter) the D3/D4
session-semantics promotion candidate: with criteria 1–9 now all pinned
by tests, the orchestrator should promote the D3/D4 semantics (skip rule
incl. the strict comparisons and stop-precedence, one play per session,
D2 track-only resolution boundary) when finalizing unit completion.

GATES (verbatim tails):
- `uv run pytest -q`: `205 passed, 1 warning in 12.15s` (the 1 warning is
  the pre-existing StarletteDeprecationWarning from fastapi.testclient,
  present on main)
- `uv run ruff check .`: `All checks passed!`
- `uv run ruff format --check .`: `48 files already formatted`

Commit: `1396717` (pushed to
`origin/ai-dlc/lazy-indexing-telemetry/unit-02-playback-sessions`).

---

UNIT 02 (playback-sessions): COMPLETE

(Finalized by the orchestrator from the step sections above; the step
sections are the evidence, this section is the consolidated mandatory
fields.)

GO/NO-GO CHECK (each completion criterion → the OBSERVED evidence that
covers it):
- Criterion 1 (parse_ma_uri accept/reject): GO — Step 1: 4 accept rows →
  exact `MARef(provider, media_type, item_id)`; 14 reject rows (all 7 Scope
  shapes + empty segments, single colon, double scheme, `""`, `None`,
  `42`) → `None`.
- Criterion 2 (track_fields_from_state): GO — Step 1: full attributes →
  exactly {title, artist, album, duration, artwork_url} and the repo's own
  `_validate_track_fields` accepts the dict; `media_title` None/`""`/blank →
  whole result `None`; relative/empty `entity_picture` omitted, absolute
  https kept; unknown/extra attributes ignored; missing optional attributes
  omit their key; `media_duration` coerced to int.
- Criterion 3 (seed): GO — Step 2: `playing` and `buffering` active
  resolvable seed → exactly one `play` with full fields; `paused` seed →
  none; 5 unresolvable seed rows → none; double seed → still one.
- Criterion 4 (dedup, N ≥ 10): GO — Step 2: 12-event stream (position
  ticks, play→buffering→play, volume change, pause→resume, same content) →
  exactly one `play` total, zero skips.
- Criterion 5 (skip rule matrix): GO — Step 3: 22-row matrix, all 7
  required rows + boundary pins (ratio exactly 0.5 no-skip, 99/200 skip,
  pos 0 skip, pos exactly 30 no-skip / 29 skip) + missing/malformed-data
  rows + counted-play gate rows + new-state independence + at-most-one-per
  session; every row passed against the Step-2 implementation unchanged.
- Criterion 6 (stop semantics): GO — Step 3: 5 stop rows (content absent,
  content `""`, → `off`, → `idle`, → `off` with a content change) → no skip
  in any; the break state takes precedence over a simultaneous content
  change.
- Criterion 7 (session lifecycle): GO — Step 2: same URI after `idle`/`off`
  gap → fresh `play`; identical state re-fired without a gap → nothing;
  `unavailable` mid-session → no transition, session ends, resume → fresh
  `play`.
- Criterion 8 (feed ordering): GO — Step 2: a single interrupting event
  returned `[skip(A, fields=None), play(B, full fields)]` in that order.
- Criterion 9 (reset): GO — Step 2: seed A → `reset()` → feed A → fresh
  `play`; seed A → `reset()` → early A→B change → `play` only, no skip.
- Criterion 10 (quality gates): GO — orchestrator's final runs, GATES
  below (205 passed / 126 baseline before this unit → +79 new tests).

OBSERVED — see the three step sections above (each entry cites the
criterion it covers; 33 + 19 + 27 = 79 new tests, full suite 205 passed).

NOT VERIFIED — implemented but not exercised, and why:
- Nothing of this unit requires a container: the tracker is pure logic and
  every criterion is observed through the pytest suite (in-test event
  streams; unit-01's mock HA state builder for the state shapes). No
  docker build / compose check is part of this unit's criteria.
- The tracker is deliberately NOT wired into `app/main.py` / the HA
  listener (unit Scope: "No changes to `app/ha/`, `app/main.py`, or the DB
  in this unit"); that wiring is unit 03's scope, so "listener event →
  DB write" is not exercised here by design.

DEVIATIONS — anything not done as the unit specified:
- none (consolidated from all three steps: `resolve.py` untouched by steps
  2–3, no earlier-unit files touched, no spec changes).

GATES (orchestrator's own final runs at head `aa9df4c`, verbatim tails):
  uv run pytest -q:            205 passed, 1 warning in 11.84s
  uv run ruff check .:         All checks passed!
  uv run ruff format --check .: 48 files already formatted
(the 1 warning is the pre-existing StarletteDeprecationWarning from
fastapi.testclient, present on main before this unit)

ASSUMPTIONS (consolidated from the step sections):
1. `parse_ma_uri` is shape-only: any well-formed
   `<provider>://<media_type>/<item_id>` parses (S1-A1).
2. Intent D2's track-only filter is applied by the tracker: "resolvable" =
   parses AND `media_type == "track"` (S1-A1, S2-A1).
3. "Non-empty segments" read literally (no strip); exactly one `://`;
   non-string input → `None` (S1-A2).
4. Blank (whitespace-only) `media_artist`/`media_album_name` omitted,
   mirroring title; values stored raw; non-numeric `media_duration`
   omitted, numeric coerced to `int` (S1-A3).
5. "Complete TRACK_FIELDS dict" = the 5 derivable keys; `mb_*` never
   derived from events (D5) (S1-A4).
6. A session is established on the first seed/event presenting a non-empty
   `media_content_id` for the entity, even when non-active or unresolvable;
   re-seeding the same (entity, content) emits nothing and leaves
   `play_counted` untouched (S2-A2).
7. `seed` with different pre-existing content ends that session without a
   skip (S2-A3).
8. A resolvable track with no usable `media_title` still yields a counted
   `play` (`fields=None`); dropping no-title plays is the pipeline's D5 job
   (unit 03), not the tracker's (S2-A4).
9. Position rule: non-numeric `media_position`/`media_duration` treated as
   absent; `media_duration <= 0` treated as absent (ratio undefined →
   `pos < 30` fallback); `old_state is None` → no skip (S2-A5; pinned as
   contract by S3's data-shape rows).
10. `feed` consumes `old_state` only for the position rule; session
    continuity is the tracker's internal per-entity state (stream assumed
    consistent — the listener is single-writer, invariant 21) (S2-A6).
11. `idle`/`off`/`unavailable` (or a malformed new_state lacking a `state`
    string) end the session without a skip, taking precedence over a
    simultaneous content change (S2-A7; pinned by S3's stop rows).
12. Criterion 6 names `off`; the normative stop semantics name
    `idle`/`off` — both pinned (S3-A2).

UNKNOWN — behaviour I could not explain:
- none.

BLOCKERS:
- none. (Step 3's first matrix run failed 24/27 on the subagent's own
  incomplete expectations — omitted the seed's own `play`; corrected the
  test, not the code. Recorded in Step 3's section; no finding.)

## Review round 1
- Reviewer: independent subagent (agentic-code-review skill, worktree at PR
  head `485892e`); full report posted as PR #7 comment. Verdict: APPROVE
  (1 minor, 1 nit — no blocker/major).
- FINDING 1 (minor): report's step-2 line claimed "no-title-free play pins"
  but no test exercised a title-less resolvable track — ASSUMPTION 8 was
  documented, not pinned. FIXED (this commit): `test_seed_resolvable_track_
  without_title_still_counts_play` (core) + matrix row
  `no-title-play-still-counted-early-exit-skip` (a no-title play is counted,
  so a later early exit still skips). The step-2 line above is corrected by
  this section: the pins now exist and are round-1 additions.
- FINDING 2 (nit): no per-entity isolation test for a per-player tracker.
  FIXED (this commit): `test_sessions_are_isolated_per_entity` (two entities
  seeded on the same URI → two plays; an early exit on one entity skips only
  its own session; the other entity's session still ticks silently).
- Orchestration note: reviewer suggested finding 1 could wait for unit 03;
  orchestrator fixed both pre-merge (cheap, pins the contract unit 03 builds
  on). Recorded in the ledger as a deviation from "APPROVE → exit loop".
- GATES re-run tails (post-fix, full suite):
  - `uv run pytest -q`: `208 passed, 1 warning in 11.96s` (pre-existing
    StarletteDeprecationWarning, present on main)
  - `uv run ruff check .`: `All checks passed!`
  - `uv run ruff format --check .`: `49 files already formatted`
- OBSERVED additions: the 3 new tests above — no-title seed → exactly one
  counted play with `fields=None`; no-title session + early exit → skip
  still emitted; per-entity isolation holds (skip confined to the acting
  entity, other entity's active session untouched).
