# Unit 01 (file-source-of-truth) — report

UNIT 01 (file-source-of-truth): COMPLETE

GO/NO-GO CHECK
  What it was: blocker B3's scheduled fix, and the rule every later unit of
    intent 8 imports — an item is a sync-eligible local file iff MA handed
    out a `filesystem_local`-domain `provider_mapping` whose `url` is a
    non-empty string (intent-8 facts 2/3), AND that path starts `/media/`
    (inherited intent-6 fact 11). The unit is TDD: `app/sync/eligibility.py`
    did not exist when its tests were written, `media_api` moves from the
    flat `item.get("url")` to the mapping, the fixtures move to the shape the
    real `music/item_by_uri` serialization produces, and the drift guard
    (a flat-url item) must NOT redirect.
  Did you run it: YES
  What you observed: `uv run pytest -q` → **1270 passed, 1 warning** (1219
    inherited green unmodified + 51 new). The eligibility tests were red
    BEFORE the module existed (collection error, `No module named
    'app.sync'`); the redirect tests were red against the corrected fixtures
    BEFORE the source line moved (13 failed); and reverting the source line
    after the fact turns the redirecting-item test AND the drift-guard test
    red in the same harness (the two-claim rule — verbatim below). A real MA
    2.10.6 is not reachable from here, so "MA really serializes
    `provider_mappings[].url`" is inherited from the intent's verified facts
    1–4, not re-derived: container/live-MA checks are NOT VERIFIED.

STEPS (the unit's four build steps, in order)
  - Step 1 `tests/test_sync_eligibility.py` written FIRST (50 tests) →
    red: `ModuleNotFoundError: No module named 'app.sync'` (collection error,
    1 error). The file is the specification; nothing in `app/` was written
    yet.
  - Step 2 `app/sync/__init__.py` (empty) + `app/sync/eligibility.py` →
    `47 passed` on the eligibility file; the 3 remaining reds were the
    fixture-shape pins (correctly still red — the fixtures were untouched):
    `test_no_item_fixture_carries_a_top_level_url`,
    `test_every_remaining_url_key_is_a_provider_mapping_entry`,
    `test_drift_guard_fixture_keeps_the_drift_shape`.
  - Step 3 `tests/ma_fixtures.py` corrected (D5's sanctioned shape
    exception) → the redirect suite went RED with the OLD source line
    (`12 failed, 24 passed`: every stream/download test, because the flat
    `url` is gone and `item.get("url")` is now always None) while
    eligibility/ma_api/ma_client/mock_ma_server stayed green. That is the
    two-claim half of the discipline: the harness that passes after the fix
    demonstrably fails without it.
  - Step 4 `media_api.py` url-source switch + docstring citations →
    `37 passed` on `test_subsonic_media.py`, full suite `1270 passed`.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - Ran the eligibility suite before the module existed → collection error
    `ModuleNotFoundError: No module named 'app.sync'` (recorded red, TDD).
  - `file_mapping(LOCAL_TRACK)` on the CORRECTED fixture →
    `FileMapping(url='/media/local/Music/daft-punk/one.flac',
    details='1730000000', domain='filesystem_local', instance_id='local--1')`
    — each field byte-equal to the mapping entry it came from, and
    `_media_content_id(that url)` ==
    `media-source://media_source/local/Music/daft-punk/one.flac`, the exact
    id in MockHA's recorded frame (AC 1 + the AC's cache/resolve pins).
  - `stream`/`download` on the corrected real-shape row through TestClient →
    **302** with `Location` byte-equal to MockHA's signed URL
    (`test_stream_media_item_redirects_to_ha_signed_url`,
    `test_download_media_item_matches_the_stream_redirect`); MockMA recorded
    exactly ONE `music/item_by_uri` and MockHA exactly ONE
    `media_source/resolve_media` across stream+download+stream
    (`test_caches_collapse_repeat_calls_to_one_ma_and_one_resolve`).
  - `file_mapping(LOCAL_TRACK_OUTSIDE)` → a `FileMapping` (it IS a local
    file) while `eligible(...)` → None and `is_ha_served` → False; over HTTP
    the same item answers error 0 with the `_NOT_SERVED` message and NEVER
    touches the listener (`test_stream_outside_media_share_answers_honest_zero`).
  - `file_mapping(LOCAL_TRACK_FLAT_URL)` → **None** and over HTTP
    `stream`/`download` → error 0 with the unchanged `_NOT_SERVED` message,
    while the MA lookup really happened (1 `music/item_by_uri`) and the
    signed leg was never reached (0 resolve frames) —
    `test_stream_flat_url_drift_guard_answers_honest_zero`, new in this unit.
    The item's flat `url` is `/media/local/Music/daft-punk/drift.flac`, i.e.
    a path that WOULD redirect if anything still read the flat key.
  - Ordering rule with two `filesystem_local` mappings where the list-leading
    entry is NOT the winner (instances `zz-local`/`aa-local`, items `f-9`/`f-1`)
    → the pick is `aa-local`/`f-1`, and two calls return identical values
    (`test_first_pick_is_by_instance_id_not_list_order`,
    `test_item_id_breaks_the_instance_id_tie`,
    `test_two_calls_on_the_same_item_return_identical_values`).
  - Parametrized malformed-input sweep (18 shapes: missing key, None, str,
    dict, int, empty list, non-dict entries, entry missing each field, empty
    url, int/list/None url, None/str domain, int/None instance) → `None`
    every time, no exception raised, from `file_mapping` AND `eligible`.
  - Non-local domain sweep (`filesystem_smb`, `filesystem_nfs`,
    `filesystem_google_drive`, `filesystem_onedrive`, `webdav`) → None even
    when the url is `/media/x.flac`; plus a prefix-lookalike sweep
    (`filesystem_locally`, `filesystem`, `filesystem_local_`, `""`) → None
    (exact match, not `startswith`).
  - Two-claim rule, executed: `app/subsonic/media_api.py` reverted to the
    pre-fix branch gate (`url = item.get("url")` …) with the corrected
    fixtures in place → `13 failed, 24 passed` in `test_subsonic_media.py`,
    including `test_stream_media_item_redirects_to_ha_signed_url` AND
    `test_stream_flat_url_drift_guard_answers_honest_zero`. Restored →
    `37 passed`. So the passing suite is evidence about the fix, not about
    the fixtures agreeing with themselves (the exact failure mode B3 names).
  - Fixture shape pinned structurally, not by grep: the AST walk over
    `ma_fixtures.py` finds NO item-shaped dict (`item_id` + `media_type`)
    with a top-level `url`, and every surviving `"url"` key sits next to a
    `provider_domain` (a provider_mapping entry) —
    `test_no_item_fixture_carries_a_top_level_url`,
    `test_every_remaining_url_key_is_a_provider_mapping_entry`. Grep agrees:
    3 `"url":` lines remain (2 mapping entries + the drift guard).
  - Counter/invariant-2 pins UNTOUCHED and green:
    `test_stream_and_download_never_touch_the_counters_across_all_branches`
    (byte-identical `tracks` dump across success/honest-0/missing-row/
    malformed-id on both paths) and
    `test_media_api_imports_no_counter_writer`. The drift guard was added to
    that same branch list's sibling tests, not substituted for them.
  - `/api/providers` still lists the local row after the domain rename, now
    with MA's real domain (`test_api_list_providers`,
    `test_list_providers_returns_active_and_inactive`) — nothing in `app/`
    branches on `domain`, so this was a fixture+assert correction only.

