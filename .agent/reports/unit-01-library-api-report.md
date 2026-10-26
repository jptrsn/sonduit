# Phase report — unit-01-library-api

UNIT 01 (library-api): COMPLETE

Built on `ai-dlc/ingress-ui/unit-01-library-api` (main `b5dbd27`),
committed as `4e0c38d` (PR #12; committed only after the user asked):
`backend/app/api/tracks.py` (new), `backend/tests/test_tracks_api.py` (new,
16 tests), `backend/app/main.py` (router include + handler registration),
unit spec frontmatter. 541 tests pass (525 at branch base, +16 this unit);
ruff check and ruff format clean.

Verification policy: tests-only. This unit has no container criterion and
makes no MA calls (unit spec "Scope"); nothing here needed docs-mcp's
`music-assistant` grounding. The one external fact it leans on — pydantic
`StrictInt` = `Annotated[int, Strict()]`, rejecting float/bool/str inputs —
was checked against the indexed **pydantic** docs (docs-mcp) before writing
the model, then observed live in the 422 tests below.

## GO/NO-GO CHECK

What it was: the unit's 8 completion criteria (paged catalog reads, search
incl. LIKE-escaping semantics, per-user rating join, the (b) write path and
its error shapes, write isolation to `user_ratings`, Ingress duality,
quality gates) — all observable through `TestClient` + the temp DB, the
observation devices AGENTS.md names for this repo.
Did you run it: YES
What you observed: every criterion → the OBSERVED entries that cover it:

| # | Criterion | Covered by (OBSERVED) |
|---|---|---|
| 1 | `GET /api/tracks`: empty → `{"items": [], "total": 0}`; 250 seeded → default page 50 in `date_added DESC, id DESC` order + `total` 250; `limit=200&offset=200` → remaining 50; `limit=0`/`1001`, `offset=-1` → 422 | `test_get_tracks_empty_db`, `test_get_tracks_default_page_and_total`, `test_get_tracks_paging_to_last_page`, `test_get_tracks_bound_rejections_422` |
| 2 | Search: title/artist/album term → exactly the matching rows + `total`; `%`/`_` literal; blank `q` unfiltered | `test_search_matches_title_artist_album`, `test_search_like_wildcards_are_literal`, `test_search_blank_term_is_unfiltered` |
| 3 | Owner-scoped rating join, global row set (A=80 → 80; default → 0 COALESCE) | `test_list_rating_is_owner_scoped_rows_are_global` |
| 4 | PUT echo 200 + `user_ratings` row; re-PUT same row; 0/100 accepted; 101/-1/12.0/"80"/true → 422 no write | `test_put_rating_writes_row_and_echoes`, `test_put_rating_reput_updates_same_row`, `test_put_rating_boundaries_accepted`, `test_put_rating_invalid_values_422_no_db_write` |
| 5 | PUT per-user isolation; missing header → default user (invariant 7) | `test_put_rating_is_per_user` (+ default-user rows asserted in criterion-4 tests) |
| 6 | PUT missing id → 404 `track_not_found` structured body; list unaffected | `test_put_rating_missing_track_404` |
| 7 | Write touches only `user_ratings`; tracks row unchanged (invariant 3) | `test_put_rating_touches_only_user_ratings` |
| 8 | Both routes identical bare vs `X-Ingress-Path` prefixed (invariant 14) | `test_tracks_routes_under_ingress_prefix` |

## OBSERVED — actions you took and results you saw (tests, TestClient)

- GET on an empty DB → `200 {"items": [], "total": 0}`
  (`test_get_tracks_empty_db`).
- Seeded 250 rows via `get_or_insert_track` on `client.app.state.db`, then
  GET → default page held exactly rows 250→201 in `date_added DESC, id
  DESC` order with `total` 250, and every row's keys equalled the D4 set
  (D7 item keys minus `position`, no `mb_*`) —
  `test_get_tracks_default_page_and_total`; `limit=200&offset=200` returned
  the oldest 50 (t50..t1) — `test_get_tracks_paging_to_last_page`.
- `limit=0`, `limit=1001`, `offset=-1` → 422 with the standard pydantic
  `detail` body (`test_get_tracks_bound_rejections_422`).
- `q=echo` matched the title, artist and album hits (3 rows, `total` 3) and
  excluded the rest; `q=%` matched only the row literally titled
  "100% Pure" and `q=_core` only "Under_core" — the `_like_escape` semantics
  hold, no LIKE wildcarding (`test_search_*`).
- Two users rated the same track 80/20: `X-Remote-User-Id: user-a` read 80,
  no header read 0 (COALESCE), identical `total` — rating join is
  owner-scoped, row set global (`test_list_rating_is_owner_scoped_...`).
- PUT `{"rating": 80}` → 200 `{"track_id", "rating"}` and a
  `user_ratings` row `(user_id=default, rating=80)` read back from
  `client.app.state.db`; re-PUT 60 left exactly one row at 60 (upsert, no
  duplicate); 0 and 100 accepted (`test_put_rating_*`).
- PUT `101`, `-1`, `12.0`, `"80"`, `true` → 422 each, and `user_ratings`
  stayed **empty** — then 42 — across all five invalid values: pydantic
  rejects before any DB touch (matches the docs-mcp `StrictInt` fact:
  float/bool/str are not int in strict mode)
  (`test_put_rating_invalid_values_422_no_db_write`).
- PUT for `track_id=999999` → 404 body exactly
  `{"error": {"type": "track_not_found", "detail": <str>}}`, and the same
  client's `GET /api/tracks` still returned `{"items": [], "total": 0}` —
  handler registration did not disturb the list route
  (`test_put_rating_missing_track_404`).
