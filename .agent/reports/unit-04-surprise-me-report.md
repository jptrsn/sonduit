# Unit 04 (multi-user-ui-stats / surprise-me) — report

UNIT 04 (multi-user-ui-stats: surprise-me): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of
    `.ai-dlc/multi-user-ui-stats/unit-04-surprise-me.md` (intent D5, the human
    fork): `backend/app/db/history.py` gains `recently_played_set(db, user_id,
    days) -> set[track_id]` over the user's own `kind='play'` rows only (NULL-user
    plays exclude nobody); `backend/app/api/surprise.py` is new, exposing
    `GET /api/library/surprise?limit=10&seed=<int>` with `limit` StrictInt clamped
    to [1,50] (422 on a non-integer), optional `seed` StrictInt, identity per
    invariant 7; module constants `SURPRISE_EXCLUDE_DAYS = 7` and
    `SURPRISE_MIN_WEIGHT = 0.05`; candidates = the user's `tracks` rows on the
    `list_tracks` owner model minus `recently_played_set(user, 7)`; weight =
    `max(affinity, SURPRISE_MIN_WEIGHT)` with the affinity IMPORTED from U3's
    single implementation (`history.affinity_rows`); algorithm = Efraimidis–Spirakis
    keys `key = u ** (1/w)` over `random.Random(seed)` (stdlib only), top-`limit`
    keys, output in DRAW ORDER (key DESC); `seed` absent ⇒ a
    `random.SystemRandom()`-seeded instance; response
    `{"items": [TrackOut + {"score": float}], "seed": int|null}` reusing
    `app/api/tracks.py::TrackOut` by import; zero writes (invariant-2 byte-compare
    across all eleven tables); `main.py` gains one import + one prefix-free
    `include_router`. Scope: `history.py`, `app/api/surprise.py`, the `main.py`
    include line, `backend/tests/test_surprise.py`. NOT in scope: frontend,
    `sort=affinity`. Dependencies #45/#46/#47 (U01–U03) verified CLOSED on
    `develop` before building (`history.affinity_rows`, `AFFINITY_W`, the v8
    `playback_history` and `list_tracks`' owner-rating join all exist).
  Did you run it:        YES
  What you observed: `cd backend && uv run pytest -q` → **1723 passed, 1 warning
    in 191.21s**. The baseline on `develop` (1343b63, before any change) was 1670
    passed; +53 comes from the new `tests/test_surprise.py` and nothing else moved.
    `uv run pytest tests/test_surprise.py -q` → 53 passed, 1 warning in 8.86s.
    `tests/test_history.py` (the module `history.py` was edited in) → 56 passed.
    The unit's headline claims were each observed as a specific assertion, not as a
    green count — see OBSERVED.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA)
  - Called `GET /api/library/surprise?seed=42` twice through `TestClient` on a
    corpus of 59 rows and compared the full JSON bodies → byte-identical both times,
    and `seed` echoed back as `42` (`test_the_same_seed_twice_is_byte_identical`,
    plus a two-candidate corpus version). Same with `seed` omitted → `"seed": null`.
  - Called `?seed=1` and `?seed=2` on the 59-candidate corpus → different id lists
    (`test_a_different_seed_on_a_wide_corpus_differs`); across `SEEDS = range(1,25)`
    every draw had `len(items) == len(set(ids))` — the without-replacement pin is
    checked on every statistical draw, not once (`test_no_track_is_drawn_twice*`).
  - Drew with `limit=50` while the user had fewer candidates → the response is
    exactly the candidate set, in draw order, no padding (`test_limit_beyond_the_
    candidate_count_returns_every_candidate`).
  - Read `items[0]` over the fixed 24-seed sweep on the two-candidate corpus (heavy
    weight ≈ 0.9632 vs floored ≈ 0.05, so Efraimidis–Spirakis predicts P(lead) ≈
    0.951 ⇒ 22.8/24) → the heavy arm led 23/24, and the assertion `>= 19` is what
    kills the weight-blind (≈12/24) and key-inverted (≈1/24) draws
    (`test_the_heavy_arm_leads_the_draw_by_weight`).
  - Ran a three-tier corpus (rated+fresh ≈ 0.548 / fresh-unrated ≈ 0.098 / stale
    raw ≈ 0.001) over 48 seeds × 9 slots = 432 slots → measured 266 / 91 / 75. The
    stale tier appearing at all (≥ 40) pins that the floor exists; the heavy tier's
    266 (≥ 220) pins that the RAW score, not the floor, is what the draw saw — that
    is the assertion that punishes flooring before the draw
    (`test_the_weights_are_the_raw_scores_with_one_floor`).
  - Compared the wire `score` of every returned item with `GET /api/stats/affinity`
    for the same tracks and user → equal to 1e-9 for all of them, including the row
    whose affinity is NEGATIVE on the wire (`test_scores_match_the_affinity_surface_
    for_the_same_tracks`, `test_score_is_the_raw_affinity_not_the_floored_weight`).
    The negative row is in the corpus on purpose: returning the floored weight
    instead of the raw score is visible without a spy.
  - Asserted the response items serialise with exactly `TrackOut.model_fields`
    (imported from `app/api/tracks.py`) plus `score`, and `rating` is the requester's
    own (alice 100 / bob 20 on the same track, and neither leaks)
    (`test_response_is_items_plus_seed_in_the_frozen_trackout_shape`).
  - Dumped all eleven tables before and after draws for three users (seeded,
    unseeded, header-absent) → the dumps are equal, with controls that the dump is
    non-vacuous and that `playback_history` had rows BEFORE the call
    (`test_the_call_writes_nothing_anywhere`). Same byte-compare on the empty-catalog
    and fully-excluded arms.
  - Asserted `mock.requests == []` after a full draw and then that the SAME recorder
    DOES see a MA command (`list_providers`) → the empty list is a claim, not a dead
    recorder (`test_the_surface_is_ma_silent`).
  - Exclusion arms, with `history.now_utc` frozen to `NOW` so the edges are exact
    (test_stats_api.py's idiom): alice's play 3 days ago → track never appears in 24
    seeds; a play stamped EXACTLY 7 days ago → still excluded (closed near edge); a
    play 8 days ago → eligible again; a SKIP 2 days ago → NOT excluded; a NULL-user
    play → excludes nobody, including the default user; bob's play → alice still
    gets the track (`test_the_users_own_recent_play_ghosts_the_track`,
    `test_the_window_edge_is_closed_at_exactly_seven_days`,
    `test_a_recent_skip_does_not_ghost_the_track`,
    `test_a_null_user_play_never_ghosts_anyone`,
    `test_one_users_plays_never_exclude_anothers`).
  - Unit-tested the new reader directly against the DB: `recently_played_set` returns
    exactly the caller's `play` ids inside the window, and nothing for a `skip`,
    another user, a NULL user, or a stale row.
  - Fresh-user arm: zero `playback_history` rows and zero `user_ratings` rows (both
    asserted as SQL counts first) → a full 10-item draw, all `score > 0` (recency
    alone scores), all `rating == 0` (`test_a_brand_new_user_still_gets_a_surprise`).
  - Clamp matrix read as a LENGTH, not as a spy: 8 arms on a 59-candidate corpus —
    absent→10, 1→1, 10→10, 50→50, 0→1, −99→1, 51→50, 100000→50 — each also
    duplicate-free (`test_the_limit_clamp_arms`).
  - Non-integer arms: `limit`/`seed` = `abc`, `true`, `3.5`, `1e3`, `""` → FastAPI's
    own 422 body (`detail`, no `error` key), and the documented wire form
    `?limit=10&seed=42` in either order, zero-padded (`010`), signed (`+42`) and
    `seed=2**62` all answer 200 with the integer echoed (`seed` is not truncated to
    32 bits) (`test_a_non_integer_limit_or_seed_is_the_clients_422`,
    `test_the_query_string_the_contract_names_answers_200`).
  - Empty-population arms: no `tracks` rows at all → `{"items": [], "seed": 42}` with
    a 200 (no 500 from indexing an empty key list); every candidate inside the
    exclusion window → the same empty body. Both with the zero-write byte-compare.
  - Unseeded arm pinned as an EQUIVALENCE rather than as a formula: with
    `surprise_module.random.SystemRandom` replaced by a recorder that hands out
    chosen values, two requests consuming one entropy value returned identical
    bodies, the recorder was hit exactly once per request at the module's declared
    bit width, and the body equalled `?seed=<the value it consumed>` — so the
    unseeded path runs the SAME sampler
    (`test_the_unseeded_path_is_the_seeded_path_under_entropy`). With the real
    source restored, five bare draws were not one fixed set
    (`test_the_unseeded_path_is_not_a_constant_order`).
  - Identity: `?user=bob` with alice's header leaves the exclusion set, the joined
    `rating` and the affinity window on alice (control: bob IS reachable via the
    header, so the probe has something to bite)
    (`test_identity_cannot_be_set_by_a_query_parameter`).
  - Duality (invariants 10/14): the same seed answers byte-identically at
    `/api/library/surprise` and under `X-Ingress-Path: /api/sonduit`; the known-absent
    arm `/api/sonduit-extra/...` is a 404, and the sibling paths `/api/library`,
    `/api/library/nope`, `/api/surprise` are 404s — the surface is one route added by
    one prefix-free include.
  - Invariant-23 absence pin: with `history.recently_played_set` patched to raise
    `ValueError`, the request still answers 500 (control: unpatched it answers 200),
    i.e. this router registers no convenience handler that would rewrite error
    semantics app-wide (`test_an_unhandled_fault_inside_the_route_still_500s`).
  - Mutation-tested the sampler rather than trusting the green count: 26 mutants
    applied one at a time to `app/api/surprise.py` / `app/db/history.py`, the suite
    re-run each time (`-p no:randomly`), the sources restored and diff-checked after
    every one. 25 were caught; the one that stayed green is an EQUIVALENT mutant
    (see DEVIATIONS). The table number is the count of failing tests observed:

      | mutant | caught |
      |---|---|
      | weight = the floor (score ignored) | 3 |
      | no floor at all | 3 |
      | uniform weight 1.0 (weight-blind draw) | 3 |
      | `u ** w` instead of `u ** (1/w)` | 3 |
      | key sort ASC (key inverted) | 3 |
      | sort by score DESC (a sort, not a draw) | 3 |
      | output order reversed after the draw | 2 |
      | output order shuffled after the draw | 1 |
      | `seed` not echoed | 4 |
      | `Random(seed)` → `Random()` (entropy only) | 3 |
      | unseeded arm: constant entropy, no `SystemRandom` | 2 |
      | unseeded arm: entropy from global `random`, not `SystemRandom` | 1 |
      | wire `score` = the floored weight | 3 |
      | floor 0.05 → 0.5 | 4 |
      | exclude window 7 → 8 days | 10 |
      | no clamp at all | 4 |
      | clamp the floor only | 2 |
      | clamp ceiling 50 → 100 | 2 |
      | candidates paged at 50 instead of unpaged | 40 |
      | exclusion removed entirely | 6 |
      | exclusion `kind`-blind (skips exclude too) | 8 |
      | exclusion `user`-blind (anyone's play excludes) | 7 |
      | NULL-user plays excluded for everyone | 3 |
      | window near edge `>=` → `>` | 3 |
      | identity read from a `?user=` query param | 1 |

    The survivors are reported in DEVIATIONS, and the two classes this suite was
    built to catch that a naive version would miss — flooring before the draw
    (invisible to "the top looks right") and a score-sort masquerading as a draw
    (plausible, seed-stable, wrong) — are each caught by three tests.
  - Measured (not assumed) the `StrictInt`-on-a-query-parameter question with two
    throwaway FastAPI apps: a strict union 422s `?seed=42` — every documented request
    — while `StrictInt` with `strict=False` answers 200; and `StrictInt` vs plain
    `int` with `strict=False` gave identical status/body on 26 inputs (`3`, `3.0`,
    ` 3`, `0x10`, `1_000`, `+3`, `٣`, `１０`, `true`, `[]`, …). Scratch scripts lived
    in `/tmp` and are not part of the diff.
  - `uv run ruff check .` → `All checks passed!`; `uv run ruff format --check .` →
    `132 files already formatted`.

NOT VERIFIED — implemented but not exercised, and why
  - Container verification (`docker build`, `docker compose up`) — manual (human)
    work in this repo per the verification protocol (tests-only device policy,
    2026-10-12). No criterion of this unit is a container check, so the unit is not
    BLOCKED.
  - That U6's SPA actually renders these rows through the existing VirtualTable and
    context menu unchanged. The shape is pinned here against the imported
    `TrackOut` model (that is the contractual half); the consumer is U6's file and
    out of this unit's scope.
  - The real `random.SystemRandom()` entropy source's statistical quality — only the
    seam is exercised (the recorder pins that it is consulted once per request and
    that what it returns is what the sampler consumed). The distribution claim is
    CPython's, not this code's.
  - The unpaged candidate read at scale: the corpus tops out at 59 rows, so
    `LIMIT = MAX_SQLITE_INT` is exercised as "the whole table", never as a
    large-table plan. A 100k-track draw (and its latency, which intent flags as
    "six figures" for the affinity pass) was not measured.
  - `sort=affinity` and any frontend surface — explicitly out of scope.
  - The 422-body assertions are FastAPI's own `detail` shape, checked for presence
    and for the absence of the `{"error": …}` shape; the exact `detail` contents are
    framework output and are not pinned.

DEVIATIONS — anything not done as the unit specified
  - `limit`/`seed` are annotated `Annotated[StrictInt, Query(strict=False)]`, not a
    bare `StrictInt`. A strict union 422s every documented request, `?seed=42`
    included (measured — FastAPI's path-B trap: a query value is always text). The
    observable contract pinned by the tests is therefore pydantic's lax int-string
    parse (`true`, `3.5`, `1e3`, `abc`, `""` → 422; signed/zero-padded/huge decimal
    text → parses), and `StrictInt` vs plain `int` is NOT observable on a query value
    (measured identical on 26 inputs). The annotation still states the contract and
    keeps a coercion out if a typed client is ever added. The `Annotated` form (rather
    than `= Query(...)`) is because the repo's ruff config selects B008, which flags a
    call in an argument default; `stats.py` predates that selection and was left
    alone.
  - `backend/tests/test_stats_api.py` gained ONE line — `"recently_played_set",` in
    the literal `sorted(history.__all__)` list pinned by
    `test_history_exports_the_write_and_read_surface`. That file is outside the unit's
    frozen Scope (which names `test_surprise.py` for tests). The alternative was to
    keep the new reader off `__all__`, which would break `history.py`'s own
    convention of exporting every public reader; the pin is a literal list, so any
    addition forces this edit. Precedent: U3's ratified carve-out for
    `test_history.py` (02dc425). Nothing else in that file changed.
  - `recently_played_set` takes a keyword-only `now: str | None = None` like its
    sibling readers (`window_counts`, `top_*`), which the frozen signature line does
    not mention. It is what lets the window-edge arms be exact rather than a race
    with the host clock, and it defaults to `now_utc()` so the frozen contract's
    positional call works verbatim.
  - `.agent/invariants.md` gained invariant 38 (index row + section), per "Done
    means". It states what a future session must not undo: that this surface imports
    D4's math rather than restating it, that the floor belongs to the weight and
    never to the wire `score`, that the output is DRAW order (key DESC) and must not
    become a score sort, and that the candidate read stays unpaged with the
    `user_id = :user_id AND kind = 'play'` closed-edge exclusion.
  - NOT A GAP, CORRECTED AFTER MEASURING: the one mutant that first appeared to
    survive — `recently_played_set` returning its own ids UNIONed with "every row's
    id where track_id > 0" — is an EQUIVALENT mutant, not a hole. Track ids are
    always positive, so the union is the same set and behaviour does not change;
    green is the correct result there. The genuinely over-broad version (the
    exclusion set = every id in `tracks`) fails 29 of the 53 tests, and each narrow
    arm of the helper is pinned too (kind-blind 8, user-blind 7, NULL-rows-included
    3, open near edge 3). No defect shipped and no coverage gap remains in that
    helper.
  - Adjacent problems raised, NOT fixed (out of scope): (1) the
    `StarletteDeprecationWarning: Using httpx with starlette.testclient is
    deprecated; install httpx2 instead` warning comes from the installed
    `fastapi`/`starlette`/`httpx` combination and predates this change (it is the
    one warning in the baseline suite too). (2) `app/api/stats.py` still uses the
    `= Query(...)` form that ruff's B008 now flags; making it `Annotated` is a
    two-line change in a file this unit does not own.

GATES
  uv run pytest -q:
    1723 passed, 1 warning in 191.21s (0:03:11)
    (baseline on develop/1343b63 before any change: 1670 passed; +53 = the new
    tests/test_surprise.py. The single warning is the pre-existing
    StarletteDeprecationWarning from fastapi.testclient, not from a new file.)
    targeted: tests/test_surprise.py → 53 passed, 1 warning in 8.86s
    targeted: tests/test_history.py → 56 passed, 1 warning in 2.22s
  uv run ruff check .:
    All checks passed!
  uv run ruff format --check .:
    132 files already formatted

UNKNOWN — behaviour you could not explain
  - none. Two things were mysteries until measured rather than assumed, and are
    recorded above as measurements: why a strict `StrictInt` union cannot answer a
    documented query (FastAPI passes query values as text), and why the unseeded arm
    emitted a `UserWarning: Underlying random() generator does not supply enough bits`
    when the entropy was drawn with `randrange(2**64)` from a stub whose `random()`
    supplied 53 bits — switching the entropy draw to `getrandbits(64)` (a
    `SystemRandom` method, and the narrower expression of "64 bits of entropy")
    removed the warning and is what the recorder now asserts on.
