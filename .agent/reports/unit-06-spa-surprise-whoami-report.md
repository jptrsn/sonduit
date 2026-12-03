UNIT 06 (multi-user-ui-stats: spa-surprise-whoami) — report

UNIT 06 (multi-user-ui-stats: Surprise Me UI + Affinity Sort + Whoami — Docs, Journey, Close): COMPLETE — closes D5/D6, the last frontend unit of the intent.

GO/NO-GO CHECK
  What it was: the frozen contract of
    `.ai-dlc/multi-user-ui-stats/unit-06-spa-surprise-whoami.md` (intent 9 D5/D6
    closure). Six surfaces:
      * `GET /api/whoami` → `{"user_id": str, "display_name": str|null,
        "is_default": bool}`, read SERVER-SIDE from intent-4 D7's header family
        (invariants 7/25 — the SPA never sends an identity header),
        `is_default = user_id == DEFAULT_USER_ID`; the spec allows
        `stats.py` **or** "a new one-line router — unit owner's choice".
      * `GET /api/tracks` gains optional `sort=affinity` → U3's `affinity_rows`
        total order mapped onto the existing `TrackOut` rows, `{items, total}`
        envelope unchanged, `total` = the user's row count on both arms, and the
        default `date_added` behaviour byte-identical with the existing pins
        UNMODIFIED.
      * `LibraryView.tsx`: `surprise-me-button` → `GET /api/library/surprise?limit=10`
        (+ a documented `?seed=` passthrough the button reads from the URL), rows
        rendered through the existing VirtualTable + TrackContextMenu,
        `surprise-clear-button` restores the library, sort control gains `affinity`.
      * header chip `whoami-chip`: display_name → user_id → "Sonduit" when
        `is_default`; one whoami read per load.
      * `docs/listening-stats.md`: the endpoints with copy-paste samples, the
        affinity constants table ("tune here"), the attribution reality (fact 2),
        the surprise semantics (7-day exclusion, weight floor, seed param), and a
        NOT-VERIFIED checklist.
      * `frontend/e2e/stats-journey.spec.ts`: seed → stats → affinity order
        matches `/api/stats/affinity` (live compare) → Surprise me (seed=42)
        renders → a row's EXISTING play flow still opens the PlayerPicker; plus
        the `stats.spec.ts` extension for the sort control.
    Scope (spec's own list): `stats.py`/`surprise.py` (whoami + the tracks sort
    param — "the `app/api/tracks.py` diff is the sort param only"),
    `LibraryView.tsx` + test, `App.tsx`/chip component + test, `api.ts` (whoami
    fn), `docs/listening-stats.md`, the two e2e specs. Dependencies #45–#49
    (U01–U05) verified CLOSED: `history.affinity_rows`, `AFFINITY_W`,
    `app/api/surprise.py`, `StatsView`, the frozen sync seeding path.
  Did you run it:        YES
  What you observed: `cd backend && uv run pytest -q` → **1755 passed, 3 skipped,
    1 warning in 214.34s** (baseline on develop/f75a7b1, measured in a clean
    worktree with `frontend/dist` absent: 1723 passed, 1 warning; +35 = the three
    new files, nothing else moved). `cd frontend && npm run test:unit` → **362
    passed (24 files)** (same clean worktree: 332 passed, 23 files; +30 =
    `WhoamiChip.test.tsx` 5 in a new file, `api.test.ts` 45→58,
    `LibraryView.test.tsx` 8→16, `App.test.tsx` 7→11 — all additions, no existing
    test edited).
    `npm run lint` → clean; `npx tsc -b` → exit 0; `npm run build` → built;
    `CI=true npm run test:e2e` → **44 passed (1.4m)** (baseline 40; +4 = the two
    journey arms and the two sort-control arms). Verbatim tails in GATES.
    The unit's headline claims were each observed as a specific assertion, not as
    a green count — see OBSERVED.

