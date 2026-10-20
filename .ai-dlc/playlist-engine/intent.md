---
workflow: default
git:
  change_strategy: intent
  auto_merge: true
  auto_squash: false
announcements: []
passes: [dev]
active_pass: "dev"
iterates_on: ""
created: 2026-10-19
status: pending
quality_gates:
  - name: tests
    command: "cd backend && uv run pytest -q"
  - name: lint
    command: "cd backend && uv run ruff check ."
  - name: format-check
    command: "cd backend && uv run ruff format --check ."
---

# Playlist Engine: Static Playlist CRUD + Smart Playlist JSON→SQL Rule Compiler

## Problem

Intent 1 ships the *schema* (`playlists`, `playlist_items`,
`idx_smart_playlist_filter`, `idx_playlists_user`) and intent 2 ships lazy-
insertion trigger (c) (playback), but nothing implements the playlist engine
itself: no playlist endpoints, no rule compiler, no trigger (a) (FR-2.2).
US-07 (static playlists, context-menu creation), US-08 (rules-based smart
playlists with nested boolean logic and limits), FR-1.4 and the backend half
of FR-1.5 are unimplemented. The "Playlist Engine (Smart & Static + UI)" box
in the spec §1 architecture diagram does not exist yet.

## Solution

- `backend/app/playlists/rules.py` — the pure rule engine: the grammar
  (Pydantic models + field×operator matrix + nesting/limit bounds),
  JSON→SQL compilation (validated rules + owner user id → a parameterized
  SELECT), and the rule-fields catalog the rule editor (intent 4) builds
  from. No I/O, no DB, no asyncio.
- `backend/app/db/playlists.py` — playlist repositories: CRUD for both
  kinds (per-user), static item operations implementing lazy-insertion
  trigger (a) through `get_or_insert_track`, dense `position` management,
  and smart membership evaluation via the compiler. Raw SQL (invariant 5).
- `backend/app/api/playlists.py` — the REST surface (D7): the API contract
  the `ingress-ui` intent consumes — playlist CRUD, item operations,
  computed smart membership, `GET /playlists/rule-fields`.
- No MA calls (invariant 8 untouched), no HA involvement, no new runtime
  dependency, no schema delta (verified: intent 1's migration already
  created everything this intent needs — see D8).

Quality gates: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`.

## Verified external facts

**None required.** This intent leans on no HA or MA behaviour: the rule
engine evaluates the local `tracks` catalog, the add-item payload's metadata
is client-supplied (the UI reads it off the row being added), and neither
the rule compiler nor the playlist repositories call Music Assistant or
Home Assistant. There is therefore no external behaviour to pin, and this
intent adds no `websockets`-style dependency.

## Design decisions

**D1. Rule grammar (JSON shape).** A smart playlist's `rules_json` is:

```json
{
  "logic": "ALL" | "ANY",
  "conditions": [ <group> | <leaf>, ... ],
  "limit": 1..10000 | null,
  "sort": { "field": <rule field>, "direction": "asc" | "desc" } | null
}
```

A **group** is `{"logic", "conditions"}` (no `limit`/`sort` — those are
root-only). A **leaf** is `{"field", "op", "value"}`. The two shapes are
disjoint (a group has `logic`+`conditions`, a leaf has `field`+`op`+
`value`); a node carrying both is invalid. Pydantic v2 models carry the
validation; `rules_json` is stored as canonical JSON
(`json.dumps(model_dump(), sort_keys=True)`) so a no-op re-save is
byte-identical.

WHY: FR-1.5/US-08 require nested `Match ALL`/`Match ANY` + item limits saved
as structured JSON; one fixed shape is what makes the compiler (D4), the
rule editor (intent 4, via D7's catalog endpoint), and the stored rows agree
without a schema-migration story.

**D2. Rule fields and operator matrix (how rules map onto `tracks` columns).**

| field | SQL expression | value type | operators |
|---|---|---|---|
| `rating` | `COALESCE(ur.rating, 0)` (owner's rating, via `LEFT JOIN user_ratings ur ON ur.track_id = t.id AND ur.user_id = :owner`) | int 0–100 | `= != < <= > >=` |
| `play_count` | `t.play_count` | int ≥ 0 | `= != < <= > >=` |
| `skip_count` | `t.skip_count` | int ≥ 0 | `= != < <= > >=` |
| `duration` | `t.duration` | int ≥ 0 | `= != < <= > >=` |
| `date_added` | `t.date_added` | ISO-8601 UTC string | `< <= > >=` |
| `last_played` | `t.last_played` | ISO-8601 UTC string | `< <= > >=` |
| `last_skipped` | `t.last_skipped` | ISO-8601 UTC string | `< <= > >=` |
| `title` / `artist` / `album` | `t.<field>` | non-empty string | `contains`, `=` |
| `provider` | `t.provider` | non-empty string | `=` |

- `rating` is **per-owner**: a playlist is per-user (`playlists.user_id`,
  invariant 6), so a rating condition is relative to the playlist owner.
  The dead `tracks.rating` column (invariant 16 note) never appears in
  compiled SQL.
- Date fields compare as ISO-8601 TEXT — invariant 16 makes lexicographic
  order equal to chronological order. The UI sends absolute timestamps;
  relative expressions ("last 30 days") are a client-side computation, not
  grammar.
- **NULL semantics**: comparisons against NULL are false (SQL semantics).
  A never-played track matches neither `last_played < X` nor
  `last_played >= X`; a track without `artist` matches neither `contains`
  nor `=`. A track the owner never rated matches `rating = 0` (via
  COALESCE). No `IS NULL`/`IS NOT NULL` operators in v1.
- `contains` compiles to `LIKE '%v%' ESCAPE '\'` (ASCII case-insensitive —
  same behaviour as `list_tracks` search) with the value escaped by the
  existing `_like_escape` helper.
