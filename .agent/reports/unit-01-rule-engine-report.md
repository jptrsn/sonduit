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

Commit: (recorded in the ledger after commit+push.)