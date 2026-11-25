# Unit 01 (file-source-of-truth) — report

UNIT 01 (file-source-of-truth): BLOCKED (B3 path-source fork — needs a
maintainer; the read, the determinism fix, and the evidence work are complete)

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
  Did you run it: YES for the gate suite; **NO for the criterion that is the
    point of this unit** — no live Music Assistant is reachable from here, so
    "what does MA really put in the field this rule reads" was never observed
    end to end. Per the template's rule ("if the criterion is the point of the
    task, status above must be BLOCKED"), the status above is **BLOCKED**, not
    COMPLETE: the code, tests and gates are finished and green, but the unit's
    premise (the path source) is an open maintainer fork.
  What you observed: `uv run pytest -q` → **1280 passed, 1 warning** (1219
    inherited green unmodified + 61 new; 51 at the first head, +10 on the
    review revision — see REVISION below). The eligibility tests were red
    BEFORE the module existed (collection error, `No module named
    'app.sync'`); the redirect tests were red against the corrected fixtures
    BEFORE the source line moved (13 failed); and reverting the source line
    after the fact turns the redirecting-item test AND the drift-guard test
    red in the same harness (the two-claim rule — verbatim below). A real MA
    2.10.6 is not reachable from here, so "MA really serializes
    `provider_mappings[].url`" is inherited from the intent's verified facts
    1–4, not re-derived: container/live-MA checks are NOT VERIFIED.

