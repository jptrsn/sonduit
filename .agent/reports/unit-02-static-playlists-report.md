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

Commit: `e8af77f` (pushed to `origin/ai-dlc/playlist-engine/unit-02-static-playlists`).

## Step 2 — Static item repositories + trigger (a)

Files modified/created:

- `backend/app/db/playlists.py` — `_require_owned` / `_require_static` (the
  no-existence-leak + kind guards), `_ITEM_SELECT` (the D7 item shape:
  membership JOIN `tracks` LEFT JOIN the owner's `user_ratings`),
  `get_items` (static branch; smart branch lands in S3), `add_items` (the
  (a) trigger: validate-all → one transaction → `_insert_items` → return
  updated membership), `remove_item` (dense renumber), `move_item` (clamp +
  dense renumber, FR-1.4), `_renumber` / `_renumber_to`.
- `backend/app/db/__init__.py` — S2 exports (`add_items`, `get_items`,
  `move_item`, `remove_item`, `PlaylistItemNotFound`).
- `backend/tests/test_playlist_items.py` — 14 tests, criteria 5–9.

OBSERVED (all from `tests/test_playlist_items.py` on the real `db` fixture):

| action | result | criteria |
|---|---|---|
| `test_adding_unindexed_item_indexes_it_exactly_once` | exactly one `tracks` row with the supplied metadata, `play_count` 0, `date_added` between the test's before/after `now_utc()` reads | 5 |
| `test_adding_already_indexed_item_is_a_noop_for_tracks` | no new row; `date_added` byte-identical; stored title/artist untouched despite a different payload (invariant 3) | 5 |
| `test_items_append_at_dense_positions_in_order` | 4 items → positions 0..3 in request order | 6 |
| `test_readding_existing_member_is_a_noop` | re-adding `b` keeps its position (1) and title; `c` appends at 2 | 6 |
| `test_duplicate_refs_in_one_request_yield_one_row` | two refs to `dup` → one track + one membership, "First" title wins | 6 |
| `test_mid_batch_failure_leaves_no_partial_state` | `db.execute` fault-injected on the 2nd item's track insert (call #4 of the batch): `add_items` raises, **0** membership rows, **0** new tracks (the first item's track row rolled back with the batch); the connection then succeeds a clean add (positive control) | 7 |
| `test_remove_renumbers_dense` | removing position 1 of 4 → survivors at 0,1,2 | 8 |
| `test_remove_non_member_raises`, `test_move_non_member_raises` | `PlaylistItemNotFound`; state unchanged | 8 |
| `test_move_repositions_and_renumbers_dense` | `c` from 2 → 0 renumbers `a`/`b` dense | 8 |
| `test_move_clamps_out_of_range_positions` | `position -5` → 0; `99` → n−1 (survivors keep relative order) | 8 |
| `test_item_ops_on_smart_playlist_raise_kind_error` | add/remove/move on a smart playlist → `PlaylistKindError("smart_playlist_readonly")` | 8 |
| `test_get_items_static_shape_and_order` | membership in position order; each row has exactly the 15 D7 keys | 9 |
| `test_get_items_rating_is_the_owners` | unrated → 0 (COALESCE); alice 77 vs bob 55 on the same membership | 9 |

ASSUMPTIONS:

1. `get_items(db, user_id, playlist)` takes the already-fetched playlist
   meta dict (the API fetches via `get_playlist`, which enforces
   ownership); the repository does not re-check ownership.
2. `move_item`'s clamp uses 0..n−1 of the *current* membership (n = member
   count); the spec says "clamped into 0..n−1".