NOT VERIFIED — implemented but not exercised, and why
  - `docker build` / `docker compose up` — manual (human) work under the
    tests-only device policy (2026-10-12). Not BLOCKED: this unit serves no
    bytes and adds no container surface.
  - Live MA 2.10.6: that `music/item_by_uri` really returns
    `provider_mappings[].url`/`.details` and no top-level `url`. Inherited
    from `.ai-dlc/local-file-sync/intent.md` "Verified external facts" 1–4
    (music-assistant-models 1.1.205 `media_item.py`/`provider_mapping.py`,
    MA 2.10.6 `controllers/music/controller.py:1137` +
    `controllers/webserver/controller.py`), pinned in
    `.agent/blockers.md` B3. A real MA holds the user's library; not
    reachable from this environment. Checklist for the human: against a real
    install, `curl` a `music/item_by_uri` for a local track and confirm the
    response has `provider_mappings` with a `filesystem_local` entry and no
    top-level `url`, then `GET /rest/stream?id=ca-tr-<n>` (or a Subsonic
    client) and confirm a 302 where pre-fix it answered error 0.
  - Live HA `media_source/resolve_media` issuance + Range resume on
    `LocalMediaView` — inherited intent-6 fact 11 (source-verified against
    HA core 2025.10.2); MockHA stands in here, as in intent 6.
  - Real third-party Subsonic client (Symfonium et al.) offline download
    against a real install — operator-side smoke.

DEVIATIONS — anything not done as the unit specified
  - `test_ma_api.py::test_api_list_providers` and
    `test_ma_client.py::test_list_providers_returns_active_and_inactive`
    assert `domain == "filesystem_local"` instead of `"filesystem"`. This is
    an EXISTING-TEST assertion change, so it is declared here: it is forced by
    the frozen contract's own line "`PROVIDERS` fixture rows' local `domain` →
    `filesystem_local` (fact 3)" — the assertion restates the fixture, which
    the contract says is wrong (fact 3: `"filesystem"` is not a real MA
    domain). Nothing in `app/` reads `domain` (scope is the enabled-flag rule),
    so the assertion's meaning ("the local row's fields pass through the
    normalizer") is preserved, not weakened. The assertion was adjusted to
    match the code by design, and the design is the frozen contract.
  - `test_subsonic_media.py::test_stream_smb_url_answers_same_honest_zero`:
    the test-local item's flat `url: "smb://…"` was rewritten as a
    `filesystem_smb` `provider_mappings` entry. Assertions unchanged; the
    item shape had to become real for the test to probe the domain gate at
    all (with a flat key it would pass for the wrong reason after the fix).
  - The unit spec's frozen text says `media_api`'s gate reads
    `file_mapping(item)` … `is_ha_served(mapping)`. Implemented exactly so,
    which makes the internal `eligible()` helper unused by `media_api` (the
    contract specifies the two-gate form at that call site, and the manifest
    unit needs the gates separate anyway). Kept, not dropped.
  - No other deviations: no new route, no schema, no `main.py` change, no new
    dependency, no `.ai-dlc/` edit, and `ma_fixtures.py` was changed only in
    the four sanctioned ways (plus `LOCAL_TRACK_FLAT_URL` registration in
    `_TRACKS_BY_URI`, required for the mock to serve it at all).

