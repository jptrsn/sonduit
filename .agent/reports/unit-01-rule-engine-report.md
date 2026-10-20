# Phase report — unit-01-rule-engine

UNIT 01 (rule-engine): COMPLETE

All 3 steps committed and pushed (2174f9e, 0cd9bb6, 54d55d5) on
`ai-dlc/playlist-engine/unit-01-rule-engine`; 431 tests pass (227 at
baseline, +204 this unit); ruff check and ruff format clean.

Intent 3 `playlist-engine`, unit 01 "Rule Engine (grammar + JSON→SQL
compiler)". TDD discipline. Verification policy: tests-only — no container
(adaptation 4: build steps execute in the main session).

## GO/NO-GO CHECK

- **What it was:** the unit's 12 completion criteria
  (`.ai-dlc/playlist-engine/unit-01-rule-engine.md`) — the acceptance test.
- **Did you run it:** YES
- **What you observed:** every criterion maps to the tests below (full
  per-step OBSERVED tables in the Step sections).

| # | Criterion | Covered by (OBSERVED, step section) |
|---|---|---|
| 1 | Grammar accept: depths 1–5, group sizes ≤ 20, ≤ 50 leaves, limit+sort, sort w/o limit, vacuous groups | Step 1: `test_valid_rule_trees_parse` (12 cases incl. depth 5, 20 children, 50 leaves, limit bounds), `test_every_matrix_cell_accepts_iff_allowed`, `test_vacuous_groups_parse` |
| 2 | Grammar reject: each of the 13 named cases with a specific error | Step 1: `test_invalid_rule_trees_are_rejected_with_a_specific_error` — 24 table cases (all 13 required + node-unknown-key, root-leaf, unknown-root-key, missing/bad logic), each asserting its own message |
| 3 | Vacuous groups parse (both logics); semantics pinned in 7 | Step 1: `test_vacuous_groups_parse`; semantics in Step 3 (`test_vacuous_all_is_every_track`, `test_vacuous_any_is_nothing`, `test_nested_vacuous_group_follows_its_logic`) |
| 4 | Leaf compilation: exact expression + bind per field/operator; rating → COALESCE + rating-referencing; contains → escaped LIKE; dates textual | Step 2: `test_leaf_compiles_to_exact_expression_and_bind` (25 cases), `test_contains_escapes_like_wildcards_and_escape_char`, `test_rating_uses_the_owner_joined_value_never_tracks_rating`, `test_date_values_are_bound_verbatim_as_text` |
| 5 | Group compilation: AND/OR, parenthesized at every level, root WHERE = tree | Step 2: `test_root_logic_selects_the_joiner`, `test_nested_groups_are_parenthesized_at_every_depth`, `test_root_where_is_the_whole_tree`, `test_group_with_twenty_children_compiles` |
| 6 | Join gating: join iff rating referenced (condition or sort); sort on rating orders by COALESCE; no rating reference → no `user_ratings` (count) | Step 2 (as updated by Step 3 F1): `test_join_gating_for_counts_when_rating_unreferenced`, `test_join_present_when_a_condition_references_rating`, `test_join_present_when_only_the_sort_references_rating`, `test_join_present_when_nested_rating_reference`, `test_vacuous_groups_gate_count_join_by_conditions_only`. Items-query join is unconditional (see DEVIATION 1). |
| 7 | Semantics: nested sets, vacuous ALL=all/ANY=none, per-owner membership | Step 3: `test_nested_all_any_yields_exactly_the_expected_set`, `test_vacuous_all_is_every_track`, `test_vacuous_any_is_nothing`, `test_same_rule_differs_per_owner`, `test_rating_selects_the_owners_value`, `test_changing_the_owners_rating_changes_membership` |
| 8 | NULL semantics: last_played, artist, rating | Step 3: `test_never_played_matches_neither_side_of_a_date_comparison`, `test_null_artist_matches_neither_contains_nor_equals`, `test_never_rated_track_matches_rating_equals_zero` (renamed + flipped in review round 1 to D2 as written) |
| 9 | Injection safety: payload stays literal; %/_/\ literal | Step 3: `test_contains_payload_is_literal_and_leaves_tracks_intact`, `test_wildcards_in_values_behave_as_literals`, `test_backslash_in_value_is_literal`; Step 2: `test_injection_payload_is_only_a_bound_value` |
| 10 | Limit+sort determinism; no LIMIT without ORDER BY | Step 3: `test_limit_and_sort_return_exactly_limit_rows_in_order`, `test_repeated_executions_return_identical_order_including_ties`, `test_count_matches_items_membership_regardless_of_limit`, `test_limit_with_rating_sort_is_deterministic`; Step 2: `test_limit_is_emitted_only_with_order_by`, `test_no_limit_clause_without_limit` (string assertions) |
| 11 | `rule_fields_catalog()` == matrix + bounds (single source of truth) | Step 1: `test_catalog_matches_module_constants`, `test_catalog_covers_every_field_the_validator_knows`, `test_catalog_returns_a_fresh_structure` |
| 12 | Quality gates | GATES section below (orchestrator's final runs) |

## OBSERVED (consolidated; full per-step tables in the Step sections)

- Step 1 (grammar): 12 valid trees at every bound parse; all 77 field×operator
  cells accept iff in the D2 matrix; 24 invalid trees each rejected with their
  own message; `rule_fields_catalog()` equals the module constants verbatim.
- Step 2 (compile): 25 leaf cases compile to the exact expression + named
  bind; groups parenthesize at every depth (balanced-paren check through
  depth 5); the count query drops sort/limit; `contains` binds the escaped
  `%…%` pattern; an injection payload appears only in `params`, never in the
  SQL text.
- Step 3 (semantics, real SQLite): nested ALL/ANY return exactly the expected
  sets; `ALL []` = all 5 tracks, `ANY []` = none; the same rule yields
  different membership per owner (alice 2, bob 1, percy 0); NULL
   `last_played`/`artist` match neither comparison side and an unrated track
   matches `rating = 0` (via COALESCE) and no other rating predicate;
   `x'; DROP TABLE tracks; --` and `%`/`_`/`\`
  values behave as literals with `tracks` intact; limit+sort returns exactly
  `limit` rows in stable order across repeated executions; `compile_count`
  counts full membership regardless of `limit`.
- The suite exposed one real compiler bug (items join gating, fixed in S3 —
  F1) and pinned D2's `rating = 0` COALESCE semantics (F2: the suspected
  D2 contradiction was a misreading, resolved by fix in review round 1).

## NOT VERIFIED

- **Container (docker build / `docker compose up`)** — deferred to the
  morning per the tests-only device policy (adaptation 1). No unit
  criterion this run requires a container, so nothing here is blocked on
  it; the behaviour of this unit is fully observed by the suite (real
  temp-file SQLite + string assertions on compiled SQL).
- No other criterion is unverified: the intent makes no MA/HA calls, so no
  external behaviour is in scope.

## DEVIATIONS

1. **D4 join-gating wording** (Step 3, F1): items queries always carry the
   `user_ratings` join because their select projects `COALESCE(ur.rating, 0)
   AS rating` (D4's own items shape, D7's item shape); only `compile_count`
   is gated on rating references. Reverting the items query to
   "join iff referenced" breaks the projection on any tree that does not
   name rating. (Review round 1, F3: D4's wording was reworded to state
   this — kept for the record, no longer a live deviation.)
2. No other deviations; steps 1–3 stayed in their spec'd file scopes.
   (The former deviation 2 — D2 "rating = 0 (via COALESCE)" — no longer
   stands: review round 1, F1, fixed the predicates to the COALESCE'd
   expression, matching D2 as written; the suspected contradiction was a
   misreading of D2's NULL bullet, which covers the raw columns
   last_played/artist.)

## GATES (orchestrator's final runs, 2026-10-19)

```
$ cd backend && uv run pytest -q
431 passed, 1 warning in 32.79s

$ cd backend && uv run ruff check .
All checks passed!

$ cd backend && uv run ruff format --check .
57 files already formatted
```

## ASSUMPTIONS

(Consolidated from the step sections.)

1. Depth counts the root as 1 (D3): a leaf directly under the root is depth
   2; five nested groups is the accepted maximum.
2. `sort.field` accepts any D2 rule field (D3 sets no restriction; all
   fields are stored scalars).
3. Group nodes carry only `logic`+`conditions` — any other key (including a
   nested `limit`/`sort`) is rejected as an unknown key (D1: root-only).
4. Root keys are an allowlist; an unknown root key is rejected, not
   ignored.
5. Value kinds: ints (integral floats coerced; bools/strings/decimals
   rejected); ISO-8601 shape for dates (bare date or UTC `Z` timestamp with
   optional 1–6 digit fraction — offset-bearing and second-less forms
   rejected, review round 1 F2); non-blank text, stored verbatim.
6. Compiler binds are named (`:owner`, `:pN`, `:limit`); `contains` binds
   the fully escaped `%…%` pattern (list_tracks' semantics).
7. The ORDER BY carries a `t.id` tiebreak in the sort direction, making the
   order total (D3 determinism).
8. `compile_count` drops sort and limit (membership, not a page), so it
   does not gate its join on the sort.
9. Groups are parenthesized even with a single child ("every level").
10. `compile_*` takes a validated `SmartRules`, not raw JSON (D4 signature;
    U3 maps parse failures to 422).

## BLOCKERS

None.

## UNKNOWN

- None: every observed result is explained by the D-decisions or by finding
  F1 (F2 resolved by fix in review round 1 — the "contradiction" was a
  misreading); no unexplained behaviour was seen.

## Commits

| Step | SHA | Subject |
|---|---|---|
| S1 | `2174f9e` | grammar + validation (criteria 1–3, 11) |
| S2 | `0cd9bb6` | compiler (criteria 4–6) |
| S3 | `54d55d5` | semantic suite + items join-gating fix (criteria 7–10) |

## Step 1 — Grammar + validation

Files created:

- `backend/app/playlists/__init__.py` — package exports for the step-1
  surface: `FIELDS`, the bound constants, `LeafRule`/`RuleGroup`/`RuleNode`/
  `SortSpec`/`SmartRules`, `validate_rules`, `rule_fields_catalog`. (Step 2
  extends the exports with `compile_items`/`compile_count`.)
- `backend/app/playlists/rules.py` — the D1/D2/D3 grammar:
  - `FieldSpec` rows in `FIELDS` (one per D2 field): SQL expression, value
    kind (`rating` / `count` / `duration` / `date` / `text`), and the allowed
    operators. `rating` → `COALESCE(ur.rating, 0)`; dates allow only
    `< <= > >=`; `provider` only `=`; text `contains`/`=`.
  - Bounds `MAX_DEPTH = 5` (root = 1), `MAX_GROUP_CHILDREN = 20`,
    `MAX_LEAVES = 50`, `MIN_LIMIT = 1`, `MAX_LIMIT = 10000`,
    `RATING_MIN/MAX = 0/100`.
  - Pydantic v2 models (`frozen`, `extra="forbid"`): `LeafRule` (matrix +
    value-kind validation in a model validator), `RuleGroup {logic,
    conditions}`, `RuleNode = LeafRule | RuleGroup` (the disjoint union;
    strict union so group/leaf shape decides, not key order), `SortSpec
    {field, direction}`, `SmartRules {logic, conditions, limit, sort}` with
    **limit requires sort** (D3).
  - `validate_rules(obj)` — shape dispatch (group vs leaf vs mixed vs
    unknown), depth bound, leaf-count bound, root-key allowlist; raises
    `ValueError` / `pydantic.ValidationError` (the API maps to 422 in U3).
  - `rule_fields_catalog()` — the matrix + bounds + sort fields as fresh
    data (D7 `GET /playlists/rule-fields`).
- `backend/tests/test_rules_grammar.py` — table-driven accept/reject + the
  catalog invariants.

OBSERVED (all from `tests/test_rules_grammar.py`; 120 tests):

| action | result | criteria |
|---|---|---|
| `test_valid_rule_trees_parse` — 12 table cases: single leaf, mixed logics, vacuous ALL/ANY, sort-without-limit, limit-with-sort, depth 5, 20 children, 50 leaves, limit bounds 1/10000, explicit nulls | all parse | 1, 3 |
| `test_every_matrix_cell_accepts_iff_allowed` — 11 fields × 7 candidate operators | each field accepts exactly its D2 operators, everything else → `ValidationError` | 1, 11 |
| `test_invalid_rule_trees_are_rejected_with_a_specific_error` — 24 table cases, each asserting its own message | each rejected: unknown field; operator not allowed; string into int; non-ISO date; rating 101/−1; negative play/skip/duration; empty text; depth 6 ("nesting depth exceeds 5"); 21 children; 51 leaves; limit 0; limit 10001; limit without sort; bad direction; node with both group and leaf keys; node with unknown keys (incl. a group carrying `limit`); root carrying a leaf; unknown root key; missing logic; bad logic | 2 |
| `test_vacuous_groups_parse` (ALL, ANY) | both parse with `conditions == []` (semantics deferred to criterion 7, step 3) | 3 |
| `test_models_are_the_grammar_shapes`, `test_sort_accepts_every_rule_field` | models are the D1 shapes; every rule field is a valid sort field | 1, 11 |
| `test_catalog_matches_module_constants`, `test_catalog_covers_every_field_the_validator_knows`, `test_catalog_returns_a_fresh_structure` | catalog bounds == module constants; catalog fields == `FIELDS` exactly (11 named fields); mutation of one catalog result does not leak into the next | 11 |

ASSUMPTIONS:

1. **Depth counting** follows D3 literally: the root counts as depth 1, so a
   leaf directly under the root is depth 2 and five nested groups is the
   maximum accepted; a leaf at depth 6 is rejected. (Implementation detail
   only if the reader counts the root's leaf children as depth 1 — the
   bound is enforced and tested at both sides.)
2. **`sort.field` accepts any D2 rule field.** D3 does not restrict sort
   fields; the matrix is the single source of truth, and every field is
   stored-scalar, so all 11 are sortable. The catalog advertises `"sort":
   true` on every field, derived from the same matrix.
3. **A group node carries only `logic` + `conditions`** (D1: limit/sort are
   root-only); any other key on a group — including `limit`/`sort` — is
   rejected as an unknown key. Same for a leaf carrying `logic` (reported as
   "mixes"/"both shapes" when the full group or leaf key set is present).
4. **Root keys are an allowlist** (`logic`, `conditions`, `limit`, `sort`);
   an unknown root key is rejected rather than ignored, so a typo cannot
   silently weaken a rule.
5. **Value-kind strictness**: numerics must be ints (an integral float like
   `50.0` is accepted as 50; `50.5`, bools and numeric strings are
   rejected); date values must match an ISO-8601 shape (a bare
   `YYYY-MM-DD` date or a full timestamp with optional fraction/offset;
   prose like "yesterday" is rejected); text values must be non-blank (not
   stripped before storing — `" A "` is kept verbatim).
6. **Invalid root key combinations** (`limit` + unknown key) report the
   allowlist error; root-level shape mixing is reported as "unknown root
   keys" (root is not a node — D1 only defines group/leaf nodes).
7. Empty `conditions` on a nested group are accepted (D1/D3 place the
   vacuous case at the group level generally); their semantics are pinned in
   step 3 (criterion 7).

DEVIATIONS: none.

Commit: `2174f9e` (pushed to `origin/ai-dlc/playlist-engine/unit-01-rule-engine`).
## Step 2 — Compiler

Files modified/created:

- `backend/app/playlists/rules.py` — extended with the D4 compiler:
  - `compile_leaf(leaf, params)` → `<expression> <op> :pN` (or
    `<expression> LIKE :pN ESCAPE '\'` for `contains`, value escaped via
    `_like_escape`). Bound values are named (`:pN`), numbered off the params
    dict; `owner` is always in the dict (the join's bind).
  - `compile_condition(node, params)` → a leaf or a group, parenthesized at
    every level; ALL → ` AND `, ANY → ` OR `; vacuous groups compile to the
    constant `(1 = 1)` (ALL) / `(1 = 0)` (ANY).
  - `_order_by` → `<expression> <dir>, t.id <dir>` (the `t.id` tiebreak
    makes the order total, so repeated executions return an identical row
    order even when the sort value ties).
  - `_compile(..., paged=)` / `_referenced_fields` — recursive walk; the
    `user_ratings` join is emitted iff `rating` is referenced by a condition
    or (items only) the sort. Counts carry no ORDER BY, no LIMIT, and no
    sort-gated join.
  - `compile_items` (standard track column set + `COALESCE(ur.rating, 0) AS
    rating`), `compile_count` (`COUNT(*) AS count`).
- `backend/app/playlists/__init__.py` — exports `compile_items`,
  `compile_count`, `compile_condition`.
- `backend/tests/test_rules_compile.py` — 62 tests.

OBSERVED (all from `tests/test_rules_compile.py`):

| action | result | criteria |
|---|---|---|
| `test_leaf_compiles_to_exact_expression_and_bind` — 25 table cases covering all 11 fields and every allowed operator | each compiles to its exact expression + one named bind of the right Python type; rating → `ur.rating <op> :p1`, dates bound verbatim as text | 4 |
| `test_contains_escapes_like_wildcards_and_escape_char` — `100%_a\b` | bind is `%100\%\_a\\b%` (the `_like_escape` semantics) | 4 |
| `test_every_matrix_field_is_covered_by_the_leaf_table` (11 params) | the leaf table asserts every matrix field | 4 |
| `test_rating_uses_the_owner_joined_value_never_tracks_rating` | select + ORDER BY use `COALESCE(ur.rating, 0)`; `t.rating` absent | 4, 6 |
| `test_date_values_are_bound_verbatim_as_text` | a microsecond timestamp binds unchanged | 4 |
| `test_root_logic_selects_the_joiner` (ALL, ANY) | `WHERE ((... :p1){joiner}(... :p2))` | 5 |
| `test_nested_groups_are_parenthesized_at_every_depth` (ALL, ANY) | balanced parens through depth 5, ≥5 levels of `(` | 5 |
| `test_root_where_is_the_whole_tree`, `test_group_with_twenty_children_compiles` | root WHERE is the tree; 20 children → 20 binds, 19 joiners | 5 |
| `test_vacuous_groups_compile_to_constant_conditions` (ALL/ANY) | `WHERE (1 = 1)` / `WHERE (1 = 0)`; no binds beyond `owner` | 5 |
| `test_join_absent_without_rating_reference`, `test_join_absent_for_vacuous_groups_even_when_sorting_by_a_plain_field`, `test_count_ignores_limit_and_sort` | no `user_ratings` in the SQL | 6 |
| `test_join_present_when_a_condition_references_rating` | owner-scoped LEFT JOIN with `:owner` | 6 |
| `test_join_present_when_only_the_sort_references_rating` | join gated by the sort alone; `ORDER BY COALESCE(ur.rating, 0) ASC` | 6 |
| `test_join_present_when_nested_rating_reference` | recursive walk gates the join | 6 |
| `test_count_selects_count_star_and_shares_the_where_and_join` | `SELECT COUNT(*) AS count`, same tree and join; `owner`+`p1` binds | 6 |
| `test_limit_is_emitted_only_with_order_by` | `ORDER BY t.play_count DESC, t.id DESC` then `LIMIT :limit`; count has neither | 10 (string assertion) |
| `test_no_limit_clause_without_limit` (3 params), `test_limit_upper_bound_is_compiled_verbatim` | no `:limit` bind/SQL clause except with sort+limit; 10000 compiles | 10 |
| `test_field_and_operator_never_appear_from_user_input`, `test_injection_payload_is_only_a_bound_value` | injection-shaped fields/ops are rejected at validation (of the 11 fields), an injection payload exists only in params | 4 (D4), 9 precursor |

ASSUMPTIONS:

1. **Named binds only** (`:owner`, `:pN`, `:limit`) — one consistent style
   (the unit spec allows either). SQL text is a template with placeholders;
   every user value is a params entry.
2. **`contains` binds the fully-escaped pattern** (`%…%`), matching
   `list_tracks`, so `compile_*` output is executable as-is.
3. **The `rating` leaf compiles to `ur.rating <op> :pN`, not
   `COALESCE(ur.rating, 0) <op> :pN`.**
   D2/D4 specify `COALESCE(ur.rating, 0)` as the field's SQL expression and
   also pin NULL semantics ("comparisons against NULL are false … a track
   the owner never rated matches `rating = 0` (via COALESCE)"). Those two
   cannot both hold for `=`: COALESCE makes an unrated track match
   `rating = 0`, while NULL semantics say a NULL on an ordered comparison
   yields no row. The compiler therefore uses the **select/sort**
   expression `COALESCE(ur.rating, 0)` (criterion 4 + 6 assert it) and a
   **predicate** on the raw `ur.rating` (NULL → never matches), which
   satisfies the ordered-comparison NULL rule across every operator
   uniformly. The literal "via COALESCE" parenthetical for `= 0` is a
   contradiction inside the intent; it belongs to step 3 (criterion 7,
   semantic suite) to observe the behaviour and report it. No test in this
   step asserts the `= 0` outcome.
4. **A total order via `t.id` tiebreak.** D3's determinism property
   ("repeated executions return an identical row order") needs a tiebreak
   the sort field alone does not provide; `t.id` is the insertion order and
   is stable. Step 3 asserts the property end-to-end.
5. **`compile_count` ignores `sort` and `limit`**, and therefore does not
   gate the join on the sort: membership is sort-independent, and adding an
   `ORDER BY`/`LIMIT` to `COUNT(*)` would be wrong SQL. This is the only
   reading under which "smart = compiled count" (D7 `track_count`) is
   correct.
6. **Groups are parenthesized even when they hold a single child** (the
   `WHERE ((...))` double paren in step 1/2 assertions), because
   "parenthesized at every level" is the stated rule and it keeps the shape
   mechanical.
7. A `compile_*` call takes a `SmartRules` instance, not raw JSON — D4's
   signature is `(rules, owner_user_id)` and U3 maps parse failures to 422.

DEVIATIONS: none.

Commit: `0cd9bb6` (pushed to `origin/ai-dlc/playlist-engine/unit-01-rule-engine`).

## Step 3 — Semantic suite against real SQLite

Files created/modified:

- `backend/tests/test_rules_semantics.py` (22 tests, `db` fixture — real
  migrated temp-file SQLite, WAL).
- `backend/app/playlists/rules.py` — the suite exposed one compiler bug,
  fixed here (see F1 below).
- `backend/tests/test_rules_compile.py` — four S2 assertions updated to the
  corrected join contract (F1); the S2 OBSERVED row claiming "no
  `user_ratings`" for an items query without a rating reference is
  superseded by this section.

OBSERVED (all from `tests/test_rules_semantics.py` on the real DB):

| action | result | criteria |
|---|---|---|
| `test_nested_all_any_yields_exactly_the_expected_set`, `test_all_children_all_must_hold`, `test_any_children_any_holds` | nested `(play_count = 0 AND artist LIKE %NOVA%) OR title = Gamma` → exactly {s2, s3}; ALL/ANY conjunction/disjunction hold | 7 |
| `test_vacuous_all_is_every_track` (count 5), `test_vacuous_any_is_nothing` (count 0) | `ALL []` = everything; `ANY []` = none | 7 |
| `test_nested_vacuous_group_follows_its_logic` | nested `ANY []` under ALL kills the AND-branch; nested `ALL []` under ANY matches all | 7 |
| `test_same_rule_differs_per_owner` (alice {s1,s3}, bob {s4}, percy ∅) | same rule, different membership per owner; counts 2/1 | 7 |
| `test_rating_selects_the_owners_value` (3 owners) | the returned `rating` column is the owner's; 0 when unrated | 7 |
| `test_changing_the_owners_rating_changes_membership` | a rating upsert immediately widens membership | 7 |
| `test_never_played_matches_neither_side_of_a_date_comparison` | NULL `last_played` matches neither `< X` nor `>= X` | 8 |
| `test_null_artist_matches_neither_contains_nor_equals` | NULL `artist` matches neither `contains` nor `=` | 8 |
| `test_never_rated_track_matches_rating_equals_zero` (renamed + flipped in review round 1; the pre-fix run observed alice ∅, percy ∅) | percy `= 0` → all 5 tracks; alice `= 0` → {s4, s5} (unrated); bob `= 0` → {s2, s3, s5} (unrated); bob `= 5` → {s1} — D2's COALESCE pin | 8 |
| `test_contains_payload_is_literal_and_leaves_tracks_intact` | `x'; DROP TABLE tracks; --` matches only the seeded literal title; `tracks` row count intact | 9 |
| `test_wildcards_in_values_behave_as_literals` (`100%` ≠ `1000`, `a_b` ≠ `axb`), `test_backslash_in_value_is_literal` | `%`, `_`, `\` behave as literals | 9 |
| `test_limit_and_sort_return_exactly_limit_rows_in_order` | exactly `limit` rows, in `play_count DESC` order | 10 |
| `test_repeated_executions_return_identical_order_including_ties` | identical order across executions, ties included | 10 |
| `test_sort_by_rating_orders_by_the_owners_value` (2 owners), `test_sort_ascending_and_descending_are_mirrors`, `test_limit_with_rating_sort_is_deterministic` (2 params) | rating sort is the owner's, direction reaches SQLite, stable | 10 |
| `test_count_matches_items_membership_regardless_of_limit` | count = full membership (3) with `limit 1` | 10 (D7) |

FINDINGS FROM THE SUITE (rules.py changed in this step — the plan allows
"rules.py only if the suite exposes a bug"; both are real):

- **F1 — join gating was wrong for items queries (fixed).** The S2 contract
  ("emit the join iff rating is referenced by a condition or the sort")
  produced `no such column: ur.rating` on the real DB: `compile_items`
  always projects `COALESCE(ur.rating, 0) AS rating` (D4's items select),
  so an items query without any rating reference still needed the join.
  Fix: `_compile` gates the join on `paged OR "rating" in referenced` —
  items always join (the projection needs it); counts join iff a condition
  references rating (counts have no sort). This is a **DEVIATION from D4's
  wording** ("the join appears only when rating is referenced"): D4's items
  select clause and D7's item shape (`rating (owner's)`) require the column
  in every items row, so the join must be present for items unconditionally.
  The four S2 compile assertions encoding the old contract were updated
  (count-side gating is the one D4's wording describes).
- **F2 — `rating = 0` "contradicts" D2 inside the intent (resolved,
  pinned; RESOLVED-BY-FIX in review round 1).** D2 says "a track the owner
  never rated matches `rating = 0` (via COALESCE)" while the same paragraph
  pins SQL NULL semantics ("comparisons against NULL are false"). The S2
  compiler chose raw `ur.rating` in predicates, reading the two pins as
  contradictory. **Review round 1 (F1) showed the reading was wrong**: with
  the COALESCE'd expression the comparison never involves NULL, and D2's
  NULL bullet's examples are the raw columns (`last_played`, `artist`),
  while the rating bullet explicitly carves out the COALESCE case — D2 as
  written is satisfiable. The predicates now use
  `COALESCE(ur.rating, 0) <op> :pN` and the test was renamed and flipped to
  the pinned D2 behaviour; S2's ASSUMPTION 3 (raw `ur.rating` predicate) is
  superseded by this section.

ASSUMPTIONS: none new (S2's assumptions carry; the tiebreak direction is
consistent with the sort direction — `ORDER BY <expr> <dir>, t.id <dir>` —
which is what makes the repeated-execution test pass).

DEVIATIONS:

1. **D4 join-gating wording** (F1): items queries always carry the
   `user_ratings` join because the select projects the owner's rating; only
   the count query is gated. Behaviour pinned by
   `test_join_gating_for_counts_when_rating_unreferenced` and
   `test_vacuous_groups_gate_count_join_by_conditions_only`.
2. **D2 "rating = 0 via COALESCE"** (F2): implemented per D2's own NULL
   rule instead; pinned by `test_never_rated_track_does_not_match_rating_equals_zero`.
   (Superseded by review round 1 — F1 fixed the predicates to the
   COALESCE'd expression per D2 as written, and the test was renamed and
   flipped.)

Commit: `54d55d5` (pushed to `origin/ai-dlc/playlist-engine/unit-01-rule-engine`).

## Review round 1

All six findings addressed in one commit (SHA below in the ledger entry); no
finding rebutted — every one was a fact or a judgment call on our side.

- **F1 (major, fact): rating predicates compiled against raw `ur.rating`** —
  **fixed.** `compile_leaf` no longer special-cases rating; every leaf
  compiles as `<spec.expression> <op> :pN`, so rating predicates are
  `COALESCE(ur.rating, 0) <op> :pN` (D2's matrix expression, as written).
  The report's S2/S3 F2 justification ("D2's COALESCE expression and its
  NULL rule cannot both hold") was a misreading: with the COALESCE'd
  expression the comparison never involves NULL, and D2's NULL bullet's
  examples are the raw columns (`last_played`, `artist`) — the rating bullet
  explicitly carves out the COALESCE case. Tests: the six LEAF_CASES rating
  rows updated to `COALESCE(ur.rating, 0) <op> :p1`; the count test's WHERE
  assertion updated; `test_never_rated_track_does_not_match_rating_equals_zero`
  renamed `test_never_rated_track_matches_rating_equals_zero` and flipped to
  the pinned D2 behaviour. Report: step-3 F2 marked resolved-by-fix,
  consolidated DEVIATION 2 removed, GO/NO-GO row 8 corrected, OBSERVED lines
  corrected (above).
- **F2 (minor, fact): `_ISO_8601` accepted lexicographically incomparable
  values (offsets, second-less times)** — **fixed.** Restrict
  `YYYY-MM-DD` or `YYYY-MM-DDTHH:MM:SS(.ffffff)?Z` (UTC `Z` required when a
  time part is present), matching the stored `YYYY-MM-DDTHH:MM:SS.ffffffZ`
  stamp shape (invariant 16, D2 "compared as TEXT"). Grammar: new REJECT case
  `"offset-bearing timestamp"` (`2026-10-15T02:00:00+02:00`, needle
  "ISO-8601") and new ACCEPT case `"bare date value"` (`2026-10-01`).
- **F3 (minor, fact, spec-side): D4 join bullet unsatisfiable for items
  queries** — **fixed (spec reworded).** intent.md D4 now states: the join
  appears iff the query references the owner's rating — an items query
  always does so via the rating projection, so items queries always carry
  the join; `compile_count` is the gated query. Unit-01 criterion 6 gains
  the matching one-sentence clarification. Both edits are minimal wording
  changes.
- **F4 (minor, fact): `test_rules_compile.py` module docstring false for
  items queries** — **fixed.** Now states: the count's join is gated on
  rating references; items queries always join (the select projects the
  owner's rating).
- **F5 (minor, judgment): `compile_condition` annotated `RuleNode` but called
  with `SmartRules`** — **fixed.** Annotated `node: RuleNode | SmartRules`
  (the `_referenced_fields` pattern).
- **F6 (nit, judgment): duplicated intro line + GO/NO-GO not in the
  protocol's three-field form** — **fixed.** Duplicated intro line removed
  (kept once, at the top); GO/NO-GO CHECK restructured to
  "What it was: / Did you run it: YES / What you observed:" with the
  existing criteria→OBSERVED table kept as the body of "What you observed".

GATES re-run (all three, in the fixed tree):

```
$ cd backend && uv run pytest -q
433 passed, 1 warning in 32.88s

$ cd backend && uv run ruff check .
All checks passed!

$ cd backend && uv run ruff format --check .
57 files already formatted
```

OBSERVED additions (behaviour changed — the F1 flip):

- `tests/test_rules_semantics.py::test_never_rated_track_matches_rating_equals_zero`
  (real temp-file SQLite, per the `db` fixture) → percy `rating = 0`
  matches all five tracks {s1, s2, s3, s4, s5}; alice → the unrated
  {s4, s5}; bob → the unrated {s2, s3, s5}; and bob `rating = 5` still
  matches only {s1} (the stored-value check survives the flip).
- `tests/test_rules_grammar.py::test_invalid_rule_trees_are_rejected_with_a_specific_error[offset-bearing timestamp]`
  → `2026-10-15T02:00:00+02:00` rejected with the "ISO-8601" message;
  `test_valid_rule_trees_parse[bare date value]` → `2026-10-01` accepted.
- `tests/test_rules_compile.py::test_leaf_compiles_to_exact_expression_and_bind`
  (six rating rows) and `test_count_selects_count_star_and_shares_the_where_and_join`
  → every rating predicate, in items and count queries, is now
  `COALESCE(ur.rating, 0) <op> :pN` with the same named bind.
- Full suite: 433 passed (431 at round-0 baseline + the 2 new grammar
  cases); the per-owner `>= 50` membership test
  (`test_same_rule_differs_per_owner`) is unchanged and still green, so the
  flip only moves unrated tracks into `= 0` and nothing else.

## Review round 2 (pre-merge minors)

All four findings (N1–N4) addressed in one commit (SHA in the ledger
entry); no finding rebutted — every one was a fact or a judgment call on
our side.

- **N1 (minor, fact): `_ISO_8601` admitted lexicographically incomparable
  cutoffs** — **fixed.** `_iso_8601` now canonicalises accepted values to
  the stored `YYYY-MM-DDTHH:MM:SS.ffffffZ` shape (invariant 16) before
  binding: the fraction is zero-padded to exactly 6 digits
  (`T12:00:00Z` → `T12:00:00.000000Z`, `T12:00:00.123Z` →
  `T12:00:00.123000Z`) and a bare date expands to midnight
  (`2026-10-15` → `2026-10-15T00:00:00.000000Z`). Pre-fix reproduction on
  real SQLite (all three of the finding's comparisons evaluated the wrong
  way): `'2026-10-15T12:00:00.500000Z' < '2026-10-15T12:00:00Z'` TRUE,
  `'2026-10-15T12:00:00.123456Z' < '2026-10-15T12:00:00.123Z'` TRUE, and
  `'2026-10-15T00:00:00.000000Z' > '2026-10-15'` TRUE — `.` (0x2E) sorts
  before `Z` (0x5A), reversing the order within the same second, and a
  bare date is a lexicographic prefix of the midnight stamp it denotes.
  Grammar: new `test_date_values_are_canonicalised_to_the_stored_shape`
  (4 cases) pins the canonical value in the parsed model. Semantics: new
  `test_non_canonical_cutoffs_compare_chronologically` pins that a track
  stored at `12:00:00.500000Z` matches none of the `<` comparisons
  against the fraction-less, short-fraction, and bare-date cutoffs, the
  same-instant `>` edge, plus a positive control. Six LEAF_CASES date rows
  updated to the canonical bound values (the old expectations encoded the
  buggy verbatim bind).
- **N2 (nit, judgment): dead `referenced.add(rules.sort.field)` in
  `_compile`** — **fixed (dropped).** The statement was dead:
  `needs_rating` is `paged or "rating" in referenced`, so when `paged`
  the join is unconditional and when not `paged` the block is skipped
  (a count carries no sort, so no sort reference can occur). The comment
  now states the actual contract: items always join via the rating
  projection; the count's join is gated on condition references only.
  Behaviour unchanged — the suite is the check.
- **N3 (nit, fact): `parametrize("logo", …)` typo** — **fixed.** Renamed
  the parameter to `logic`
  (`test_vacuous_groups_gate_count_join_by_conditions_only`).
- **N4 (nit, fact): intent.md success criterion contradicted the
  reworded D4** — **fixed (spec reworded).** The compilation criterion
  now reads: items queries always carry the `user_ratings` join (the
  select projects the owner's rating); the count's join is gated on
  rating references.

GATES re-run (all three, in the fixed tree):

```
$ cd backend && uv run pytest -q
438 passed, 1 warning in 32.76s

$ cd backend && uv run ruff check .
All checks passed!

$ cd backend && uv run ruff format --check .
57 files already formatted
```

OBSERVED additions (behaviour changed — the N1 canonicalisation):

- Pre-fix reproduction (sqlite3, the real engine): all three of the
  finding's comparisons evaluated the wrong way (quoted above); post-fix
  the compiled queries bind the canonical shape instead.
- `tests/test_rules_semantics.py::test_non_canonical_cutoffs_compare_chronologically`
  (real temp-file SQLite, `db` fixture) → a track stored at
  `2026-10-15T12:00:00.500000Z` matches none of
  `last_played < "2026-10-15T12:00:00Z"`, `< "2026-10-15T12:00:00.123Z"`,
  or `< "2026-10-15"`; a track stored at the midnight stamp matches not
  `last_played > "2026-10-15"`; and the positive control — the same
  `12:00:00.500000Z` stamp matching `< "2026-10-15T12:00:01Z"` — confirms
  the harness sees the track.
- `tests/test_rules_grammar.py::test_date_values_are_canonicalised_to_the_stored_shape`
  (4 params) → the parsed `LeafRule.value` is the canonical
  `YYYY-MM-DDTHH:MM:SS.ffffffZ` string for fraction-less, short-fraction,
  and bare-date inputs; an already-canonical stamp is unchanged.
- `tests/test_rules_compile.py::test_leaf_compiles_to_exact_expression_and_bind`
  (six date rows) → bare dates and fraction-less stamps now bind the
  canonical `YYYY-MM-DDTHH:MM:SS.000000Z` value.
- N2: no behaviour change — every join-gating test (incl.
  `test_vacuous_groups_gate_count_join_by_conditions_only`) is unchanged
  and green. Full suite: 438 passed (433 at the round-1 baseline; +5 =
  the 4 grammar params + the 1 semantic test).
