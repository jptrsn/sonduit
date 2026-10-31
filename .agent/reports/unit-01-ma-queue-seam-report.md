# Phase report — unit-01-ma-queue-seam

UNIT 01 (ma-queue-seam): COMPLETE

## GO/NO-GO CHECK

- What it was: the queue/player seam is *observable* — the six frozen client
  methods ride the verified MA 2.10.6 command surface, and the D7 lifecycle
  ("play → snapshot → next → play_pause" with state mutation seen through
  the client) runs against the behavioural MockMA; the standalone e2e server
  answers the same handler.
- Did you run it: YES
- What you observed: `tests/test_ma_queue_client.py` 13/13 green (transport
  payload equality + state-machine lifecycle with clamping), and
  `tests/test_mock_ma_server.py` 5/5 green including per-command
  app-vs-direct-mock parity. Full suite `564 passed, 3 skipped` with the
  pre-existing 546 unmodified (criterion 9). Red-first discipline: the
  contract landed RED (Step 1 ImportError observed) before any
  implementation existed.

## OBSERVED — actions taken and results seen (consolidated; step sections hold the tails)

- Step 1 red run (personally re-run): `pytest tests/test_ma_queue_client.py`
  → collection `ImportError: cannot import name 'PlayerInfo'` — the TDD red
  recorded before implementation.
- Step 2 (shim-observed): 8 Part A transport tests green pre-fixture —
  exact `command`/`args` equality for all six commands (`players/all`
  `{}`; `player_queues/play_media` `{"queue_id","media":[...],"option"}`;
  `items` `{"queue_id","limit","offset":0}` with client-side clamp at 500;
  `players/cmd/{action}` `{"player_id"}`; `music/item_by_uri` `{"uri"}`;
  `get_active_queue` `{"player_id"}`), `MAAPIError(400)` on unknown-queue
  400, `None` on 404, `MAAPIError` on 500, and the `Literal` whitelist
  asserted type-level via `typing.get_args` (criterion 4).
- Step 3 (personally re-run): full lifecycle through `MockMA().client()` —
  play 3 URIs → snapshot `state "playing"`, `current_index 0`, titles joined
  from the track fixtures ("Midnight City"/M83, "Get Lucky"/Daft Punk);
  `next` clamps at last item with `next_item None`; `previous` clamps at 0;
  `play_pause` toggles playing↔paused; `qi-1..3` ids in RECEIVED order
  (permuted URIs pin it); fixed `session_id`; unknown player →
  `get_active_queue` JSON null → `None`; unknown queue → 400 plain text;
  never-played known player → idle snapshot with null pointers;
  `music/item_by_uri` raw fixture dict vs 404→None (criteria 1–8).
- ASGI smoke (criterion 8): the standalone `mock_ma_server.app` answers all
  six new commands identically (status + body) to a fresh direct `MockMA`
  across a 15-command trajectory.
- Regression (criterion 9): `test_ma_client.py` re-run 17 passed; full suite
  564/3-skip with pre-existing files untouched.

## NOT VERIFIED — implemented but not exercised, and why

- Container checks: none expected (no Dockerfile/compose change) — manual
  (human) per the tests-only device policy; N/A recorded.
- Real-MA behaviour of the new commands is grounded in the 2.10.6 SOURCE
  (files/lines cited throughout) and the docs-mcp `/api` page, not a live
  instance — by repo policy (mocked MA is the observation device; live MA is
  read-only manual work).
- U4/U5 e2e actually consuming the standalone server's new commands: this
  unit's smoke test proves parity; the Playwright journeys are U4/U5 scope.

## DEVIATIONS — anything not done as the unit specified

- Spec text vs source (recorded, not "fixed"): D7/unit-spec say MockMA
  answers 400 "like MA" for unknown queue and U2's step-2 says "MA 404";
  MA 2.10.6 actually answers **500 "Internal server error"** (fixed body)
  for every non-`InvalidDataError` command failure (source-fetched
  `controllers/webserver/controller.py:820-830`). The mock implements the
  frozen spec statuses (400/404) — the client maps every ≥400 to
  `MAAPIError`, so no sonduit behaviour depends on the difference, and the
  statuses the tests pin are what U2's `candidate_not_found` path is built
  against. Future readers: do not "align" the mock to 500.
