# Phase report — unit-02-sqlite-database

UNIT 02 (sqlite-database): COMPLETE

## GO/NO-GO CHECK

- What it was: container verification (docker build / `docker compose up`) —
  the standing GO/NO-GO item from U1.
- Did you run it: NO
- What you observed: n/a — excluded from this unattended run by the tests-only
  device policy (2026-10-12). U2 carries no completion criterion that
  requires a container: every unit criterion is observable through the pytest
  suite (aiosqlite on temp files) and a live uvicorn host run (executed in
  the Dockerfile's exact CMD form, see OBSERVED). The image shipping the new
  code is unexercised, as in U1 — a packaging check left for the human,
  listed in NOT VERIFIED.

## OBSERVED — actions you took and results you saw

Schema and connection (step 1, commit `f21a167`):

- `test_journal_mode_is_wal` (opened a `Database` on a temp file, ran
  `PRAGMA journal_mode`) → `"wal"` — unit criterion 1.
- `test_foreign_keys_are_enabled` → `PRAGMA foreign_keys` = 1 (invariant 1).
- `test_busy_timeout_is_set` → `PRAGMA busy_timeout` > 0 (5000 ms applied).
- `test_migrate_is_idempotent` (ran `migrate()` twice on the same file) →
  identical `sqlite_master` snapshot after both runs, and exactly one
  `schema_version` row at version 1 — criterion 2.
- `test_all_spec_tables_exist` (introspection) → `tracks`, `playlists`,
  `playlist_items`, `user_ratings`, `schema_version` all present — criterion 3.
- `test_all_spec_indexes_exist` → `idx_tracks_provider_item`,
  `idx_smart_playlist_filter`, `idx_user_ratings_user`, `idx_playlists_user`
  all present.
- `test_tracks_carry_musicbrainz_anchor_columns` → `mb_track_id`,
  `mb_album_id`, `mb_artist_id` on `tracks` (spec §6.2).
- `test_playlists_carry_user_id` + `test_playlist_covering_index_shape` →
  `playlists.user_id` present (spec §6.1); `idx_playlists_user` columns are
  exactly `(user_id, is_smart, name)`.
- `test_data_dir_env_wins` / `test_falls_back_to_data_dir_or_cwd` →
  `SONDUIT_DATA_DIR` env var resolves to `<dir>/sonduit.db`; without it, the
  dev host (no `/data`) resolves to CWD-relative `data/sonduit.db`.

Repositories (step 2, commit `4d02a34`):

- `test_new_track_is_inserted_with_utc_date_added` → `created is True`, all
  supplied fields (incl. `mb_track_id`) persisted, `play_count`/`skip_count`
  0, `last_played`/`last_skipped` NULL, `date_added` between `now_utc()`
  before/after the call and ending in `Z` — criterion 4a.
- `test_repeat_returns_existing_row_without_rewriting` → second
  `get_or_insert_track` with different fields → `created is False`, same
  `id`, same `date_added`, title unchanged, `COUNT(*)` for the key = 1 —
  criterion 4b.
- `test_same_item_id_from_another_provider_is_a_distinct_row` →
  `(local, item-1)` and `(spotify, item-1)` get distinct ids (invariant 4).
- `test_provider_track_uniqueness_is_enforced_at_the_database` → raw
  duplicate INSERT (bypassing the repository) raises
  `sqlite3.IntegrityError` — `uq_provider_track` is real, not just code.
- `test_insert_requires_a_title` / `test_insert_rejects_unknown_fields` /
  `test_insert_rejects_empty_provider` → `ValueError` before any write.
- `test_rating_upserts_per_track_and_user` → alice 42 then 87 (upsert, one
  row) and bob 13 → exactly `[("alice", 87), ("bob", 13)]` — criterion 5.
- `test_rating_boundary_values_are_persisted` (0/10/50/100) → stored as
  given; `test_rating_out_of_range_is_rejected` (-1/101/1000) →
  `ValueError`, zero rows in `user_ratings`; `test_rating_requires_an_existing_track`
  → `LookupError`.
- `test_played_increments_play_count_and_sets_last_played` (two plays) →
  `play_count` 2, `last_played` set with `Z` suffix; `test_skipped_...` →
  `skip_count` 1, `last_skipped` set; `test_played_does_not_touch_skip_state`
  → skip state untouched; `test_unknown_event_is_rejected` → `ValueError`;
  `test_playback_stats_require_an_existing_track` → `LookupError` —
  criterion 6.
- `test_search_matches_title_artist_and_album` → search "midnight" hits the
  title, "nova" hits artists of two tracks, "ORBITAL" (upper-case) hits the
  album — case-insensitive, all three fields — criterion 7a.
- `test_search_ignores_like_wildcards_in_the_term` → search "100% pure"
  matches only the literal "100% Pure" track (LIKE metacharacters escaped).
- `test_pagination_covers_every_row_exactly_once` (25 rows, pages of 10 at
  offsets 0/10/20) → `total` 25 on every page, 25 unique ids across pages,
  first page exactly ids 25..16 (newest first; id DESC tie-break makes it
  deterministic) — criterion 7b.
- `test_search_and_pagination_compose` → filtered totals (3 for "Artist 0",
  3 for "Artist 1") with offset/limit returning the right single row (id 7).
- `test_rating_join_is_user_filtered` → unrated reads 0; after alice=74 and
  bob=12 on the same track, alice's listing shows 74 and bob's shows 12 —
  the join is per caller (invariant 6).
- `test_header_value_is_the_stable_user_id` / `_stripped` /
  `test_missing_header_resolves_to_default_user` /
  `test_blank_header_resolves_to_default_user` → header value (stripped) is
  the user_id; `None` and blank → `"default"` (invariant 7).

App wiring (step 3, commit `fd1728f`):

- `test_health_reports_db_ok` (TestClient `GET /api/health` with lifespan) →
  200, body exactly `{"status": "ok", "db": "ok"}` — criterion 8.
- `test_health_under_ingress_prefix_reports_db_ok`
  (`GET /api/sonduit/api/health` + `X-Ingress-Path: /api/sonduit`) → 200,
  same body — criterion 8 under the ingress shape (invariant 14).
- `test_health_reports_unavailable_when_database_is_closed` → with the DB
  open, `db: "ok"`; after closing it out from under the running app, the
  next request → 200 `{"status": "ok", "db": "unavailable"}` — the
  unavailable branch is still reachable.
- Live server, Dockerfile's exact CMD form on the host (`uv run --frozen
  uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8199`,
  `SONDUIT_DATA_DIR` pointed at a fresh temp dir to simulate the `/data`
  mount) → `curl /api/health` → `{"status":"ok","db":"ok"}`;
  `curl -H 'X-Ingress-Path: /api/sonduit' /api/sonduit/api/health` → same
  body; the data dir gained `sonduit.db` + `sonduit.db-wal` + `sonduit.db-shm`
  (WAL sidecars visible on disk); clean shutdown logged.
- `sqlite3` on the live-run file after shutdown → `PRAGMA journal_mode` =
  `wal`, `schema_version` = 1, all five tables and the four explicit indexes
  present in the file the real server created.
- No dependency change: `aiosqlite>=0.20` was already in
  `backend/pyproject.toml` (locked at 0.22.1) per the unit's mandated stack
  (invariant 11), so `uv.lock` is untouched and reproducible.

## NOT VERIFIED — implemented but not exercised, and why

- `docker build` / `docker compose up` (image build, container startup, the
  new DB code under the real Supervisor `/data` mount): manual (human)
  verification per the tests-only device policy (2026-10-12). The exact CMD
  form was verified on the host (see OBSERVED); the image itself is
  unexercised, as in U1.
- Supervisor watchdog polling the real app: requires a Supervisor; the URL
  shape was verified in U1, and the `db` field it now reports is pinned by
  tests.
- Real multi-process write contention (the `busy_timeout` path against a
  competing process): the single-connection serialization (invariant 17) and
  WAL are exercised, but no second process contended for the lock in this
  run.
- WAL crash recovery / checkpoint behaviour on abnormal termination: not
  exercised; only clean shutdown was observed.
- Per-user playlist CRUD: out of this unit's scope (playlist-engine intent);
  the schema and covering index exist but no code writes `playlists` yet.

## DEVIATIONS — anything not done as the unit specified

- The U1 health/ingress tests pinned the placeholder body `db:
  "unavailable"`; unit criterion 8 supersedes that placeholder, so those
  assertions were updated to `db: "ok"`. This is the intended contract
  change the unit calls for, not a silent fix — the old test
  `test_health_returns_ok_with_db_unavailable` is replaced by
  `test_health_reports_db_ok` (+ the unavailable branch gets its own test).
- "Covering index for playlist queries" (unit scope) is interpreted as
  `idx_playlists_user ON playlists(user_id, is_smart, name)` — it covers the
  per-user playlist listing query. No index was added beyond the two named
  in spec §4 plus the two named in the unit.
- Spec §4's `tracks.rating` column is kept in the DDL (the unit says the
  schema is spec §4 *extended by* §6), but the repository layer never writes
  it: per-user ratings live in `user_ratings` (invariant 6) and
  `list_tracks` returns the joined per-user rating. Recorded in invariant 16.
- `set_user_rating` / `update_playback_stats` raise `LookupError` for an
  unknown `track_id` instead of no-oping (the unit is silent; the event
  pipeline that decides what a missing track means is a later intent).
- `list_tracks` ordering is `date_added DESC, id DESC` (the unit specifies
  search + pagination but no order); newest-first fits the US-03 library
  view and the id tie-break makes pages deterministic when timestamps match.

## GATES

`uv run pytest -q` (verbatim tail, final tree at `fd1728f`):

```
......................................................                   [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/fastapi/testclient.py:1
  /Users/oblivious/Documents/sonduit/backend/.venv/lib/python3.12/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture/warnings.html
54 passed, 1 warning in 0.27s
```

`uv run ruff check .` (verbatim tail):

```
All checks passed!
```

`uv run ruff format --check .` (verbatim tail):

```
21 files already formatted
```

## UNKNOWN — behaviour you could not explain

- none. (The single pytest warning is the pre-existing starlette TestClient
  deprecation inside `fastapi/testclient.py`, unchanged from U1. A
  CPython-sqlite3 DeprecationWarning about numbered `?N` placeholders with
  sequence bindings appeared during step 2 and was eliminated by design —
  see ASSUMPTIONS.)

## ASSUMPTIONS

- DB file location (recorded as invariant 15): `SONDUIT_DATA_DIR` wins, else
  `/data` when it exists (the HA mount), else CWD-relative `data/`. The
  Dockerfile already exports `SONDUIT_DATA_DIR=/data`, so the container is
  unaffected and host runs work with no env var.
- "Sane busy_timeout" = 5000 ms (invariant 1 leaves it open).
- All DATETIME values are stored as fixed-width UTC ISO-8601 TEXT
  (`...Z`), stamped by `app.db.now_utc()` (invariant 16) — chosen so
  lexicographic order equals chronological order.
- Single shared connection as writer+reader (invariant 17) — the minimal
  reading of the unit's "single writer connection or queue".
- `duration` is INTEGER seconds (Music Assistant convention); no unit column.
- `list_tracks` default page size is 50; the default user id is the literal
  string `"default"`.
- `list_tracks` uses named `:params` with a dict for the repeated search
  pattern: CPython 3.12 deprecates (and 3.14 will reject) numbered `?N`
  placeholders bound via a sequence, and the stack pins `>=3.12` — avoiding
  the deprecation kept the suite warning-free.

## BLOCKERS

- none raised. (B1 from U1 remains open and untouched.)