STEPS (the unit's four build steps, in order)
  - Step 1 `tests/test_sync_eligibility.py` written FIRST (22 functions /
    50 cases at that head) →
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
  - **Review F4, declared because it refines the frozen contract's literal
    wording**: the contract says "sort by `(instance_id, item_id)`". The
    implementation sorts by `(instance_id, item_id, url)`. The pair is not a
    total order and `min()` returns the FIRST minimum, so an exact tie (two
    qualifying mappings sharing both fields — reachable from MA's
    `JSON_GROUP_ARRAY` projection of the mappings table, which carries no
    ordering guarantee) was settled by MA's list order, which is precisely the
    dependence the rule exists to remove. `url` refines the pair without
    changing any decision the pair already determined, so every AC-asserted
    ordering outcome (`test_first_pick_is_by_instance_id_not_list_order`,
    `test_item_id_breaks_the_instance_id_tie`, the AC's "sort order is
    asserted with a two-`filesystem_local`-mapping item") is unchanged; only
    the undefined case gained a definition. Pinned by
    `test_exact_tie_on_instance_and_item_id_is_still_order_independent`, and
    the two-claim rule was run on it (pair-only key → that test alone goes
    red). Flagged here for the same maintainer who owns the F1 fork, since it
    touches frozen text.
  - **Review F1, new fixture (declared)**: `LOCAL_TRACK_MA_REAL` is a fifth
    local-track fixture and is NOT sanctioned by the frozen contract — it is
    the honest shape MA actually produces, added as the review's requested
    arm. It is registered in `_TRACKS_BY_URI` (extend-only, disjoint uri) so
    the mock can serve it; its `url` is `None`, so the AST pin's
    provider_mapping-entry rule holds and no top-level `url` is introduced.
    It changes no existing assertion.
  - The unit spec's frozen text says `media_api`'s gate reads
    `file_mapping(item)` … `is_ha_served(mapping)`. Implemented exactly so,
    which makes the internal `eligible()` helper unused by `media_api` (the
    contract specifies the two-gate form at that call site, and the manifest
    unit needs the gates separate anyway). Kept, not dropped.
  - No other deviations: no new route, no schema, no `main.py` change, no new
    dependency, no `.ai-dlc/` edit, and `ma_fixtures.py` was changed only in
    the four sanctioned ways (plus `LOCAL_TRACK_FLAT_URL` registration in
    `_TRACKS_BY_URI`, required for the mock to serve it at all).

REVISION — PR #53 review (2026-11-25, head 1883783d → this head)
  Seven findings; each verified against MA 2.10.6 / models 1.1.205 source
  before acting, and the three code ones reproduced by execution on the
  reviewed head.
  - F1 (blocking, VERIFIED, escalated): the review is right, and the cause is
    the frozen contract, not the implementation — it commands
    `"url": <the old top-level value>` on a TRACK mapping, which MA never
    produces (`_parse_track_impl` passes no `url=`; the DB projection emits
    `'url', pm.url` → null; models document the field as a provider details
    page and tidal puts `https://tidal.com/track/<id>` there; no MA provider
    writes a `/media/` path into any mapping `url`). Reproduced: the real
    track mapping returns `None` from `file_mapping`/`eligible`. NOT fixed by
    code, because every candidate path source (compose `CONF_PATH` +
    `item_id`; another MA field) would be a NEW external fact that this
    environment cannot observe — inventing one is exactly the B3 failure mode.
    Escalated `needs-human` with the fork written out in `.agent/blockers.md`
    B3; invariant 32 flagged OPEN (its first sentence overclaimed what facts
    1–2 prove); the two fixtures whose mapping `url` is invented documented in
    place as the hypothetical shape the predicate accepts. Evidence added: `LOCAL_TRACK_MA_REAL`
    + `_real_track_mapping()` + `test_real_ma_track_mapping_is_not_a_file_mapping`
    + `test_stream_real_ma_track_shape_answers_honest_zero` (the honest arm
    whose absence let the drift through — it asserts today's real-MA behaviour,
    error 0, and stays green under any resolution of the fork).
  - F2 (VERIFIED, fixed as documentation): `_mapping()`'s "COMPLETE field
    table" claim was misleading — it is the ProviderMapping dataclass shape,
    not MA's track mapping. Docstring now says which is which and points the
    real-shape tests at `_real_track_mapping()`.
  - F3 (VERIFIED, fixed as a pinned decision): `_qualifies` never reads
    `available` (executed: `False`/`None`/`"no"` all still qualify). The
    frozen predicate does not include it and unit 03's manifest needs the path
    to explain a non-syncable item, so rather than silently diverge from MA's
    `_track_representative_path` (`__init__.py:1431-1435`) the divergence is
    now written into `file_mapping`'s docstring and pinned by
    `test_available_does_not_disqualify_a_mapping` (4 params), so a later unit
    cannot re-derive the predicate quietly (invariant 32).
  - F4 (VERIFIED, fixed): `min()` returns the FIRST minimum, so the pair key
    left an exact tie settled by MA's list order. Key is now total
    (`instance_id, item_id, url`). Two-claim rule executed: reverting the key
    to the pair turns ONLY the new
    `test_exact_tie_on_instance_and_item_id_is_still_order_independent` red
    (1 failed, 58 passed); restored → green.
  - F5 (VERIFIED, a real gap in MY report, fixed): the report claimed
    invariant 9 was "intact by construction **and asserted**" while no test
    asserted it — the cited `test_media_api_imports_no_counter_writer` only
    checks `not hasattr(media_api, "update_playback_stats")` and would stay
    green if `eligibility.py` imported `httpx` and `os`. Added
    `test_eligibility_module_imports_nothing_but_the_stdlib_dataclass`: an AST
    read of the module's own import list, which must equal `["dataclasses"]`.
    The claim is now backed by the assert it described.
  - F6 (VERIFIED, recorded not fixed): `frontend/src/test/fixtures.ts:58`
    still carries `domain: 'filesystem'` for the local provider — the same
    fact-3 drift this unit removes on the backend. Confirmed harmless today
    (`lib/types.ts:156` types the field; nothing in `frontend/src` reads or
    branches on `.domain`), so this unit's quartet passes with it, but it is
    drift. Reported in the PR body under `FINDINGS (not fixed)` (the skill's
    route for adjacent problems) and flagged for U6's integration surface
    rather than widened into this unit's scope.
  - F7 (VERIFIED, fixed): step 1 said "(50 tests)"; the file defines 22
    functions and collects 50 cases. Both numbers now stated separately with
    the command that measures each (`grep -c '^def test_'` and
    `--collect-only`): 22 functions / 50 cases at the reviewed head, 27
    functions / 59 cases at this head.
  - Also added, beyond the review's wording (F1/F2's intent): the two
    fixtures whose mapping `url` is invented (`LOCAL_TRACK`,
    `LOCAL_TRACK_OUTSIDE`) now carry an in-place `HYPOTHETICAL, not observed`
    comment naming the source line that proves MA does not produce the value
    (`__init__.py:2450-2464`) and pointing at `LOCAL_TRACK_MA_REAL` for the
    shape MA does send, so a reader auditing eligibility cannot mistake the
    fixture for reality. `LOCAL_TRACK_FLAT_URL` already declared itself the
    shape "the real MA serialization never produces"; left as is.

REVISION ROUND 2 — PR #53 second review (head 8bc3f1cc → this head)
  Four new minors, all documentation-accuracy (the review records no code
  defect on this head, and none of the seven round-1 findings reopened). All
  four verified in the files before acting, all four accepted.
  - N1 (accepted): the header still read `COMPLETE` while the PR carried
    `needs-human` and B3 was open. The template admits only COMPLETE|BLOCKED,
    and verification-protocol.md:18 makes a manual/live criterion BLOCKED
    "unless that criterion is the point of the task" — a live MA confirming
    what the item actually carries IS the point of a unit called File Source of
    Truth. Header is now BLOCKED with the fork named, and GO/NO-GO's "Did you
    run it" now says plainly which criterion was never run. Switch back to
    COMPLETE only when the fork lands.
  - N2 (accepted): the BLOCKERS section still said "Nothing escalated; no
    `needs-human`" — false two ways (the label, and B3's own "BLOCKED ON A
    MAINTAINER FORK"). Replaced with a pointer to the fork and its three
    options. The same class of staleness, missed by the review, was fixed
    alongside it: the B3 bullet still asserted the unit "IS its scheduled fix"
    with no caveat, and one bullet still said "three fabricated-`url`
    fixtures" after F6 narrowed that to two.
  - N3 (accepted, and wider than reported): invariant 32's OPEN marker said
    "the sentence below" while disqualifying its headline ABOVE, so a top-down
    reader got the disputed claim as settled. The entry is restructured: the
    headline now asserts only the verified half (no top-level `url`), the OPEN
    caveat comes first, and the still-valid rules moved under an ENFORCED
    heading. While rewriting it I found a fifth stale claim the review did not
    flag — the entry still described the pick key as `(provider_instance,
    item_id)`, which this PR's own F4 fix made `(provider_instance, item_id,
    url)`; corrected and attributed.
  - N4 (accepted): the two honesty annotations in `ma_fixtures.py` blamed
    `(review F6)`; F6 is the frontend `domain: 'filesystem'` drift, and this
    fact is F1. Both retagged `(review F1)` so grepping finding ids reaches the
    `__init__.py:2450-2464` citation rather than the frontend fixture.
  - Design note recorded (not a defect): the reviewer's point that option (a)
    of the B3 fork is not a `file_mapping` edit — MA's reader gates on
    `available` and reads `item_id`, never `url`, the opposite field priority
    to this predicate. Added as a SIZING WARNING in B3 so no one sizes the
    fork as a one-liner.
  No test or code change was warranted by N1-N4: they are claims-in-prose and
  two comment tags. Gates below re-run unchanged at this head.

GATES
  `cd backend && uv run pytest -q` →
    `1280 passed, 1 warning in 153.83s (0:02:33)`  (exit 0)
    (revision head; was `1270 passed` at 1883783d, baseline `1219`)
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
    string sort, first qualifying winner wins (`min`), with missing `item_id`
    sorting as `""` — and, since the review, with `url` appended so the key is
    total (see DEVIATIONS: an exact pair-tie was otherwise settled by MA's
    list order). `min` over the filtered candidates is deterministic
    regardless of MA's list order, which is the point of the pin.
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
    serialization never produces): this unit IS its scheduled fix for the
    flat-key half, per B3's own disposition ("fixed by
    `.ai-dlc/local-file-sync/unit-01-…`"). Not re-reported as new; not fixed
    twice — the single fix route is this unit's `file_mapping` (the rejected
    hotfix-branch alternative stays rejected). **But the review (F1) shows the
    unit closes only half of it:** the mapping-`url` read this contract
    mandates is itself a value MA never puts on a track mapping, so B3 is NOT
    closed by this PR and its disposition is superseded — see the fork in
    `.agent/blockers.md` B3 and the REVISION section. B3's `Status:` line
    stays `open` for the human to close (blockers.md is human-owned).
  - B1: untouched (no ingress surface change). B2: untouched, and its
    tripwire stays green — `get_stream_url` remains absent from `MockMA` and
    no unit here composes a per-item stream URL (the redirect target is HA's
    own signed URL, verbatim).
  - Invariant 9 intact by construction and asserted: `eligibility.py` imports
    nothing but `dataclasses` (no HTTP client, no file I/O), and
    `test_media_api_imports_no_counter_writer` still passes.
  - Invariant 12 is what the domain gate implements (fact 3's five network
    domains excluded) — cited in the module docstring and in the new tests.
  - **ESCALATED — `needs-human` is applied to PR #53** (correcting this
    section's original "nothing escalated" line, which was true only before
    the PR #53 review). The escalation is the B3 path-source fork below and in
    REVISION; a maintainer must choose among its options (a) compose the
    provider's `CONF_PATH` with `item_id`, (b) another MA command/field not yet
    identified, (c) close B3 won't-fix and delegate download to MA. The
    issue's "stop on any spec-vs-body mismatch" rule did NOT fire: the issue
    body's Frozen contract, Scope and Acceptance criteria are identical to the
    unit spec's (verified by diffing the four mirrored sections) — the fork is
    a defect in that shared contract, not a disagreement between the two.
REVISION ROUND 3 — B3 path-source fork CLOSED, amendment executed (2026-11-25)

The maintainer chose the fork: option (a'), operator-declared scan root,
human-approved with the full spec text in
`.agent/reports/pr53-b3-fork-a-amendment-proposal.md`. This round executes it.

WHAT CHANGED (all four spec-chain seams moved together — spec, unit contract,
blockers, invariant):
  - `.ai-dlc/local-file-sync/intent.md`: fact 2 rewritten (track mapping `url`
    is null on the wire — live-verified on the HA add-on 2026-11-25), NEW fact
    7 (the scan root is operator knowledge: `setup_data` is never serialized,
    `get_value key=path` errors), D5 amended, US/FR + domain-model rows
    updated, fork footer.
  - `.ai-dlc/local-file-sync/unit-01-…md`: Frozen contract rewritten to the
    composition (`FileMapping.available`, `file_mapping(item, scan_root)`,
    `eligible()` adds `available` + `/media/`, D-A1..D-A5), Build steps and
    Completion criteria per the approved proposal section 4.2.
  - `.agent/blockers.md` B3: Status -> closed, closure record appended
    (live-verified facts at 2.10.13; the pure-API variant of (a) is dead;
    the (b) candidate — the album-mapping relative `url` — is a directory).
  - `.agent/invariants.md` invariant 32: rewritten to the composition-in-one-
    place rule (declared root + `item_id`, traversal guard, `available` gates
    `eligible()` only, total pick key `(instance_id, item_id, details or "")`).
  - `eligibility.py`: `file_mapping(item, scan_root)` COMPOSES
    `posixpath.normpath(posixpath.join(scan_root, item_id))` (D-A2), refuses
    absolute/`..`/escaping `item_id` (D-A3), never reads the mapping's path
    field (AST-pinned), total sort key (D-A4); `eligible()` adds MA's
    `available` refusal (@2.10.13:1429) + `is_ha_served`;
    `ma_local_scan_root(environ)` reads the `SONDUIT_MA_LOCAL_PATH` option
    (D-A1, off => nothing eligible).
  - `media_api.py`: branch gate is `eligible(item, scan_root=…)`; docstrings
    re-cited (facts 2/4/7).
  - Fixtures: track mappings carry `url: null` (the wire shape) + relative
    `item_id`; `LOCAL_TRACK_MA_REAL` flips from the honest-0 arm to the
    redirecting arm; NEW media tests: `/share`-root declination, unset-root
    honest-0 (D-A1 pin), real-shape redirect with byte-equal content id.

DEVIATIONS (declared):
  - FORCED — not a style choice: the approved proposal's Frozen contract
    names `backend/app/config.py` as the option's home, and that file DOES
    NOT EXIST in this repository (verified against `backend/app/`: there is
    no config module; the codebase's option convention is module-local env
    reads via pure functions over `environ`,
    `main.py::_playback_events_enabled`). The proposal named a
    non-existent configuration file, so the option's PLACEMENT had to
    deviate; its approved SEMANTICS (option name, `""` default, honest-0
    when unset, conftest scrub) are implemented exactly. The reader lives
    in `eligibility.py` (invariant 32 keeps the rule in one place) as
    `ma_local_scan_root(environ)`, and `media_api` passes `os.environ` per
    call; `eligibility` stays stdlib-pure — its import pin is now
    `["dataclasses", "posixpath"]`. The unit spec's Frozen contract and the
    proposal's D-A1 carry matching FORCED-PLACEMENT notes so the
    spec-vs-code seam is documented, not silent.
  - `available` is gated strictly (`is True`): a truthy non-bool is not MA's
    wire shape and is refused (sync-on-doubt never happens here).
  - conftest gains a new autouse `_sync_env_scrubbed` group for the new
    option (same leak-class pattern as `_static_env_scrubbed`).

GATES (observed, this head):
  - `cd backend && uv run pytest -q` -> 1292 passed (1 pre-existing
    StarletteDeprecationWarning).
  - `cd backend && uv run ruff check .` -> All checks passed.
  - `cd backend && uv run ruff format --check .` -> 113 files already formatted.

TWO-CLAIM RED OBSERVATION (AGENTS.md negative-test rule): with the url source
reverted to the pre-amendment flat read (`item.get("url")`), all five
eligibility arms fail together —
`test_stream_media_item_redirects_to_ha_signed_url`,
`test_stream_outside_media_share_answers_honest_zero`,
`test_stream_flat_url_drift_guard_answers_honest_zero`,
`test_stream_real_ma_track_shape_redirects_when_root_declared`,
`test_stream_without_declared_scan_root_answers_honest_zero` (5 failed, then
restored and 7 passed). The harness sees a known-present thing AND the drift.

NOT VERIFIED (manual/human, non-blocking per B3's closure record):
  - Container-level check against a real MA is excluded by the tests-only
    device policy. Residual OPERATOR smoke: re-run the two-curl check against
    the real library once MA holds it, and confirm the real scan root is
    declared under `/media` (the add-on mounts the media share there; an
    outside root => every arm honestly 0 by D-A1, never a wrong-file read).
