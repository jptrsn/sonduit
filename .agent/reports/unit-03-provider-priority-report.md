# Phase report — unit-03-provider-priority

UNIT 03 (provider-priority): COMPLETE

## GO/NO-GO CHECK

- What it was: the D4 table with **exactly one consumer** must be
  observable — set a priority, and a plan for an un-indexed candidate
  visibly re-pins to the user's preferred in-scope sibling, while every
  other plan form stays byte-identical.
- Did you run it: YES
- What you observed: with priority `{local--1: 0, spotify--s: 1}` and a
  local sibling row sharing the candidate's recording id,
  `build_plan(provider="spotify--s", item_id="T1")` returns the item with
  `provider == "local--1"`, `provider_item_id == "loc-1"`, recomposed
  `local--1://track/loc-1` uri, row-supplied title (observed
  `"Get Lucky (24/96)"` — the LOCAL row's, not the Spotify raw's), `track`
  still null; the mock log stays `["music/item_by_uri"]` (one call, no
  re-rank MA traffic). All six no-rerank cases observed separately;
  playlist/track_id plans byte-identical with and without priority rows.
  Failed PUTs leave the old list intact (observed via follow-up GETs);
  the exclude-branch defect reproduces (`OperationalError near "("`) with
  the fix reverted and passes with it.

## Completion-criteria mapping (unit spec order)

1. v3 migration (fresh + idempotent re-run, one v3 row) —
   `test_repo_priorities` (mirrors test_db_migrate style).
2. PUT→200 + GET ordered `(priority, provider_id)` + UTC `updated_at`;
   second PUT replaces (no merge) — `test_priorities_api` + repo tests.
3. 422s with no DB write: duplicate id; unknown id → 422
   `unknown_provider` (specific-class handler); `-1`/`1.5`/`"0"`/`true`
   (StrictInt) — `test_priorities_api` (parametrized, each followed by a
   GET proving the old list).
4. Per-user isolation (A vs B; no header → default user) — api tests.
5. D4 re-rank pins the in-scope preferred sibling (`provider`, `uri`,
   metadata from the row; `track` null) — `test_playback_plan`.
6. No-rerank cases (a)–(f), each observed: no priority rows; prefers
   candidate; no sibling; out-of-scope sibling (invariant 19);
   `track_id` pin honored; playlist plans byte-identical — api+plan tests.
7. Dedup key: mb wins across differing titles; case/whitespace fallback
   within `DURATION_BUCKET_SECONDS`; +6 s / differing artist /
   NULL-vs-non-NULL rejected; NULL/NULL matches — `test_playback_plan`.
8. Duality GET/PUT bare vs `X-Ingress-Path` — `test_priorities_api`.
9. Gates — below.

## NOT VERIFIED

- Container checks: none applicable (no Dockerfile/compose change) —
  manual (human), tests-only policy.
- Real-MA behaviour: none touched (re-rank is DB-side only; the single
  `music/item_by_uri` contract was U1/U2 scope and is regression-pinned).
- SPA consumption (U4/U5).

## DEVIATIONS

- Orchestrator-found defect (fixed in Step 2, negative control recorded):
  `find_sibling_tracks` exclude branch emitted invalid SQL (missing
  `AND`); latent at Step 1 (no callers; Step 1's only sibling test used a
  pseudo-row). Now pinned by a real-row test that fails when reverted.
- Criterion 5's illustrative provider ids (`filesystem--1`, `spotify--2`,
  `sp-1`) are unreachable through the frozen MockMA (its item store
  answers fixture URIs); the test uses the same-shape candidate
  (`spotify--s`/`T1`, recording id derived from the fixture's own
  `external_ids`) with a `local--1` sibling — the criterion's assertions
  are unchanged.
- Candidate-side mb anchor is `musicbrainz_recordingid` (via
  `normalize.MB_RECORDING`), not `musicbrainz_trackid` — matches
  sonduit's existing `tracks.mb_track_id` convention (normalize.py:25-35).
