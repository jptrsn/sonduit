# Phase report — unit-02-playback-plan-api

## Step 1 — plan builder + GET /playback-plan

Files created/modified (exactly the ownership list):

- `backend/app/playback/__init__.py` (new) — exports `Plan`, `build_plan`.
- `backend/app/playback/plan.py` (new) — read-only builder: playlist selector
  via `get_playlist` (+`PlaylistNotFound`) then `get_items` (smart membership
  through the frozen compiler); `track_id` pin via the new `get_track_by_id`
  (None → returns `None`, the router's not-found signal); provider/item_id
  dispatch raises `NotImplementedError("unit-02 step 2")`; `uri` composed as
  `{provider}://track/{provider_item_id}`; `next_hint` chain (null last);
  `stream_url`/`queue_item_id` always null; `generated_at` from `now_utc()`.
- `backend/app/api/playback.py` (new) — router + `PlaybackPlanOut` /
  `PlaylistMetaOut` / `PlanItem` / `NextHint` response models (frozen field
  set), XOR enforcement raising `RequestValidationError` (standard 422),
  `TrackNotFound` raised for a missing pin (existing registered handler
  answers 404), `register_playback_error_handlers` registers nothing in step
  1 (docstring: handlers arrive with steps 2-4).
- `backend/app/main.py` — `include_router(playback_router, prefix="/api")` +
  `register_playback_error_handlers(application)` following existing lines.
- `backend/app/db/repositories.py` + `backend/app/db/__init__.py` — ONE
  additive read-only helper `get_track_by_id` (orchestrator-approved
  deviation; see below), exported in both `__all__`s.
- `backend/tests/test_playback_plan.py` (new) — 9 DB-level builder tests.
- `backend/tests/test_playback_api.py` (new) — 11 route tests.

OBSERVED — actions taken and results seen:

- `uv run pytest -q tests/test_playback_plan.py tests/test_playback_api.py`
  → `20 passed, 1 warning in 0.17s`. Specific behaviours seen:
  `test_static_plan_order_fields_and_chain` asserted stored-position order
  `a,b,c`, `set(item) == PLAN_ITEM_KEYS` (12 frozen names), `stream_url`
  null everywhere, `next_hint` chain with last null, `track == get_items()`
  row objects; `test_smart_plan_order_equals_get_items` asserted plan order
  equals `get_items` on the same rules fixture (rating>=50 desc limit 2 →
  `["s1"]`) — no rule logic duplicated; `test_plan_gets_never_write`
  snapshotted `tracks`/`playlist_items`/`user_ratings` (ORDER BY rowid)
  byte-identical before/after playlist + track_id + not-found builder paths;
  `test_track_id_pin_preserves_provider_and_row` pinned a `spotify` row
  (provider preserved, `track == row`).
- `test_playback_api.py::test_plan_gets_issue_zero_ma_commands` built the
  app with `create_app(..., ma_client=MockMA().client())`, cleared the log
  after startup, seeded via POST /api/playlists, then GETted both plan forms
  → `mock.requests == []` (criterion 1: zero MA commands).
- XOR matrix observed 422s: no params, `playlist_id`+`track_id`, provider
  only, item_id only. 404s observed as structured
  `{"error": {"type": "playlist_not_found", ...}}` and
  `{"error": {"type": "track_not_found", ...}}`; bob's playlist 404s for the
  default user while bob gets 200. Empty playlist → `items == []` (200).
- Full suite: `uv run pytest -q` → `585 passed, 3 skipped, 1 warning in
  34.54s` (baseline 565+3 skipped, +20 new).
- `uv run ruff check .` → `All checks passed!`
- `uv run ruff format --check .` → `74 files already formatted`

NOT VERIFIED:

- Container-level checks (docker build / compose up) — manual (human) work
  per the tests-only device policy; none required by step-1 criteria.
- `provider`+`item_id` selector: deliberately `NotImplementedError` (step 2,
  S2) — not exercised beyond the raise assertion.
- Ingress duality matrix: same `/api` mount by construction (invariants
  10/14); the pinned duality tests belong to step 4 per the unit plan.

ASSUMPTIONS:

- Builder "not-found signal" for a missing `track_id` = return `None`; the
  router raises the existing `TrackNotFound` (brief left the signal shape
  open; None is the minimal reading).
- `track` in a playlist plan = the `get_items` row (playlist-item row, D7
  shape); in a `track_id` pin = the `tracks` row — matching the brief's
  "(playlist item row / track row)".
- `is_smart` cast to `bool` in the plan's playlist meta (SQLite stores int).
- Zero-MA test clears `mock.requests` after lifespan startup because the
  startup provider-scope reconcile records a leading `providers` call
  (documented in `tests/test_ma_api.py`); the assertion then pins that the
  plan GETs themselves add zero commands.
- Unrated rows score 0 in the smart fixture (compiler semantics already
  pinned by `tests/test_playlist_items.py`).

DEVIATIONS:

- Approved orchestrator ruling: added `get_track_by_id` to `app/db/` despite
  the unit spec's "No changes to app/db/" — invariant 5 keeps SQL in
  `app/db/` and no by-id read primitive existed; docstring cites unit-02
  criterion 4. One read-only helper, both `__all__` exports updated; no
  writes touched (invariant 2 set unchanged).
- `GET /api/tracks`' search param is `q` (not `search` as guessed while
  writing tests) — tests were switched to the deterministic
  `/api/playlists/{id}/items` ids instead of guessing search behaviour; no
  app change.
