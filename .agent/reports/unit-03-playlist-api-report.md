# Phase report — unit-03-playlist-api

UNIT 03 (playlist-api): COMPLETE

All 3 steps committed and pushed (0da23f9, f84faa5, 7cb1b1f) on
`ai-dlc/playlist-engine/unit-03-playlist-api`; 521 tests pass (489 at
branch base, +32 this unit); ruff check and ruff format clean.

Verification policy: tests-only — no container (adaptation 4: build steps
execute in the main session).

## GO/NO-GO CHECK

What it was: the unit's 12 completion criteria (per-user CRUD over HTTP,
error shapes, no existence leak, item operations incl. the (a) trigger
end-to-end, computed smart membership, the rule-fields catalog, ingress,
the two user journeys, quality gates).
Did you run it: YES
What you observed: every criterion → the OBSERVED entries that cover it (per
step, full tables in the Step sections):

| # | Criterion | Covered by (OBSERVED) |
|---|---|---|
| 1 | `GET /playlists`: current user only (header + default), ORDER BY name, track_count both kinds | Step 1: `test_list_only_current_user_ordered_by_name`, `test_list_missing_header_resolves_default_user`, `test_list_track_count_both_kinds` |
| 2 | `POST /playlists`: 201 both kinds (with/without items), smart rules reflected, invalid rules 422 naming the condition, rules-on-static 400, items-on-smart 400, bad name 422 | Step 1: `test_create_static_and_smart_201`, `test_create_smart_reflected_in_get`, `test_create_invalid_rules_422_naming_condition`, `test_create_rules_on_static_400`, `test_create_items_on_smart_400`, `test_create_blank_or_overlong_name_422` |
| 3 | `GET /{id}`: meta + rules (smart) + track_count; foreign → 404 no leak | Step 1: `test_get_meta_rules_and_track_count`, `test_get_foreign_playlist_404_no_leak` |
| 4 | `PATCH /{id}`: rename both kinds, rules smart-only (400 otherwise), re-stamp updated_at, created_at unchanged, empty 422, foreign 404 | Step 1: `test_patch_rename_both_kinds_restamps_updated`, `test_patch_rules_smart_only`, `test_patch_empty_body_422`, `test_patch_foreign_404` |
| 5 | `DELETE /{id}`: 204, memberships gone, tracks survive, second 404 | Step 1: `test_delete_204_cascades_memberships_keeps_tracks` |
| 6 | `GET items` (static): position order, D7 shape, owner rating | Step 2: `test_get_items_static_shape_order_rating` |
| 7 | `GET items` (smart): exact set, sort, limit | Step 2: `test_get_items_smart_exact_set_sort_limit` |
| 8 | `POST items`: trigger (a) end-to-end (track row + membership, UTC stamp, metadata), 200 = updated membership, re-add no-op byte-identical, smart 400, missing title 422 no writes | Step 2: `test_post_items_trigger_a_end_to_end`, `test_post_items_readd_noop_date_added_unchanged`, `test_post_items_on_smart_400`, `test_post_item_missing_title_422_no_writes` |
| 9 | `DELETE item` 204 dense renumber; `PATCH items` (move) 200 clamped; non-member 404 | Step 2: `test_delete_item_204_renumbers_dense`, `test_move_item_200_renumbers_clamped`, `test_item_ops_non_member_404`, `test_item_ops_foreign_playlist_404` |
| 10 | `GET /playlists/rule-fields` == `rule_fields_catalog()` verbatim | Step 3: `test_rule_fields_is_the_unit_01_catalog_verbatim`, `test_rule_fields_under_ingress_prefix` |
| 11 | Ingress parity: `GET /playlists` and `POST items` bare vs prefixed | Step 1: `test_get_playlists_under_ingress_prefix`; Step 2: `test_post_items_under_ingress_prefix` |
| 12 | Journeys: (i) context-menu instant create; (ii) rule-editor rating-driven membership | Step 3: `test_journey_context_menu_instant_create`, `test_journey_rule_editor_rating_driven_membership` |