GATES
  `cd backend && uv run pytest -q` →
    `1270 passed, 1 warning in 155.87s (0:02:35)`  (exit 0)
    (the 1 warning is the pre-existing Starlette
    `StarletteDeprecationWarning: Using httpx with starlette.testclient is
    deprecated` from site-packages, present on the untouched baseline too)
  `cd backend && uv run ruff check .` → `All checks passed!`
  `cd backend && uv run ruff format --check .` → `113 files already formatted`
  Baseline for comparison, recorded on `origin/develop` (51ca03b) before any
  edit: `1219 passed, 1 warning in 166.55s`.
  Frontend quartet: NOT applicable — this unit touches no `frontend/` file and
  changes no surface the SPA consumes (the `/api/providers` payload shape is
  unchanged; only a fixture's `domain` VALUE moved, and no backend or frontend
  code branches on it). `frontend/src/test/fixtures.ts` carries its own
  `domain: 'filesystem'` mock that never crosses the wire; left alone as
  out-of-scope frontend test data.

UNKNOWN — behaviour you could not explain
  - none. (One expected surprise, explained: the frozen contract's
    `FileMapping.instance_id` is a required `str`, but the AC list asks for
    None on "entries missing fields". Resolved by reading the frozen
    docstring's qualification predicate literally — domain + non-empty str
    url — so `provider_instance` is required (it is a typed field of the
    result) while `item_id` is ordering-only and defaults to `""` in the sort
    (pinned by `test_item_id_is_ordering_only_not_a_qualification`).)

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - `details` non-str → `None` (rather than disqualifying the mapping): the
    frozen type is `str | None`, and fact 4 makes `details` metadata (the
    change token), not an eligibility input. Pinned by
    `test_details_may_be_absent_and_the_mapping_still_qualifies`.
  - `file_mapping`'s "sort by `(instance_id, item_id)`" read as ascending
    string sort on the PAIR, first qualifying winner wins (`min`), with
    missing `item_id` sorting as `""`. `min` over the filtered candidates is
    deterministic regardless of MA's list order, which is the point of the
    pin.
  - `is_ha_served` is `startswith("/media/")` exactly — so bare `/media`
    is NOT served and `/mediaextra/…` is not. Pinned both ways.
  - `LOCAL_TRACK_FLAT_URL` (spec: "a `filesystem_local`-item whose dict
    carries ONLY a top-level `url`") implemented as provider `local--1` with
    item_id `f-3` and a `/media/`-prefixed flat url — the strongest form of
    the guard: same provider, same namespace, only the source key differs.
  - Registered the drift guard in `_TRACKS_BY_URI` (extend-only, disjoint uri
    `local--1://track/f-3`) — the spec names it a fixture but does not say how
    MA dispatch reaches it; without the entry the mock 404s and the test would
    prove nothing.
  - `PROVIDERS`' `back`/root browse rows keep `provider: "filesystem"` —
    those are browse-folder listings, not `PROVIDERS` rows, and fact 3 is
    about provider domains. Out of the frozen line's wording, left untouched.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - **B3** (Subsonic stream/download reads a top-level item `url` the real
    serialization never produces): this unit IS its scheduled fix, per B3's
    own disposition ("fixed by `.ai-dlc/local-file-sync/unit-01-…`"). Not
    re-reported as new; not fixed twice — the single fix route is this unit's
    `file_mapping` (the rejected hotfix-branch alternative stays rejected).
    B3's `Status:` line stays `open` for the human to close on merge
    (blockers.md is human-owned).
  - B1: untouched (no ingress surface change). B2: untouched, and its
    tripwire stays green — `get_stream_url` remains absent from `MockMA` and
    no unit here composes a per-item stream URL (the redirect target is HA's
    own signed URL, verbatim).
  - Invariant 9 intact by construction and asserted: `eligibility.py` imports
    nothing but `dataclasses` (no HTTP client, no file I/O), and
    `test_media_api_imports_no_counter_writer` still passes.
  - Invariant 12 is what the domain gate implements (fact 3's five network
    domains excluded) — cited in the module docstring and in the new tests.
  - Nothing escalated; no `needs-human`. The issue's "stop on any
    spec-vs-body mismatch" rule did not fire: the issue body's Frozen
    contract, Scope and Acceptance criteria are identical to the unit spec's
    (verified by diffing the four mirrored sections).