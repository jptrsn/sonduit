---
status: completed
workflow: default
depends_on: [unit-02-playback-plan-api]
discipline: backend
---

# Unit 03: Per-User Provider Priority (schema v3 + `/api/me/provider-priority` + re-rank)

Intent D4 is normative: the schema-v3 table with **exactly one consumer**
(the un-indexed single-track re-rank) — no dead config (the invariant-20
lesson). Plan rows pinned by `track_id` and every playlist row are **never**
re-ranked; only the un-indexed `(provider, item_id)` candidate re-ranks, to
an **in-scope** sibling (invariant 19) joined on invariant 4's dedup key.

The dedup key is frozen here (it is invariant 4's "query-time" rule made
concrete for the first time): two `tracks` rows are siblings when
`mb_track_id` is non-NULL and equal on both, **else** when
`lower(trim(title/artist/album))` (NULL-safe, per-column) all match and
`abs(duration - other.duration) <= 5` (seconds; module constant
`DURATION_BUCKET_SECONDS = 5`; NULL duration only matches NULL).
Priority semantics: **lower number = preferred**; ties broken by
`provider_id` ascending; users with **no** priority rows are unaffected.

## Scope

- `backend/app/db/schema.py` — `SCHEMA_VERSION = 3`; statement:
  ```sql
  CREATE TABLE IF NOT EXISTS user_provider_priority (
      user_id TEXT NOT NULL,
      provider_id TEXT NOT NULL,
      priority INTEGER NOT NULL CHECK (priority >= 0),
      updated_at DATETIME NOT NULL,
      PRIMARY KEY (user_id, provider_id)
  )
  ```
  + `CREATE INDEX IF NOT EXISTS idx_user_provider_priority_user
  ON user_provider_priority(user_id, priority)`. `migrate()` bookkeeping
  unchanged (idempotent `IF NOT EXISTS` pattern).
- `backend/app/db/priorities.py` (new, raw SQL per invariant 5):
  `list_priority(db, user_id) -> list[dict]` (ordered `priority,
  provider_id`), `replace_priority(db, user_id, rows) -> list[dict]`
  (single `Database.transaction`, stamps `updated_at` via `app.db.now_utc()`
  — invariant 16), and `find_sibling_tracks(db, row) -> list[dict]`
  implementing the frozen dedup key.
- `backend/app/api/playback.py` — `GET /me/provider-priority` →
  `{"items": [{provider_id, priority, updated_at}]}`; `PUT
  /me/provider-priority` body `{"items": [{provider_id, priority}]}`
  (full replace; `StrictInt >= 0`; duplicate `provider_id` → 422; any id
  absent from `provider_config` → 422 `{"error": {"type":
  "unknown_provider", …}}` via a new specific-class handler or router-local
  conversion per invariant 23 — **not** a base-class handler).
  Per-user via `resolve_user_id` (invariants 6/7).
- `backend/app/playback/plan.py` — the re-rank hook in the un-indexed
  branch ONLY: after enrichment, `find_sibling_tracks`; if the user has
  priority rows and an in-scope sibling exists, pin that sibling's
  row-provided fields (its `provider`/`provider_item_id`/`uri`/metadata;
  `track` stays `null`); otherwise return the candidate as given.
- Tests: `backend/tests/test_priorities_api.py`,
  `backend/tests/test_repo_priorities.py`, extend
  `backend/tests/test_playback_plan.py` (re-rank cases).
- No changes to `app/ma/`, `frontend/`, `pyproject.toml`. No new
  dependencies.

## Build steps

(One fresh sub-agent session per step; gates after each.)

- **Step 1 — schema + repo + routes** (`app/db/schema.py`,
  `app/db/priorities.py`, `app/api/playback.py`, tests): v3 migration,
  CRUD semantics, all validation 422s, per-user isolation, duality for the
  two new routes. No plan-builder change yet.
- **Step 2 — re-rank integration** (`app/playback/plan.py`,
  `test_playback_plan.py`): sibling search + priority pick in the un-indexed
  branch only; the pin/playlist no-touch assertions; dedup-key unit cases.

## Completion Criteria

- [ ] Fresh DB migrates to `schema_version` 3 with the table+index;
      re-running `migrate()` on an existing v2 file adds them idempotently
      and records v3 once (tests).
- [ ] `PUT /api/me/provider-priority {items:[{filesystem--1: 0},
      {spotify--2: 1}]}` → 200 and `GET` returns them ordered
      `(priority, provider_id)` with `updated_at` stamped UTC by
      `now_utc()`; a second PUT **replaces** (old rows gone, no merge)
      (tests, invariant 16).
- [ ] PUT validations, each a 422 with no DB write: duplicate
      `provider_id`; `provider_id` with no `provider_config` row (422
      `unknown_provider`); `priority` `-1`, `1.5`, `"0"`, `true`
      (StrictInt) (tests).
- [ ] Per-user: user A's priority list does not affect user B's plan
      re-rank or `GET`; missing header → default user (invariants 6/7)
      (tests).
- [ ] Re-rank (D4): un-indexed candidate
      `("spotify--2", "sp-1")`, sibling indexed row
      `("filesystem--1", "loc-1")` sharing `mb_track_id`, user priority
      `{filesystem--1: 0, spotify--2: 1}` → plan item pins the **local**
      sibling (`provider == "filesystem--1"`, `track` still `null`,
      `uri` local) (tests).
- [ ] No-re-rank cases, each observed: user has no priority rows →
      candidate as given; no sibling → as given; sibling exists but user
      prefers the candidate's provider → as given; sibling's provider is
      out of scope (invariant 19) → as given; `track_id` selector with
      identical sibling → **pin honored**; static + smart playlist plans
      byte-identical with and without priority rows (tests).
- [ ] Dedup key: mb match wins across differing titles; fallback matches
      case/whitespace variants of title/artist/album within
      `DURATION_BUCKET_SECONDS` and rejects +6 s or a differing artist or
      NULL-vs-non-NULL duration (tests).
- [ ] `GET`/`PUT /api/me/provider-priority` answer identically bare and
      under `X-Ingress-Path` (invariant 14) (tests).
- [ ] Quality gates pass: `cd backend && uv run pytest -q`, `uv run ruff
      check .`, `uv run ruff format --check .`.
