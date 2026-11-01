# Phase report — unit-03-provider-priority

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