## OBSERVED (consolidated; full per-step tables in the Step sections)

- Step 1 (CRUD): D7 routes and shapes over HTTP; user resolution honours
  X-Remote-User-Id and falls back to the default user; the structured error
  model — 404 `playlist_not_found` (foreign and non-existent ids identical),
  400 kind errors with their `error_type`, standard pydantic 422s whose
  entry carries the failing rule node in `input`; rename re-stamps
  `updated_at` only; delete cascades memberships but keeps `tracks`.
- Step 2 (items): the (a) trigger over HTTP — one POST indexes an unindexed
  track (supplied metadata, fresh UTC stamp, `play_count` 0) and stores the
  membership in the same batch, returning the updated membership; re-adding
  leaves `date_added` byte-identical and the metadata untouched; smart
  playlists reject item operations with `smart_playlist_readonly`; a missing
  `title` is a 422 with zero DB writes; remove renumbers dense; move clamps;
  non-members and foreign playlists 404.
- Step 3 (rule-fields + journeys): `GET /playlists/rule-fields` returns the
  unit-01 catalog verbatim (asserted for equality against the module
  constants) and is not shadowed by the `{playlist_id}` route; the
  context-menu flow creates playlist + memberships + tracks in one POST;
  the rule-editor flow's smart membership recomputes on each read as ratings
  move tracks across the threshold.

## NOT VERIFIED

- **Container (docker build / `docker compose up`)** — deferred to the
  morning per the tests-only device policy (adaptation 1). No unit
  criterion requires a container; behaviour is fully observed by the suite
  (TestClient over a temp DB, DB assertions below the HTTP surface).
- **One flaky full-suite failure (pre-existing, outside this diff)**: a
  single full-suite run reported 1 failed / 520 passed; 8 subsequent
  full runs were 521 passed, and the HA-listener tests pass in isolation
  and on re-run. Matches the flake the PR-10 round-2 reviewer recorded on
  the U2 tree (`test_ha_listener.py::test_handshake_auth_get_states_subscribe_in_order`,
  intent-2 websocket handshake timing). Not fixed: intent-2 territory,
  deliberately out of scope (AGENTS.md: raise, don't silently fix).

## DEVIATIONS

1. **`app/db/__init__.py` re-exports `validate_rules`** — outside the unit's
   declared file scope; the API needs it to run grammar validation before
   the kind/ownership path (a bad rule on a foreign playlist must 404, not
   422). Pure re-export; no behaviour change.
2. No other deviations; `app/db/playlists.py` and `app/playlists/rules.py`
   are untouched.

## GATES (orchestrator's final runs)

```
$ cd backend && uv run pytest -q
521 passed, 1 warning in 36.34s
$ cd backend && uv run ruff check .
All checks passed!
$ cd backend && uv run ruff format --check .
63 files already formatted
```

## ASSUMPTIONS

(Consolidated from the step sections.)

1. `RuleFieldsOut` is not defined as a model: D7 pins the endpoint as
   `rule_fields_catalog()` *verbatim* and the test asserts equality against
   the unit-01 constants — a response model would be a second source of
   truth.
2. An empty PATCH body (`{}`) is 422 ("provide name and/or rules").
3. The kind-error 400 `detail` sentences are mapped in the API handler from
   `error_type` (the repository exception carries the type, not the sentence).
4. Grammar 422s carry the failing node in each entry's `input` (U1 validates
   leaves at parse time, so `loc` is `()`); `ctx` is dropped — it embeds a
   non-serializable `ValueError`.

## BLOCKERS

None.

## UNKNOWN

- None: the single flaky full-suite failure is attributed to the recorded
  pre-existing HA-listener websocket handshake flake (see NOT VERIFIED);
  every observed result otherwise follows D6/D7, invariants 7/14, or the
  U1/U2 contracts.

## Commits

