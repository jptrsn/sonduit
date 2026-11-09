# Unit 05 report — Integration Surface (ha-media-player-bridge)

Branch `ai-dlc/ha-media-player-bridge/unit-05-integration-surface`; base
main (`a04b7f6`). Steps: S1 config+packaging (sub-agent), S2 journey
(sub-agent), S3 docs (sub-agent). Orchestrator verified every step
personally (diffs + gates + commits).

STATUS: BUILD COMPLETE (gates green; awaiting review)

## Per-criterion GO/NO-GO

1. config.yaml both keys, exact `"true"`/`"false"`, `str` schema, WHY
   comments, nothing else touched — GO. `test_app_packaging.py`
   append-only extension pins exact quoted-string defaults (a Supervisor
   boolean would break the code's string parse), str-schema, why-comment
   presence; `git diff` on config.yaml shows additions-only; the existing
   `test_every_option_has_a_schema_entry` unmodified. (invariant 20)
2. Full journey as ONE test through real `create_app` — GO.
   `tests/test_ha_bridge_journey.py::test_full_bridge_journey` (453
   lines): API-seeded playlists (two users, static+smart, spotify
   item) → `sonduit_command` play_playlist with event
   `context_user_id="alice"` (fact 2) → `player_queues/play_media`
   pinned `option=="replace"`, `shuffle==False`, seed-order URIs
   (inherited intent-5 pins) + seam's 4-command total-traffic cap →
   exactly one result with the full success shape → state_changed
   telemetry → `sonduit_playback` frames `["play","skip","play"]`
   byte-equal to the just-written rows (D4) → counters exactly the
   intent-3 block with command legs writing ZERO rows (byte-compare) →
   `sync_playlists` → `sonduit · <name> · #<id>` markers for every
   playlist of every user (store converged, provider builtin) → second
   command sync READS ONLY (delta set == library_items + playlist_tracks,
   zero create/add/remove/tasks) → whole-run exactly-6-frames cap.
   3× repeat runs green (no flake).
3. Docs: three automations + fact-2 identity note + D5 caveats + manual
   smoke checklist — GO. `docs/ha-bridge.md` (421 lines); identity note
   describes what `bridge.py` does (inbound `context.user_id` →
   `resolve_user_id`, `default` when absent); D4 restart caveat
   reproduces intent wording; mirror caveats include the round-1
   out-of-namespace-rename orphan limit; checklist carries the
   facts-5/13 live confirmation as human/container work.
4. Doc-claim greppability — GO. Reviewer step greps both sides; sub-agent
   self-check: `grep -o 'sonduit_[a-z_]*' docs/ha-bridge.md | sort -u` →
   exactly the three frozen event names (all in `events.py`); 30/30
   checked tokens (actions, result fields, all eight error_type members,
   queue sub-keys, playback payload fields, option names) hit
   events.py/bridge.py/main.py/mirror.py; 5/5 YAML blocks parse
   (PyYAML per-block) and carry the types bridge.py validation actually
   accepts. (invariant 23)
5. Regression files green UNMODIFIED — GO. `git status` at each step
   showed only owned files; `test_ingress_guard.py`/`test_ingress_path.py`
   /`test_ha_listener.py`/`test_ha_config.py` untouched (U5 diff = 2
   option keys + 3 test/doc files); whole suite below. (D6, invariants
   10/14/21)
6. Gates (all seven for a backend unit: backend trio observed; frontend
   quartet untouched-code regression — frontend/ not in the diff; CI
   re-runs all seven) — GO, verbatim below. B2 tripwire green.
7. NOT VERIFIED recorded verbatim — GO, next section.

## NOT VERIFIED — and why (verbatim from the spec's criterion 7)
- Live supervisor admin session (fact 5) — real fire_event/subscribe of
  custom types through `ws://supervisor/core/websocket`.
- Real HA issuing/accepting the events in automations.
- Mirrored playlists visible + playable in a real HA media browser
  (facts 10/13).
- Real background-task timing.
- Anything container-side (tests-only device policy).
All are the manual smoke checklist in `docs/ha-bridge.md` (human work).

## UNKNOWN — none

## FINDINGS (not fixed — repo rule: a failing/absent thing is a finding)
- Pre-existing ~10.0 s teardown per live-listener TestClient test
  (`HAEventListener.stop()`'s `ws.close()` handshake timeout against
  `MockHAServer`): reproduced UNMODIFIED in
  `test_telemetry_app.py::test_shutdown_cancels_worker_and_closes_ws_without_leaks`
  and `test_telemetry_events.py::test_e2e_skip_fires_kind_skip_and_ticks_fire_nothing`;
  the journey pays the same ~10.4 s. Out of U5 scope (production code +
  prior units' tests); candidate for a follow-up ticket.
- Spec-template YAML typing: the unit spec's play_playlist example
  (`unit-02-play-playlist-service.md:99`, unquoted `playlist_id: <seeded>`)
  invites the mirrored mistakes — a QUOTED playlist_id is exactly what
  `bridge.py` rejects as `invalid_params` (it must be an int ≥ 1), and an
  unquoted player_id parses as int and also fails (non-empty str
  required); the doc follows the CODE and documents both traps. No code
  change. (Report r1 Minor 2 corrected the original overclaim — no quoted
  example exists in the specs.)
- Transition-kind values `"play"`/`"skip"` live in
  `backend/app/telemetry/sessions.py:31` (+ `pipeline.py:197`) — the
  doc-claim criterion's four named files carry the field NAME; the
  VALUES are intent-3's frozen transition kinds. Cited here for the
  reviewer's grep.

## GATES (orchestrator's own verbatim final runs, workdir backend/)
- `uv run pytest -q`:              `1216 passed, 3 skipped, 1 warning in 138.03s (0:02:18)`
- `uv run ruff check .`:           `All checks passed!`
- `uv run ruff format --check .`:  `110 files already formatted`
- Commits: `0963aee` (S1), `c51d5f5` (S2), `8ceddf6` (S3); pushed.
- Frontend quartet: frontend/ absent from the diff (CI regression).

## DEVIATIONS
- None from the frozen contract. The S2 deviations (observation-window
  choices, second sync driven via a second command event rather than a
  direct `sync_once()`, local `_wait_for`) are test-internal mechanics
  documented in the step ledger entries; journey coverage is exactly the
  spec's ordered list.