- **Index note**: `idx_smart_playlist_filter (rating, play_count,
  last_played, date_added)` was designed pre-multi-user; v1 rating
  predicates ride the `user_ratings` join (`idx_user_ratings_user`), while
  the index still serves `play_count`/`last_played`/`date_added`
  predicates and sorts. No new indexes in v1 (NFR-1 — the catalog is
  lightweight by design; a composite scan over the existing covering index
  is sufficient at catalog scale).

WHY: the matrix is the entire contract between the rule editor (intent 4),
the stored `rules_json`, and the compiled SQL. Fixing it now — including
the per-owner rating interpretation and the NULL rule — keeps intent 4's
editor a pure consumer of the catalog endpoint (D7) with zero
re-negotiation.

**D3. Nesting and limits.**

- Max nesting depth **5** (root counts as 1); max **20** children per
  group; max **50** leaves per rule.
- `limit` ∈ 1..10000. **`limit` requires `sort`** — a `LIMIT` without
  `ORDER BY` is a non-deterministic truncation, which is rejected at
  validation, not left to luck. `sort` without `limit` is allowed.
- Vacuous groups: `ALL` with zero conditions matches **all** tracks;
  `ANY` with zero conditions matches **none**. (`{"logic": "ALL",
  "conditions": []}` is the "everything" playlist.)

WHY: bounds keep the compiled SQL, the stored JSON, and the UI editor
finite and reviewable; limit-determinism is a correctness property (which
items get cut off must be stable across reads), not a convenience.

**D4. JSON→SQL compilation semantics (the contract).**

- Pure functions in `app/playlists/rules.py`:
  `compile_items(rules, owner_user_id) -> (sql, params)` and
  `compile_count(rules, owner_user_id) -> (sql, params)`. `sql` is a full
  SELECT — items: the standard track column set with
  `COALESCE(ur.rating, 0) AS rating` (same shape as `list_tracks` rows,
  plus `id`); count: `COUNT(*)`. `params` is a dict (named binds).
- A group compiles to its children joined with `AND` (ALL) or `OR` (ANY),
  parenthesized at every level; a leaf compiles to
  `<expression> <op> ?` (`contains` → `LIKE ? ESCAPE '\'`).
- The `user_ratings` join is emitted when — and only when — the query
  references the owner's rating: an items query always does so via its
  `COALESCE(ur.rating, 0) AS rating` projection, so items queries always
  carry the join; `compile_count` is the gated query (join iff a condition
  references rating).
- **Injection safety**: field and operator come only from the fixed matrix
  (never from user input); values are always bound parameters; `contains`
  values are escaped per D2. User input never reaches the SQL text.