- Step 2 evidence used an out-of-repo shim (injecting the four Step-3
  constants) to observe Part A green without touching `ma_fixtures.py`
  out of turn; re-run by the orchestrator. No repo artifact from it.
- Build-step commits were made by the orchestrator (no sub-agent commits)
  per the backlog Resume playbook; the two Step-2 orchestrator amendments
  (null-document handlers, thin client) are documented in the Step 2/3
  sections.
- Process note: two sub-agent attempts died (SSE timeout) writing the
  446-line test file in one generation; the retry briefed for ≤120-line
  incremental writes succeeded (flash-builder lesson recorded in the
  ledger).

## GATES (orchestrator's own final verbatim runs, from `backend/`)

```
uv run pytest -q:            564 passed, 3 skipped, 1 warning in 34.39s
uv run ruff check .:         All checks passed!
uv run ruff format --check .: 69 files already formatted
```

## UNKNOWN — behaviour you could not explain

- none

---

## Step 1 — red contract tests

TDD red step: the contract tests for the frozen unit-01 interfaces are in
place and fail before any implementation exists. No app code, no
`tests/ma_fixtures.py`, no `mock_ma_server.py` changes.

### FILES

- `backend/tests/test_ma_queue_client.py` (new, 446 lines) — 11 test
  functions: Part A (criteria 1–6) per-test recording `httpx.MockTransport`
  handlers with inline raw payloads mirroring MA 2.10.6 / models 1.1.205
  shapes (cited in comments: `players/all`, `player_queues/get_active_queue`
  PlayerQueue-or-null, `player_queues/items` QueueItem with no top-level
  `uri` and no `path` inside `streamdetails`, `player_queues/play_media`,
  `players/cmd/{action}`, `music/item_by_uri`); Part B (criteria 1–7, D7)
  MockMA state machine via `MockMA().client()`: list_players typed,
  play→snapshot→next(clamp)→previous(clamp)→play_pause, qi-1..n ids +
  received-URI order + fixed session id, item_by_uri fixture/None, two
  identical plays deterministic, unknown-queue direct-handler 400 plain text.
- `.agent/reports/unit-01-ma-queue-seam-report.md` (this file).

### OBSERVED — verbatim red run + gates

`cd backend && uv run pytest -q tests/test_ma_queue_client.py` (tail):

```
==================================== ERRORS ====================================
________________ ERROR collecting tests/test_ma_queue_client.py ________________
ImportError while importing test module '/Users/oblivious/Documents/sonduit/backend/tests/test_ma_queue_client.py'.
Hint: make sure your test modules/packages have valid Python names.
Traceback:
/Library/Frameworks/Python.framework/Versions/3.12/lib/python3.12/importlib/__init__.py:90: in import_module
    return _bootstrap._gcd_import(name[level:], package, level)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
tests/test_ma_queue_client.py:36: in <module>
    from app.ma.models import PlayerInfo, QueueItemInfo, QueueSnapshot
E   ImportError: cannot import name 'PlayerInfo' from 'app.ma.models' (/Users/oblivious/Documents/sonduit/backend/app/ma/models.py)
=========================== short test summary info ============================
ERROR tests/test_ma_queue_client.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 warning, 1 error in 0.09s
```

RED as intended: module-level import of the frozen interfaces fails (the
client methods and the `KITCHEN`/`BEDROOM`/`MOCK_SESSION_ID`/`PLAYERS`
fixture symbols are the next failures Step 2/Step 3 resolve). The pre-existing
suite was not run (per the brief, no full-suite run in this step).

Gates (`cd backend`):

- `uv run ruff format tests/test_ma_queue_client.py` → 1 file reformatted
- `uv run ruff check .` → `All checks passed!`
- `uv run ruff format --check .` → `68 files already formatted`

### ASSUMPTIONS

- "Imports failing IS the red": the collection ImportError is the step
  deliverable; individual test failures are only observable after Step 2/3
  supply the interfaces, at which point these tests turn green.
- `get_item_by_uri` not-found is MA's **HTTP 404 plain text**; the client
  contract is None-on-404, re-raise others (Part A asserts both, plus 500 →
  `MAAPIError`).
- Part B determinism test plays the URI list in a permuted order (T1 first)
  in `test_mockma_queue_items_ids_uris_and_session` to pin that items are
  derived from the RECEIVED URIs, not a fixed order.