3. The fault-injection point (call #4) was chosen as the 2nd item's track
   insert — the first item's track row is then provably rolled back, which
   is exactly the "no track row from the failed batch" clause.
4. `get_items`' smart branch raises `NotImplementedError` until S3 lands
   (plan: S3 replaces it with the compiler-backed evaluation).

DEVIATIONS: none beyond Step 1's DEVIATION 1 (reentrant transaction), which
S2 exercises (the (a) batch's nested `get_or_insert_track` calls).

Commit: `0133e4b` (pushed to `origin/ai-dlc/playlist-engine/unit-02-static-playlists`).

## Step 3 — Smart membership evaluation

Files modified:

- `backend/app/db/playlists.py` — `get_items`' smart branch now executes
  `compile_items(rules, user_id)` (the unit-01 compiler, D4) via `db.query`
  and projects the rows onto the shared D7 item shape (the compiler's row
  set minus the `mb_*` anchor columns, which are not in the API shape) with
  a 0-based ordinal `position`. `_ITEM_KEYS` names the D7 shape once.
- `backend/tests/test_playlist_items.py` — extended with 4 criterion-10
  tests on the same 5-track / two-owner fixture as the unit-01 semantic
  suite.

OBSERVED (all from `tests/test_playlist_items.py` on the real `db` fixture):

| action | result | criteria |
|---|---|---|
| `test_smart_items_exactly_the_compilers_result` | `rating >= 50` (alice) → exactly [s1, s3] in `rating DESC`, `limit 2` respected, positions 0/1, the owner's rating column (90/55), each row exactly the 15 D7 keys (no `mb_*`); the same rule without limit returns the full set | 10 |
| `test_smart_vacuous_rules_are_the_everything_playlist` | `ALL []` → all 5 tracks, positions 0..4 (the compiler's `(1 = 1)`) | 10 |
| `test_smart_track_count_agrees_with_membership` | `list_playlists` track_count = 3 (full membership, `limit 1` ignored) while `get_items` returns exactly 1 row (limit applied, `title ASC` first) | 10 |
| `test_smart_evaluation_is_owner_scoped_both_ways` | the same `rating >= 50` rule: alice → [s1, s3] (90/55), bob → [s4] (95); `rating = 95`: alice → ∅, bob → [s4] — A's rule never sees B's ratings, and vice versa | 10 |

ASSUMPTIONS: none new (Step 2's assumption 4 is superseded: the smart
branch is implemented; `playlist` must be the owner-fetched meta carrying
parsed `rules`).

DEVIATIONS: none.

Commit: (see ledger — S3 commit).

## Review round 1

All four findings addressed in one fix commit; no finding rebutted — F1
and F2 are facts, F3 and F4 are judgment calls that stand on inspection
(the double parse is provably redundant per read; the guard is provably
dead code given the membership check above it).

- **F1 (major, fact): the three membership mutations never re-stamped
  `playlists.updated_at`.** D6 (intent, "CRUD surface and ownership")
  settles "`updated_at` re-stamped via `now_utc()` (invariant 16) on every
  mutation (rename, rules, membership)"; `rename_playlist` and
  `update_rules` did, `add_items`/`remove_item`/`move_item` did not.
  **fixed** (commit `4545526`): each of the three item-op transactions
  now runs `UPDATE playlists SET updated_at = ? WHERE id = ? AND user_id =
  ?` (`now_utc()`) after the mutation/renumber. New test
  `test_membership_mutation_restamps_updated_at` (one parametrized test
  over the three ops, mirroring
  `test_rename_restamps_updated_keeps_created`): forces `updated_at` to a
  known 1970 stamp via direct UPDATE, runs the op, asserts
  `updated_at != old` and `updated_at >= created_at`, `created_at`
  byte-identical. Guards D6.
- **F2 (minor, fact): stale module docstring.** "Static item operations
  (trigger (a)) and smart membership evaluation follow in the next build
  steps" — both shipped in this PR (S2/S3). **fixed** (commit `4545526`):
  the docstring now describes the full module surface (per-user CRUD for
  both kinds, the trigger-(a) item ops, smart evaluation via the unit-01
  compiler — D5/D6/D4).
- **F3 (minor, judgment): a smart row's `rules_json` was parsed +
  validated once in `_meta` and again in `_track_count` per read,
  multiplied per playlist by `list_playlists`.** **fixed** (commit
  `4545526`): `_track_count` takes `rules: SmartRules | None = None` and
  the three read paths (`_meta_with_count` / `list_playlists` /
  `get_playlist`) pass the parsed rules `_meta` already produced, so each
  smart row parses and validates exactly once per read. Behaviour
  unchanged by construction (same `validate_rules` output feeds
  `compile_count`); the suite is the check.
- **F4 (nit, judgment): unreachable `max(len(order) - 1, 0)` in
  `move_item`'s clamp.** `track_id in order` (checked just above) implies
  `len(order) >= 1`, so the inner `max` can never bind. **fixed** (commit
  `4545526`): `min(max(position, 0), len(order) - 1)`, with a comment
  recording why the empty-list guard is unneeded.

GATES re-run tails (full tree, post-fix):

    uv run pytest -q:              483 passed, 1 warning in 33.52s
    uv run ruff check .:           All checks passed!
    uv run ruff format --check .:  60 files already formatted

OBSERVED additions:

- `test_membership_mutation_restamps_updated_at` (3 parametrized cases on
  the real `db` fixture) → with the pre-fix code (stashed) all three
  cases failed: `updated_at` was still the forced 1970 stamp after
  add/remove/move. With the fix: each op re-stamps `updated_at`
  (>= `created_at`) and `created_at` is byte-identical — D6's "every
  mutation" clause now holds for membership too (negative control
  recorded; the harness sees the known-present re-stamp, per the
  protocol's trap note).
- F3: no behaviour change by construction; the pre-existing smart
  evaluation / track-count / owner-scoping tests (criteria 2 and 10)
  passed unmodified — 480 → 483, the only new tests are the three F1
  cases.

Invariants: none added — the round brings the code into line with an
existing settled sentence (D6), not a new fact.

## Review round 2 (pre-merge minors)

Round-2 verdict: APPROVE (no blocker/major); the two minor/nit findings
were fixed pre-merge per the repo's established pattern, none rebutted.

- **N1 (minor, fact — test gap): the `add_items` payload contract was
  untested.** The unit spec's `add_items` requires "title required,
  provider/provider_item_id non-empty (validated before any DB write)"
  and D5 pins the `mb_*`/unknown keys as rejected, but no test exercised
  an invalid payload. **fixed** (commit `3633e09`): one parametrized
  test `test_invalid_item_payload_rejected_before_any_row` in
  `tests/test_playlist_items.py` (6 cases: missing title, blank title,
  blank provider, blank provider_item_id, non-dict item, unknown key
  `mb_track_id`). Each case asserts `ValueError` from both entry
  points — `create_playlist(items=…)` (zero `playlists` rows: the
  rolled-back batch leaves nothing) and `add_items` on an existing
  static playlist (zero `tracks` and zero `playlist_items` rows) —
  mirroring `test_invalid_rules_rejected_before_any_row`.
- **N2 (nit, fact): stale module docstring.** Line 1 claimed "unit-02
  criteria 5-9" although the file also holds the D6 membership re-stamp
  pin (round 1) and the criterion-10 smart-evaluation tests (S3).
  **fixed** (commit `3633e09`): "unit-02 criteria 5-10 (+ the D6
  membership re-stamp pin)".

GATES re-run tails (full tree, post-fix):

    uv run pytest -q:              489 passed, 1 warning in 33.45s
    uv run ruff check .:           All checks passed!
    uv run ruff format --check .:  60 files already formatted

OBSERVED additions:

- `test_invalid_item_payload_rejected_before_any_row` (6 parametrized
  cases on the real `db` fixture) → every invalid payload raises
  `ValueError` from both `create_playlist(items=…)` and `add_items`,
  with zero `playlists`/`tracks`/`playlist_items` rows afterwards.
  Negative control: with `_validate_item_payload` temporarily
  disabled, the `non-dict` and `unknown-mb-track-id` cases fail — the
  latter is the load-bearing one: `TRACK_FIELDS` (the track layer)
  explicitly *accepts* `mb_*` as lazy-indexing fields, so the
  item-payload allowlist is the sole enforcement point of D5's `mb_*`
  rejection (a regression would let `mb_track_id` flow into
  `tracks.mb_track_id` via a playlist add). The other four cases stay
  green in that state via `get_or_insert_track`'s own field
  validation (defense in depth) and remain pinned by the zero-rows
  clause.
- No production code changed: 483 → 489; the only new tests are the
  six N1 cases.

Invariants: none added — the round adds coverage for the existing D5
contract (and corrects the test file's own docstring), not a new fact.
