# Phase report — unit-03-playlist-api

## Step 1 — Playlist CRUD endpoints

Files modified/created:

- `backend/app/api/playlists.py` — S1 surface: `ItemPayload` /
  `PlaylistCreate` / `PlaylistPatch` / `PlaylistOut` / `PlaylistDetailOut`
  models (D7 shapes), the five CRUD routes, and
  `register_playlist_error_handlers` (the D7 structured error model:
  `playlist_not_found` / `playlist_item_not_found` → 404,
  `PlaylistKindError` → 400 with its `error_type`, `ValidationError` →
  standard pydantic 422 with the failing node carried in `input`,
  repository `ValueError` → 422 in the same envelope; FastAPI's own
  `RequestValidationError` keeps the standard 422 via an isinstance guard).
- `backend/app/main.py` — router included under `/api` + handler
  registration (the existing registration lines, nothing else).
- `backend/app/db/__init__.py` — re-exports `validate_rules` (the API
  validates grammar before the kind/ownership path so a bad rule on a
  foreign playlist still 404s, not 422s).
- `backend/tests/test_playlists_api.py` — 17 tests, criteria 1–5 + the
  ingress half of 11.

OBSERVED (all from `tests/test_playlists_api.py` on the shared `client`
fixture; DB assertions through `client.app.state.db`):

| action | result | criteria |
|---|---|---|
| `test_list_only_current_user_ordered_by_name` | only the header user's playlists, ORDER BY name, no `user_id` in the body | 1 |
| `test_list_missing_header_resolves_default_user` | no header → default user (invariant 7) | 1 |
| `test_list_track_count_both_kinds` | static = membership count, smart = compiled count, both correct on one list | 1 |
| `test_create_static_and_smart_201` | 201 + list shape (no `rules` key) for both kinds | 2 |
| `test_create_smart_reflected_in_get` | rules persisted, returned by `GET /{id}` (limit+sort round-trips) | 2 |
| `test_create_invalid_rules_422_naming_condition` | `op: "badop"` → 422 whose entry carries the failing node in `input` and names the op in `msg`; nothing persisted | 2 |
| `test_create_rules_on_static_400` | 400 `static_playlist_no_rules` | 2 |
| `test_create_items_on_smart_400` | 400 `smart_playlist_readonly` | 2 |
| `test_create_blank_or_overlong_name_422` | 422s, nothing persisted | 2 |
| `test_get_meta_rules_and_track_count` | meta + parsed `rules` + `track_count` | 3 |
| `test_get_foreign_playlist_404_no_leak` | foreign id → 404 `playlist_not_found`, identical to a non-existent id | 3 |
| `test_patch_rename_both_kinds_restamps_updated` | rename 200; `created_at` byte-identical, `updated_at` re-stamped | 4 |
| `test_patch_rules_smart_only` | smart rules update 200 + reflected; static → 400 `static_playlist_no_rules` | 4 |
| `test_patch_empty_body_422` | `{}` → 422 | 4 |
| `test_patch_foreign_404` | 404 `playlist_not_found` | 4 |
| `test_delete_204_cascades_memberships_keeps_tracks` | 204; memberships gone, `tracks` survive; second delete 404 | 5 |
| `test_get_playlists_under_ingress_prefix` | `GET /playlists` bare vs under `X-Ingress-Path: /api/sonduit` → identical bodies | 11 (ingress half) |

ASSUMPTIONS:

1. `RuleFieldsOut` is not defined as a model: D7 pins `GET
   /playlists/rule-fields` as `rule_fields_catalog()` *verbatim*, and the
   S3 test asserts equality against the unit-01 module constants — a
   response model would be a second source of truth for the same shape.
2. An empty PATCH body (`{}`) is 422 ("provide name and/or rules") — D7
   names the patch fields as optional individually but a no-op patch has no
   defined semantics, so it is rejected.
3. The kind-error 400 `detail` strings ("smart playlists are read-only" /
   "static playlists carry no rules") are mapped in the API handler from
   `error_type` (the repository exception carries the type, not the
   sentence).
4. Grammar 422s carry the failing node in each entry's `input` (U1 validates
   leaves at parse time, so `loc` is `()`); `ctx` is dropped because it
   embeds a non-serializable `ValueError`.

DEVIATIONS: none (U2 files untouched; `app/db/__init__.py` only gained a
re-export).

Commit: `0da23f9` (pushed to `origin/ai-dlc/playlist-engine/unit-03-playlist-api`).
