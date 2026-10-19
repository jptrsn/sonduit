# Phase report — unit-01-rule-engine

Intent 3 `playlist-engine`, unit 01 "Rule Engine (grammar + JSON→SQL
compiler)". TDD discipline. Verification policy: tests-only — no container
(adaptation 4: build steps execute in the main session).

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

Commit: (recorded in the ledger after commit+push.)
