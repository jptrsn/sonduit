# Phase report — unit-02-static-playlists

## Step 1 — Playlist CRUD repositories

Files created/modified:

- `backend/app/db/playlists.py` — exceptions (`PlaylistNotFound`,
  `PlaylistItemNotFound`, `PlaylistKindError` carrying the API error type),
  `_validate_name`, `_get_row`, `_meta` (smart rows carry the parsed
  `SmartRules`), `_track_count` (static = membership count; smart =
  `compile_count`), `_validate_item_payload` (D5 allowlist — `mb_*` and
  unknown keys rejected), `_insert_items` (the trigger-(a) core shared with
  S2's `add_items`: validate-all-before-write, dedup, dense append,
  idempotent), `create_playlist`, `list_playlists`, `get_playlist`,
  `rename_playlist`, `update_rules`, `delete_playlist`.
- `backend/app/db/__init__.py` — re-exports the S1 surface (S2/S3 extend).
- `backend/app/db/database.py` — `Database.transaction` is now reentrant
  (no-op passthrough when the connection is already in a transaction; the
  outermost frame owns BEGIN/COMMIT/ROLLBACK). See DEVIATION 1.
- `backend/tests/test_playlist_repos.py` — 24 tests, criteria 1–4.

OBSERVED (all from `tests/test_playlist_repos.py` on the real `db` fixture):

| action | result | criteria |
|---|---|---|
| `test_create_static_and_smart_stamp_now_utc` | both kinds get `created_at`/`updated_at` inside the before/after `now_utc()` window, equal at creation | 1 |
| `test_smart_playlist_stores_canonical_rules_json` | stored `rules_json` re-parses and re-serializes byte-identical; the parsed tree equals the input rules | 1 |
| `test_invalid_rules_rejected_before_any_row` | unknown-field rules raise the grammar's ValidationError; `SELECT COUNT(*) FROM playlists` = 0 afterwards | 1 |
| `test_kind_guards_on_create` (rules-on-static, smart-without-rules) | `PlaylistKindError("static_playlist_no_rules")` / `ValueError`; no row written | 1 |
| `test_items_on_smart_rejected` | `PlaylistKindError("smart_playlist_readonly")`; no row written | 1 |
| `test_blank_or_long_name_rejected` ("", "   ", 201 chars), `test_padded_name_stored_stripped` | blank/>200 rejected; "   Padded   " stored as "Padded" | 1 |
| `test_create_static_with_items_indexes_them` | 2 items → 2 tracks + 2 membership rows, `track_count` 2 | 1 (S2 pins the (a) semantics) |
| `test_list_shows_only_owner_ordered_by_name` | alice sees [Alpha, Zeta], never bob's; bob sees only his own | 2 |
| `test_foreign_playlist_is_invisible`, `test_missing_playlist_is_none` | foreign id → `None` / not listed (no existence leak) | 2 |
| `test_track_count_static`, `test_track_count_smart` | static count = membership rows; smart count = `compile_count` (2 of 4 rated ≥50) | 2 |
| `test_rename_restamps_updated_keeps_created` | name changes; `created_at` byte-identical; `updated_at` re-stamped | 3 |
| `test_rename_foreign_raises_not_found`, `test_rename_validates_name` | foreign → `PlaylistNotFound`; blank name → `ValueError` | 3 |
| `test_update_rules_smart_only`, `test_update_rules_foreign_raises_not_found` | smart rules replace + reparse equal; static → `PlaylistKindError`; foreign → `PlaylistNotFound` | 3 |
| `test_delete_removes_row_and_memberships_keeps_tracks` | delete → True; row + 2 memberships gone (FK cascade), `tracks` count unchanged | 4 |
| `test_delete_second_time_false`, `test_delete_foreign_returns_false` | second delete → False; foreign delete → False, owner's row intact | 4 |

ASSUMPTIONS:

1. **S1 shape adjustment (plan is a record, not a contract):** the plan put
   "smart `track_count` in `list_playlists`" under S3, but criterion 2 (an
   S1 criterion) requires `track_count` for both kinds, so `_track_count`
   (smart via `compile_count`) landed in S1; S3 is now smart `get_items` +
   criterion 10 only. Likewise `_insert_items` (the trigger-(a) core)
   landed in S1 because `create_playlist(items=…)` for the context-menu
   instant-create must "go through the same path as `add_items`" (D5) and
   criterion 1 tests items-on-smart rejection; S2's `add_items` reuses the
   same core rather than duplicating it.
2. `create_playlist` returns the same meta shape as `get_playlist` (with
   `track_count`), so the API layer has one shape to serialize.
3. `PlaylistKindError` carries the API error type in `.error_type`
   (`smart_playlist_readonly` / `static_playlist_no_rules`) for unit-03's
   400 mapping.
4. Name validation validates the *stripped* value against 1–200 ("a padded
   name is stored stripped").

DEVIATIONS:

1. **`app/db/database.py` `Database.transaction` reentrancy** — outside the
   unit's declared file scope, forced by D5 + criterion 7: the all-or-nothing
   batch must run `get_or_insert_track` (which opens its own transaction —
   invariant 2's single write path, D5's mandatory route) inside the batch's
   single `BEGIN IMMEDIATE`; SQLite rejects a nested `BEGIN IMMEDIATE`
   (`cannot start a transaction within a transaction`, verified). The
   passthrough is behaviour-invariant for every existing top-level caller
   (verified: the pre-existing 438-test suite green). A future caller that
   accidentally nests now gets one commit (the outermost) — the only correct
   SQL semantics.

Commit: (recorded in the ledger after commit+push.)