- `MockMA().queues` is keyed by queue_id (== player_id for the fixture
  players); `session_id` lives in the queue dict (`"sess-mock-1"`).
- `queue_play_media` handlers answer `200 json null`; the method returns
  `None` regardless of MA's result body.
- The type-level Literal test uses `inspect.signature` + `typing.get_args`
  on `MusicAssistantClient.player_cmd`'s `action` parameter, expecting
  exactly `("play_pause", "next", "previous")`.

### DEVIATIONS

- None. Part A adds a small local `_client(handler)` helper (mirrors the
  existing `ma`/`MockMA.client()` style in `test_ma_client.py`); this is
  test-internal only.

### NOT VERIFIED (belongs to later steps / manual)

- Steps 2–3 make these tests green; `mock_ma_server` parity (criterion 8)
  and the full-suite-unregressed criterion (criterion 9) are Step 3 gates.
- Container checks: none expected (no Dockerfile change) — manual (human),
  N/A per tests-only device policy.

Commit pending orchestrator: no git state changes were made; changes are in
the working tree only.

## Step 2 — client + normalize

Implemented the frozen Step 2 interfaces (unit spec lines 19–44) verbatim:
three models, six client methods (all through `self._command`, invariant 18),
three normalize functions reusing `artwork_url`/`_artist_str`. The MA
commands/args were re-checked against the music-assistant docs in docs-mcp
(`players/all`, `player_queues/play_media`/`get_active_queue`/`items` with
limit-≤500 caution, `players/cmd/{action}`, `music/item_by_uri {"uri"}`).

### FILES

- `backend/app/ma/models.py` — appended `PlayerInfo`, `QueueItemInfo`,
  `QueueSnapshot` (existing models untouched).
- `backend/app/ma/client.py` — appended `list_players`, `get_item_by_uri`,
  `queue_play_media`, `get_active_queue`, `queue_items`, `player_cmd` to
  `MusicAssistantClient`; imports extended (`Literal`, `json`, `suppress`,
  new models). Existing methods and `_command` untouched.
- `backend/app/ma/normalize.py` — appended `normalize_player`,
  `normalize_queue_item`, `normalize_queue_snapshot`; model import extended.
- `.agent/reports/unit-01-ma-queue-seam-report.md` (this section).

### OBSERVED — verbatim tails

Part A as named (`uv run pytest -q tests/test_ma_queue_client.py -k "not
mockma"`) — **collection ImportError, expected at Step 2**: the test module
imports `KITCHEN/BEDROOM/PLAYERS/MOCK_SESSION_ID` at module level from
`tests/ma_fixtures.py`, which Step 3 owns (Step 1 recorded "imports failing
IS the red"). Not fixable in Step 2 without touching `backend/tests/`
(forbidden, Step 3 file ownership).

```
tests/test_ma_queue_client.py:37: in <module>
    from tests.ma_fixtures import (
E   ImportError: cannot import name 'BEDROOM' from 'tests.ma_fixtures' (/Users/oblivious/Documents/sonduit/backend/tests/ma_fixtures.py)
=========================== short test summary info ============================
ERROR tests/test_ma_queue_client.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 warning, 1 error in 0.06s
```

Part A observed green via an **out-of-repo** pytest plugin (temp dir,
`-p shim_ma_fixtures`, PYTHONPATH only — no repo change) injecting the four
Step 3-owned constants (`kitchen-speaker`, `bedroom-speaker`, `[]`,
`"sess-mock-1"`):

```
PYTHONPATH=/var/folders/.../opencode uv run pytest -q tests/test_ma_queue_client.py -k "not mockma" -p shim_ma_fixtures
8 passed, 5 deselected, 1 warning in 0.01s
```

Part B as named (`uv run pytest -q tests/test_ma_queue_client.py`) — the 5
`test_mockma_*` tests remain red (whole-module collection ImportError
including them; MockMA state machine + fixture constants are Step 3):

```
ERROR tests/test_ma_queue_client.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 warning, 1 error in 0.06s
```

Gates (`cd backend`):

- `uv run ruff check .` → `All checks passed!`
- `uv run ruff format --check .` → `68 files already formatted`

### ASSUMPTIONS

- Part A greenness is evidenced via the out-of-repo constant shim because
  the brief's own constraint set (do not touch `tests/`, Step 3 owns
  `ma_fixtures.py`) makes the literal (a) command un-runnable green at
  Step 2; the shim changed nothing in the repo and its constants match the
  unit spec (`kitchen-speaker`/`bedroom-speaker`, `session_id =
  "sess-mock-1"`).
