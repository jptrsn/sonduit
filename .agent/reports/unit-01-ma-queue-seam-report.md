# Phase report — unit-01-ma-queue-seam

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