- Dedup-key + exclude-branch tests live in `test_playback_plan.py` (this
  step's explicit instruction) rather than the repo file that labeled
  them "Step 2's".

## GATES (orchestrator's own final verbatim runs, from `backend/`)

```
uv run pytest -q:             660 passed, 3 skipped, 1 warning in 36.03s
uv run ruff check .:          All checks passed!
uv run ruff format --check .: 78 files already formatted
```

## UNKNOWN

- none

---

## Step 1 — schema v3 + repo + routes

Scope: schema v3 (`user_provider_priority` + index), `app/db/priorities.py`
repo layer, `GET/PUT /api/me/provider-priority` on the playback router,
plus the two new test files. Step 2's `plan.py` re-rank NOT touched.

### Files

- `backend/app/db/schema.py` — `SCHEMA_VERSION = 3`; the two v3 statements
  verbatim from the unit spec (table + `idx_user_provider_priority_user`),
  IF NOT EXISTS pattern; docstring bullet for the new table.
- `backend/app/db/priorities.py` (new) — `DURATION_BUCKET_SECONDS = 5`,
  `list_priority`, `replace_priority` (single `db.transaction()`,
  `now_utc()` stamps), `find_sibling_tracks` (single WHERE: mb-branch OR
  metadata-branch, `IS` for NULL-safe equality, `t.id != :exclude` only
  when the row carries `id`); raw SQL per invariant 5.
- `backend/app/db/__init__.py` — imports + `__all__` for the three
  functions + the constant.
- `backend/app/api/playback.py` — `PriorityItemIn` (`StrictInt`,
  `Field(ge=0)`), `PriorityReplaceBody`, `PriorityItemOut`,
  `PriorityListOut`, `UnknownProvider(LookupError)`,
  `_check_priority_duplicates` (router-local `RequestValidationError`,
  invariant 23), the two routes (validations before any DB write), and the
  `UnknownProvider` specific-class handler (structured **422**
  `unknown_provider`) inside `register_playback_error_handlers`.
- `backend/tests/test_repo_priorities.py` (new), `backend/tests/
  test_priorities_api.py` (new).

### OBSERVED — verbatim tails

`uv run pytest -q tests/test_repo_priorities.py tests/test_priorities_api.py`:

```
21 passed, 1 warning in 0.26s
```

`uv run pytest -q` (full suite; baseline 625 passed, 3 skipped + 21 new):

```
646 passed, 3 skipped, 1 warning in 35.68s
```

`uv run ruff check .` / `uv run ruff format --check .`:

```
All checks passed!
78 files already formatted
```

Behaviour actually exercised (not just the green counts):

- `test_fresh_db_migrates_to_version_3_with_table_and_index` asserts
  `schema_version` == [3] and both objects in `sqlite_master` on the
  migrated fixture DB (criterion 1 first half).
- `test_migrate_rerun_on_v2_shaped_file_records_v3_once` drops the v3
  table + version row on a real file (the exact v2 state), runs
  `migrate()` twice, and sees exactly one v3 row + table + index back
  (criterion 1 second half, test_db_migrate.py style).
- `test_replace_priority_bad_row_leaves_old_rows_intact` seeds two rows,
  PUTs a list whose second row has `priority: "1"` (str) — the
  `ValueError` lands after the DELETE inside the transaction, and the
  follow-up `list_priority` returns the OLD two rows (single-transaction
  rollback observed, not just asserted).
- `test_duplicate_provider_id_422_no_write`,
  `test_unknown_provider_id_422_no_write` (body
  `error.type == "unknown_provider"`, detail names `tidal--9`), and
  `test_bad_priority_422_no_write[-1 / 1.5 / "0" / True]` each GET the
  old two-row list back after the 422 — no partial replace (criterion 3).
- `test_second_put_replaces_no_merge`: one-row PUT after a two-row PUT →
  GET shows only `spotify--2` (criterion 2 replace half).
- `test_users_see_only_their_own_lists`: alice PUTs 1 row, bob 2, each
  GET sees only own; headerless GET is `{"items": []}` (criterion 4).
- `test_routes_answer_identically_bare_and_under_ingress`: PUT under
  `X-Ingress-Path: /api/sonduit` == bare GET == ingress GET; the
  ingress empty-items PUT clears the bare GET (criterion 7).

### ASSUMPTIONS

- Unknown-provider check source: one `scope.list_config()` read (all
  provider_config ids) rather than N `get_enabled` calls — same rows,
  one query. An *unconfigured* provider raises (D4: "validated against
  provider_config"), even though scope treats unconfigured as in-scope.
- `UnknownProvider` detail text: `provider {id!r} has no provider_config
  row` — the unit requires the offending id to be named; wording free.
- Duplicate-422 is checked in request order (first repeat is reported in
  `loc`); pydantic field errors (StrictInt/ge) naturally precede it since
  parsing runs before the body executes.
- `find_sibling_tracks` excludes `t.id != :exclude` only when the input
  dict carries `id` (real row vs candidate pseudo-row, per the brief).
  Dicts with extra keys bind fine (sqlite3 named-param mapping).
- Bool priority: `True` rejected at the repo too (`isinstance(bool)`
  guard, matching `set_user_rating`'s pattern), belt over the API's
  StrictInt.

### DEVIATIONS

- None. `plan.py`, `app/ma/`, `frontend/`, `pyproject.toml` untouched; no
  new dependencies; no existing test adjusted.

commit pending orchestrator

## Step 2 — re-rank integration

### Files

- `backend/app/playback/plan.py` — D4 re-rank hook in the un-indexed
  `(provider, item_id)` branch ONLY, after the one `music/item_by_uri`
  enrichment (call count unchanged). `_candidate_pseudo_row` builds the
  dedup-key inputs from the enriched raw dict via the *same* helpers
  `_item_from_raw` now uses (`_title_from_raw` / `_album_from_raw` /
  `_duration_from_raw`), so projection and sibling search cannot drift;
  `mb_track_id` comes from the raw item's own `external_ids` under
  `normalize.MB_RECORDING` only ("musicbrainz_trackid" never fills it —
  normalize.py:29-31). `_pick_sibling` keeps in-scope providers only
  (invariant 19, per-provider result cached), requires a priority row for
  the sibling's provider, picks lowest with ties by `provider_id` asc
  (SQL returns provider asc; strict `<` keeps the first seen), and the
  sibling wins only STRICTLY below the candidate's own priority
  (unranked candidate = `math.inf`; equal keeps candidate). Winner
  re-pinned via `_item_from_row(winner, None)` with `track` forced back
  to `null` (criterion 5). Zero MA calls added, zero writes.
- `backend/app/db/priorities.py` — orchestrator-found defect (found by
  orchestrator review of Step 1; negative control reproduced
  `OperationalError: near "(": syntax error` before the fix, now pinned
  by `test_find_sibling_tracks_excludes_a_real_rows_own_id`): the exclude
  branch built `WHERE t.id != :exclude ((...)` — missing `AND`. Fixed to
  `exclude = "t.id != :exclude AND " if "id" in row else ""`.
- `backend/tests/test_playback_plan.py` — 14 new tests (below); imports
  only extended (`plan_module`, `find_sibling_tracks`, `now_utc`,
  `replace_priority`, `LOCAL`, `MB_RECORDING`, `MB_LOCAL_RECORDING`).

### OBSERVED

`uv run pytest -q tests/test_playback_plan.py tests/test_priorities_api.py
tests/test_repo_priorities.py tests/test_playback_api.py` → `95 passed`
(81 baseline + 14 new). `uv run pytest -q` FULL →
`660 passed, 3 skipped, 1 warning in 38.92s` (baseline 646+3 skipped, +14,
zero regressions). `uv run ruff check .` → `All checks passed!`;
`uv run ruff format --check .` → `78 files already formatted`.

New tests (all PASSED, `-v` observed):
criterion 5 `test_rerank_pins_preferred_in_scope_sibling` (pins
local--1/loc-1 — provider/provider_item_id/uri recomposed from the
sibling, `track` null, metadata from the ROW — observed
`title == "Get Lucky (24/96)"` ≠ raw's "Get Lucky"; invariant-2 DB
snapshot before/after byte-identical incl. the un-indexed candidate never
indexed; per-user: "other-user" pins SPOTIFY);
call-count is asserted inside it: `_ma_calls(mock) ==
["music/item_by_uri"]` — the re-ranked GET makes EXACTLY one
`music/item_by_uri` and zero other MA commands.
No-rerank (a) `test_rerank_no_priority_rows_keeps_candidate`;
(b) `test_rerank_candidate_preferred_or_tied_keeps_candidate` (0<1 and
the equal-numbers case); (c) `test_rerank_without_sibling_keeps_candidate`;
(d) `test_rerank_out_of_scope_sibling_never_wins` (provider_config
enabled=0 seeded via `db.execute` + `now_utc()`);
(e) `test_track_id_selector_never_reranks` (provider preserved, plan
identical with/without rows, items included);
(f) `test_playlist_plans_byte_identical_with_and_without_priorities`
(static AND smart, full-items compare, matching-metadata bait row never
used); structural half `test_rerank_hook_unreachable_from_pin_and_playlist_branches`
(monkeypatched `_rerank_candidate` raises → playlist + track_id builds
succeed, hook never reached).
Dedup-key direct-call cases: `test_dedup_key_mb_match_wins_across_differing_metadata`,
`..._fallback_matches_case_and_whitespace_variants`,
`..._fallback_rejects_plus_six_seconds`, `..._fallback_rejects_differing_artist`,
`..._null_duration_matches_only_null`.
Exclude-branch real row: `test_find_sibling_tracks_excludes_a_real_rows_own_id`
(seeded row WITH id → excludes itself, sibling still returned; same-key
pseudo-row without id → both included, provider asc). Negative control
observed: reverting the AND makes exactly this test fail
(`1 failed`), restoring makes it pass.

### ASSUMPTIONS

- Candidate URIs derived from the MockMA `_TRACKS_BY_URI` store: the only
  streaming candidate the mock answers is `spotify--s://track/T1`
  (SPOTIFY_TRACK, recording id `ma_fixtures.MB_RECORDING`) — used as the
  un-indexed candidate; the sibling is seeded sharing that fixture id
  (no hardcoded MB ids, no fixture edits). The unit spec's illustrative
  `spotify--2`/`sp-1` pair is unreachable by the frozen mock — NOT a
  FINDING since the mock answers a candidate of the same shape.
- Candidate-side mb extraction reads the raw item's OWN `external_ids`
  (contract wording), not `normalize.mb_ids` (which also scans nested
  album/artists) — stricter against the "musicbrainz_trackid never
  fills mb_track_id" rule.
- Same-(provider, provider_item_id) sibling: no explicit exclusion — a
  same-provider sibling carries the candidate's own priority number and
  can never be *strictly* lower, so the strict-lower rule already keeps
  the candidate.
- Fast path (no priority rows → return before `find_sibling_tracks` /
  `is_in_scope`, i.e. zero sibling SQL) kept behind the simple
  `_rerank_candidate(...) is None` contract rather than a flag.
- Scope checks are cached per provider inside the selection loop and run
  only for siblings that already beat the candidate (fewer SQL reads,
  identical outcome).
- Byte-for-byte comparisons exclude `generated_at` (a wall-clock
  `now_utc()` stamp, not plan content); items/selector/playlist compared
  in full.

### DEVIATIONS

- None to file ownership: `app/ma/`, `app/api/`, schema, `frontend/`,
  dependencies untouched; no fixture edited; no existing test adjusted.
  (The dedup-key unit cases and the exclude-branch test live in
  `test_playback_plan.py` per this step's explicit ownership/test
  instructions, though `test_repo_priorities.py` notes behaviour cases are
   "Step 2's" — ownership instruction wins; noted rather than moved.)

commit pending orchestrator

## Review round 1 — dispositions

Reviewer round-1 VERDICT: **APPROVE** (no blockers, no majors). B1/B2 not
re-reported.

| Finding | Severity | Disposition | Action |
|---|---|---|---|
| 1 | minor | ACCEPT-DOCUMENT | Incumbent-keeps tie rule documented in the `_pick_sibling` docstring (`backend/app/playback/plan.py`): a candidate–sibling priority tie is an incumbent-keeps decision — the candidate is what the user clicked, and re-pinning on a tie would silently override the click (intent.md D4's elaboration note "no explicit user pin is ever silently overridden"); the `priority >= own` skip encodes it. Pinned by `test_rerank_candidate_preferred_or_tied_keeps_candidate`. The unit spec and intent.md were deliberately NOT edited — they are human-owned contract inputs; the rule is pinned here instead. No code/test change. |
| 2 | nit | ACCEPT-DOCUMENT | ASCII-only `lower(trim(...))` limitation documented in the `find_sibling_tracks` docstring (`backend/app/db/priorities.py`): the frozen key inherits SQLite's ASCII-only `lower()`, so non-ASCII case variants (e.g. accented titles) never match the fallback branch (observed `lower('ÉCHO')` → `'Écho'`); inherent to the frozen key — SQL deliberately left on-spec (no Python-side casefold, which would deviate from the unit spec's frozen text). No code/test change. |

GATES re-run tails (sub-agent): `uv run pytest -q` → `660 passed, 3
skipped, 1 warning in 35.94s`; `uv run ruff check .` → `All checks
passed!`; `uv run ruff format --check .` → `78 files already formatted`.