- Null-result tolerance: `httpx.Response(200, json=None)` serializes to an
  **empty body** (verified: `httpx.Response(200, json=None).content ==
  b''`), which frozen `_command`'s `response.json()` cannot parse. The
  three null-result methods (`queue_play_media`, `get_active_queue`,
  `player_cmd`) treat that body as a null result (`suppress`/`except
  json.JSONDecodeError`), per Step 1's assumption "handlers answer 200 json
  null; the method returns None regardless of the result body". `_command`
  itself was left frozen; auth/4xx/5xx errors raise before the decode and
  still propagate.
- `normalize_queue_snapshot(raw, base_url="")`: the frozen interface shows
  `(raw)`; `base_url` got a default so both call shapes work, and the
  client passes `self._config.base_url` ("Client uses
  `self._config.base_url` for normalize base_url").
- `get_item_by_uri` annotated `-> dict | None` exactly as frozen;
  `None` only on `MAAPIError.status_code == 404`, everything else
  (incl. `MAAuthenticationError`) re-raises.
- QueueSnapshot/QueueItemInfo fields are required-but-nullable per the
  frozen interface (no defaults); normalize always fills all fields.

### DEVIATIONS

- Added `import json` / `from contextlib import suppress` to `client.py`
  (needed for the null-result handling above); existing imports/methods
  otherwise untouched.
- No other deviations: tests/, `ma_fixtures.py`, `mock_ma_server.py`, and
  all non-owned files unchanged.

### NOT VERIFIED (later steps / manual)

- The 5 `test_mockma_*` behavioural tests and `mock_ma_server` parity
  (criteria 7–8) and the full-suite-unregressed criterion (9) — Step 3.
- No container work in this step; manual (human), N/A per tests-only
  device policy.

### Orchestrator amendments + verification (contract/integration owner)

- **Null-body workaround rejected as fixture drift** (AGENTS.md
  fixtures-drift trap): the Step 1 handlers used
  `httpx.Response(200, json=None)` (empty body) — but MA 2.10.6 serializes
  every command result through `_localized_json_response` →
  `web.json_response(result)`, so a None result is the JSON document
  `null`, never an empty 200 (server `controllers/webserver/controller.py`
  `:819, :872-887`, fetched from the 2.10.6 tag). Fix: the three Part A
  null handlers now return `_null_result()` (`content=b"null"` + JSON
  content-type) — the fixture mirrors MA — and the client-side
  `suppress(json.JSONDecodeError)`/`except` blocks (and the `json`/`suppress`
  imports) were removed — the thin seam reflects MA only.
- **Personal verification** (orchestrator re-ran the step's tests):
  `PYTHONPATH=<shim> uv run pytest -q tests/test_ma_queue_client.py -p
  shim_ma_fixtures` → `5 failed, 8 passed` — Part A all 8 green; the 5
  `test_mockma_*` fail with `MAAPIError: MA command 'players/all' failed
  with HTTP 400: unknown command players/all` (MockMA state machine absent
  — correct pre-Step-3 red). The shim (out-of-repo plugin injecting the
  four Step-3 constants per the frozen spec) is how Part A is observed
  green without touching `ma_fixtures.py` out of turn.
- `uv run ruff check .` → `All checks passed!`;
  `uv run ruff format --check .` → `68 files already formatted`.
- `normalize_queue_snapshot(raw, base_url="")` default accepted as-is
  (frozen call form satisfied; client always passes the base URL).

## Step 3 — MockMA state machine + server parity

Implemented the frozen Step 3 mock surface: `KITCHEN`/`BEDROOM`/
`MOCK_SESSION_ID`/`PLAYERS` constants, `MockMA.queues` state, and the six
new `handler()` dispatch branches (players/all, music/item_by_uri,
player_queues/play_media/get_active_queue/items, players/cmd/{action}) per
the Step 1 acceptance contract. `mock_ma_server.py` needed **no functional
change** — it already forwards every command verbatim through
`MockMA.handler` (verified by the smoke test); only a docstring note was
added. The new ASGI smoke test covers all six commands end-to-end through
the standalone app and pins server-vs-direct-mock parity (criterion 8) by
replaying an identical 15-step command sequence against the ASGI app and a
fresh direct `MockMA`.

### FILES

- `backend/tests/ma_fixtures.py` — **additive only** (git numstat
  190/-0): `KITCHEN`, `BEDROOM`, `MOCK_SESSION_ID`, `PLAYERS` (raw
  serialized `Player` dicts, models 1.1.205 `player.py`; kitchen
  available/powered True + "playing", bedroom both False + "idle"),
  `_PLAYERS_BY_ID`, `_TRACKS_BY_URI` (LOCAL_TRACK + SPOTIFY_TRACK + the
  f-2 "No Metadata" track **reused** from `_BROWSE_LOCAL_TOP`, not
  re-declared), `_null_response()`, `_queue_item_from_uri()`,
  `MockMA.__init__` + `self.queues`, extended `MockMA` docstring (MA
  2.10.6 provenance + the two deliberate mock simplifications: 400
  unknown-queue / 404 item-not-found stand in for MA's uniform 500
  (webserver.py:820-830); queue commands mutate queue state directly
  instead of round-tripping a player provider). All pre-existing commands,
  fixtures, and the constructor signature are byte-identical (0 deleted
  lines).
- `backend/tests/mock_ma_server.py` — docstring note only (+5/-0): the
  queue/player seam dispatches through the existing `MockMA.handler`
  forwarding verbatim (null JSON bodies and plain-text errors included).
- `backend/tests/test_mock_ma_server.py` (new) — 5 ASGI smoke tests
  (`httpx.ASGITransport(app=mock_ma_server.app)`): players/all lists both
  fixture players; item_by_uri raw-known + 404-unknown text/plain;
  play_media unknown queue 400 text/plain; full queue flow (play → b"null"
  → snapshot playing/qi-1/qi-2 → cmd/next b"null" + index 1 → items
  qi-1..3 + session id on the module singleton → bedroom idle snapshot →
  unknown player b"null"); parity test (criterion 8) comparing app vs
  fresh direct `MockMA` status + json/text per step. Module docstring
  records it as the e2e device for U4/U5 (intent 5 D5/D7).
- `.agent/reports/unit-01-ma-queue-seam-report.md` (this section).

### OBSERVED — verbatim tails (`cd backend`)

(a) `uv run pytest -q tests/test_ma_queue_client.py` — **13 passed** (the
5 `test_mockma_*` behavioural tests green; no shim):

```
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
13 passed, 1 warning in 0.02s
```

(b) `uv run pytest -q tests/test_mock_ma_server.py` — **5 passed**:

```
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
5 passed, 1 warning in 0.04s
```

(c) `uv run pytest -q` FULL suite — **564 passed, 3 skipped, 0 failed**
(546 pre-existing + 13 contract + 5 smoke; pre-existing tests UNMODIFIED —
criterion 9):

```
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
564 passed, 3 skipped, 1 warning in 34.38s
```

(d) Gates:

```
$ uv run ruff check .
All checks passed!
$ uv run ruff format --check .
69 files already formatted
```

### ASSUMPTIONS

- `PLAYERS` device_info (`{"model": "Chromecast Audio", "vendor":
  "Google"}`) and display names "Kitchen Speaker"/"Bedroom Speaker" are
  fixture invention — the frozen spec fixes only the required keys; no
  test asserts device_info.
- `player_queues/items` for a **known player never played** answers 400
  (no queue entry) — "unknown queue" is read as "no queue state", the
  minimal reading; only played queues list items. `get_active_queue`
  differs by design (known-never-played → idle PlayerQueue dict, per the
  frozen spec's explicit parenthetical).
- `players/cmd/*` unknown-player 400 text is `f"Player {player_id} is not
  available"` (the spec fixed only the play_media/items "Queue ... is not
  available" text verbatim).
- The 3-fixture track set for `music/item_by_uri` matches on the `"uri"`
  field via `_TRACKS_BY_URI`; the f-2 entry is the same dict object as in
  `_BROWSE_LOCAL_TOP` (single source of fixture truth).
- Smoke-test state sharing: read-only assertions never depend on prior
  test order; every play-dependent assertion plays first in the same
  test, the parity test's app-side trajectory is fully determined by its
  own sequence (play_media stamps `queues[KITCHEN]` fresh), and the
  never-played-idle path uses BEDROOM, which no test plays.
- "561+ passed" gate read as satisfied by 564 (546+13+5).

### DEVIATIONS

- None to file ownership: exactly the three owned test files + this
  report were touched; `app/`, `test_ma_queue_client.py` (working-tree
  diff is the orchestrator's own uncommitted `_null_result()` amendment
  from the Step 2 verification, left untouched), and `test_ma_client.py`
  are unchanged by this step (pre-existing MA client suite re-run green:
  17 passed).
- `mock_ma_server.py` required no code change (brief anticipated this:
  "verify, don't rewrite") — the dispatch was already handler-forwarding;
  smoke test proves it.

### NOT VERIFIED (later steps / manual)

- Container checks: N/A, no Dockerfile/compose change — manual (human),
  tests-only device policy.

### Orchestrator amendments + verification (contract/integration owner)

- **Fact-6 fidelity fix**: `player_queues/items` for a known-but-never-played
  registered player returned 400 ("no queue state"); per fact 6 a queue
  exists per registered player, so it now answers the empty listing
  (`items[offset:offset+limit]` over `[]`). Unknown player still 400.
- The Step 2 working-tree amendment (`_null_result()` handlers in
  `test_ma_queue_client.py`, mirroring MA's `web.json_response(None)` →
  `"null"` document) is committed with this step.
- Orchestrator re-ran every gate personally: `pytest -q
  tests/test_ma_queue_client.py tests/test_mock_ma_server.py` → `18 passed`;
  `pytest -q` → `564 passed, 3 skipped` (pre-existing 546 unmodified —
  criterion 9); `ruff check .` → `All checks passed!`; `ruff format --check
  .` → `69 files already formatted`.

## Review round 1

Reviewer (fresh subagent, agentic-code-review): CHANGES_REQUESTED — 1 major,
2 minor, 1 nit; gates independently green.

- FINDING F1 (major, fact — get_active_queue IndexError on empty media):
  fixed (this commit). Bounds-checked `current_item`/`next_item` (MA's
  PlayerQueue pointers are Optional, models 1.1.205); regression test
  `test_mockma_empty_media_never_crashes_the_snapshot` (the U2
  play-on-empty-playlist trajectory).
- FINDING F2 (minor, fact — items answered 400 for unknown queue ids where
  MA returns []): fixed (this commit). Verified against source first
  (queues_controller items(): `queue_data.get(queue_id) is None -> return
  []`). Mock now mirrors MA (200 []) for unknown ids; MockMA docstring
  restates the simplification umbrella (play_media 400 / item_by_uri 404 /
  players/cmd 400 stand in for MA's uniform 500).
- FINDING F3 (minor, fact — device_info "vendor" not in DeviceInfo;
  active semantics): fixed (this commit). "manufacturer" (models 1.1.205
  player.py:57); `active` = started session (playing|paused) with the
  pq-controller active_source-semantics comment.
- FINDING F4 (nit, docstring — "rejects limit > 500"): fixed (this commit).
  MA does not reject (plain slice, pq:283-287); docs caution per fact 11.

GATES re-run tails (after fixes, backend/): `565 passed, 3 skipped, 1
warning in 34.36s`; `All checks passed!`; `69 files already formatted`.
OBSERVED additions: empty-media play → snapshot null pointers, queue_items
[] (new regression test green).

## Review round 2

Reviewer (fresh subagent): all four round-1 findings verified RESOLVED
(each re-grounded against upstream 2.10.6/models-1.1.205 source); gates
independently green. VERDICT: APPROVE.

- FINDING M1 (minor — F2 behaviour lacked an independent pin; parity
  compares app-vs-same-handler so a re-added 400 would pass both sides):
  fixed (follow-up commit) — `queue_items("attic-speaker") == []` asserted
  in the F1 regression test.
- FINDING M2 (minor — leftover "vendor" in the inline players/all payload
  of test_ma_queue_client.py): fixed (follow-up commit) — "manufacturer".
- GATES re-run tails: contract file `14 passed`; full `565 passed,
  3 skipped`; `All checks passed!`; `69 files already formatted`.
- OBSERVED additions: unknown-queue-id queue_items answers [] through the
  client (new pin green).
