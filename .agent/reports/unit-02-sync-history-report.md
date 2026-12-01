# Unit 02 (multi-user-ui-stats / sync-history) — report

UNIT 02 (multi-user-ui-stats: sync-history): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of
    `.ai-dlc/multi-user-ui-stats/unit-02-sync-history.md` (intent 9 D2's third
    writer normative, and intent 8's D6 module docstring for everything already
    frozen there): `backend/app/sync/scrobbles.py` — the file intent 8 shipped
    and this unit is the only later writer allowed to touch — gains ONE write
    on the APPLIED arm inside the existing per-item transaction:
    `history.record(db, user_id, track_id, "play" if event == "played" else
    "skip", "sync")`, plus the `from app.db import history` import (the
    `app/telemetry/pipeline.py` / `app/subsonic/annotation_api.py` precedent).
    `user_id` is the value the route already passes in — the credential row's
    `request.state.sync_user_id` (`app/sync/auth.py:103/133`), never a header
    (invariants 25/33). The `duplicated` and `rejected` arms gain nothing; the
    pre-transaction refusals stay pre-transaction; the response shape is
    unchanged (`applied/duplicated/rejected` — the history write is invisible
    protocol-side). Scope is two files: `app/sync/scrobbles.py` (one insert +
    the import) and `tests/test_sync_scrobbles.py` (existing intent-8 pins
    UNMODIFIED, new assertions appended, `playback_history` added to `_TABLES`
    so the duplicated/rejected byte-compare actually covers the new table).
    `app/db/history.py` untouched (surface frozen at U1); no schema change
    (`playback_history` and the `'sync'` source value shipped in v8 with U1).
    Dependency #45 (U01) verified CLOSED as COMPLETED and its work present on
    `develop` (`d190418`, PR #66) before building — `history.py` and the v8
    migration exist, so the unit is not building on an interface that does not
    exist.
  Did you run it:        YES
  What you observed: `cd backend && uv run pytest -q` → **1607 passed** (the
    1601 baseline at `d190418` + the 6 tests this unit appends). New pins, all
    green: a `played`+`skipped` batch left exactly two rows
    `[(usr-scrob-a, track, 'play', 'sync'), (usr-scrob-a, track, 'skip',
    'sync')]` with `occurred_at` bracketed between two `now_utc()` captures;
    the `duplicated` replay and the `track_not_found` refusal left the
    ten-table dump (now including `playback_history`) byte-identical; forcing
    `history.record` to raise on item #2 answered 500 and left item #2 with
    `play_count == 1, skip_count == 0` (its skip never moved), its
    `sync_scrobble_events` row absent and no history row, while item #1 stayed
    fully applied with its own row; the same `event_id` under a second
    credential applied independently and each row named its own credential's
    user; with the sanctioned counter writer swapped for a no-op the counters
    stayed `(0, 0)`/NULL while the history row still landed. The structural
    ledger read `BEGIN LEDGER COUNTER ROW COMMIT` on the shipped code. ruff
    check + format clean; `scripts/check_contract_consistency.py` PASS (one
    pre-existing unrelated WARN). `git diff --name-only` shows exactly the two
    files the frozen Scope names, plus this report. Nothing the unit owns is
    unobservable from the test environment → COMPLETE.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - Ran the six new tests FIRST against the unmodified module (red): all six
    failed — five on empty/absent `playback_history` rows, and the crash probe
    reported `AssertionError: assert 200 == 500` because with no history call
    there was no fault to raise. Green only after the one insert landed
    (TDD discipline, build steps 1–3 in order).
  - `_post` of `[_item("h-play", t, "played"), _item("h-skip", t, "skipped")]`
    → 200 `{applied: 2, duplicated: 0, rejected: []}` and
    `SELECT user_id, track_id, kind, source FROM playback_history ORDER BY
    rowid` returned exactly
    `[('usr-scrob-a', <track>, 'play', 'sync'), ('usr-scrob-a', <track>, 'skip', 'sync')]`
    — one row per applied item, request order, the CREDENTIAL's user; each
    `occurred_at` matched the invariant-16 fixed-width regex AND sat between a
    `now_utc()` captured before the request and one captured after (stamped at
    apply time, not at insert time in some other clock).
  - Replayed the identical batch → `{applied: 0, duplicated: 2, rejected:
    [ghost]}` and `_dump` over all ten tables (including `playback_history`)
    compared byte-identical to the post-first-batch dump; then a fresh
    `track_not_found` refusal (`888888`) → the dump still byte-identical, so
    neither the duplicated nor the rejected arm writes a history row.
  - Crash probe at the wire: monkeypatched `app.db.history.record` to raise
    `RuntimeError("history crash point")` on the second call and posted three
    items → response 500 (`raise_server_exceptions = False`), `calls ==
    ['play', 'skip']` (the fault really fired, at item #2), and the DB showed
    `play_count == 1, skip_count == 0` for the track,
    `SELECT event_id FROM sync_scrobble_events` `== ['c-1']`,
    `playback_history` `== [('play', 'sync')]` — item #2's counter, ledger row
    and history row all rolled back together, item #1 fully applied beside it
    (per-item, not per-batch, atomicity: the sibling's failure did not eat the
    applied one).
  - Structural ledger (`test_history_statement_sits_inside_the_item_frame`): a
    read-only spy on `db.conn.execute` (every call still reaches the driver)
    labelled the applied item's statements → exactly
    `['BEGIN', 'LEDGER', 'COUNTER', 'ROW', 'COMMIT']` — one frame, the frozen
    order (ledger insert first, conflict-safe, then the imported writer, then
    the history INSERT), and the same test asserts a row really landed so the
    ledger cannot be vacuous.
  - Cross-user: `same-key` posted under `KEY_A` (`played`) and `KEY_B`
    (`skipped`) → both `applied: 1`, and the rows were
    `[('usr-scrob-a', 'play', 'sync'), ('usr-scrob-b', 'skip', 'sync')]`;
    each user's own replay stayed `duplicated` and the row list was unchanged.
  - Counter-boundary pin: `monkeypatch.setattr(scrobbles_module,
    "update_playback_stats", no_op_writer)` then applied one item → counters
    stayed `(0, 0)` with `last_played`/`last_skipped` NULL and `observed ==
    [(track, 'played')]` (the batch still called the sanctioned wrapper
    exactly once), while `playback_history` still held
    `[('usr-scrob-a', 'play', 'sync')]` — history is the counter's sibling,
    not a second counter path.
  - Harness-capability control (AGENTS.md's negative-test rule, and the one
    thing the `_TABLES` extension is for): with the `duplicated` arm mutated to
    write a history row AND `playback_history` removed from `_TABLES`, only
    `test_history_attribution_follows_the_credential` caught it — the two
    byte-compare tests went green, proving the extension is load-bearing
    rather than decorative. With the table in `_TABLES` the same mutant fails
    three tests including the pre-existing `test_replay_moves_nothing_byte_compare`.
  - Mutated the implementation eight ways (throwaway harness under /tmp, files
    restored from a byte copy and `diff` confirmed clean afterwards):
    remove-the-record (6 failed), hoist-the-record-out-of-the-frame (2 failed:
    `AssertionError: {'play_count': 1, 'skip_count': 1}` from the crash probe —
    item #2's counter committed alone — and `the sync history INSERT did not
    sit inside its item's frame: BEGIN LEDGER COUNTER COMMIT ROW`),
    swap-counter-and-record-order (1 failed: `BEGIN LEDGER ROW COUNTER
    COMMIT`), attribute-to-a-constant-user (4 failed), invert-the-kind-mapping
    (5 failed), source-'telemetry' (5 failed), duplicated-arm-writes (3
    failed), rejected-arm-writes (5 failed). ALL EIGHT CAUGHT — no mutant
    survived. The order-swap mutant is caught ONLY by the ledger and the
    hoisting mutant only by the crash probe, which is why the pair is
    complementary rather than redundant.
  - Existing intent-8 pins: `uv run pytest -q tests/test_sync_scrobbles.py` →
    `52 passed` (46 pre-existing + 6 new) with the pre-existing tests
    byte-for-byte unmodified. `git diff` on the test file shows two edited
    lines only — the `_TABLES` tuple's comment plus the new
    `"playback_history"` entry, and the `now_utc` added to the existing
    `from app.db.database import Database` import (build step 4's named
    extension of the assertion data; no expectation altered).
  - `scripts/check_contract_consistency.py --unit
    .ai-dlc/multi-user-ui-stats/unit-02-sync-history.md` → `PASS: 1
    contract-consistency finding(s) across 57 spec documents` (the single
    pre-existing WARN is `bridge_disabled` in intent 5's spec — unrelated).
  - Read the frozen contract against the implementation line by line: the
    single added statement is `await history.record(db, user_id,
    item.track_id, "play" if item.event == "played" else "skip", "sync")`
    inside the existing `async with db.transaction():` frame, after
    `update_playback_stats`, with no other write path added anywhere and the
    route/response models untouched.

NOT VERIFIED — implemented but not exercised, and why
  - Container build / `docker compose up` and live HA/MA smoke — manual
    (human) work per the tests-only device policy (2026-10-12); not the point
    of this unit, so not BLOCKED.
  - A real offline sync client's resend behaviour (crash-before-ack duplicate
    batches under a real network partition) — the overlap arms are intent 8's
    and stay green; this unit added no new concurrency surface, and the history
    INSERT rides the frame those pins already cover.
  - What U3's stats/affinity read path does with `source='sync'` rows — U3
    (`unit-03-stats-api`) is the consumer and does not exist yet; this unit
    only makes the rows land. Their readability through `app/db/history.py`'s
    future read helpers is U3's claim, not this one's.
  - Scale (a client replaying a large offline backlog, and the
    `idx_playback_history_user_time` scan that eventually serves it) — the
    500-item batch arm covers the batch ceiling; nothing here exercises the
    index, which U3 reads.
  - End-to-end attribution against a real Home Assistant user store — the
    attribution here is the sync credential row, which the test seeds through
    `upsert_bootstrap`; the credential→user mapping is intent 8's U2 surface
    and unchanged by this unit.

DEVIATIONS — anything not done as the unit specified
  - None to the frozen contract. Two judgement calls inside it, both pinned:
    (1) `history.record` is called AFTER `update_playback_stats` in the frame.
    The frozen snippet is given positionally after the counter update and the
    unit spec's step 2 names the counter as the thing that must not move when
    the record fails, so the order is the spec's; the ledger pin freezes it
    explicitly (`BEGIN LEDGER COUNTER ROW COMMIT`) rather than leaving it to a
    reading, because the swap survives every other test.
    (2) The crash probe asserts the 500 rather than a structured per-item
    answer. The unit spec's step 2 asks only what the counter/ledger/history
    state is after the fault; the status code follows from intent 8's own
    module contract (this path deliberately does not swallow — invariant 36's
    sync arm) and from the pre-existing `test_reject_holds_under_insert_probe`,
    which already asserts a 500 for a mid-transaction fault on the same frame.
  - `now_utc` was added to the test file's existing
    `from app.db.database import Database` import so the stamp could be
    bracketed between two real `now_utc()` calls instead of only shape-matched
    against the existing regex. Import-data extension, no expectation change.
  - One existing comment line in the test file gained a sentence naming why
    `playback_history` is now in the compared set. No assertion altered.

GATES
  cd backend && uv run pytest -q
    1607 passed, 1 warning in 192.03s (0:03:12)
    (the one warning is the pre-existing Starlette `testclient` httpx
    deprecation from the venv; the baseline run at d190418 on this branch:
    `1601 passed, 1 warning in 188.94s` — the +6 are this unit's new tests)
  cd backend && uv run ruff check .
    All checks passed!
  cd backend && uv run ruff format --check .
    128 files already formatted
  cd backend && uv run pytest -q tests/test_sync_scrobbles.py
    52 passed, 1 warning in 3.13s
  (frontend gates: not applicable — backend-only unit, `frontend/` untouched,
  and no backend surface the SPA consumes changed: the response shape is
  explicitly unchanged, so the frontend quartet is not re-run)

UNKNOWN — behaviour you could not explain
  - none.

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - `history.record`'s missing-track `ValueError` arm is unreachable from this
    caller: `_track_exists` already decided the item applies before the frame
    opens, and the row cannot vanish mid-batch (invariant 17 — one shared
    connection, this request owns the write frame). It was therefore not given
    a dedicated test: a probe for it would have to lie to the batch's own
    existence check, which `test_reject_holds_under_insert_probe` already does
    for the counter writer on the same frame (and answers 500 with zero writes).
  - "same `event_id` under a second credential → its own history row" is read
    as intent 8's per-user-uniqueness pin extended to the new table (the two
    rows are independently attributable), not as a claim that a second
    credential's replay of an already-applied key writes anything — the
    duplicated arm stays write-free for every credential, which the same test
    asserts by re-posting both keys and comparing the row list.
  - The unit spec's `occurred_at = now_utc()` is read as "stamped by
    `now_utc()` at apply time" (invariant 16 is `history.record`'s own
    behaviour, owned by U1 and already pinned there); this unit pins the
    bracketing rather than re-pinning the primitive.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - None raised by this unit. B1–B3 unchanged; B2's tripwire
    (`test_b2_tripwire_mockma_has_no_stream_url_command`) is green in the
    1607-test run.
