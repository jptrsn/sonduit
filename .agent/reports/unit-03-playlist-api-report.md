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

## Step 2 — Item endpoints

Files modified/created:

- `backend/app/api/playlists.py` — `ItemsAdd` / `ItemMove` /
  `PlaylistItemOut` (the D7 item shape) models and the four item routes:
  `GET /playlists/{id}/items`, `POST /playlists/{id}/items` (200, updated
  membership — trigger (a) end-to-end), `DELETE /playlists/{id}/items/{track_id}`
  (204), `PATCH /playlists/{id}/items` (200, the renumbered membership).
  Shared `_owned_playlist` (fetch-first, so foreign ids 404 before any
  item operation runs).
- `backend/tests/test_playlist_items_api.py` — 11 tests, criteria 6–9 +
  the items ingress half of 11.

OBSERVED (all from `tests/test_playlist_items_api.py` on the shared
`client` fixture; DB assertions through `client.app.state.db`):

| action | result | criteria |
|---|---|---|
| `test_get_items_static_shape_order_rating` | stored membership in position order; every row exactly the 15 D7 keys; owner rating 42, unrated 0 (COALESCE) | 6 |
| `test_get_items_smart_exact_set_sort_limit` | `rating >= 50` + `limit 1` + `rating DESC` → exactly [s1] with the owner's rating column | 7 |
| `test_post_items_trigger_a_end_to_end` | one POST → exactly one `tracks` row (supplied metadata, `play_count` 0, `date_added` UTC ISO-8601) + one membership; 200 body = updated membership | 8 |
| `test_post_items_readd_noop_date_added_unchanged` | re-add → 200, membership unchanged, `date_added` byte-identical, stored title untouched | 8 |
| `test_post_items_on_smart_400` | 400 `smart_playlist_readonly` | 8 |
| `test_post_item_missing_title_422_no_writes` | 422 (pydantic body validation) with zero `tracks`/`playlist_items` rows | 8 |
| `test_delete_item_204_renumbers_dense` | 204; survivors at 0,1 in dense order | 9 |
| `test_move_item_200_renumbers_clamped` | `position: -5` → clamped to 0; 200 body renumbered dense | 9 |
| `test_item_ops_non_member_404` | DELETE and PATCH move on a non-member → 404 `playlist_item_not_found` | 9 |
| `test_item_ops_foreign_playlist_404` | GET/POST items on a foreign playlist → 404 (fetch-first) | 9 |
| `test_post_items_under_ingress_prefix` | `POST items` bare vs under `X-Ingress-Path` → identical bodies | 11 (ingress half) |

ASSUMPTIONS: none new.

DEVIATIONS: none (U1/U2 files untouched).

Commit: (recorded in the ledger after commit+push.)

## Step 3 — Rule-fields endpoint + end-to-end journeys

Files modified:

- `backend/app/api/playlists.py` — `GET /playlists/rule-fields` returning
  `rule_fields_catalog()` (unit-01) verbatim; registered before
  `/playlists/{playlist_id}` so the path parameter cannot shadow it.
- `backend/tests/test_playlist_items_api.py` — 4 more tests (criterion 10
  + the criterion-12 journeys).

OBSERVED:

| action | result | criteria |
|---|---|---|
| `test_rule_fields_is_the_unit_01_catalog_verbatim` | body == `rule_fields_catalog()` exactly (non-trivial `fields`); not shadowed by `{playlist_id}` | 10 |
| `test_rule_fields_under_ingress_prefix` | identical body under `X-Ingress-Path` | 10 |
| `test_journey_context_menu_instant_create` | one `POST /playlists` with 2 items → 201 with `track_count` 2; exactly 1 playlist, 2 memberships, 2 tracks in one round trip; items readable in order | 12(i) |
| `test_journey_rule_editor_rating_driven_membership` | smart playlist matches `rating >= 50`; `set_user_rating` (repository level, no ratings API in v1) at 95 pulls s2 in above s1 (90); dropping s2 to 10 removes it — membership recomputed on each read | 12(ii) |

ASSUMPTIONS: none new.

DEVIATIONS: none (U1/U2 files untouched).

Commit: (recorded in the ledger after commit+push.)