| Step | SHA | Subject |
|---|---|---|
| S1 | `0da23f9` | CRUD endpoints (criteria 1–5, ingress) |
| S2 | `f84faa5` | item endpoints (criteria 6–9, ingress) |
| S3 | `7cb1b1f` | rule-fields + journeys (criteria 10–12) |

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

## Review round 1

Verdict: CHANGES_REQUESTED (2 major, 3 minor, 1 nit). F5 (the phase-report
header) was already fixed by the orchestrator in `d411959` before this
round and is not re-addressed. All five remaining findings fixed in
`c93d789`; none rebutted.

- **F1 (major, fact): fixed (c93d789).** The app-level `ValidationError` /
  `ValueError` handlers are gone from `register_playlist_error_handlers`;
  the three specific domain handlers (`PlaylistNotFound` /
  `PlaylistItemNotFound` / `PlaylistKindError`) are registered app-wide
  exactly as before (the providers.py pattern). The playlist routes now
  convert their own validation failures locally (module helpers
  `_as_request_validation_error` / `_validated` in `app/api/playlists.py`)
  into `RequestValidationError` — grammar entries are
  `exc.errors(include_url=False, include_input=True, include_context=False)`
  (the failing node stays in `input`); repository ValueErrors are
  `[{"loc": ("body",), "msg": str(exc), "type": "value_error"}]` — and
  FastAPI's built-in handler serves them with the standard 422 shape.
  `PlaylistKindError` (a `ValueError` subclass) is explicitly re-raised so
  its 400 handler keeps owning it. Regression pin:
  `test_telemetry_counter_corruption_still_500s` — corrupts
  `app.state.telemetry.counters` to a dict carrying 1 of the 7 D10 keys,
  canaries that `TelemetryCounters.model_validate` really raises on it,
  and asserts `GET /api/telemetry` answers **500** (the pre-PR-11
  behaviour the canary comment at `app/api/telemetry.py:50-52` documents —
  verified by reading the route: `model_validate(pipeline.counters)`
  raising is the route's only uncaught-error path, and no base-class
  handler remains to rewrite it).
- **F2 (major, fact): fixed (c93d789).** `patch_playlist_route` validates
  both operands before the first write: `validate_rules(body.rules)`
  (already present) and `_validate_name(body.name)` (imported from
  `app.db.playlists`, the finding's prescribed option — the repo's name
  check) now run before `update_rules` / `rename_playlist`. Pin:
  `test_patch_rules_and_blank_name_422_no_rules_persisted` — PATCH
  `{"rules": <valid new rules>, "name": "   "}` → 422, and the subsequent
  GET returns the OLD rules with `updated_at` byte-identical (no commit,
  no re-stamp).
- **F3 (minor, fact): fixed (c93d789, by deletion).** The dead
  `isinstance(exc, RequestValidationError)` guard and its false comment
  were removed with the `ValueError` handler; a grep over `backend/`
  confirms nothing of it remains (no `exception_handler(ValidationError)`,
  no `exception_handler(ValueError)`, no dead guard, no false comment).
  The finding's premise verified against the installed fastapi 0.143.0:
  `RequestValidationError`'s MRO is
  `RequestValidationError → ValidationException → Exception` — not a
  `ValueError` — so the guard was indeed unreachable.
- **F4 (minor, fact): fixed (c93d789).** Added
  `test_create_smart_without_rules_422_nothing_persisted` (POST
  `{"name": …, "is_smart": true}` → 422 carrying the repository
  ValueError entry; `GET /playlists` empty — nothing persisted) and
  `test_patch_blank_name_422_no_mutation` (PATCH `{"name": "   "}` → 422;
  DB name and `updated_at` unchanged).
- **F6 (nit, judgment): fixed (c93d789), with one deviation from the
  proposed mechanism** (recorded below). Static detail responses now
  omit the `rules` key entirely; smart detail still carries it. Pins:
  `test_get_meta_rules_and_track_count` (extended — the static half now
  asserts `"rules" not in body`) and a new assertion in
  `test_patch_rename_both_kinds_restamps_updated` (the PATCH detail route
  serves the same shape).