- Execution is through the existing `Database.query` on the single shared
  connection (invariant 17) — NFR-2 holds by construction: smart
  evaluation is a short query on the same serialized connection the
  telemetry writer uses, with no added concurrency machinery.

WHY: the compiler is the only path from user-authored JSON to SQL. Making
it pure, matrix-validated, and parameter-bound is what makes "save the rule
as structured JSON and re-evaluate it at read time" safe; the pure function
shape is also what makes it testable without a DB (compile tests) as well
as against a real temp-file SQLite (semantic tests).

**D5. Lazy-insertion trigger (a): static playlist membership only.**

- Adding an item to a **static** playlist is the (a) trigger of FR-2.2.
  Each item payload `{provider, provider_item_id, title, artist?, album?,
  duration?, artwork_url?}` goes through `get_or_insert_track` — the only
  write path into `tracks` (invariant 2) — which stamps `date_added` in UTC
  exactly once, at first indexing (invariant 3, FR-2.3), and then the
  membership row is inserted. `title` is required in the payload (`title`
  is NOT NULL); the `mb_*` fields are not accepted in v1 add-item payloads
  (they arrive with playback-plan/sync paths, not from the UI row).
- **All-or-nothing**: the whole add runs in one `BEGIN IMMEDIATE`
  transaction (`Database.transaction`); a DB-level failure rolls back every
  item, including any track rows the same request indexed. Re-adding an
  existing member is a no-op (membership and position unchanged); duplicate
  refs within one request are deduplicated (first occurrence wins).
- **Smart playlists never insert.** Membership is a computed view over
  `tracks`: a track cannot match a rule until it is a row, so rule
  evaluation cannot be an insertion trigger. The "or smart playlist" half
  of FR-2.2(a) is thereby resolved by construction — a track becomes
  visible in a smart playlist only after being indexed by (a) static
  inclusion, (b) rating assignment, or (c) playback.
- Deleting a playlist removes its memberships (FK `ON DELETE CASCADE` on
  `playlist_items`); it never deletes `tracks` rows. There is no v1
  endpoint that deletes tracks.

WHY: (a) is *explicit inclusion* — a user action that names a track by
identity. Only static playlists name tracks; that is the only half of (a)
that can fire, and routing it through `get_or_insert_track` keeps the
invariant 2/3 contract (one write path, one stamp) intact.

**D6. CRUD surface and ownership.**

- Every playlist operation is scoped to the resolved user (invariant 7:
  `X-Remote-User-Id`, missing → default user). A playlist owned by
  someone else is indistinguishable from a missing one: **404**
  `playlist_not_found` (no existence leak).
- Names: stripped, 1–200 characters, non-empty; **duplicates are allowed**
  (iTunes parity; no unique constraint, no schema delta).
- **Static-only** operations: item add/remove/reorder. **Smart-only**:
  `rules` (required at creation, updatable). Cross-kind operations →
  **400** (`smart_playlist_readonly` for item ops on a smart playlist,
  `static_playlist_no_rules` for rules on a static one).
- **Reorder** (FR-1.4) = reordering *tracks within* a static playlist —
  the spec §4 schema has no position column on `playlists`, so this is the
  only reorder the schema supports. Mechanism: move one item to a 0-based
  `position` (clamped into 0..n−1); `playlist_items.position` is kept
  **dense 0..n−1** after every mutation (renumbered in-transaction).
- `created_at` at creation; `updated_at` re-stamped via `now_utc()`
  (invariant 16) on every mutation (rename, rules, membership).
- No per-user playlist count limit in v1 (the catalog is modest by design).

WHY: per-user scoping with 404 (not 403) is the multi-user model of
invariant 6/7 made operational; dense positions make `position` an honest
ordinal the UI can render and the playback-plan intent (5) can consume
without re-deriving order.

**D7. API surface (the contract `ingress-ui` consumes).**

All routes under `/api`; the existing Ingress middleware handles the
`X-Ingress-Path` prefix (invariants 10/14, no per-route work). User
resolution: `resolve_user_id(request.headers[REMOTE_USER_HEADER])` — the
first API-level use of invariant 7 (the repo primitive already exists).