- `register_playback_error_handlers` is a no-op in step 1 (per brief):
  playlist/track 404s ride the existing global handlers; no catch-alls
  (invariant 23).

commit pending orchestrator

## Step 2 — single-track selectors + un-indexed enrichment

Files created/modified (exactly the ownership list):

- `backend/app/playback/plan.py` — replaced the `NotImplementedError`
  dispatch: keyword-only `ma` param on `build_plan`; new
  `CandidateNotFound(LookupError)`; un-indexed selector composes the URI,
  calls `ma.get_item_by_uri` exactly once, maps raw-None (MA 404) to
  `CandidateNotFound(f"no MA item for {uri}")`, and projects
  `_item_from_raw` (`track`/`stream_url`/`next_hint`/`queue_item_id` null;
  title non-empty-str-guarded; `artist` via `normalize._artist_str`;
  album dict-name guarded; duration int-not-bool guarded; `artwork_url`
  via `normalize.artwork_url(raw, ma.base_url)` — invariant 16 reuse).
  Module docstring's "step 2 lands later" note updated. `track_id` pin
  untouched (never re-ranked — S3/S4/U3 territory).
- `backend/app/api/playback.py` — route passes `ma=request.app.state.ma`;
  `register_playback_error_handlers` now registers the **specific**
  `CandidateNotFound` class → 404 `{"error": {"type":
  "candidate_not_found", "detail": str(exc)}}` (invariant 23; no catch-alls;
  MA errors still ride `register_ma_error_handlers` — fact 12, no new
  handler).
- `backend/app/ma/client.py` — ONE additive read-only `base_url` property
  (orchestrator ruling, DEVIATIONS below); nothing else touched.
- `backend/tests/test_playback_plan.py` — S1 placeholder
  (`test_unindexed_selector_not_implemented_until_step_2`) replaced by six
  un-indexed tests: projection + call-count (`== ["music/item_by_uri"]`),
  MA-not-found → `CandidateNotFound`, `ma`-required ValueError, half-pair
  ValueError, empty-name item → nulls (direct `httpx.MockTransport`),
  zero-write (seeded rows byte-identical + tracks COUNT unchanged for the
  absent SPOTIFY/T1 pair).
- `backend/tests/test_playback_api.py` — four new tests: full shape + one
  `music/item_by_uri`, unknown item → 404 `candidate_not_found` exact body,
  zero-write via side sqlite3 connection, `mock.fail="http500"` after
  seeding → 502 `ma_error`. S1's zero-MA pins kept passing unchanged
  (playlist/track_id GETs on the ma-bearing app add no commands).

OBSERVED (verbatim tails, run from `backend/`):

```
$ uv run pytest -q tests/test_playback_plan.py tests/test_playback_api.py
29 passed, 1 warning in 0.26s
$ uv run pytest -q
594 passed, 3 skipped, 1 warning in 34.79s   (was 585 + 3 skipped; +9 here)
$ uv run ruff check .
All checks passed!
$ uv run ruff format --check .
74 files already formatted
```

Container checks: none required (no Dockerfile change) — N/A, manual
(human) per tests-only device policy.

ASSUMPTIONS:

- Half-pair (`provider` xor `item_id`) reaching the builder directly
  raises `ValueError("provider and item_id must be provided together")` —
  minimal reading of the selector contract; the router already 422s it and
  no MA call is made (asserted).
- MA not-found is recognised exactly where the brief says: the client's
  documented raw-None (its 404 mapping); any other MA status propagates as
  `MAAPIError`/`MAConnectionError` to the existing 502/503 handlers.
- Artwork expectation asserted per fixture reality: the SPOTIFY_TRACK has
  no own images → resolver falls back to the album image's `proxy_id` →
  `<BASE>/imageproxy/<PROXY_ALBUM>` (normalize.artwork_url, invariant 16 —
  never re-implemented).
- Zero-write API check reads the temp DB over a side `sqlite3` connection
  (WAL readers don't block the app writer) because the async `db` object
  belongs to the TestClient's event loop.
- `CandidateNotFound` imported by the API from `app.playback.plan`
  directly — `app/playback/__init__.py` is not on this step's ownership
  list, so it was not extended.

DEVIATIONS:

- Approved orchestrator ruling #2: added the `base_url` property to
  `MusicAssistantClient` despite the unit spec's "No changes to app/ma/" —
  invariant 16 mandates the shared artwork resolver outside the client and
  reading `MA_BASE_URL` in the playback layer would diverge from the
  client's transport target. Additive read-only property, docstring as
  ruled; no other `app/ma/` change.
- No further deviations: `track_id` pin untouched; no schema change; no
  dependencies; no new MA-error handler (fact 12).

commit pending orchestrator
