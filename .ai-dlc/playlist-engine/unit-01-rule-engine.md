---
status: completed
workflow: tdd
depends_on: []
discipline: backend
---

# Unit 01: Rule Engine (grammar + JSON→SQL compiler)

The pure-logic core of US-08: the smart-playlist rule grammar (Pydantic
models + field×operator matrix + nesting/limit bounds) and the JSON→SQL
compiler. No I/O, no DB, no asyncio, no API — fully deterministic given the
rule JSON, so its tests are the acceptance criteria (the intent's D1–D4
semantics *are* the spec, not a restatement of an implementation).

The intent's D1–D4 pin the grammar, the matrix, the bounds, and the
compilation semantics; do not re-derive them. There are no Verified
external facts in this intent (it leans on no HA/MA behaviour).

## Scope

- `backend/app/playlists/` module:
  - `__init__.py` — package exports (models, `validate_rules`, the
    `compile_items`/`compile_count` functions, `rule_fields_catalog`, the
    bound constants).
  - `rules.py` — the whole rule engine:
    - **Matrix constants (single source of truth)**: for each field — the
      SQL expression (or the expression template), the allowed operators,
      the value kind (`int` range / ISO-8601 date / text) and its
      validation, and whether the field is sortable. `rating` compiles to
      `COALESCE(ur.rating, 0)` and marks the query as rating-referencing.
    - **Bounds**: `MAX_DEPTH = 5` (root = 1), `MAX_GROUP_CHILDREN = 20`,
      `MAX_LEAVES = 50`, `MAX_LIMIT = 10000` (D3).
    - **Pydantic v2 models**: `LeafRule {field, op, value}`,
      `RuleGroup {logic: "ALL"|"ANY", conditions: list[RuleNode]}`,
      `SortSpec {field, direction: "asc"|"desc"}`, and the root
      `SmartRules {logic, conditions, limit: int | None, sort: SortSpec |
      None}` — with validators enforcing: the field×operator matrix, value
      kinds/ranges (rating 0–100; counts/duration ≥ 0; ISO-8601 for date
      fields; non-empty strings), nesting bounds, and **limit requires
      sort** (D3). `RuleNode` is the disjoint group/leaf union (a node with
      both shapes is invalid, D1).
    - `validate_rules(obj: dict) -> SmartRules` — parse + validate (raises
      `ValueError`/pydantic `ValidationError`; the API maps it to 422 in
      unit-03).
    - `compile_items(rules: SmartRules, owner_user_id: str) ->
      tuple[str, dict]` and `compile_count(rules: SmartRules,
      owner_user_id: str) -> tuple[str, dict]` — full parameterized SELECTs
      per D4 (items: standard track column set + `COALESCE(ur.rating, 0)
      AS rating`, `WHERE <compiled>`, optional `ORDER BY`/`LIMIT`; count:
      `COUNT(*)`). Named binds (`:owner` for the user_ratings join,
      positional or named `?`/`:pN` for leaf values — one consistent style).
    - `rule_fields_catalog() -> dict` — the matrix + bounds + sort fields
      as data (serves unit-03's `GET /playlists/rule-fields`).
- Tests: `tests/test_rules_grammar.py`, `tests/test_rules_compile.py`,
  `tests/test_rules_semantics.py` (the last two use the `conftest.db`
  temp-file fixture; `asyncio_mode = "auto"`).
- No changes to `app/db/`, `app/api/`, `app/main.py`. No schema changes.
  No new dependencies.

## Build steps

(The overnight pipeline builds one step per subagent, gates green after
each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — Grammar + validation**
  (`app/playlists/__init__.py`, `app/playlists/rules.py` — matrix, bounds,
  models, `validate_rules`, `rule_fields_catalog`, `tests/test_rules_grammar.py`):
  the full D1/D3 grammar. Table-driven accept/reject. Covers criteria 1–3,
  11.
- **Step 2 — Compiler**
  (extend `app/playlists/rules.py` — `compile_items`/`compile_count`;
  `tests/test_rules_compile.py`): leaf/group → SQL per D4, join gating,
  escaping, parameter binding. Table-driven. Covers criteria 4–6.
- **Step 3 — Semantic suite against real SQLite**
  (`tests/test_rules_semantics.py`, reusing the `conftest.db` fixture;
  `rules.py` only if the suite exposes a bug): fixture tracks across two
  users' ratings; sets/vacuous/per-owner/NULL/injection/limit-sort
  assertions. Covers criteria 7–10.

## Completion Criteria

- [ ] Grammar accept: valid rule trees at every depth up to 5, group sizes
      up to 20, up to 50 leaves, `limit`+`sort`, `sort` without `limit`,
      and zero-condition groups (both logics) all parse (table-driven).
- [ ] Grammar reject (each a distinct case in a table-driven test, each
      with a specific validation error): unknown field; operator not
      allowed for the field; wrong value kind (string into an int field,
      non-ISO-8601 into a date field); `rating` outside 0–100; negative
      `play_count`/`skip_count`/`duration`; empty text value; depth 6; 21
      children in one group; 51 leaves; `limit` of 0 or 10001; `limit`
      without `sort`; bad `direction`; a node carrying both group and leaf
      keys.
- [ ] Vacuous groups parse (both `ALL` and `ANY` with `[]`); their
      *semantics* are pinned in criterion 7.
- [ ] Leaf compilation: every field/operator combination → the exact SQL
      expression and the exact bound value (table-driven): `rating` →
      `COALESCE(ur.rating, 0)` and marks the query rating-referencing;
      `contains` → `LIKE ? ESCAPE '\'` with the value escaped by the
      existing `_like_escape` semantics (`%`, `_`, `\` doubled); date
      fields → string parameters compared textually.
- [ ] Group compilation: ALL → children joined with `AND`, ANY → `OR`,
      parenthesized at every nesting level (table-driven through depth 5);
      the root WHERE clause is the whole tree.
- [ ] Join gating: the `user_ratings LEFT JOIN` appears in the compiled
      SQL iff `rating` is referenced by a condition or the sort (for
      `compile_count`; an items query always projects the owner's rating
      and therefore always carries the join); sort on `rating` orders by
      `COALESCE(ur.rating, 0)`; a query without any rating reference
      contains no `user_ratings` at all.
- [ ] Semantics on a real temp-file SQLite DB (fixture tracks, ratings for
      two different users): nested ALL/ANY yield exactly the expected
      track sets; `ALL` with `[]` = all tracks; `ANY` with `[]` = none;
      the same rule returns different memberships per owner (rating
      conditions see only the owner's ratings).
- [ ] NULL semantics: a never-played track (NULL `last_played`) matches
      neither `last_played < X` nor `last_played >= X`; a NULL `artist`
      matches neither `contains` nor `=`; a track the owner never rated
      matches `rating = 0` (tests).
- [ ] Injection safety: a `contains` value like `x'; DROP TABLE tracks;
      --` compiles and executes against a temp DB — the `tracks` table is
      intact and the value matches only a track seeded with that literal
      title; `%`/`_`/`\` in values behave as literals (tests).
- [ ] Limit + sort determinism: with `limit` + `sort`, exactly `limit`
      rows are returned in sort order, and repeated executions of the same
      rule return an identical row order; `compile_items` never emits
      `LIMIT` without `ORDER BY` (tests, incl. a string-assert on the
      compiled SQL for the absence cases).
- [ ] `rule_fields_catalog()` returns exactly the matrix + bounds the
      validator and compiler use (assert equality against the module
      constants — single source of truth, no drift).
- [ ] Quality gates pass: pytest, ruff check, ruff format.