| Route | Behaviour |
|---|---|
| `GET /playlists` | Owner's playlists, `ORDER BY name`: `[{id, name, is_smart, track_count, created_at, updated_at}]`. `track_count`: static = membership count; smart = compiled count (D4). |
| `GET /playlists/{id}` | Meta + `rules` (parsed, smart only) + `track_count`. |
| `POST /playlists` | Create: `{name, is_smart, rules?, items?}` → 201 meta. `rules` for smart, `items` for static (context-menu instant-create: one call creates the playlist and adds the tracks — the (a) trigger fires for each). |
| `PATCH /playlists/{id}` | Rename (`{name?}`, both kinds) and/or update rules (`{rules?}`, smart only). |
| `DELETE /playlists/{id}` | 204; memberships cascade, tracks remain. |
| `GET /playlists/{id}/items` | Static: stored membership in `position` order. Smart: **computed** membership (rule evaluation + sort + limit, 0-based `position`). Shared item shape: `{position, id, provider, provider_item_id, title, artist, album, duration, artwork_url, play_count, skip_count, rating (owner's), date_added, last_played, last_skipped}`. |
| `POST /playlists/{id}/items` | Static only; body `{items: [...]}` (D5 item payload) → 200 with the **updated membership** (the (a) trigger fires). |
| `DELETE /playlists/{id}/items/{track_id}` | Static only → 204; positions renumbered dense. |
| `PATCH /playlists/{id}/items` | Static only; body `{track_id, position}` → 200 with the updated membership. |
| `GET /playlists/rule-fields` | The D2 matrix + D3 bounds + sort fields, from the **single source of truth** in the rules module. The intent-4 rule editor builds its controls from this — no grammar drift between UI and backend. |

Errors: structured `{"error": {"type", "detail"}}` — 404
`playlist_not_found` / `playlist_item_not_found`, 400
`smart_playlist_readonly` / `static_playlist_no_rules`; body/rule/name
validation uses the standard pydantic 422. Exception→status mapping lives
in a `register_playlist_error_handlers(application)` following the existing
`app/api/providers.py` pattern.

WHY: one stable REST contract, pinned before intent 4 exists, is what lets
the UI be built against a frozen shape; the catalog endpoint exists
specifically so the rule editor never re-implements the grammar.

**D8. v1 scope guards.**

- No `NOT`/negation operator, no `IS NULL`/`IS NOT NULL`, no cross-field
  comparisons, no relative-date expressions (the UI computes absolute
  timestamps from the rule).
- No playlist sharing / share links, no M3U import/export (both parked in
  the backlog), no track-delete endpoint, no HA media-source exposure
  (intent 7), no Subsonic playlist mapping (intent 6). The playback-plan
  intent (5) will read the same `playlists`/`playlist_items` rows later —
  nothing here blocks it.
- **No schema delta.** Verified against `backend/app/db/schema.py` (schema
  version 2, intent 1): `playlists (id, user_id, name, is_smart,
  rules_json, created_at, updated_at)`, `playlist_items (playlist_id,
  track_id, position)` with both `ON DELETE CASCADE` FKs,
  `idx_playlists_user (user_id, is_smart, name)`, and
  `idx_smart_playlist_filter (rating, play_count, last_played, date_added)`
  all exist. **No new tables, indexes, columns, or runtime dependencies.**

WHY: each excluded item is a settled scope decision with its own intent or
backlog slot; freezing them in here would repeat invariant 13's failure
mode (unvalidated designs hardening early).

## Domain model

### Entities

- **Playlist**: `id`, `user_id` (owner), `name`, `is_smart`, `rules_json`
  (smart only; canonical JSON per D1), `created_at`, `updated_at`.
- **PlaylistItem**: `(playlist_id, track_id, position)` — static
  membership, dense 0..n−1 (D6).
- **Rule** (smart playlists only): root `SmartRules` (logic, conditions,
  limit, sort) built from **RuleGroup** nodes and **LeafRule**
  `{field, op, value}` nodes, per D1–D3.

### Relationships

- An owner has 0..n playlists (static or smart).
- A static playlist has 0..n ordered items (junction, FK-cascade both
  directions).
- A smart playlist has 0..n *evaluated* members — a query result, never
  stored (D4/D5).
