---
status: completed
workflow: default
depends_on: [unit-04-media-source-mirror]
discipline: backend
---

# Unit 05: Integration Surface — Add-on Options, Automation Docs, Full-Bridge Acceptance Journey

The whole intent's surface in one place: the two `app/config.yaml` options
(invariant 20), the operator/automation documentation the §6.5 promises
make usable from HA, and an end-to-end journey through the real
`create_app` with both mocks. No new behaviour — if this unit finds
behaviour to add, a previous unit's spec was wrong (report it, don't
silently patch).

## Frozen contract

- `app/config.yaml` (repo root — the add-on packaging surface; the
  Subsonic/B1 blocks are the comment precedents): two keys in `options:`
  + `schema:` (`str`, like every other key), each with a WHY comment —
  `SONDUIT_HA_PLAYBACK_EVENTS: "true"` (D4 gate) and
  `SONDUIT_MA_PLAYLIST_MIRROR: "false"` (D5 gate; MA-write surface
  defaults off). `ingress`/`map:`/`homeassistant_api`/stdin untouched
  (D1: no `stdin: true`; D5: no media map needed).
- `backend/tests/test_app_packaging.py`: asserts the two new keys exist
  with the right defaults/schema (extend-only, existing assertions
  frozen).
- Documentation lives in a new **`docs/ha-bridge.md`** (repo has no
  README precedent — same standing as the spec docs): the three §6.5
  surfaces with copy-paste YAML — (a) `play_playlist` automation
  (event trigger → `event: sonduit_command` fire with
  `playlist_id`/`player_id`/`request_id`, plus a
  `sonduit_command_result` listener), (b) `sonduit_playback` automation
  subscription (kind/entity_id/provider/title fields, the
  key-on-`time_fired` restart caveat, D4), (c) mirror enablement
  (option + `sync_playlists` action + staleness/stray-edit caveats, D5)
  and the fact-2 identity note (event `context.user_id` = the firing
  user via automations). Documentation claims must match the frozen
  contract byte-for-byte (event names from `app/ha/events.py` quoted).
- Acceptance test `backend/tests/test_ha_bridge_journey.py`: real
  `create_app` (TestClient + real lifespan) with `MockHAServer` +
  `MockMA`, env set exactly like the container (HA token, both options
  on): seeded playlists via the **API routes** → command event (user
  context) → **MockMA** `player_queues/play_media` observed with
  `option == "replace"` + `shuffle == false` (inherited intent-5 pins)
  → result event in MockHA → `state_changed` play injected →
  `sonduit_playback` in MockHA → skip → `kind: "skip"` →
  `sync_playlists` command → MockMA store shows the
  `sonduit · … · #<id>` markers → second sync zero-write idempotence →
  counters advanced by telemetry exactly as intent 3 predicts (the
  command itself wrote nothing).
- Regression pins (no edits, just green): `test_ingress_guard.py` /
  `test_ingress_path.py` (D6 — zero routes added), `test_ha_listener.py`
  (except U1's explicit additions), `test_ha_config.py`,
  `test_app_packaging.py` prior assertions, the whole suite.

## Scope

- `app/config.yaml`
- `docs/ha-bridge.md` (new)
- Tests: `backend/tests/test_ha_bridge_journey.py` (new);
  `test_app_packaging.py` extension

## Build steps

(one fresh sub-agent session per step; gates after each)

- **Step 1 — config + packaging assertions** (`config.yaml`,
  `test_app_packaging.py`).
- **Step 2 — journey test** (`test_ha_bridge_journey.py`): the full
  ordered journey above; fix **nothing else** — any gap found is a
  finding for the report (per repo rule: a failing test is a finding).
- **Step 3 — docs** (`docs/ha-bridge.md`): the three YAML recipes + the
  NOT-VERIFIED manual smoke checklist for the operator (below); doc
  event/field names diff-checked against `app/ha/events.py` + U2/U3/U4
  contracts.

## Completion Criteria

- [ ] `config.yaml`: both keys present, defaults exactly
      `"true"`/`"false"`, schema `str`, WHY comments; no other key or
      block changed (`test_app_packaging.py` extended assertions +
      git-clean check on the rest) (invariant 20).
- [ ] Full journey passes as ONE test: API-created playlists →
      `sonduit_command` → MockMA queue command with the inherited pins →
      result event → telemetry-driven `sonduit_playback` (play and skip)
      → `sync_playlists` → markers in MockMA's store → idempotent resync
      → counters match intent-3 predictions with the command itself
      writing zero rows (tests; the intent's success criteria observed
      end-to-end through real `create_app`).
- [ ] Docs exist with the three automations + the identity note (fact 2)
      + the mirror caveats (D5) + the manual smoke checklist: install on
      HAOS, fire `sonduit_command` from dev-tools, watch
      `sonduit_command_result` in the event listener, confirm the MA
      player starts, confirm mirrored playlists appear in the HA media
      browser and play (facts 5/13 live confirmation — human).
- [ ] Doc claim check: every event name, field name and error_type in
      `docs/ha-bridge.md` appears in `app/ha/events.py` or a unit's
      frozen contract (review step greps both) (invariant 23).
- [ ] Ingress/HA-config/packaging regression files green unmodified
      (git-clean check) (D6, invariants 10/14/21).
- [ ] Gates: **all seven** quality gates pass (frontend ones as
      untouched-code regressions); B2 tripwire green.
- [ ] NOT VERIFIED (record verbatim in the report): live supervisor
      admin session (fact 5) — real fire_event/subscribe of custom
      types through `ws://supervisor/core/websocket`; real HA issuing/
      accepting the events in automations; mirrored playlists visible +
      playable in a real HA media browser (facts 10/13); real background-
      task timing; anything container-side (tests-only device policy).
