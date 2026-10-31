---
status: completed
workflow: tdd
depends_on: [unit-05-library-playlists]
discipline: frontend
---

# Unit 06: Smart Playlists — Catalog-Driven Rule Editor (Material Modal)

US-08 / FR-1.5: the Material modal rule editor that constructs nested
boolean rules (`Match ALL` / `Match ANY`), item limits and sort — and
saves them as the frozen D1 JSON. The editor is **catalog-driven**
(intent D5): every control — field, operator, value kind, sort field,
logic, bound — renders from the one `GET /playlists/rule-fields` fetch,
never from a hardcoded list; it emits rules that validate against the
frozen grammar, and it surfaces grammar 422s **at their `input` node**
(verified shape: `backend/tests/test_playlists_api.py::test_create_
invalid_rules_422_naming_condition`).

TDD discipline: the pure rule model + validation + 422-mapping land as
failing tests first (the frozen grammar's client-side mirror is the
spec — its tests are table-driven against a fixture that copies the
real `rule_fields_catalog()` payload verbatim).

The intent's D5 (editor model), D4 (row shapes), D11 (scope guards)
pin this unit; the frozen grammar (intent 3 D1–D3) and D7 contract are
normative. No backend changes, no new dependencies (D9's budget is
closed).

## Scope

- `frontend/src/lib/catalog.ts` — the `rule-fields` module cache: one
  `GET /playlists/rule-fields` fetch (module singleton, cached), typed
  as `RuleFieldsCatalog` (unit-03's type). The e2e asserts the live
  endpoint is the source (criterion 9).
- `frontend/src/lib/rules.ts` — the pure rule model (no React):
  - Types mirroring the frozen D1 grammar: `LeafRule
    {id, field, op, value}`, `RuleGroup {id, logic: "ALL"|"ANY",
    conditions: RuleNode[]}`, `RuleNode = LeafRule | RuleGroup` (the
    `id` is editor-local identity for highlighting — **stripped before
    serialization**), root `RootRules {logic, conditions, limit:
    number|null, sort: {field, direction}|null}`.
  - Tree ops (pure, immutable): `createLeaf(catalog)`,
    `createGroup(logic)`, `addCondition(nodes, index, node, catalog)`,
    `removeCondition(nodes, id)`, `setLeafValue(node, value)`,
    `toggleLogic(node)`, `setLimit(root, n|null)`, `setSort(root,
    spec|null)`, `depthOf(tree)`.
  - `serialize(tree: RootRules): object` — the D1 JSON exactly
    (`{logic, conditions, limit?, sort?}`; nodes as
    `{field, op, value}` / `{logic, conditions}`; no `id`s; `limit`/
    `sort` keys **omitted** when null — the backend's `extra="forbid"`
    grammar rejects unknown keys, and `null` for `limit` is accepted
    but omitting is the canonical form intent 3 D1 stores).
  - `clientValidate(tree, catalog): RuleIssue[]` — the fast-feedback
    mirror of the frozen bounds (D5): depth ≤ `max_depth`; children ≤
    `max_group_children`; leaves ≤ `max_leaves`; `limit` ∈
    [`min_limit`, `max_limit`]; **limit requires sort**; per-leaf:
    `op` ∈ the catalog's operators for `field`; value kind checks
    (rating int ∈ [`rating_min`, `rating_max`]; count/duration int ≥ 0;
    date a well-formed ISO-8601 UTC string; text non-empty after
    trim). Each issue carries the node `id` + a human message. The
    backend 422 remains the authority (D5) — this is preflight only.
  - `isRuleNodeInput(obj): boolean` (has `field`+`op`+`value` or
    `logic`+`conditions`) and `findNodeByPayload(tree, obj): string |
    null` — deep equality between a 422 entry's `input` and the
    serialized form of an editor node (first match wins) — the D5
    422-surfacing contract.
  - `localDateTimeToUtcIso(value: string): string` — the date field's
    `<input type="datetime-local">` value → an ISO-8601 UTC string the
    frozen grammar accepts (`YYYY-MM-DDTHH:MM:SS(.f)?Z` — the
    backend's `_iso_8601` canonicalizes it; relative expressions are
    client-side per intent-3 D2).
- `frontend/src/components/RuleEditorDialog.tsx` (FR-1.5): the MUI
  `Dialog` (modal, wide): name `TextField` (create mode only; 1–200
  chars, blank rejected client-side) → root logic `ToggleGroup`
  (Match ALL / Match ANY, from `catalog.logics`) → the conditions list
  (groups rendered indented with their own logic toggle + Add
  condition / Add group / Remove; leaves: field `Select` (catalog's
  `fields`), op `Select` (that field's `operators` only), value input
  per `value_kind` — rating: numeric 0–100; count/duration: numeric ≥
  0; date: `datetime-local`; text: `TextField`) → root section: limit
  numeric (catalog's `min_limit`/`max_limit`) + sort field `Select`
  (`catalog.sort_fields`) + direction select; bound-gated affordances
  ("Add group" disabled at `max_depth`, "Add condition" disabled at
  `max_group_children`/`max_leaves`, limit field shows the client
  issue when set without a sort); the `clientValidate` issues render
  inline under their node + a summary bar; **Save** (create:
  `POST /playlists {name, is_smart: true, rules: serialize(tree)}` →
  201; edit: `PATCH /playlists/{id} {rules: serialize(tree)}` → 200) —
  on a 422: parse `detail[]`, for each entry with
  `isRuleNodeInput(entry.input)` find the node via
  `findNodeByPayload` and highlight it (error border + the entry's
  `msg` under the node), non-node entries → snackbar with `msg`; the
  modal stays open on 422 (fixable in place); Cancel closes without
  writing.
- Wiring: the drawer's Smart section "New" opens create mode; the
  smart playlist's entry overflow menu gains **Edit rules** (edit
  mode, preloaded from `GET /playlists/{id}`'s `rules` — the parsed
  D1 object maps 1:1 onto the editor tree). `PlaylistView` for a smart
  playlist renders the computed membership **read-only** (no Remove /
  Move up / Move down row actions; the context menu keeps the two D6
  actions, which act on *other* playlists / a new one).
- Tests (TDD — written first, table-driven): `src/lib/rules.test.ts`,
  `src/lib/catalog.test.ts`, `src/components/RuleEditorDialog.test.tsx`;
  fixture `src/test/rule-fields.fixture.ts` — the `rule_fields_catalog()`
  payload **copied verbatim** from `backend/app/playlists/rules.py`
  (11 fields, `sort_fields`, `logics`, the seven bounds) with a comment
  pinning the source (the e2e's criterion 9 catches drift live).
  `frontend/e2e/smart.spec.ts`.
- No backend changes. No new dependencies.

## Build steps

(TDD: each step starts from the step's failing tests; gates green after
each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — Rule model + catalog cache (TDD)**
  (`src/lib/rules.ts`, `src/lib/catalog.ts`, `src/test/
  rule-fields.fixture.ts`, `src/lib/rules.test.ts`,
  `src/lib/catalog.test.ts`): serialize/tree-ops/validation/422-mapping
  table suites. Covers criteria 1–6.
- **Step 2 — Editor dialog (TDD)**
  (`src/components/RuleEditorDialog.test.tsx` first, then
  `src/components/RuleEditorDialog.tsx`): catalog-driven controls,
  bound gating, 422 highlighting. Covers criteria 7, 8.
- **Step 3 — Smart playlist wiring + journeys**
  (update `src/components/PlaylistsDrawer.tsx` — New/Edit rules,
  `src/views/PlaylistView.tsx` — smart read-only rows,
  `frontend/e2e/smart.spec.ts`): create/edit/journeys. Covers criteria
  9–12.

## Completion Criteria

- [ ] Serialize (vitest, table-driven): the editor's nested tree
      (root ALL → [group ANY → [leaf, leaf], leaf]) serializes to
      exactly the D1 shape — `{logic, conditions, limit?, sort?}`,
      leaves `{field, op, value}`, groups `{logic, conditions}`, no
      `id` keys, `limit`/`sort` omitted when null; a `limit`+`sort`
      tree carries both at the **root only** (no nested
      limit/sort possible — the types have no place for them) (tests).
- [ ] `clientValidate` (vitest, table-driven against the fixture
      catalog): a valid deep tree → no issues; depth 6 → an issue
      naming the offending node; 21 children in one group → issue; 51
      leaves total → issue; `limit` 0 and 10001 → issues; `limit` set
      with no sort → issue ("limit requires sort" — the D3 rule);
      `rating` value 101 → issue; a count value `-1` → issue; an op not
      in the catalog's list for the field → issue; an empty/whitespace
      text value → issue; a non-ISO date value → issue (tests).
- [ ] 422 node mapping (vitest, captured shapes):
      `{"field": "title", "op": "badop", "value": "x"}` (the exact
      `input` the merged backend emits, per
      `test_create_invalid_rules_422_naming_condition`) matches the
      corresponding leaf in a multi-node tree; a group-shaped `input`
      matches its group; a non-node `input` (e.g. the
      `loc: ["body"]` "smart playlist requires rules" entry's input)
      → `isRuleNodeInput` false / `findNodeByPayload` null (tests).
- [ ] Date conversion (vitest): a `datetime-local` value converts to a
      string matching `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?
      Z$` in UTC (table: local midnight, local noon, a DST-adjacent
      date — computed via the test environment's timezone) (tests).
- [ ] Catalog cache (vitest): a stubbed fetch resolves the catalog
      once; a second call reuses the cache (one network call for two
      consumers); a failed fetch surfaces a retryable error (tests).
- [ ] 422 surfacing (vitest, component): feeding a captured 422 body
      (the standard pydantic `detail[]` with a rule-node `input`) into
      the save flow highlights exactly that node's row (error indicator
      + the entry's `msg`), keeps the modal open, and does not highlight
      other nodes; a body with only non-node entries → snackbar only,
      no highlight (tests).
- [ ] Editor UI (vitest, catalog-driven rendering): the field Select
      lists exactly the fixture catalog's 11 fields; selecting `rating`
      shows its 6 operators, selecting `provider` shows exactly `=`,
      selecting `date_added` shows the 4 date operators (per-field
      `operators` from the catalog, not a global list); "Add group" is
      disabled at depth 5, "Add condition" at 20 children / 50 leaves;
      entering a limit with no sort renders the inline issue; toggling
      the root ALL→ANY and back preserves the children (tests).
- [ ] Smart create journey (e2e, OBSERVED): seed 4 tracks via one
      `POST /playlists` static with 4 items (titles A–D); rate A 90 and
      B 40 via the star widget; Smart "New" → name "Top Rated", root
      ALL, one leaf `rating >= 60`, sort `rating desc`, limit 10 → save
      → 201 → the drawer's Smart section shows "Top Rated" with
      `track_count` 1 → its items view shows exactly track A (e2e).
- [ ] Rating-driven membership (e2e, OBSERVED — mirrors intent-3
      unit-03 criterion 12(ii) at the UI level): rate C 80 → refresh
      the smart items view → 2 rows, ordered A (90) then C (80); set A
      to 10 → refresh → only C remains (e2e).
- [ ] Catalog is the source (e2e, OBSERVED): the editor's field Select
      contains exactly the live `GET /playlists/rule-fields` fields
      (assert count 11, `last_skipped` present, `mb_track_id` absent —
      the endpoint, not a hardcoded list, drives the control); the
      limit input's min/max reflect the catalog bounds (1 / 10000)
      (e2e reading the live endpoint in the test).
- [ ] Edit rules (e2e): the smart entry's overflow menu opens the
      editor preloaded with the stored rules; change the leaf to
      `rating >= 20` → save → 200 → the items view shows 2 rows (A=10
      excluded, B=40 and C=80 included, from criterion 9's end state)
      (e2e).
- [ ] Smart read-only (e2e): a smart playlist's items rows offer no
      Remove / Move up / Move down actions (the static-only item ops
      are absent from the row menu), while the two D6 context-menu
      actions (new playlist / add to existing static) remain available
      (e2e).
- [ ] All quality gates pass (backend trio + frontend quartet).