- A rule references `tracks` columns (and the owner's `user_ratings` row)
  only; it writes nothing (invariant 2 untouched).

### Data sources

- **SQLite only**: `playlists`, `playlist_items`, `tracks`,
  `user_ratings`. Music Assistant is not called by this intent (invariant
  8 untouched); Home Assistant is not involved.

### Data gaps

- `tracks` rows may lack `artist`/`album`/`duration` (NULL) and may never
  have been played — handled by D2's NULL semantics.
- Item metadata added via the (a) trigger is exactly what the client
  supplied (title required, rest optional); a later playback event or
  rating may reference a row whose display fields were sparse at index
  time (metadata is not rewritten — invariant 3's row-rewrite prohibition
  covers it).

## Success criteria

- [ ] The rule engine accepts and rejects the grammar exactly per D1–D3
      (table-driven accept/reject, incl. depth/children/leaf bounds,
      limit-without-sort, and the field×operator matrix) (tests).
- [ ] Compilation: every leaf shape → exact SQL expression + bound value;
      groups → parenthesized AND/OR at every depth; items queries always
      carry the `user_ratings` join (the select projects the owner's
      rating); the count's join is gated on rating references; no `LIMIT`
      without `ORDER BY` (tests).
- [ ] Semantics against a real temp-file SQLite DB: nested ALL/ANY
      produce exactly the expected sets; vacuous `ALL` = all tracks,
      vacuous `ANY` = none; the same rule yields different membership per
      owner (rating is per-owner); NULL semantics per D2; injection
      payloads stay literal bound values (tests).
- [ ] Static CRUD: create/list/get/rename/delete scoped per user; another
      user's playlist → 404 (no existence leak); delete cascades
      memberships but leaves `tracks` rows (tests).
- [ ] Trigger (a) end-to-end: adding an unindexed item creates a `tracks`
      row with a UTC `date_added` stamped exactly once; re-adding is a
      no-op (byte-identical `date_added`, no metadata rewrite); a
      mid-transaction failure leaves no partial state (tests).
- [ ] Smart playlist end-to-end: create with rules → `GET items` returns
      exactly the matching set in sort order with the limit applied;
      changing the owner's rating changes membership (tests).
- [ ] Cross-kind rejection: item operations on a smart playlist → 400
      `smart_playlist_readonly`; rules on a static playlist → 400
      `static_playlist_no_rules` (tests).
- [ ] Reorder: a move renumbers positions dense; moving a non-member →
      404 `playlist_item_not_found` (tests).
- [ ] Ingress: the endpoints answer at the bare path and under an
      `X-Ingress-Path` prefix (invariant 14) (test).
- [ ] All quality gates pass (tests, ruff check, ruff format).

## Context

- Spec: `project_specification.md` — §1 (architecture "Playlist Engine"
  box), US-07/US-08, FR-1.4 (reorder = track reorder within a static
  playlist — D6), FR-1.5 (the backend half: grammar, validation, storage,
  evaluation; the Material modal editor itself is intent 4), FR-2.2
  trigger (a), FR-2.3 (via invariant 3 on the (a) path), NFR-1/NFR-2, §4
  (`playlists`/`playlist_items` DDL), §5 step 3.
- Invariants: 2/3/4 (the (a) write path runs through
  `get_or_insert_track` — one write path, one stamp, one row per key),
  5 (raw SQL), 6 (per-user playlists and ratings), 7 (user resolution,
  first API-level use in this intent), 8 (no MA calls), 10/14 (Ingress),
  16 (UTC ISO-8601 via `now_utc()`), 17 (single connection — NFR-2 by
  construction).
- Foundation shipped by earlier intents that this builds on: the schema
  incl. both playlist tables and both indexes (intent 1, `schema.py` v2),
  `get_or_insert_track` / `_like_escape` / the track column set
  (`backend/app/db/repositories.py`), `Database` + `now_utc()` +
  `Database.transaction` (`backend/app/db/database.py`),
  `resolve_user_id` / `REMOTE_USER_HEADER` (`backend/app/db/users.py`),
  the error-handler registration pattern (`backend/app/api/providers.py`),
  router registration in `create_app` (`backend/app/main.py`), and the
  TestClient + temp-file-`db` test fixtures (`backend/tests/conftest.py`,
  `asyncio_mode = "auto"`).
- Docs: none new — the intent leans on no HA/MA behaviour, so the
  review-grounding library set stays as-is.
- Verification policy: tests-only — a **real temp-file SQLite database**
  is the observation device for SQL/rule semantics (stronger than mocks
  for this intent), plus TestClient for the API surface; container checks
  stay manual (human) work.
