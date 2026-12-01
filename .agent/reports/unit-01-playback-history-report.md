# Unit 01 (multi-user-ui-stats / playback-history) — report

UNIT 01 (multi-user-ui-stats: playback-history): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of `.ai-dlc/multi-user-ui-stats/unit-01-playback-history.md`
    (intent D1/D2 normative; triage #45 Q2 ratified option (a), 2026-11-24):
    `schema.py` MIGRATIONS gains the verbatim-D1 tuple as version 8 (+ the two
    indexes) with `SCHEMA_VERSION = 8` and base STATEMENTS untouched (the R7
    pin); `app/db/history.py` (new) ships `KINDS`/`SOURCES` and `record(db,
    user_id, track_id, kind, source)` — caller owns the transaction, ONE
    INSERT, `occurred_at = now_utc()`, `ValueError` on bad kind/source or a
    missing track — and NOTHING else (the read helpers are U3's; a test pins
    no premature reads). `Transition` gains `user_id` as the last field
    (default `None`, existing constructions green); `feed` populates it from
    the driving state dict's `context.user_id` (malformed/missing → `None`,
    never raises); `seed` transitions stay `None`. `_dispatch`'s existing
    `old_state is None` branch threads a keyword-only `seed: bool` into
    `_apply_play`/`_apply_skip` (their only call sites are that loop;
    `ingest`'s signature and `main.py`'s wiring untouched); the two
    `_apply_*` call `history.record(..., "telemetry")` after the counter
    write inside the same `db.transaction()` frame ONLY when not seed,
    wrapped `try/except Exception: log` (the `_fire_event_sink` failure
    shape); seed moves counters exactly as today and writes zero history.
    `annotation_api.scrobble`'s true-set branch calls `history.record(db,
    cred["user_id"], track_id, "play", "subsonic")` post-`update_playback_stats`
    in the same batch transaction; `submission=false`/unknown-id write nothing.
    Dependency #44 (local-file-sync U06) verified landed on `develop`
    (`861c391`, PR #65) before building, per Q1.
  Did you run it:        YES
  What you observed: `test_history.py` (new, 52 tests) passed against the
    real implementation and the whole frozen contract is pinned there:
    PRAGMA shape == intent D1's verbatim DDL (six columns, `user_id` the only
    nullable text, one `tracks(id)` FK with `on_delete=CASCADE`, both CHECK
    strings, both indexes' exact column lists); version list exactly
    `[4, 5, 6, 7, 8]` on fresh AND on a hand-built v7-shaped file; base-only
    files never create the table; a second `migrate()` is row- and
    schema-identical with exactly one version-8 row; the attribution arms
    (real user / both spec NULL arms / four malformed shapes) each landed
    exactly one row; the seed pin showed counters moved (`play_count == 1`
    ×2) with the history table at ZERO rows; the forced-failure run was
    byte-identical to the control in all seven pipeline counters and every
    `tracks` row with two WARNINGs and `errors == 0`; the scrobble true-set
    wrote `(cred-user-7, track, 'play', 'subsonic')` rows and the crash-point
    probe showed the counter AND the row rolling back together in both
    directions. `cd backend && uv run pytest -q` → **1597 passed** (52 of
    them new on this branch: 1545 baseline at `861c391` + 52), ruff check +
    format clean. The frozen telemetry/subsonic sessions
    (`test_pipeline.py`, `test_telemetry_events.py`, `test_sessions_*.py`,
    `test_subsonic_annotation.py`, `test_subsonic_playlists.py`) are green
    UNMODIFIED — `git diff --name-only` shows no test file touched except the
    four version-list pins the documented bump duty requires
    (`test_db_migrate.py`, `test_repo_priorities.py`, `test_sync_file_meta.py`,
    `test_sync_scrobbles.py`). No frontend surface exists for this unit
    (backend discipline; `frontend/` untouched, its gates not applicable).
    Nothing the unit owns is unobservable from the test environment → COMPLETE.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - Ran `test_history.py` FIRST against an empty contract (red): the file
    failed at `from app.db import history` (no module) before any assertion,
    then — with `schema.py` at v7 — `test_migrations_ship_the_v4_through_v8_tuples`
    failed `assert [4, 5, 6, 7] == [4, 5, 6, 7, 8]`. Green only after the
    implementation landed (TDD discipline).
  - Read `PRAGMA table_info(playback_history)` / `foreign_key_list` /
    `index_info` off a migrated temp DB → six columns exactly D1's
    types/nullability (`user_id TEXT` notnull 0; `id` pk), one FK
    `track_id → tracks.id` with `on_delete=CASCADE`, both CHECK strings
    present in `sqlite_master.sql`, `idx_playback_history_user_time` ==
    `['user_id','occurred_at']`, `idx_playback_history_track` == `['track_id']`.
  - Built a v7-shaped file by hand (base STATEMENTS + v4–v7 DDL + four
    `schema_version` rows + a real track), called `migrate()` → version list
    `[4, 5, 6, 7, 8]`, the pre-existing track kept, `record` accepted
    `(None, 1, 'skip', 'subsonic')`.
  - Inserted with `user_id="ha-user-1"` between two `now_utc()` captures →
    exactly one row, `occurred_at` bracketed by the captures and matching the
    invariant-16 fixed-width `…T…….……Z` regex, `id == 1`.
  - Monkeypatched `app.db.history.record` to raise, replayed the SAME event
    stream on two temp DBs (control vs faulty) → `plays/skips/errors/...`
    counters dict byte-identical, projected `tracks` rows byte-identical,
    history empty in the faulty DB, `boom["raised"] == 2` (the fault really
    fired), exactly two WARNING records on `app.telemetry.pipeline`,
    `errors == 0`, and a fresh pipeline on the same DB still applied events
    and (fault cleared) wrote history again — the swallow wedged nothing.
  - Seeded via the `old_state is None` marker for two entities (the exact
    shape tests/test_pipeline.py uses for the restart/reconnect re-announce)
    → `plays == 2`, `tracks.play_count == [1, 1]`, `SELECT * FROM
    playback_history` `== []` (the seed pin's two-claim form: counters moved,
    rows absent).
  - Fed a real `state_changed` whose `new_state` carried
    `context.user_id="ha-user-1"` → exactly one row `("ha-user-1", 'play',
    'telemetry')` naming the new track's id; fed the six unattributable
    context shapes (absent key / None / user_id None / non-dict / list /
    int) → each exactly one row with `user_id IS NULL` and `errors == 0`
    (never raised into the worker).
  - Fed a content-change skip (position 10 of 200, new track) with
    `context.user_id="ha-user-9"` → rows `[('ha-user-9', abc-id, 'skip'),
    ('ha-user-9', def-id, 'play')]` — the skip names the track that was left.
  - `GET /rest/scrobble?id=tr-<a>&id=tr-<b>` over TestClient with the seeded
    credential → two rows `(cred-user-7, <id>, 'play', 'subsonic')`, each
    counter moved (`play_count == 1`, `last_played` stamped); the five
    true-arm spellings (absent/true/TRUE/1 — absent defaulting true per
    fact 8) each wrote one row; the six non-true spellings (false/FALSE/0/
    yes/banana/true1) wrote ZERO rows with counters frozen; `id=good&
    id=tr-999999` → error 70, zero rows, counters at baseline, no minted
    tracks row.
  - Crash-point probe BOTH directions: `record` raising on the second id →
    both `play_count == 0`, `last_played NULL`, history empty (the row for
    the first id rolled back with its counter); `record` succeeding then
    raising after the first id → same empty state. Neither
    row-without-counter nor counter-with-row was reachable.
  - Mutated the implementation ten ways (throwaway harness, deleted after use):
    seed-fence-off (10 failed), swallow-removed (1), attribution-always-None
    (3), skip-attribution-dropped (1), subsonic-writer-removed (8),
    validate-kind-removed (6), validate-source-removed (6),
    validate-track-removed (1), stamp-not-now-utc (22) — ALL NINE CAUGHT.
    The tenth mutant survived: bypassing `db.execute` for `db.conn.execute` —
    an equivalent mutant (same aiosqlite connection, same in-flight `BEGIN`
    frame), so no behavioural claim is left unpinned.
  - `scripts/check_contract_consistency.py` → PASS (1 pre-existing WARN,
    unrelated: `bridge_disabled` in intent 5's spec).
  - Read the DDL side-by-side against intent.md:176-185 → column definitions
    character-identical; the indexes differ only by `IF NOT EXISTS` (the
    migrate-on-every-startup idempotency the module docstring requires; the
    same adjustment v6/v7 made).

NOT VERIFIED — implemented but not exercised, and why
  - Container build / `docker compose up` and live HA/MA smoke — manual
    (human) work per the tests-only device policy (2026-10-12); not the point
    of this unit, so not BLOCKED.
  - Real Home Assistant `context.user_id` semantics (which changes stamp the
    acting user vs None) — driven from fact 1's documented delivered-state
    shape with raw dicts through `MockHAListener`/`pipeline.ingest`; the
    threading is pinned either way, the upstream stamping rule is HA's.
  - The `sync` writer arm (`source='sync'`) — this unit only makes it
    admissible (SOURCES + the CHECK); intent 9's U2 lands the caller. Its
    admissibility is pinned (`record(..., 'sync')` succeeds in
    `test_playback_history_lands_on_a_fresh_database`'s sibling and the
    parametrized arms reject only non-members), its production call site is
    U2's surface.
  - FK cascade behaviour on track delete — pinned as a PRAGMA fact
    (`on_delete=CASCADE`); no track-delete flow exists to exercise it, and
    delete semantics are another intent's surface.
  - Scale (window reads via `idx_playback_history_user_time`) — the index
    exists with its frozen columns; the reads are U3's and so is the
    range-scan claim.

DEVIATIONS — anything not done as the unit specified
  - None to the frozen contract. Two judgement calls inside it, both pinned:
    (1) `record` validates `user_id` is `str | None` (ValueError) beyond the
    three arms the contract names (kind/source/missing-track) — a non-string
    attribution is unmatchable by every U3 read and would land a permanently
    invisible row; the frozen contract's "…" list is a minimum, and the check
    precedes the INSERT so nothing half-writes.
    (2) The missing-track arm is a named `ValueError` (as specified) rather
    than the FK's `IntegrityError`; the spec names ValueError, so this is the
    spec, implemented with a pre-check so the caller learns the cause before
    the INSERT attempt.
  - Test adjustments were ONLY the four documented version-list pin files
    (bump duty recorded in `test_db_migrate.py`'s comment and
    `test_repo_priorities.py`'s docstring): `[4,5,6,7] → [4,5,6,7,8]`,
    `[4,5,6,SCHEMA_VERSION] → [4,5,6,7,SCHEMA_VERSION]`, `SCHEMA_VERSION == 7
    → == 8`, plus the two test names carrying the stale version list
    (`…v4_v5_v6_and_v7_tuples → …v4_through_v8_tuples`). No assertion outside
    the version lists was altered; no frozen telemetry/subsonic test was
    touched.

GATES
  cd backend && uv run pytest -q
    1597 passed, 1 warning in ~176s  (the one warning is the pre-existing
    Starlette `testclient` httpx deprecation from the venv, present on the
    baseline run too; baseline at 861c391: 1545 passed — the +52 are
    tests/test_history.py)
  cd backend && uv run ruff check .
    All checks passed!
  cd backend && uv run ruff format --check .
    128 files already formatted
  (frontend gates: not applicable — backend-only unit, `frontend/` untouched)

UNKNOWN — behaviour you could not explain
  - none.

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - The frozen snippet's `(state or {}).get("context", {}).get("user_id")`
    reads literally only when `context` is absent or a dict; a
    `context: None`/non-dict raises AttributeError, contradicting the same
    sentence's "malformed/missing context → None, never raises". Implemented
    the sentence's stated behaviour (isinstance-guarded chain), which agrees
    with the snippet on every shape the snippet handles without raising.
  - For the skip transition the driving dict is taken to be `new_state` (the
    delivery that left the track carries the acting user; `old_state` carries
    the skipped track's identity, which comes from the session). The frozen
    phrase "the new_state/old_state dict that drove the transition" reads the
    same way.
  - `record`'s "one INSERT" is read as exactly one `db.execute` of the INSERT
    plus one pre-read for the missing-track arm the contract itself demands;
    `record` opens no transaction (pinned).
  - "cred_user_id" in the subsonic contract = the authenticated credential
    row's `user_id` (the row the auth step already resolved); no header is
    consulted on this surface (invariant 7 belongs to the REST surface, and
    the supervisor-injected header names the *viewing* user — facts 1-2).
  - Test names that hardcode a stale version list were renamed
    (`…v4_through_v8…`); renaming a test name is not adjusting an assertion,
    and both files' docstrings were updated to record the duty.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - None raised by this unit. B1–B3 unchanged.