- Captured the full `tracks` row (`SELECT *`) before and after a PUT →
  dicts equal: no `date_added` rewrite, no metadata change; the (b) trigger
  holds by construction (row pre-exists) (`test_put_rating_touches_only_user_ratings`).
- Prefixed `GET /api/sonduit/api/tracks` (+ `X-Ingress-Path`) returned the
  identical status and body as the bare GET; the prefixed PUT answered 200
  and the written rating was visible on the next prefixed list read
  (`test_tracks_routes_under_ingress_prefix`).
- Harness-sanity for the negatives (the AGENTS.md two-claim trap): every
  404/422/empty-DB negative sits in a file whose positive paths (200s,
  seeded rows, 200 echo, DB rows) pass in the same run — the harness sees
  known-present things before the suite claims absence.
- Invariant-23 spot-check: `TrackNotFound` is registered as its own specific
  class; `rg LookupError app/` shows the only bare-`LookupError` raiser is
  `repositories._require_track`, reached over HTTP only through the new
  route (converted) — `PlaylistNotFound`/`PlaylistItemNotFound` are sibling
  classes, not subclasses, so MRO dispatch is unaffected; the
  `test_telemetry_counter_corruption_still_500s` canary passes in the full
  suite.

## NOT VERIFIED — implemented but not exercised, and why

- Real Home Assistant Ingress header injection (`X-Remote-User-Id` /
  `X-Ingress-Path` from the Supervisor): simulated by request headers, as
  every prior unit does (invariant 14's pinned middleware tests).
- Behaviour of the routes inside a container: no container criterion in
  this unit (no Dockerfile/schema change); container checks stay manual
  (tests-only device policy).
- "Byte-identical" for criterion 7 was exercised as full-row dict equality
  from `SELECT *` (value-level), not a binary dump of the row on disk.
- MA behaviour: untouched by design (unit spec: no MA calls); the `client`
  fixture's MockMA only satisfies startup reconcile.

## DEVIATIONS — anything not done as the unit specified

- One test expectation was wrong at first write (mine, not the spec's):
  `test_get_tracks_paging_to_last_page` first asserted the offset-200 page
  as t200..t1; the actual `date_added DESC` page is the oldest 50 (t50..t1)
  — which is what the criterion ("the remaining 50 rows") asks for, so the
  test was corrected to match the repository's documented order, not the
  code changed to match the test.
- Cosmetic: the wildcard assertions use a local `ids(q)` helper (line-length
  under ruff's 100) — semantics unchanged.
- Report file named `unit-01-library-api-report.md` (template naming),
  written before any commit since the run is interactive.

## GATES

uv run pytest -q:
  `541 passed, 1 warning in 34.55s` (the warning is the pre-existing
  `StarletteDeprecationWarning: Using httpx with starlette.testclient`
  from fastapi's testclient import — present at branch base, not from a
  new file)
uv run ruff check .:
  `All checks passed!`
uv run ruff format --check .:
  `65 files already formatted`

## UNKNOWN — behaviour you could not explain

- none

## Review round 1

Independent sub-agent review (review-only), commit `4e0c38d`, all six axes.
Verdict: APPROVE — no blocker/major findings.

- FINDING F1 (minor, `app/api/tracks.py:107` — route-local `except
  LookupError` is wider than its intent; a future KeyError/IndexError in
  `set_user_rating`'s chain would be mislabeled 404 `track_not_found`):
  rebutted-as-of-today / recorded — the conversion shape is spec-mandated;
  the reviewer traced the only reachable `LookupError` raiser to
  `repositories._require_track` (ValueError/sqlite3 paths raise
  non-LookupError types). Suggested future hardening: repository-specific
  exception. No change in this PR.
- FINDING F2 (minor, report header claimed "uncommitted in the working
  tree" — stale after commit `4e0c38d`): fixed (this commit).
- FINDING F3 (nit, `TrackOut(**row)` drops `mb_*` via pydantic
  `extra="ignore"`): no change — D4 key set pinned by
  `test_get_tracks_default_page_and_total`, drift fails loudly.
- FINDING F4 (nit, criterion-8 bare/prefixed PUTs use different ids, so
  PUT equality is status/shape/semantics not a literal body match; GET is
  byte-equal): no change.
- FINDING F5 (minor, pre-existing outside the diff — tests use
  `client.app.state.db` from the pytest loop while the TestClient portal
  loop runs handlers; safe today because aiosqlite resolves futures on the
  caller's loop, latent only on the `transaction()` re-entrancy check under
  concurrent writes, unreachable with serial TestClient): pre-existing
  pattern of every prior API test; noted for the data layer, not a defect
  of this PR.
- FINDING F6 (nit, no API-level test for `offset` beyond `total`): no
  change — not a unit criterion; repo-level coverage exists
  (`tests/test_repo_list_tracks.py`).
- Invariant-23 verification (reviewer's own): `TrackNotFound` has no
  subclasses anywhere; `PlaylistNotFound`/`PlaylistItemNotFound` are
  LookupError siblings with their own handlers; no `LookupError` handler
  registered; every other route-raised class enumerated as non-LookupError.
- GATES re-run tails: `541 passed, 1 warning in 33.94s` (pre-existing
  StarletteDeprecationWarning) / `All checks passed!` /
  `65 files already formatted`.
- OBSERVED additions (if behaviour changed): none — no behaviour change
  since the initial report.
