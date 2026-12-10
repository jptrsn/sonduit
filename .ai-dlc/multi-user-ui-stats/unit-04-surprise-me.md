---
status: completed
workflow: default
depends_on: [unit-03-stats-api]
discipline: backend
---

# Unit 04: Surprise Me — Weighted Without-Replacement Sampler

Intent D5 (human fork) is normative: `GET /api/library/surprise` samples
the requesting user's lazy-indexed tracks ∝ `max(affinity, floor)`,
excluding their own recent plays, `seed`-deterministic, zero writes
(invariant-2 byte-identity across the call is the pin).

## Frozen contract

- `backend/app/db/history.py` (extend): `recently_played_set(db, user_id,
  days)` → `set[track_id]` (the user's `kind='play'` rows only — NULL-user
  plays never exclude, the D5 pin).
- `backend/app/api/surprise.py` (new; one `include_router` line in
  `main.py`): `GET /api/library/surprise?limit=10&seed=<int>` —
  `limit` StrictInt clamp [1,50] (422 on non-int), `seed` optional
  StrictInt; identity per invariant 7.
- Sampling (module constants): `SURPRISE_EXCLUDE_DAYS = 7`,
  `SURPRISE_MIN_WEIGHT = 0.05`; candidates = the user's `tracks` rows
  (their lazy-indexed set — the `list_tracks` owner model) minus
  `recently_played_set(user, 7)`; weight = `max(affinity_score,
  SURPRISE_MIN_WEIGHT)` (reuse U3's affinity computation — ONE source,
  imported, not restated); algorithm = Efraimidis–Spirakis keys
  `key = u ** (1/w)` over `random.Random(seed)` (stdlib only), top-`limit`
  keys, output in DRAW ORDER (key DESC). `seed` absent →
  `random.SystemRandom()`-seeded instance (non-deterministic in prod,
  deterministic-under-seed in tests).
- Response: `{"items": [TrackOut + {"score": float}], "seed": int|null}`
  — the frozen `TrackOut` shape (tracks.py's model reused via import,
  owner-rating COALESCE included; the U6 SPA renders these rows through
  the existing VirtualTable/context-menu unchanged — the shape is the
  contract).
- Zero writes: the call performs no INSERT/UPDATE anywhere (full-table
  byte-compare pin); no `tracks` mutation, no history row (a surprise is
  not a play — the client's playback flow does the (c)-trigger later).

## Scope

`history.py` (`recently_played_set`), `app/api/surprise.py`, the
`main.py` include line, `backend/tests/test_surprise.py`. NOT in scope:
frontend, `sort=affinity`.

## Build steps

1. `test_surprise.py`: seeded corpus (high-affinity, floor-tier,
  recently-played, foreign-user tracks); `seed=42` twice → identical
  lists; `seed=43` on a wide corpus → different list; without-replacement
  (no duplicates; `limit` > candidates → all candidates, draw order).
2. Exclusion pins: the user's play within 7 days ghosts the track;
  day-8 play does not; NULL-user play never ghosts (pin); a SKIP within
  7 days does NOT exclude (skips aren't plays — pin).
3. Fresh-user pin: zero history + zero ratings → non-empty (floor + the
  date_added recency term), all five limit clamps, non-int seed/limit →
  422.
4. Determinism under monkeypatched `SystemRandom` (absent-seed path
  still exercises the key math); score values match U3's
  `affinity_rows` for the same tracks (ONE-source pin).
5. Byte-identity across the call (all tables), zero-MA, duality.

## Completion Criteria

- Seed determinism + no-duplicate + exclusion/fresh-user arms observed;
  draw order key-DESC pinned.
- The TrackOut-shape pin: response items serialize with exactly the
  `TrackOut` model's fields (assert against the imported model class) —
  U6's component reuse is contractual, not hopeful.
- Zero writes + zero MA + invariant 2 byte-compare green; full suite +
  ruff clean.
