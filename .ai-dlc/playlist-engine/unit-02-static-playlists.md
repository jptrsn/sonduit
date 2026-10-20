---
status: completed
workflow: default
depends_on: [unit-01-rule-engine]
discipline: backend
---

# Unit 02: Static Playlist Repos + Lazy-Insertion Trigger (a)

The data layer of US-07/US-08: playlist repositories for both kinds
(per-user CRUD), the static item operations that implement lazy-insertion
trigger (a) of FR-2.2 through `get_or_insert_track`, dense `position`
management, and smart membership evaluation via unit-01's compiler. Raw SQL
through the existing `Database` (invariants 5/17). No HTTP — the API
surface is unit-03.

The intent's D5/D6 pin the trigger (a) semantics, the ownership rules, and
the position model; D2/D4 pin how smart evaluation reads `tracks`. Do not
re-derive them.

## Scope

- `backend/app/db/playlists.py` — repository functions (all async, all
  taking `db: Database` first; write paths in `db.transaction()`):
  - Exceptions: `PlaylistNotFound(LookupError)`,
    `PlaylistItemNotFound(LookupError)`, `PlaylistKindError(ValueError)`
    (carries the error type — `smart_playlist_readonly` or
    `static_playlist_no_rules` — for unit-03's 400s).
  - `create_playlist(db, user_id, name, *, is_smart=False, rules=None,
    items=None) -> dict`:
    name stripped, 1–200 chars or `ValueError`; smart ⇔ rules (rules on a
    static → `PlaylistKindError`, smart without rules → `ValueError`,
    invalid rules → the grammar's validation error); `rules_json` stored
    as canonical JSON (`json.dumps(model_dump(), sort_keys=True)`, D1);
    `created_at`/`updated_at` = `now_utc()`; initial `items` (static only —
    on a smart playlist → `PlaylistKindError`) go through the same path as
    `add_items`.
  - `list_playlists(db, user_id) -> list[dict]` — owner's playlists,
    `ORDER BY name` (served by `idx_playlists_user`), each with
    `track_count` (static: `COUNT(*)` on `playlist_items`; smart:
    `compile_count` via unit-01).
  - `get_playlist(db, user_id, playlist_id) -> dict | None` — `None` for
    missing **or foreign** (no existence leak, D6); smart playlists carry
    the parsed `rules` object.
  - `rename_playlist(db, user_id, playlist_id, name) -> dict` — validates
    the name, re-stamps `updated_at`, `created_at` untouched.
  - `update_rules(db, user_id, playlist_id, rules) -> dict` — smart only
    (static → `PlaylistKindError`); re-stamps `updated_at`.
  - `delete_playlist(db, user_id, playlist_id) -> bool` — `False` for
    missing/foreign; memberships removed by the FK cascade; `tracks` rows
    untouched.
  - `add_items(db, user_id, playlist_id, items: list[dict]) -> list[dict]`
    — **the (a) trigger** (D5): static only (smart → `PlaylistKindError`);
    each item `{provider, provider_item_id, title, artist?, album?,
    duration?, artwork_url?}` → `get_or_insert_track` → membership insert
    (idempotent on the `(playlist_id, track_id)` PK); `title` required,
    `provider`/`provider_item_id` non-empty (validated before any DB
    write); duplicate refs in the request deduplicated (first wins);
    appended at dense positions after the current max; the whole batch in
    one `db.transaction()` (all-or-nothing); returns the updated
    membership (static `get_items` shape).
  - `remove_item(db, user_id, playlist_id, track_id) -> None` — static
    only; `PlaylistItemNotFound` for a non-member; positions renumbered
    dense.
  - `move_item(db, user_id, playlist_id, track_id, position: int) ->
    list[dict]` — static only; clamps `position` into 0..n−1; renumbers
    dense; returns the updated membership.
  - `get_items(db, user_id, playlist) -> list[dict]` — static: stored
    membership `ORDER BY position`, `JOIN tracks` + `LEFT JOIN
    user_ratings` (owner) for the columns incl. `COALESCE(ur.rating, 0) AS
    rating`; smart: `compile_items(rules, owner)` executed via
    `db.query`, 0-based ordinal `position`. Shared item shape per D7.
- `backend/app/db/__init__.py` — re-export the new functions/exceptions
  (follow the existing `__all__` style).
- Tests: `tests/test_playlist_repos.py`, `tests/test_playlist_items.py`
  (`conftest.db` fixture; `asyncio_mode = "auto"`).
- No changes to `app/api/`, `app/main.py`. **No schema changes** (D8 —
  everything needed exists in schema v2). No new dependencies.

## Build steps

(The overnight pipeline builds one step per subagent, gates green after
each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — Playlist CRUD repositories**
  (`app/db/playlists.py` — exceptions + create/list/get/rename/
  update_rules/delete, `app/db/__init__.py`, `tests/test_playlist_repos.py`):
  per-user CRUD for both kinds, canonical `rules_json`, kind guards.
  Covers criteria 1–4.
- **Step 2 — Static item repositories + trigger (a)**
  (extend `app/db/playlists.py` — `add_items`/`remove_item`/`move_item`/
  `get_items` (static), `tests/test_playlist_items.py`): the (a) trigger
  through `get_or_insert_track`, dense positions, idempotency,
  all-or-nothing, static membership reads. Covers criteria 5–9.
- **Step 3 — Smart membership evaluation**
  (extend `app/db/playlists.py` — smart `get_items` + `track_count` in
  `list_playlists`; extend `tests/test_playlist_items.py`): evaluation via
  the unit-01 compiler with owner scoping. Covers criterion 10.

## Completion Criteria

- [ ] Create: a static row and a smart row get `created_at`/`updated_at`
      as `now_utc()` stamps (invariant 16); a smart playlist stores
      canonical `rules_json` (re-parsing the stored JSON and
      re-serializing is byte-identical — D1); invalid rules are rejected
      with the grammar's validation error before any row is written;
      rules on a static, items on a smart, and a smart without rules are
      all rejected with the right error type; a blank or >200-char name is
      rejected, a padded name is stored stripped (tests).
- [ ] List/get: only the owner's playlists are visible (`ORDER BY name`);
      a foreign playlist id → `None`/not in the list (no existence leak);
      `list_playlists` carries a correct `track_count` for both kinds
      (tests).
- [ ] Rename: the name changes and `updated_at` is re-stamped while
      `created_at` is byte-identical; renaming a foreign playlist →
      `PlaylistNotFound` (tests).
- [ ] Delete: returns `True` and removes the row with all memberships
      (FK cascade) while the referenced `tracks` rows survive (count
      unchanged); a second delete → `False` (tests).
- [ ] **Trigger (a)**: adding an unindexed item
      `{provider, provider_item_id, title, …}` creates exactly one
      `tracks` row — the supplied metadata, `date_added` a UTC ISO-8601
      stamp between the test's before/after `now_utc()` reads,
      `play_count` 0 (invariants 2/3/16); adding an already-indexed item
      creates no row and leaves `date_added` **byte-identical** with the
      metadata untouched (tests).
- [ ] Add ordering & idempotency: n items are appended at dense positions
      in the given order; re-adding an existing member is a no-op
      (position preserved, membership count unchanged); duplicate refs
      within one request yield one membership row (tests).
- [ ] All-or-nothing: a DB-level failure mid-batch (fault-injected — e.g.
      a monkeypatched `db.execute` raising on a later statement of the
      same transaction) leaves no partial state: no partial membership and
      no track row from the failed batch (tests).
- [ ] Remove/move: removing renumbers the survivors dense (0..n−2);
      `move_item` repositions and renumbers dense, clamping an
      out-of-range `position` into 0..n−1; moving a non-member →
      `PlaylistItemNotFound`; any item operation on a smart playlist →
      `PlaylistKindError` (tests).
- [ ] `get_items` (static): exactly the stored membership in `position`
      order with the full D7 item shape incl. the owner's rating
      (`COALESCE` → 0 when unrated); a second user sees the same
      membership with their own rating (tests).
- [ ] Smart evaluation: `get_items` on a smart playlist returns exactly
      the compiler's result (fixture rules → exact set, sort order, limit
      applied); `list_playlists`' `track_count` agrees; owner scoping —
      user A's rating-based rule does not see user B's ratings and vice
      versa (tests).
- [ ] Quality gates pass: pytest, ruff check, ruff format.