**F6 mechanism deviation (evidence):** the finding prescribed "in
`_detail`, return the dict WITHOUT the `rules` key". Verified against
fastapi 0.143.0: with a `response_model`, `serialize_response` re-validates
whatever the route returns (dict included) against the response model, so
a keyless dict serializes back to `"rules": null` (reproduced in
isolation: both a model instance and a dict without the key answered
`{"id": 1, "name": "x", "rules": None}`). What achieves the finding's
goal — the response omits the key for static, `PlaylistDetailOut.rules`
stays an optional field defaulting to None, and `response_model_exclude_none`
is NOT used — is `response_model_exclude_unset=True` on the two detail
routes: `_detail` already leaves `rules` *unset* for static playlists
(the repository meta carries no `rules` key), so exclude_unset drops it,
and the shared `_DETAIL_KWARGS` dict keeps GET and PATCH in lockstep. The
six base fields are always set by the repository meta, so nothing else can
be excluded.

**ASSUMPTIONS (this round):**

1. Precedence corner case: for a STATIC playlist, a PATCH sending valid
   `rules` AND an invalid `name` now answers the name 422 (previously the
   kind 400 fired first, because the kind check lives inside
   `update_rules`). Both are D7 error types; the finding's prescribed fix
   (validate the name up front, mutations in the existing
   rules-then-rename order) entails this ordering; no test pinned the old
   precedence. The finding's F2 repro case (smart playlist) and every
   previously pinned case keep their exact status.
2. `_validate_name` is imported as a private from `app.db.playlists`
   (the finding's prescribed option); `app/db/playlists.py` is untouched
   (the unit spec's file-scope guard holds).

**NOT VERIFIED (this round):**

- Container checks — tests-only policy, unchanged.
- The F1 pin exercises the telemetry route with an injected stub pipeline
  (the real `TelemetryPipeline.counters` cannot be corrupted without
  breaking the loop's own invariants). What is pinned is the load-bearing
  part: `model_validate` raising inside a non-playlist route must answer
  500, which holds iff no app-level base-class handler exists.

**GATES re-run (fixed tree, before the docs commit):**

```
$ cd backend && uv run pytest -q
525 passed, 1 warning in 34.45s
$ cd backend && uv run ruff check .
All checks passed!
$ cd backend && uv run ruff format --check .
63 files already formatted
```

(525 = 521 at the branch base + the 4 new tests of this round.)

**OBSERVED additions:**

- `test_create_smart_without_rules_422_nothing_persisted` → 422, detail
  entry `{"loc": ["body"], "msg": "a smart playlist requires rules",
  "type": "value_error"}` (the tuple `("body",)` in its JSON wire form),
  zero playlists persisted.
- `test_patch_blank_name_422_no_mutation` → 422; the DB row's name is
  still "old" and `updated_at` byte-identical.
- `test_patch_rules_and_blank_name_422_no_rules_persisted` → 422; the GET
  returns the pre-patch rules; `updated_at` byte-identical.
- `test_telemetry_counter_corruption_still_500s` → `GET /api/telemetry`
  with a corrupt counters dict answers 500. Negative control:
  re-registering the pre-fix app-level `ValidationError` handler on a
  scratch app makes the identical scenario answer 422 — the pin is
  sensitive to exactly this fix (harness canary in the test:
  `model_validate` on the corrupt dict really raises).
- `test_get_meta_rules_and_track_count` (extended) → the static detail
  carries no `rules` key; the smart detail still carries the parsed rules.
- All 521 pre-existing tests green, including the D7 422 shapes
  (`test_create_invalid_rules_422_naming_condition`'s failing-node-in-
  `input` assertion now flows through the new local conversion), the 400
  kind errors, the 404s, and FastAPI's own body-validation 422s (the
  missing-title item test) — per the finding's note,
  `RequestValidationError` is a different class and keeps the default 422.


