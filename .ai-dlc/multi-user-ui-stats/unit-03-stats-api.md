---
status: completed
workflow: default
depends_on: [unit-02-sync-history]
discipline: backend
---

# Unit 03: Stats API — Summary, Top Lists, History, Affinity (Frozen Formula)

Intent D3/D4 (human fork on the formula) are normative: three
self-only, Ingress-dual, zero-MA endpoints over `playback_history` +
`user_ratings` + `tracks`, and the affinity expression with its named
constants.

## Frozen contract

- `backend/app/db/history.py` (extend): read helpers
  `window_counts(db, user_id, days)`, `top_artists(db, user_id, days,
  limit)`, `top_albums(...)`, `top_tracks(...)`,
  `recent(db, user_id, limit)` (most-recent-first, track projection),
  `affinity_rows(db, user_id, limit, offset)` — all raw SQL (invariant
  5), all user-scoped (`user_id = ?` — NULL-user rows match NO user),
  all parameterized.
- Affinity constants (module-level, the D4 table):
  `AFFINITY_WINDOW_DAYS = 90`, `AFFINITY_RECENT_DECAY_DAYS = 30`,
  `AFFINITY_ADDED_DECAY_DAYS = 60`,
  `AFFINITY_W = {"rating": 0.45, "play": 0.30, "recency": 0.15,
  "recency_added": 0.10, "skip": 0.10}`.
  `score = Σwᵢ·termᵢ − w_skip·skip_ratio` exactly as intent D4 defines
  (`AFFINITY_W` keys name the WEIGHTS and D4 names the TERMS — the Σ
  runs over the four additive terms, `AFFINITY_W["skip"]` weighing the
  subtracted one: `score = AFFINITY_W["rating"]·rating_norm +
  AFFINITY_W["play"]·play_norm + AFFINITY_W["recency"]·recency +
  AFFINITY_W["recency_added"]·recency_added −
  AFFINITY_W["skip"]·skip_ratio`; per-user max_plays normalization for
  `play_norm`; unrated →
  `rating_norm=0`; never-played → `recency=0`; `date_added` from
  `tracks` — invariant 16 lexicographic age math against `now_utc()`).
- `backend/app/api/stats.py` (new router, prefix `/api/stats`), included
  from `main.py` beside the existing surfaces:
  - `GET /summary?days=30&limit=10` — `days` clamp [1,365], `limit` clamp
    [1,50]; body `{"window_days", "plays", "skips", "top_artists":
    [{"name","plays"}], "top_albums": [{"album","artist","plays"}],
    "top_tracks": [{"track_id","title","artist","album","plays"}]}`;
  - `GET /history?limit=50` — clamp [1,200]; bare JSON array of items
    `{"track_id","title","artist","album","kind","source",
    "occurred_at"}`;
  - `GET /affinity?limit=50&offset=0` — limit clamp [1,200], offset ≥ 0;
    bare JSON array of items `{"track_id","title","artist","album",
    "score","components":
    {"rating","play","recency","recency_added","skip_ratio"}}`, score
    DESC then `track_id` ASC (total ordering — deterministic pages).
  Identity: `resolve_user_id(request.headers.get(REMOTE_USER_HEADER))`
  (invariant 7). Errors: the standard `{"error": {...}}` model; specific-
  class handlers only (invariant 23). Duality: bare + `X-Ingress-Path`.

## Scope

`history.py` read helpers (with `__all__` growing to export them
alongside `KINDS`/`SOURCES`/`record`), `app/api/stats.py`, the
`main.py` include line, `backend/tests/test_stats_api.py`, and
`backend/tests/test_history.py` SOLELY to retire
`test_history_ships_the_write_surface_only` — the unit-01
anti-premature-read guard asserts the absence of exactly the reads
this unit ships and is designed to die with it (retaining it would
make the unit unbuildable); replace it with a positive pin that
`__all__` exports the write+read surface. NOT in scope: surprise
(U4), `sort=affinity` on tracks (U6), any frontend.

## Build steps

1. Seed a fixture corpus: user A (ratings incl. 0 and 100, plays across
   two artists/albums, a skip-heavy track, old + fresh date_added),
   user B (disjoint), NULL-user rows; fixed timestamps via stamped rows
   (invariant 16 format) so the formula is hand-computable.
2. Summary/top-N arms: counts + the three top-lists with tie-break and
   limit behavior; `days` window boundary (a play exactly at the edge —
   documented inclusive rule pinned).
3. Affinity: an INDEPENDENT pure-Python re-implementation of D4 (in the
   test, from the spec text — not the SQL) asserts `affinity_rows`
   scores to 1e-9 for every seeded track, both users; NULL-user plays
   shift nobody's components (pin); paging determinism (offset pages are
   the total-order slices).
4. Isolation + identity: user A sees nothing of B (and vice versa) on all
   three endpoints; header absent → `default` user's rows.
5. Zero-MA assertions (command log empty), duality, clamp matrix (days
   0/366/abc, limit 0/51/abc → clamped/422 per the standard model).

## Completion Criteria

- Formula pin via the independent re-implementation (the reviewer's
  spec-vs-SQL check has teeth); the five constants exist as named
  module values (a test asserts the dict equality — retuning stays a
  one-place edit).
- Top-N windows/tie-breaks/paging observed; NULL-user rows invisible.
- Zero-MA + byte-identity (stats reads write nothing — full-DB dump
  compare) + duality + invariant-23 pins green.
- Full backend suite + ruff clean.