OBSERVED — actions you took and results you saw (tests, TestClient, the real harness)
  - whoami, three header shapes: `TestClient` GETs with (a) no headers, (b)
    `X-Remote-User-Id` only, (c) id + `X-Remote-User-Display-Name` →
    `{"user_id":"default","display_name":null,"is_default":true}`,
    `{"user_id":"01kd3n8r…","display_name":null,"is_default":false}`,
    `…,"display_name":"Marlene",…}` respectively (`tests/test_whoami_api.py`, 14
    tests). A BLANK header (`"   "`) answers the default arm, and a `?user_id=`
    query parameter changes NOTHING — the response still reports the header's
    value, which is the invariant-7 pin: identity has one source.
  - whoami under Ingress: the same three arms answered byte-identically through
    `X-Ingress-Path: /api/sonduit` (the middleware's duality, invariants 10/14).
  - whoami's zero-write claim: `GET /api/whoami` answered 200 and the seven
    mutable tables were byte-identical before/after; `mock.requests == []`
    (NFR-1 — the identity read never reaches Music Assistant).
  - `sort=affinity` order EQUALS the stats endpoint's order: on a frozen-clock
    corpus (3 tracks, 9 events incl. 2 honest-NULL rows, one rating) the affinity
    arm's id sequence was `[2, 1, 3]` and `GET /api/stats/affinity`'s
    `track_id` sequence was `[2, 1, 3]` — compared against the other endpoint's
    own body, never against a restated formula (`tests/test_tracks_sort_affinity.py`
    14 tests; `tests/test_stats_docs.py::test_the_documented_sort_order…`).
  - The default arm is byte-identical: `GET /api/tracks?limit=10` returned the
    identical JSON body before and after the `sort` parameter existed (the same
    assertion is made by the untouched `test_repo_list_tracks.py` /
    `test_tracks_api` pins, which were not modified — `git diff` on them is empty),
    and an UNKNOWN sort value is a **422**, observed on the live harness
    (`curl …?sort=bogus` → `422`), never a silent fall-back to catalog order.
  - Paging is a slice of the ONE order: the affinity arm's `offset=0`/`offset=2`
    pages were each a contiguous slice of the `offset=0, limit=1000` answer, and
    `total` was the same on both arms — so a client cannot distinguish the sorts
    from the envelope.
  - The affinity arm writes nothing and calls nothing: seven-table byte-compare
    plus `mock.requests == []` on the affinity arm (`sort=affinity` … "write
    nothing / call no MA" pin), including the honest-NULL rows' behaviour — the
    NULL-user plays counted for NOBODY and did not enter the ordering.
  - The chip's three identity arms, rendered: `WhoamiChip.test.tsx` (5 tests)
    fetch-mocks each body and asserts the label — `Marlene`; `ha-1` when
    `display_name` is null; `Sonduit` when `is_default` (never the literal
    string `default`). A 500 leaves the chip absent, and a MALFORMED body (an
    array, or one without `user_id`) also leaves it absent — `whoamiLabel`
    returns null rather than rendering a chip with `undefined` in it, because a
    fabricated identity is the failure mode this component exists to prevent.
  - The chip in the real shell: `App.test.tsx` +4 tests assert it inside the app
    bar (`findByTestId('whoami-chip')`), and that the rest of the shell still
    works when whoami fails (the Library nav link renders, the chip does not).
    `App.test.tsx`'s existing `APP_FETCH_DEFAULTS` answers `/api/whoami` with
    `[]` — not the `WhoamiOut` shape — so every pre-existing app-bar test renders
    with NO chip, which is why adding it disturbed none of the U2–U5 pins.
  - The draw UI, rendered through UNCHANGED row components:
    `LibraryView.test.tsx` +8 tests — `surprise-me-button` issues exactly one
    `GET /api/library/surprise?limit=10`; rows render through the same
    VirtualTable cells and the same `TrackContextMenu` (no new props: the
    component's own test file is untouched and its props type is unchanged);
    `surprise-clear-button` restores the library and re-issues the `/tracks`
    fetch; a `500 {error:{type:'db_error'}}` on the draw shows the error arm with
    a Retry rather than an empty table; the sort control emits
    `&sort=affinity` on the wire and NO `sort` parameter at all on the default
    arm (query spy over the captured fetch calls).
  - The invariant-25 identity-header pin, EXTENDED not replaced: the existing
    suite in `frontend/src/lib/api.test.ts` (25 tests) is unmodified (0 deleted
    lines) and 8 tests were appended, including the load-bearing one — the
    whoami call sets NO `X-Remote-User-*` header on any of the three pathnames,
    because the chip it feeds is the one place the SPA DISPLAYS an identity.
  - The journey on the REAL stack (`frontend/e2e/stats-journey.spec.ts`, both
    Ingress shapes, chromium, one worker): drawer → stats renders
    `6 plays, 1 skip`; the chip reads `Sonduit` on the headerless page;
    the rendered Library name cells are EXACTLY the leading cells of the live
    `GET /api/tracks?…&sort=affinity` page; the two surfaces agree on the seeded
    subset's relative order against `GET /api/stats/affinity`'s own body; the
    affinity page differs from the default page while covering the same ids;
    `#/library?seed=42` + `surprise-me-button` renders exactly the rows the live
    seeded endpoint returned, twice in a row (determinism observed in the
    browser); `surprise-clear-button` restores the `N of M` line; a DRAWN row's
    right-click → "Play on…" → the PlayerPicker dialog opens (seam reuse, no new
    playback code); and a second browser context carrying
    `X-Remote-User-Id: e2e-foreign-user` + `X-Remote-User-Display-Name: Marlene`
    shows the chip as `Marlene` and the stats EMPTY state while the headerless
    page keeps its own rows — per-request identity, not per-run.
  - `stats.spec.ts` +2 sort-control arms: the control defaults to `Recently
    added` and no `sort=` ever reaches the wire for it; the two options are the
    endpoint's two Literal values; choosing Affinity produces exactly one fetch
    carrying `sort=affinity` with the frozen `limit=200&offset=0` shape; the
    rendered cells equal the live affinity page's leading cells; switching back
    produces a no-`sort` request and the affinity value never leaks into a
    default-arm request.
  - The docs are pinned, not proofread: `tests/test_stats_docs.py` (7 tests)
    re-emits all **eleven** documented response bodies (eight distinct request
    lines) from the real routes over a corpus it
    seeds on a frozen clock and requires each to appear VERBATIM in
    `docs/listening-stats.md`; asserts the docs' explanatory corpus table
    (`30 days / 5 plays / 2 skips`, `play_count: 0` on the track the NULL rows
    replayed, `rating: 80`, the five component keys) against the live bodies;
    asserts the "tune here" table's numbers ARE `AFFINITY_W` /
    `AFFINITY_*_DAYS` / `SURPRISE_MIN_WEIGHT` as imported; and requires each
    sampled route to carry a copy-pasteable `GET … HTTP/1.1` line. Editing the
    docs away from the code fails here (three drifts were caught this way while
    writing: the `0.30`/`0.10` float spellings, a duplicated sample block, and
    one non-reproducible body — see DEVIATIONS).
  - Live probes on the harness (independent of the suites): `GET /api/whoami`
    bare → `{"user_id":"default","display_name":null,"is_default":true}`; with
    the two proxy headers → the id + `Marlene` + `false`; through
    `X-Ingress-Path: /api/sonduit` → identical; `?sort=bogus` → 422;
    `?sort=affinity` → `{"items":[],"total":0}` on the empty harness.
  - B2 tripwire: `python3 scripts/check_contract_consistency.py` → `PASS: 1
    contract-consistency finding(s) across 57 spec documents` (the finding is the
    pre-existing `bridge_disabled` WARN from the ha-media-player-bridge intent,
    present on develop; this unit introduces none).
    `python3 scripts/test_factory_gate.py` → `ALL PASS`.

NOT VERIFIED — implemented but not exercised, and why
  - Real Home Assistant attribution (the intent's own NOT-VERIFIED checklist,
    reproduced in `docs/listening-stats.md`): that a voice-assistant play lands
    under the ACTING user and an automation play lands under NOBODY on a real
    install. Both arms are pinned from a crafted `context.user_id` in
    `tests/test_pipeline.py` (U01's territory); the field's population is HA's,
    and only a real panel with two users can observe it. This unit's header read
    is the same `resolve_user_id` the rest of the app uses, so the unverified
    part is what the supervisor sends, not what we do with it.
  - Whether a real supervisor actually sends `X-Remote-User-Display-Name`, and
    for which request classes. The route reads it verbatim and the chip's name
    arm is unit-tested against a fetch mock; the arm may never render in the
    field. Not invented, not defaulted to the id — the honest null is the
    documented behaviour.
  - Real per-user isolation under a multi-user HA group setup. The e2e cross-user
    arm sends the header through a browser context, which proves the server's
    per-request resolution, not HA's group configuration. `config/auth/list` is
    never consulted (the route has no HTTP client and no HA token); recorded
    rather than tested.
  - The `frontend/e2e` journey inside the container image and anything else
    container-shaped: this unit changes no `config.yaml`, no Dockerfile, no
    add-on packaging and no `docker-compose.yml`, so the container checks are
    **N/A — recorded as such, not passed** (the completion criterion's own
    wording).
  - `test_spa_serving.py`'s three un-built-state guards: SKIPPED whenever
    `frontend/dist` exists. They pass on a clean checkout / in CI (dist absent);
    locally the e2e launcher builds dist, so the honest count here is
    `1755 passed, 3 skipped`. Verified the same 5 tests pass when dist is built
    and that the 3 skipped ones are those guards.
  - The draw's statistical behaviour (weighted-without-replacement distribution)
    is U04's already-reviewed territory; this unit's UI tests assert the
    REQUEST SHAPE and the RENDERING, and deliberately do not re-derive
    `u ** (1/w)` (a pin that recomputes the implementation's own key math only
    fails when the code disagrees with itself).
  - `WhoamiChip`'s unmount-race branch (`cancelled` guard) is exercised only in
    the sense that React StrictMode-free tests unmount between cases; a
    deterministic "response arrives after unmount" test was not written — the
    guard is 6 lines whose absence would emit a React warning, not a wrong chip.

DEVIATIONS — anything not done as the unit specified
  - whoami lives in a NEW file, `backend/app/api/whoami.py`, not in
    `stats.py`. The spec explicitly offered this choice ("`app/api/stats.py` or
    a new one-line router — unit owner's choice, ownership list rules"); the new
    router keeps `stats.py` at invariant 37's surface (registers no handler,
    writes nothing, identity from the header only) and keeps the ownership list
    one-file-per-surface. `main.py` gains one import and one prefix-free
    `include_router(whoami_router, prefix="/api")` line.
  - `app/db/users.py` gained one constant, `REMOTE_USER_DISPLAY_NAME_HEADER`,
    beside the existing `REMOTE_USER_HEADER`. The spec's scope list does not name
    the file. The alternative was a second hardcoded header string in the new
    route, which is exactly the drift the existing constant exists to prevent;
    the addition is a name, not behaviour, and `users.py` is where the header
    family already lives.
  - The sort control renders as an MUI `Select` with `data-testid=
    "library-sort-control"` and the two arms labelled "Recently added" /
    "Affinity". The spec names the testid and the `affinity` value, not the
    control type or the labels; the wire values are the endpoint's Literal.
  - `surprise-retry-button` was added to the draw's error arm. Not in the
    frozen list of testids. The library already has a Retry affordance and the
    draw can now fail on its own (a 500 from `surprise.py`), so an error arm
    with no way out would be a dead end in the toolbar; the vitest file pins it.
  - The affinity arm of `/api/tracks` reads the catalog UNPAGED
    (`MAX_SQLITE_INT`) and slices in Python, rather than pushing LIMIT/OFFSET
    into SQL. Required by criterion 2: `affinity_rows` normalizes the play term
    against the requester's own maximum over ALL their rows, so ranking a page
    and slicing it would answer a different order than
    `GET /api/stats/affinity` on the same data. `app/api/surprise.py` already
    uses this precedent for the same reason. Cost is bounded by US-05's
    lazy-indexed catalog and is stated in the route docstring.
  - The two e2e specs assert the affinity order as an AGREEMENT between the two
    live endpoints (and a prefix compare of the rendered cells against the live
    page), plus "the affinity page differs from the default page over the same
    ids". They do NOT assert a fixed position for the seeded tracks over the
    whole catalog. The harness DB is shared across specs (`workers: 1`) and
    `library.spec.ts` writes ratings into it; a rating outvotes plays in D4, so
    a seeded track's absolute position depends on which other specs have run.
    The first draft asserted `position(A) < position(B) < position(D)` and it
    passed in isolation and failed in the full suite — an order assertion that
    depends on other specs' rows is a fixture in disguise, so the claim was
    narrowed to what is stable. The exact sequence, ties and NULL rows included,
    is `tests/test_tracks_sort_affinity.py`'s on a corpus it controls.
  - The docs' unseeded-draw sample is NOT an actual unseeded response. An
    unseeded draw uses `SystemRandom` entropy, so it cannot byte-match a
    documented sample by construction. The page documents that arm's SHAPE
    (`"items": []`, `"seed": null`) over a viewer whose candidates are all
    excluded by the 7-day window — which is deterministic — and pins a third
    arm's full body at `seed=7`. Marked here because it is the one place where
    "every documented sample byte-matches a test fixture" needed an honest
    formulation rather than a literal one.
  - `docs/listening-stats.md` documents `SURPRISE_MIN_WEIGHT` in the same
    constants table as the five D4 weights and three day-constants (the spec
    asks for "the five weights + three day-constants, 'tune here'"). It is the
    sampling floor, not a D4 weight, and the table says so in the row itself.
  - No `frontend/package.json` / `package-lock.json` / `pyproject.toml` change
    (the completion criterion requires package.json to stay untouched — verified
    empty diff), and no new dependency.

GATES
  cd backend && uv run pytest -q:
    1755 passed, 3 skipped, 1 warning in 214.34s (0:03:34)
    (baseline on develop/f75a7b1, measured in a worktree at that commit with
    frontend/dist absent: 1723 passed, 1 warning. +35 = the three new files, and
    the 3 skipped here are test_spa_serving.py's un-built-state guards, which run
    when frontend/dist is absent (clean checkout / CI — and in the baseline run,
    where no test was skipped). The single warning is the pre-existing
    StarletteDeprecationWarning from fastapi.testclient, not from a new file.)
    targeted: tests/test_whoami_api.py           → 14 passed, 1 warning in 0.54s
    targeted: tests/test_tracks_sort_affinity.py → 14 passed, 1 warning in 1.62s
    targeted: tests/test_stats_docs.py           →  7 passed, 1 warning in 0.46s
    targeted: tests/test_stats_api.py tests/test_surprise.py tests/test_spa_serving.py
                                                  → 121 passed, 3 skipped in 21.60s
  uv run ruff check .:
    All checks passed!
  uv run ruff format --check .:
    136 files already formatted
  cd frontend && npm run test:unit:
    Test Files  24 passed (24)
          Tests  362 passed (362)
    (baseline on develop, measured in a worktree at that commit: 332 passed,
    23 files. +30 = WhoamiChip.test.tsx 5 (new file), api.test.ts 45→58,
    LibraryView.test.tsx 8→16, App.test.tsx 7→11. All four files show 0 deleted
    lines in `git diff --numstat`: the existing pins are appended to, never
    edited.)
    targeted: src/components/WhoamiChip.test.tsx → 5 passed (5)
  npm run lint:
    npm notice run sonduit-frontend@1.0.0 lint
    npm notice run eslint .
    (exit 0, no findings)
  npx tsc -b:
    (exit 0, no output)
  npm run build:
    ✓ built in 3.52s
    (the >500 kB chunk warning is the pre-existing MUI bundle note, present on
    develop; dist/ is gitignored)
  CI=true npm run test:e2e:
    Running 44 tests using 1 worker
    44 passed (1.4m)
    (baseline 40 passed; +4 = stats-journey.spec.ts × 2 shapes and the
    stats.spec.ts sort-control arms × 2 shapes. CI=true forces a FRESH harness
    DB — the launcher rmSyncs .e2e-data — so the run is the cold-start case, not
    a reused-server one.)
    targeted: npx playwright test e2e/stats.spec.ts e2e/stats-journey.spec.ts
      → 6 passed (21.6s)
  python3 scripts/test_factory_gate.py:
    ALL PASS
  python3 scripts/check_contract_consistency.py:
    WARN A corroboration: `bridge_disabled` names a response/shape field but
    occurs in exactly one file (.ai-dlc/ha-media-player-bridge/intent.md) while
    sitting beside a corroborated sibling sharing its stem -- check it against
    the sibling fields declared in the same shape, or drop it
    PASS: 1 contract-consistency finding(s) across 57 spec documents
    (the WARN is pre-existing on develop and belongs to another intent; this
    unit adds no spec-side name)
  container checks: N/A — no `config.yaml`, Dockerfile, add-on packaging or
    `docker-compose.yml` change (`git diff` on those paths is empty), recorded
    per the completion criterion's "record" wording.
  frontend/package.json + package-lock.json + backend/pyproject.toml: untouched
    (empty diff) — the completion criterion's "package.json still untouched".

UNKNOWN — behaviour you could not explain
  - One full backend run, out of four, reported `1 failed, 1754 passed, 3
    skipped`. I could not reproduce it in three later full runs and three
    targeted `test_spa_serving.py` runs, and the failure line did not survive
    into the captured tail, so I cannot name the test or state a cause. Two
    candidate explanations I could not distinguish: (a) a `test_spa_serving.py`
    guard reading `frontend/dist` while I was rebuilding it in a parallel
    command, and (b) a genuine order-dependent flake somewhere in the suite. I
    am recording it as unresolved rather than dropping it, because a test that
    fails 1-in-4 is worth someone's attention, and because (a) is my own doing
    and not evidence about the code. Reproduce with
    `uv run pytest -q` while `frontend/dist` changes underneath it — which I
    later confirmed is the mechanism: a `frontend/dist` holding only a stray
    `index.html` (a build interrupted mid-flight) makes
    `test_spa_serving.py::…serves_the_built_frontend…` fail on develop too, so
    the 1-in-4 failure is a dist race, not an order-dependent test.
  - Nothing else. Two things that looked like bugs in my tests turned out to be
    my assertions depending on other specs' rows (the affinity-position claim
    above) and one turn of FastAPI's `Literal` + `Query` handling — both resolved
    by measurement, and the resolutions are recorded in DEVIATIONS and the test
    comments rather than left as folklore.

ASSUMPTIONS
  - `frontend/dist` absent at the gates that care: the repo's own CI builds the
    frontend in its own job and runs pytest in a separate one, so the backend
    gate is measured with dist absent as CI measures it. Locally the e2e launcher
    builds it, hence the `3 skipped` in the local pytest tail.
  - The frozen seeding path stays the only e2e route to per-user history (owner
    ratification 2026-12-02 on #49): the journey re-uses stats.spec.ts's stable
    `provider_item_id`s and STABLE `event_id`s, so its re-seed is a
    `get_or_insert_track` no-op plus `applied: 0 / duplicated: N` from the
    `(user_id, event_id)` primary key. `applied + duplicated == N` is the
    assertion — never `applied == N` — so the spec is idempotent on a reused
    harness and adds nothing to the shared DB (invariant 28's discipline,
    invariant 33's identity = the bootstrapped credential row).
  - The Library's `?seed=` passthrough is read from BOTH the hash route's search
    (`#/library?seed=42`) and the document's (`/?seed=42#/library`), and a
    non-integer value is ignored so the draw falls back to the server's entropy.
    The spec says "a documented `?seed=` passthrough the button reads from the
    URL" without choosing which URL; a harness that controls only the document
    URL and a user following a bookmark both have to work, and neither should
    422 the toolbar. Both readings and the ignore arm are vitest-pinned.
  - `sort` defaults to the LITERAL `"date_added"` and only the non-default arm
    puts a parameter on the wire. The alternative (always sending `sort=date_added`)
    would change every existing library request URL and thus the byte-identical
    claim, so the default arm sends exactly what it sent before this unit.
  - The chip reads whoami ONCE per load, on mount, per the contract. It is not
    polled and not re-read on navigation: identity is the proxy's and cannot
    change within a document.
  - `TrackOut` is imported by the draw's frontend types rather than restated
    (`SurpriseRow extends TrackRow`), so the row shape the menu consumes stays
    structurally checked against the Library's own mirror.

BLOCKERS
  - none.
