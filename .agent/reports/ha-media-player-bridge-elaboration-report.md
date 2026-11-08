# Report — intent 7 `ha-media-player-bridge` elaboration (2026-11-07)

UNIT ha-media-player-bridge (elaboration): COMPLETE — **awaiting human
approval of D1/D3/D5 before the pipeline is re-instantiated.**

GO/NO-GO CHECK
  What it was: produce `.ai-dlc/ha-media-player-bridge/intent.md` + five
  unit specs covering every decision the task named — the command
  mechanism (event-bus vs stdin), event firing (fire_event, its admin
  requirement, identity semantics), and media-source exposure, all
  grounded in **primary sources** (HA core 2025.10.2, HA supervisor, HA
  apps/media-source/websocket docs, MA server 2.10.6,
  music-assistant-models 1.1.205), not memory or fixtures; §6.5's LOCKED
  decisions respected (the one wording bend — "media sources" → MA-builtin
  mirror — is surfaced as a human fork with its evidence, per the
  intent-6 honest-substitute precedent, not decided silently); invariants
  respected (2, 6, 7, 8, 9, 15, 18, 20, 21, 22, 23 — each cited at its
  decision); AGENTS.md dependency rule satisfied with **zero** new
  dependencies; quality_gates = the seven (no unit touches `frontend/` —
  those four run as untouched-code regressions); Completion Criteria
  phrased as OBSERVED behaviour (MockMA/MockHA command logs, byte-identity
  checks); build steps sized one-per-fresh-sub-agent-session (standing
  rule restated in "Pipeline re-instantiation notes"); backlog "Next up"
  updated.
  Did you run it:        YES
  What you observed:
  - Three design forks put to the human — **all answered 2026-11-07
    ("subscribe_events via listener", "Approve as specced", "Approve
    MA-builtin mirror")**; `intent.md` `status: approved`.
    Original fork text: **D1** inbound transport = second `subscribe_events` on
    the existing `HAEventListener` (rejected: `hassio.addon_stdin` —
    second inbound transport outside `app/ha/`, `stdin: true` config
    change, untestable lifecycle; rejected: HTTP route — Ingress-surface
    growth + not a HA service); **D3** command whitelist + result-event
    taxonomy (`play_playlist` + U4's `sync_playlists`; MA player id, not
    HA entity id, as the player param — v1); **D5** media-source
    mechanism = opt-in mirror into MA builtin playlists (the literal
    mechanism is impossible — facts 7/8; rejected alternatives carry their
    evidence). `intent.md` `status: proposed` until answered.
  - Contract is complete: transport (U1, tdd — `app/ha/events.py` names
    + multi-subscribe + command routing), `play_playlist` over the frozen
    `start_playback` seam (U2), `sonduit_playback` from the telemetry
    transitions with counter-invariance pins (U3), the mirror over the
    verified MA commands incl. the `tasks/get` background-task wait
    (U4), options + docs + full-journey acceptance (U5). Each unit quotes
    its frozen shapes verbatim and owns its module + test files + the
    named earlier-file edits with explicit scope (intent-6 precedent).
  - No blocker touched: B1 resolved (operator duty), B2 open/upstream —
    this intent re-reports neither and its B2 tripwire stays green by
    design (D7: no unit composes or asserts on per-item stream URLs).

OBSERVED — actions you took and results you saw (primary sources, source reads, gate runs)
  - Fetched the HA WebSocket API docs (developers.home-assistant.io/docs/
    api/websocket) → pinned `fire_event` `{id, type, event_type,
    event_data}` + context-carrying result, `subscribe_events` with
    optional `event_type`, and **one subscription per event type** (fact 1).
  - Read HA core 2025.10.2 source → `handle_fire_event` is
    `@decorators.require_admin` and the fired event carries
    `connection.context(msg)` — `context.user_id` is the session (
    supervisor) user, never the end user (fact 2 → identity must travel
    in the inbound `context`); `SUBSCRIBE_ALLOWLIST` has no custom types →
    custom event subscribe/fire needs an **admin** session (fact 3);
    `local_source.py` browse filters files by `MEDIA_MIME_TYPES` and the
    upload view is admin+image/video/audio — `.m3u/.m3u8` (application/*)
    can never surface or play → the "`/media` m3u" option is a verified
    dead end (fact 8).
  - Read HA supervisor source (main) → `api/proxy.py`: app auth via
    `SUPERVISOR_TOKEN` + `homeassistant_api`, forwarded to the
    supervisor's **own privileged Core WS session**;
    `DENIED_WS_TYPE_PREFIXES = ("supervisor/", "hassio/")` — normal HA
    commands (incl. `fire_event`) pass; docstring names
    `call_service`/`subscribe_events` as the intended app uses (fact 4).
    `homeassistant/module.py` runs `config/auth/list` on that session and
    core `config/auth.py` marks it `@require_admin` → the proxied session
    is admin, which is what unlocks facts 2/3 for the app — recorded as an
    inference (fact 5) with a live smoke test as the standing NOT-VERIFIED.
  - Read HA apps docs → `config.yaml` `map:`/`stdin:`/`homeassistant_api`
    + `SUPERVISOR_TOKEN` + `ws://supervisor/core/websocket` (fact 6) and
    the media-source platform docs → **integrations only** (fact 7).
  - Read MA server 2.10.6 source → playlist commands verbatim
    (`controllers/music/media/base.py:194-231`: `library_items`/`get`/
    `remove`/`update`; `media/playlists.py:80-105`: `create_playlist`/
    `add_playlist_tracks`/`remove_playlist_tracks`/…): `create_playlist`
    defaults to the **builtin** provider (playlists.py:160-173) and
    enforces `is_safe_name` (`helpers/security.py:33-35`: rejects
    `/ \ ..`, fact 12); `player_queues/controller.py:665-686` proves the
    mirror flow is MA's own (`save_as_playlist` = create + add_tracks),
    `MediaType.PLAYLIST` is queue-supported (~120) and
    `get_playlist_tracks` expands playlists for playback (~1632) (fact
    10); `add_playlist_tracks` returns a `BackgroundTask`
    (`models 1.1.205 background_task.py`: `id`/`status`; `TaskStatus`
    SUCCESS/PARTIAL_SUCCESS done, FAILED/CANCELLED fail — polled via
    `tasks/get`, tasks/controller.py:138) → the client method's bounded
    poll loop is spec'd into U4.
  - Read music-assistant-models 1.1.205 → `Playlist` fields
    (`media_items/media_item.py:384-396`: provider/name/uri/owner/
    is_editable/is_dynamic — fact 11).
  - Read the merged seams the contract builds on (no duplication; every
    decision cites its primitive): `playback/session.py::start_playback`
    (the frozen reuse point; its exception surface `PlayerNotFound`
    :37/:66, `PlaylistNotFound` via plan.py:288, `TrackNotFound` :114 —
    U2's mapping input), `ma/client.py` (`MAError`/`MAConnectionError`/
    `MAAPIError`/`MAAuthenticationError` :34-53 — taxonomy input),
    `ha/listener.py` (public `call()` :135, bootstrap subscribe :261,
    `_safe_call` swallow :354), `telemetry/pipeline.py` (`_apply_play`
    :204/`_apply_skip` :221, `Transition` sessions.py:23, seed/feed
    split :160-181), `main.py` (listener construction :146-147, app.state
    wiring :186-187), `db/users.py::resolve_user_id` (invariant 7 —
    reused, not re-implemented), `app/config.yaml` options/schema
    (Subsonic/B1 comment precedent), `tests/{conftest,ha_ws_mock,
    ma_fixtures}.py` (extend-only contracts pinned per unit;
    `MockHAServer.send_event` already exists — U1 extends to per-type
    delivery + `fire_event` recording).
  - Ran all seven gates as the elaboration baseline (this session added
    only `.md` files): see GATES tails — backend matches the given
    baseline exactly (1093/3-skip); a clean foundation for U1's red run.

NOT VERIFIED — implemented but not exercised, and why
  - (Elaboration produces specs, not code — nothing is implemented.)
  - **Supervisor admin session end-to-end (fact 5):** the admin privilege
    of the proxied Core session is proven from source (`config/auth/list`
    is `@require_admin` and the supervisor calls it) but never exercised
    live — the real add-on firing/receiving custom `sonduit_*` events
    through `ws://supervisor/core/websocket` is the U5 manual (human)
    smoke checklist item; tests mock the WS entirely.
  - Real HA accepting `fire_event` from an app connection and delivering
    `sonduit_playback` to a real automation (fact 2's admin gate through
    the proxy): same category — mock-verified only.
  - Mirrored MA playlists visible in a real HA media browser and playable
    through MA (facts 10/13): MA/HA-integration behaviour asserted from
    source, not container-observed (tests-only device policy).
  - Real MA background-task timings for `add_playlist_tracks` (U4's poll
    loop is mock-verified; SUCCESS/FAILED paths exercised via MockMA).
  - Container parse of the two new `app/config.yaml` options (invariant
    20 consumer): manual (human), as for every options addition.

DEVIATIONS — anything not done as the unit specified
  - **The §6.5 wording bend is the deviation, surfaced deliberately as
    fork D5** rather than silently built around: "expose playlists as HA
    media sources" cannot be literal for an add-on (facts 7/8); the
    mirror delivers what users consume (HA media-browser presence via the
    MA source). U4 does not build until the human approves. If the human
    rejects the mirror, §6.5's first clause has no verified-possible
    mechanism and that becomes a spec conversation, not a code choice.
  - D3's taxonomy is richer than the task's one-liner (task named
    "structured error result"; the spec freezes seven members incl.
    `disabled` for the mirror-off case) — recorded in intent.md; the
    frozen seam's real exception surface (verified, not guessed) drove
    the member list.
  - U1 extends `ha_ws_mock.send_event` to per-event-type delivery
    (existing callers default to `state_changed`) — extend-only, existing
    consumers green is the criterion.
  - Report named `<intent>-elaboration-report.md` per the intent-3/4/5/6
    precedent rather than the `unit-NN-` template; structure follows the
    template sections.
  - No commits: the seven new `.ai-dlc/ha-media-player-bridge/*.md` +
    this report + backlog edits sit in the working tree, per the
    AGENTS.md rule.

GATES
  uv run pytest -q:           `1093 passed, 3 skipped, 1 warning in 49.42s`
                              (1 warning pre-existing — matches the
                              stated baseline)
  uv run ruff check .:        `All checks passed!`
  uv run ruff format --check .: `101 files already formatted`
  npm run test:unit:          `Test Files 22 passed (22) / Tests 305
                              passed (305)`
  npm run lint:               clean (eslint, no output)
  npm run build:              `✓ built in 1.86s` (pre-existing chunk-size
                              advisory only)
  npm run test:e2e:           `38 passed (1.4m)`
  (baseline at main @ 07761c31d7a3150d7324a7a6a9522a0a67c272c8, clean
  tree — this session added only markdown; frontend gates run per the
  intent-5/6 report precedent)

UNKNOWN — behaviour that could not be explained
  - none
