# Unit 03 (sync-manifest) — report

UNIT 03 (sync-manifest): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of `.ai-dlc/local-file-sync/unit-03-sync-manifest.md`
    — `GET /api/sync/manifest` behind the merged U2 `authenticate_sync`, answering
    `{playlist_id, name, is_smart, updated_at, version, changed, items, total_bytes}`
    over the repo's frozen membership source (`app.db.get_items`) and U1's frozen
    eligibility rule, with the frozen version builder
    `sha1("\n".join(sorted(f"{track_id}|{path_token or '-'}|{mtime or '-'}"))).hexdigest()`
    over ALL members, exactly one `music/item_by_uri` per member row (served through
    U1's shared item cache), zero MA calls on the empty path, zero rows written
    anywhere (invariant 2), `max_bytes` → 400 `budget_unsupported`, `since_version`
    hit → `changed`/`items` both null, foreign/nonexistent playlist → one
    indistinguishable 404, and `sync: true` ⟺ U1's `eligible()` (single source).
  Did you run it:        YES
  What you observed: every arm driven through `TestClient` over a real temp-file
    SQLite DB with `MockMA`, and each frozen behaviour reproduced red by a targeted
    source mutation (eight mutations, each turning the intended subset red and
    nothing else — verbatim counts under OBSERVED). `uv run pytest -q` →
    **1383 passed, 1 warning** (1341 inherited green unmodified + 42 new in
    `tests/test_sync_manifest.py`), ruff check and format clean. Nothing this unit
    owns is unobservable from the test environment, so the status is COMPLETE; the
    manual container/live checks are under NOT VERIFIED per the device policy.

STEPS (the unit's six build steps, in order)
  - Step 1 `tests/test_sync_manifest.py` over seeded fixtures, written FIRST →
    red at collection: `ModuleNotFoundError: No module named 'app.sync.manifest'`
    (reproduced by moving the new module out of the tree and re-running the file).
    Members seeded through the repositories (invariant 2's (a) trigger) so track
    ids are the dense 1..N of insertion order — stable identities per invariant
    28's seeding rule.
  - Step 2 `app/sync/manifest.py` (builder + frozen version) → the item-shape,
    reason and version pins went green; the two builder pins
    (`test_version_builder_matches_the_frozen_formula`,
    `test_version_is_independent_of_membership_order`) were checked against the
    contract text computed independently in the test, not against the module.
  - Step 3 the manifest route in `app/sync/api.py` (gate → shape refusals → owner
    read → build) → the 401/422/404/400 arms and the envelope pins went green;
    the U2 route-table pin needed the sanctioned extend-only update (see DEVIATIONS).
  - Step 4 version pins (stability, rebuild, membership, `details`, order) →
    green, including the fresh-`create_app` rebuild over identically-seeded rows.
  - Step 5 delta + smart-playlist arms → green (`since_version` hit nulls both
    item lists with every other field present; smart membership byte-equal to
    `get_items`; rule mutation moves the version).
  - Step 6 invariant-2 byte-identity across all eight arms + the zero-MA pins →
    green, plus the static twin (`test_manifest_writes_no_rows_on_any_arm`,
    `test_manifest_reads_no_write_path`).

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - `GET /api/sync/manifest?playlist_id=1` (Bearer KEY_A, `SONDUIT_MA_LOCAL_PATH=/media`)
    over a seeded static playlist spanning the four frozen member kinds → 200 with
    `{"playlist_id": 1, "name": "Mixed", "is_smart": false, "changed": null,
    "total_bytes": null, "version": "58551c24375def8fa073f7903e2f3ba34f97d75b"}`
    and exactly the 11 frozen item keys on every member, position-ordered:
    `f-1 → sync true, reason null, path_token /media/local/Music/daft-punk/one.flac,
    mtime 1730000000` (the mapping's `details`, fact 4);
    `T1 (spotify) → sync false, reason not_local_file`, both tokens null;
    `no-such-ma-item → sync false, reason file_missing`, both tokens null — and the
    MA-absent member still carries its `tracks`-row title, i.e. no member is dropped
    (`test_mixed_playlist_reports_every_arm`).
  - `not_media_served` driven with the root the arm needs: `SONDUIT_MA_LOCAL_PATH=/share`
    and the `local`/`f-2` member → `sync false, reason not_media_served`, tokens
    null, while the same harness shows `file_mapping(LOCAL_TRACK_OUTSIDE, "/share")`
    returning `url == /share/nas/music/two.flac` — so the reason came from the
    media-share gate, not from "no local file"
    (`test_share_root_members_answer_not_media_served`). Recorded as a DEVIATION
    that the unit spec's "`/share/…`-path" wording is root-dependent: with a `/media`
    root a `filesystem_local` mapping is always HA-served, so that arm is reachable
    only with a root outside the media share.
  - No declared root at all → all four members present, `sync` false across the
    board, reasons `not_local_file, not_local_file, not_local_file, file_missing`,
    zero tokens: U1's honest refusal (never a guessed root) at the manifest surface
    (`test_missing_scan_root_makes_everything_unsyncable`).
  - Network-filesystem domain (fact 3, invariant 12): a `filesystem_smb` mapping
    registered test-locally in `ma_fixtures._TRACKS_BY_URI` via `monkeypatch.setitem`
    (the `test_subsonic_media.py` precedent — zero new mock machinery) → `sync false,
    reason not_local_file`, and one `music/item_by_uri` really issued
    (`test_network_filesystem_domains_are_not_local_files`).
  - The unnamed arm (frozen contract silent, triage flagged it): `filesystem_local`,
    composed under `/media`, `available: false` → `sync false` with `reason` **null**
    and both tokens null. U1's `available` gate refuses sync; neither named reason
    applies, so no token was invented (raised under FINDINGS for the human, as the
    issue's non-goals direct).
  - `sync` ⟺ U1's rule, proven structurally as well as behaviourally: across all
    members `sync == (reason is None)` and token-presence ⟺ `sync`, and an AST walk
    of `app/sync/manifest.py` shows its only relative import is `.eligibility`, no
    `/media` literal, no `startswith`, no `provider_domain`/`provider_mappings`
    read — the rule cannot be re-derived here (invariant 32)
    (`test_sync_flag_is_u1s_rule_and_never_rederived`).
  - Version determinism/sensitivity: two calls → identical version and identical
    `items`; a **fresh `create_app`** over an identically-seeded file → the same
    hash (nothing process-local enters it); `add_items` a third member → version
    changes and `len(items) == 3`; the frozen `remove_item` writer back to the
    original set → the version returns to the ORIGINAL hash (a function of the
    member set, not of history); a fixture `details` change → `mtime` moves to
    `1730009999` and the version moves; a `move_item` (only `position` moves) →
    `items` order follows the new positions while the version is UNCHANGED; a
    `tracks.title`/`artist` UPDATE → the display field changes and the version does
    NOT (`test_version_is_stable_across_calls_and_rebuild`,
    `test_version_tracks_membership`, `test_version_tracks_the_mtime_token`,
    `test_version_is_independent_of_membership_order`,
    `test_version_ignores_display_fields`).
  - Version pinned against the contract, not against itself: for
    `[(9,None,None), (7,'/media/a.flac','1730000000'), (4,'/media/b.flac',None)]`
    the response-side builder returns `sha1("4|/media/b.flac|-\n7|/media/a.flac|1730000000\n9|-|-")`
    — computed independently in the test — reversed input order included, and the
    empty case is `sha1(b"")` = `da39a3ee5e6b4b0d3255bfef95601890afd80709`
    (`test_version_builder_matches_the_frozen_formula`).
  - Delta arm: `since_version` equal → 200 with `changed` and `items` BOTH null and
    `playlist_id`/`name`/`is_smart`/`updated_at`/`version`/`total_bytes` each equal to
    the full response; unequal (`"0"*40`) → the full `items` list, byte-equal to the
    cold build (`test_since_version_hit_returns_null_item_lists`).
  - Delta zero-MA, with its two-claim control: after a cold build (2 member rows →
    exactly 2 `music/item_by_uri`), the same request with the matching
    `since_version` and a cleared mock log records **`_item_calls(mock) == []`**;
    emptying `media_api._ITEM_CACHE` and repeating the SAME request records 2 calls
    again — so the pin observes the cache working, not a build that never runs
    (`test_since_version_hit_issues_no_ma_calls`).
  - The one honest exception to that claim, pinned rather than glossed: when a
    member MA has no item for, the delta hit issues exactly ONE call — for that URI
    alone (`local--1://track/no-such-ma-item`), zero for the resolvable members —
    because U1's cache is success-only and caching the absence would make
    `file_missing` permanent per member (MA acquiring the file later could never
    surface). Documented in `test_delta_hit_requeries_only_the_member_ma_lacks` and
    under DEVIATIONS.
  - MA-call budget: cold build over three member rows → exactly three
    `music/item_by_uri`, with the member URIs asserted as a set
    (`test_one_ma_call_per_member_row`); an empty playlist → `_item_calls == []`
    and a 200 whose `version` is the empty-input sha1, served by a second app whose
    MA client is `MockMA(fail="connect")` — an empty playlist answers 200 with MA
    unreachable because the build never enters its fetch loop
    (`test_empty_playlist_answers_without_touching_ma`).
  - Smart playlist: rule `ALL(artist contains "Nova")` over three rows →
    `is_smart true` and `items` track_ids byte-equal to the frozen
    `get_items` answer for the same meta (2 members, the non-matching row excluded),
    two consecutive calls byte-identical (computed view is stable); replacing the
    rule with `ANY(Nova, Other)` → both rows appear and the version moves
    (`test_smart_membership_equals_get_items_and_is_honest`,
    `test_smart_rule_mutation_changes_the_version`). Request-time evaluation is the
    documented staleness boundary (intent-6 D7's precedent, cited in the module
    docstring).
  - Gate + owner scoping (invariant 33): no header, unknown key and `Basic @@@@`
    each → 401 with U2's exact body, while the same path answers 200 for a real
    credential (the 401s are gate behaviour, not a 404 shadow); a `Bearer KEY_B`
    request carrying `X-Remote-User-Id: <the owner>` → 404, so header identity
    grants nothing; a foreign id and `999999` → the SAME 404 body type with the
    same two keys, while both owners read their own playlist (the canary half)
    (`test_manifest_is_credential_gated`,
    `test_spoofed_remote_user_header_grants_nothing`,
    `test_foreign_and_nonexistent_ids_answer_one_404`).
  - Shape arms: `playlist_id` ∈ `0, -1, abc, 1.5, true, "5", ""` and a missing
    `playlist_id` → 422 with ZERO MA commands; `max_bytes` ∈ `0, 1, 999999999, -1`
    supplied → 400 `{"error": {"type": "budget_unsupported"}}` with zero MA calls;
    `?max_bytes=` (present, unparseable) → 422; an unauthenticated `max_bytes`
    request → 401, not 400 (the gate never leaks option support)
    (`test_bad_playlist_ids_are_422`, `test_max_bytes_*`).
  - Invariant 2 across every arm (eligible/streaming/missing/smart/delta/404/404-
    foreign/422/400/401 and the `/share` root): the four mutable tables dumped
    whole (`tracks`, `playlists`, `playlist_items`, `user_ratings`) are identical
    before and after (`test_manifest_writes_no_rows_on_any_arm`), and the static
    twin asserts the builder's source contains no `get_or_insert_track`,
    `add_items`, `update_playback_stats` or `INSERT`.
  - Ingress duality (invariants 10/14): for the 200, 401, 404 and 400 arms, the
    bare path, the bare path carrying `X-Ingress-Path: /api/sonduit`, and
    `/api/sonduit/api/sync/manifest` carrying the same header return the same
    status AND the same JSON; `/api/sonduit-extra/api/sync/manifest` under the
    header still 404s. The middleware is untouched.
  - Two-claim rule, executed as eight source mutations, each reverted before the
    final gate pass (`RESTORED: 42 passed`) and each killing only the tests whose
    claim it violates (failing names listed verbatim, so a reviewer can check the
    mapping rather than trust the summary):
    1. `manifest_version` without `sorted()` → **2 failed, 40 passed**:
       `test_version_builder_matches_the_frozen_formula`,
       `test_version_is_independent_of_membership_order`;
    2. `not_local_file`/`not_media_served` swapped → **4 failed, 38 passed**:
       `test_mixed_playlist_reports_every_arm`,
       `test_share_root_members_answer_not_media_served`,
       `test_network_filesystem_domains_are_not_local_files`,
       `test_missing_scan_root_makes_everything_unsyncable`;
    3. `sync` gated on the available-blind `file_mapping` instead of `eligible()` →
       **2 failed, 40 passed**: `test_share_root_members_answer_not_media_served`,
       `test_unavailable_mapping_is_not_syncable_and_names_no_invented_token`
       (the second is the arm U1's `available` gate exists for — available-blind
       would wrongly mark an offline provider's file sync-able);
    4. `await authenticate_sync(...)` deleted from the route → **25 failed, 17
       passed** — every authenticated arm, including the two-claim control in
       `test_manifest_is_credential_gated`, i.e. the gate is load-bearing and not
       decoration;
    5. `max_bytes` refusal deleted (budget silently ignored) → **5 failed, 37
       passed**: all four parametrised budget cases plus
       `test_manifest_writes_no_rows_on_any_arm` (which asserts the 400);
    6. delta branch made unreachable (`if False:`) → **3 failed, 39 passed**:
       `test_since_version_hit_returns_null_item_lists`,
       `test_since_version_hit_issues_no_ma_calls`,
       `test_delta_hit_requeries_only_the_member_ma_lacks`;
    7. owner scoping removed (`get_playlist` replaced by an id-only raw read) →
       **5 failed, 37 passed**: `test_foreign_and_nonexistent_ids_answer_one_404`,
       `test_spoofed_remote_user_header_grants_nothing`,
       `test_manifest_writes_no_rows_on_any_arm`, and both smart pins (that
       hand-rolled read also omits the parsed `rules` key, so smart membership
       breaks too — an artifact of how the mutation was written, not a second
       finding);
    8. shared item-cache read deleted (every member hits MA) → **2 failed, 40
       passed**: `test_since_version_hit_issues_no_ma_calls` and
       `test_delta_hit_requeries_only_the_member_ma_lacks` — exactly the two pins
       whose claims are about that cache.
  - Response surface verified as a contract, not just as behaviour: `/openapi.json`
    publishes `GET /api/sync/manifest` with required `playlist_id` and optional
    `since_version`/`max_bytes`, and a 200 schema `SyncManifestResponse` carrying
    exactly the eight envelope fields, with `SyncManifestItem` carrying exactly the
    eleven member fields (checked through `TestClient`, not inferred).
  - U1/U2 regressions: `tests/test_sync_eligibility.py`, `tests/test_sync_auth.py`
    and `tests/test_subsonic_media.py` (which shares the item cache this unit reads)
    → 199 passed together, no fixture or assertion edits except the declared
    extend-only route-set pin.

NOT VERIFIED — implemented but not exercised, and why
  - `docker build` / `docker compose up` — manual (human) work under this repo's
    tests-only device policy (2026-10-12). Not the point of this unit (no container
    surface, no bytes path added).
  - Live Music Assistant: that `music/item_by_uri` really returns the
    `provider_mappings[].details` token this version hash is built on, and that a
    real smart playlist's computed membership behaves under load. Inherited from
    `.ai-dlc/local-file-sync/intent.md` verified facts 2/4/7 (pinned by U1's
    primary-source work and blocker B3's closure record); no live MA reachable from
    here, and a real one holds the user's curated library. Human checklist: against
    a real install declare `SONDUIT_MA_LOCAL_PATH` under `/media`, `GET
    /api/sync/manifest?playlist_id=<n>` with a sync credential, confirm the local
    members carry `sync: true` with `path_token` under `/media/` and a numeric
    `mtime`, re-touch one file and confirm the MA re-scan moves `mtime` and the
    `version`, then repeat with `since_version=<the previous version>` and confirm
    `items: null`.
  - Real-client polling behaviour (the cache-collapsing claim at production scale):
    `media_api._ITEM_CACHE` is bounded at 256 entries with first-inserted eviction,
    so a playlist larger than that would re-issue MA calls per request; the shared
    budget is pinned per test, not measured under library-scale load.
  - The `available: false` + `/media` arm's PRODUCTION meaning: only that MA's own
    reader refuses an unavailable mapping (U1's citation, `@2.10.13:1429`). Whether a
    client can do anything useful with `sync: false, reason: null` is a contract
    question for the human (FINDINGS), not something a builder may settle.
  - Behaviour behind the B1 source-IP allowlist (`SONDUIT_INGRESS_ALLOWLIST` set):
    the conftest scrubs it, and the gate runs outermost before routing, so a foreign
    peer sees the plain 403 rather than any sync response. Middleware untouched.

DEVIATIONS — anything not done as the unit specified
  - **Existing-test assertion change (declared).** `tests/test_sync_auth.py::
    test_router_carries_the_frozen_prefix_and_tag` asserted the router's path set as
    `{"/api/sync/ping"}`; it now asserts `{"/api/sync/ping", "/api/sync/manifest"}`.
    This is the extend-only rule operating exactly as unit-02's own docstring
    anticipated ("The U3-U6 route modules (manifest / file / scrobbles) attach to
    this router later"): the pin's meaning — the router carries NOTHING else, with
    the frozen prefix and tag — is preserved, not weakened. U3's own test repeats the
    pin plus the method set (`{"GET"}` only: the manifest surface is read-only), so
    the constraint stays enforced in the file that owns this unit.
  - **The unit spec's `/share/…` arm is root-dependent, so it is pinned with the
    root that reaches it.** The frozen text pairs "`not_media_served` when a
    `filesystem_local` mapping exists but its url is not under `/media/`" with
    build step 1's "`/share/…`-path" member. Under U1's composition
    (`posixpath.join(scan_root, item_id)`) a `/media` root makes EVERY
    `filesystem_local` mapping HA-served, so that reason is unreachable with the
    media root; the `LOCAL_TRACK_OUTSIDE` fixture's own comment records that its
    test "declares the scan root as `/share`". Implemented exactly as specced, with
    `not_media_served` pinned at `SONDUIT_MA_LOCAL_PATH=/share` (and the same
    member pinned as `not_local_file` with no root at all, plus its
    `file_mapping`-found control). No spec text was reinterpreted — the arm is
    simply driven with the option value that makes it observable, and
    `test_mixed_playlist_reports_every_arm` cannot accidentally satisfy it for the
    wrong reason because it asserts the reason per member with a `/media` root.
  - **`since_version` hit issues zero MA calls EXCEPT for members MA has no item
    for.** The frozen line says the hit "issues NO MA calls (command log empty)".
    U1's shared cache is success-only — a `None` (MA 404) is never cached, so MA
    recovery heals without a restart — and the manifest reads exactly that cache.
    Honouring the zero-claim literally would require caching the absence, which
    makes `file_missing` permanent for a member until eviction or a restart: the
    worse failure for a sync contract, and a change to U1's frozen cache rule that a
    downstream unit may not make unilaterally. So the build runs for every request
    (there is no memo — that IS the statelessness) and the delta response suppresses
    the item lists; the exception is pinned by name
    (`test_delta_hit_requeries_only_the_member_ma_lacks`) rather than left as an
    accident. For an all-resolvable playlist the claim holds exactly, as pinned.
  - `max_bytes` is typed `int` (its U4 type) rather than `str`: a value that is not
    an integer is a malformed value and belongs to validation (422), while ANY
    integer is the honest 400 `budget_unsupported`. Reading it as a `str` and
    400-ing everything would grade `?max_bytes=banana` as "budget unsupported", i.e.
    answer a question about an option this unit does not implement. Both arms are
    pinned (`test_max_bytes_supplied_is_400_budget_unsupported`,
    `test_max_bytes_empty_value_is_still_supplied`) so the boundary is a decision on
    record.
  - The 400 body carries no `detail` key (`{"error": {"type": "budget_unsupported"}}`),
    exactly as the frozen response body shows, unlike this repo's usual
    `{type, detail}` pairs — there is no option name to name until U4 introduces
    `SONDUIT_SYNC_MEDIA_PATH`.
  - The route reads the owner's playlist through the repo's `get_playlist` and raises
    the repo's `PlaylistNotFound` rather than rendering its own 404: that is what
    makes the no-existence-leak answer identical to the rest of the repo for free,
    and it adds NO exception handler (invariant 23 — `register_sync_error_handlers`
    still registers `{SyncUnauthorized}` alone; U2's handler-scope pin is untouched).
  - The item cache is READ AND WRITTEN as `media_api._ITEM_CACHE` through
    `app.subsonic.media_api`'s own module-level names (`_cache_put` included), not
    copied into `app/sync/`: the frozen text names "U1's shared item cache" and the
    identity is the point. Import direction is safe (the redirect surface already
    imports from `app.sync`, and `app/subsonic/__init__.py` is a docstring only, so
    no cycle). Documented in the report's cache paragraph below ASSUMPTIONS.
  - No new dependency, no `pyproject.toml`/`uv.lock` change (stdlib `hashlib`,
    `os`, `dataclasses`, `collections.abc`, `ast` only), no schema change (zero
    tables — the stateless rule), no `.ai-dlc/` edit, no fixture-file edit
    (`ma_fixtures.py` untouched: the two extra MA arms are registered test-locally
    with `monkeypatch.setitem`, which leaves existing consumers unmodified), no
    `conftest.py` edit (`SONDUIT_MA_LOCAL_PATH` is already in the autouse scrub list,
    and tests set it in the body afterwards).

GATES
  `cd backend && uv run pytest -q` (final, after every edit in this unit):
    1383 passed, 1 warning in 159.21s (0:02:39)
    (the warning is the pre-existing `StarletteDeprecationWarning: Using httpx with
    starlette.testclient is deprecated` from `fastapi/testclient.py`, present on the
    untouched baseline too)
    Baseline measured in a separate `git worktree` at `origin/develop`
    (`53e093896b18a7ec3ecc7d9adcd17adb43b5043c`, the head this branch started from),
    with the working tree untouched by this unit's edits:
    `1341 passed, 1 warning in 157.74s (0:02:37)` → +42 new, zero inherited failures,
    zero inherited tests modified (the one existing-test edit is declared under
    DEVIATIONS).
  `cd backend && uv run pytest -q tests/test_sync_manifest.py`:
    42 passed, 1 warning in 2.10s
    (33 test functions / 42 collected cases — both numbers measured, per the
    `grep -c '^async def test_\|^def test_'` → 33 and
    `pytest -q tests/test_sync_manifest.py --collect-only` → "42 tests collected")
  `cd backend && uv run pytest -q tests/test_sync_auth.py tests/test_subsonic_media.py
    tests/test_sync_eligibility.py` (the neighbouring surfaces, including the one
    that shares the item cache this unit reads):
    158 passed, 1 warning in 4.30s — plus the 42 above = 200 across the sync/media
    surface, none of them modified except the declared extend-only route-set pin.
  `cd backend && uv run ruff check .`:
    All checks passed!
  `cd backend && uv run ruff format --check .`:
    118 files already formatted
  Frontend quartet: NOT applicable — the unit's Discipline is `backend`, no
    `frontend/` file changed, and no surface the SPA consumes changed (the sync
    router is a client-facing prefix outside the SPA's API set; the Ingress
    middleware, static serving and every existing route are untouched, and the
    inherited suite is green unmodified).

UNKNOWN — behaviour you could not explain
  - None outstanding. Two framework behaviours were measured rather than assumed
    and are recorded under ASSUMPTIONS: FastAPI validates query params BEFORE the
    route body runs (so `?playlist_id=abc` without a credential is a 422, and only a
    well-formed request can reach the gate), and pydantic's `StrictInt` on a query
    param refuses `true`/`"5"`/`1.5` while accepting the lossless spellings `1.0`,
    `+5` and ` 5`.

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - **Cache identity (the contract asks for it documented):** the manifest's
    per-member lookups go through `app.subsonic.media_api._ITEM_CACHE` — literally
    the dict `stream`/`download` fill, reached via the module-level name and written
    with the module's own `_cache_put` (bounded at `_CACHE_MAX_ENTRIES = 256`,
    insertion-ordered, first-inserted eviction, success-only). One cache, one
    eviction rule, one per-URI MA budget across both surfaces: a member fetched for
    a Subsonic redirect is not re-fetched for a manifest, and vice versa. A second
    cache in `app/sync/` would have been a private budget the redirect surface could
    not see. `tests/test_sync_manifest.py` clears that dict in an autouse fixture
    exactly as `test_subsonic_media.py` does, so its per-test MA counts are honest.
  - Statelessness, operationalised: `version` is recomputed from the rows on every
    request; nothing is memoised (the two-claim mutation M8 deletes the cache READ
    and turns exactly the zero-MA pin red — proving the pin is about the cache and
    not about a shortcut around the build). `changed` is always `null`: the stateless
    design has no per-item delta, matching D3's "full-or-nothing" shape.
  - Membership order is `get_items` order in the response, while `version` is
    order-independent (the frozen `sorted()`). That pairing is what keeps a smart
    playlist's sort keys — which live in `tracks` columns the manifest never shows —
    from forcing clients to re-download unchanged files, and it is pinned both ways.
  - Display fields (`title`/`artist`/`album`/`duration`) come from the `tracks` row,
    never from MA's item dict: the row is the repo's truth for a member, it costs no
    round-trip, and it keeps a member MA has lost readable
    (`title == "Title no-such-ma-item"` in the mixed-arm observation).
  - `path_token`/`mtime` are populated only when `sync` is true, per the frozen "for
    eligible items; null + reason otherwise". An ineligible member's composed path is
    withheld deliberately even where U1 found one (the `/share` arm): a client must
    not be handed a path for a file it is told not to sync.
  - `updated_at` is the PLAYLIST's `updated_at` (the row the membership read does not
    re-stamp), not a build timestamp: a client that stores the manifest needs a value
    that is stable across polls, and a per-request timestamp would make every
    response look new. Membership changes re-stamp it via the frozen playlist
    writers; a fixture `details` change does NOT (only `version` moves) — both are
    pinned.
  - `is_smart` is emitted as `bool(row["is_smart"])` (the schema column is BOOLEAN
    stored as int) and `playlist["id"]`/`["name"]`/`["updated_at"]` come from the
    owner-fetched meta, so the caller owns the 404 and the builder never re-reads the
    playlist row.
  - `media_api._ITEM_CACHE` is read through the module (not `from ... import
    _ITEM_CACHE`): tests clear and repopulate the module attribute, and a `from`
    import would bind a stale reference to the eviction behaviour.
  - `?playlist_id=` (empty) and `?playlist_id=` unparseable values are 422s —
    FastAPI/pydantic's answer, asserted as observed rather than shaped into the
    contract's 400 family.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - B1 (ingress source-IP gate): untouched, and D7's allowlist widening is U6's, not
    this unit's. Nothing here weakens it: the allowlist middleware still runs
    outermost, before routing and before the sync gate.
  - B2 (no per-item stream URLs; tripwire must stay green): untouched — the manifest
    composes no URL of any kind. `get_stream_url` remains absent from `MockMA`, and
    `test_mock_ma_server`/`test_ma_client` are green unmodified. No MA write command
    appears anywhere in the diff.
  - B3 (path source): closed 2026-11-25 by the approved amendment; this unit CONSUMES
    that composition through U1 (`file_mapping`/`eligible`) and adds no path logic of
    its own — the AST pin is what keeps that consumption honest.
  - No invariant contradicted; nothing escalated; `needs-human` NOT applied. Invariant
    **34** appended to `.agent/invariants.md` (index row + entry): the manifest is
    stateless, its `version` formula is frozen and recomputed per request, reasons are
    read only from U1's rule, and the shared item cache is a single dict — with the
    WHY (a widened formula silently invalidates or fails to invalidate every client's
    offline library; a server-side sync-state table is the rejected alternative and
    must stay rejected). Reviewer: that is the one non-code file in the diff besides
    this report.

FINDINGS (not fixed)
  - **The `available: false` + `/media`-served arm has no reason token.** The frozen
    contract names `not_local_file`, `not_media_served` and `file_missing`, and U1's
    `available` gate (MA's own refusal, `@2.10.13:1429`) lives only in `eligible()`.
    So such a member answers `sync: false, reason: null` — honest, but the client UI
    has no word for "provider offline", which is precisely the case eligibility's
    docstring says a reason must exist for. Deliberately NOT resolved here (the
    issue's non-goals: "raise it in the phase report rather than inventing a token").
    A human decision is needed: either U1 grows a fourth reason (and the frozen
    contract's `Literal` widens with it) or the client contract documents that
    `sync: false, reason: null` means "a local file right now unavailable".
    Pinned as it behaves: `test_unavailable_mapping_is_not_syncable_and_names_no_invented_token`.
  - `total_bytes` is `null` and `max_bytes` answers `budget_unsupported`: both are
    U4's (`SONDUIT_SYNC_MEDIA_PATH` + `file_meta`), as specced. U4 should delete the
    `budget_unsupported` early return, fill `total_bytes`, add `size`/`sha256`, and
    extend the version formula only via its own spec text (invariant 34's warning).
  - The manifest builds the full member list even for a `since_version` hit. For a
    large playlist whose version is unchanged the work is DB-side only (membership
    read + hash) and MA-side is zero, so it is cheap today; but it is per-request
    full membership evaluation, and a smart playlist re-runs its compiler query every
    poll. Worth a note for U6's journey test (and for the human's live checklist) if
    polling clients prove chatty — not a defect at this unit's scale.
  - `app/sync/manifest.py` imports `_cache_put` (a private name) from
    `app.subsonic.media_api` to keep the shared-cache discipline. Both are same-app
    modules and the import is documented, but a future refactor of `media_api`'s
    caches should either promote that helper to a shared internal module or move the
    cache itself there — at which point this unit's line changes with it. Not
    pre-empted here: doing so would touch the redirect surface, outside this scope.
  - The unit spec's frontmatter still says `status: pending`; syncing it to
    `completed` is the human's post-merge step (`.ai-dlc/` is off-limits to builders).
