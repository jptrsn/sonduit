# Unit 05 (sync-file-redirect) — report

UNIT 05 (sync-file-redirect): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of `.ai-dlc/local-file-sync/unit-05-sync-file-redirect.md`
    (as amended for the 2026-11-30 ratification on develop at `ff12154`):
    `GET /api/sync/file/{track_id}` in `app/sync/api.py` calling
    `authenticate_sync` FIRST (invariant 25/33); `track_id` parsing as an int or
    answering the 404 `track_not_found` (the path param carries no 422 story, and
    the non-int arm is byte-identical to the absent-row arm); the row read through
    `app/db.repositories.get_track_by_id` (global) and membership through exactly
    ONE new `app/db` function, `track_in_user_playlists(db, user_id, track_id) ->
    bool` — an indexed static probe (`playlist_items JOIN playlists ON p.id =
    pi.playlist_id WHERE p.user_id = ? AND pi.track_id = ?`) short-circuited on
    hit, the unit-01 compiler consulted only on miss; no membership ⇒ bare 403
    `sync_unreachable` answered BEFORE any MA call, its nobody-owns and
    only-others-own sub-arms byte-identical; then `ma.get_item_by_uri` → U1
    `eligible(item)`; not-eligible ⇒ 404 `file_not_syncable` whose `detail` is
    the MANIFEST's reason (ONE source: `member_reason`), eligible ⇒ the signed leg
    extracted verbatim into `app/ha/media_signing.py` — `_ITEM_CACHE`,
    `_SIGNED_CACHE`, `_cache_put`, `_signed_url` moved with byte-identical
    semantics (bounded 256, signed TTL 3600, success-only) — with
    `signed_media_url(request, item_dict) -> str | None` as the sync route's
    adapter (every failure arm → None → bare 503 `ha_unreachable`), and
    `media_api` RE-IMPORTING the four raising names (its diff is import lines
    only, its body unchanged, `test_subsonic_media.py` UNMODIFIED); 302 carrying
    HA's signed URL verbatim with no body and no header beyond Starlette's own;
    every branch writing ZERO rows.
  Did you run it:        YES
  What you observed: every arm driven through `TestClient` against a real temp-file
    SQLite DB, `MockMA` for the item surface and `MockHAServer` on a dedicated
    event-loop thread for the listener seam (the `test_subsonic_media.py`
    precedent — the resolve reply must not be starved by the blocking
    `client.get`). The 302's `Location` asserted `== HA_SIGNED_URL` byte-equal and
    the frame's `media_content_id` `== "media-source://media_source/local/Music/
    daft-punk/one.flac"`; the invariant-9 literal asserted by scanning the
    `Location` for `token`/`api_key`/`apikey`/`authorization`/`sonduit`/
    `x-remote-user` and asserting exactly one `?`; the call budgets counted from
    `MockMA.requests` and `MockHAServer.received`; the zero-write claim checked by
    dumping ALL FIVE tables (`tracks`, `playlists`, `playlist_items`,
    `user_ratings`, `file_sync_meta`) before and after eight request arms; the
    404-arm and 403-arm byte-equality asserted as set cardinality over the raw
    response bytes; each non-eligible arm's `detail` asserted AGAINST THE MANIFEST
    ROUTE's own `reason` for the same member, not a copied literal. Twenty-seven
    valid source mutations each turned a named subset red and nothing else
    (verbatim under OBSERVED); one of them — accepting an empty signed `url` —
    survived the first pass, so a test was added and it was re-killed. `cd backend && uv run pytest -q` → **1488 passed** (38 of them new, in
    `tests/test_sync_file_redirect.py`), ruff check and format clean. The base at `origin/develop` (`ff12154`) carries exactly ONE red
    test — the TTL-0 pin `b09cbff` retargeted onto the module this unit creates —
    and this branch turns it green: `1 failed, 1449 passed` → `1488 passed`, which
    reconciles as 1449 + 1 + 38 new. Nothing the unit owns is unobservable from the
    test environment, so COMPLETE; container/live HA-MA smoke is under NOT VERIFIED
    per the tests-only device policy.

STEPS (the unit's four build steps, in order)
  - Step 1 — extraction. `app/ha/media_signing.py` created by MOVING
    `_ITEM_CACHE`, `_SIGNED_CACHE`, `_cache_put`, `_signed_url` (plus the
    constants the moved bodies read: `_REPO_URL`, `_NOT_CONNECTED`,
    `_MEDIA_URL_PREFIX`, `_MEDIA_SOURCE_PREFIX`, `_RESOLVE_MEDIA_TYPE`)
    character-for-character out of `app/subsonic/media_api.py`, and adding the
    new `signed_media_url` adapter below them. `media_api` re-imports the seven
    names; its body is untouched (the diff is the import block plus the deletion
    of the moved block).
    MUTATION OBSERVATION (the spec's named check): with `test_subsonic_media.py`
    UNMODIFIED, breaking the TTL line
    (`_SIGNED_URL_TTL_SECONDS = 3600.0` → `0.0`) fails TWO pins in the frozen
    file — `test_caches_collapse_repeat_calls_to_one_ma_and_one_resolve` and
    `test_stream_transcoding_params_are_accepted_and_ignored` —
    `2 failed, 37 passed in 2.27s`, both at the `_resolve_frames` count assertion
    (`tests/test_subsonic_media.py:802`). Restored: `39 passed in 2.18s`.
    The frozen file needed ZERO edits to its assertions, and the TTL-0 pin
    already targets `app.ha.media_signing` (retargeted on develop at `b09cbff`).
  - Step 2 — `tests/test_sync_file_redirect.py` over the harness above: eligible
    member (static playlist, owner's own) → 302, `Location` byte-equal MockHA's
    signed URL, exactly one `music/item_by_uri` + one `media_source/resolve_media`;
    the cached second request issuing NEITHER; the Subsonic `stream` redirect
    signing first and the sync route then answering from the same `_SIGNED_CACHE`
    at one resolve frame total (the extraction's payoff, asserted across both
    surfaces); row-not-found (and every un-parsable param) vs no-membership
    distinguishable as 404 vs 403; cross-user 403; the four classifier arms with
    the manifest's own reason.
  - Step 3 — failure arms: `app.state.ha_listener = None` → 503 `ha_unreachable`;
    MockHA answering `success: false` (the listener raising `HACommandError`) → the
    same 503 bytes, nothing cached; a raw non-`HACommandError` raise inside
    `call` → the same 503 and no 500; malformed MockHA SUCCESS (no `url`; `url`
    `""`; `url` carrying CRLF) → the same 503. All three HA arms asserted
    byte-identical to one another.
  - Step 4 — byte-identity: the five-table dump identical across a successful
    redirect and every failure arm (invariant 2, `file_sync_meta` included);
    duality pins bare / `X-Ingress-Path` / prefixed for the 302, 401, 403 and 404
    arms and the 503; unauthenticated → 401 with the U2 body byte-for-byte; a
    foreign prefix still 404.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - GET `/api/sync/file/{id}` for a member of the requester's own static playlist,
    `SONDUIT_MA_LOCAL_PATH=/media`, MockHA connected → `302`, `response.content ==
    b""`, `headers["location"] == "http://ha.local/local/Music/daft-punk/one.flac?
    signature=abc123"` byte-equal, and the header set exactly
    `{content-length, location}` — Starlette composed nothing else.
  - Read the frames MockHA actually received → exactly one
    `{"type": "media_source/resolve_media",
    "media_content_id": "media-source://media_source/local/Music/daft-punk/one.flac",
    "id": <int>}` — the composed content id, asserted key-by-key with `id`
    excluded, so the derivation (not just the shape) is pinned.
  - Read the MA commands → exactly one `music/item_by_uri` with
    `args == {"uri": "local--1://track/f-1"}`, i.e. the URI composed from the
    `tracks` row (`provider`/`provider_item_id`), not from MA's item.
  - Scanned the `Location` for `token`, `api_key`, `apikey`, `authorization`,
    `sonduit`, `x-remote-user` → none present; `location.count("?") == 1` → the
    only query is HA's own signature. Invariant 9's literal, asserted rather than
    assumed.
  - Repeated the same request inside the window → the same `Location` returned, and
    `MockMA.requests` and `MockHAServer.received` both still held ONE entry → the
    second request touched neither backend.
  - Drove `/rest/stream` for the same track FIRST, then the sync route → two
    byte-equal `Location`s and still only ONE resolve frame and ONE item call
    across both surfaces. Then the static check
    `media_api._ITEM_CACHE is media_signing._ITEM_CACHE` (and the same for
    `_SIGNED_CACHE`, `_cache_put`, `_signed_url`) → all four are identity-equal,
    so `media_api` re-imports rather than copies; after a sync request the URI is
    present in `media_api._ITEM_CACHE` — the write is visible under both names.
  - GET with `SONDUIT_MA_LOCAL_PATH` UNSET → `404
    {"error":{"type":"file_not_syncable","detail":"not_local_file"}}` and ZERO
    resolve frames; then setting the root → `302`. The root, not the item, is the
    cause — measured rather than inferred.
  - GET the mapping-less (Spotify) member → 404 `detail: not_local_file`; the
    `filesystem_local` member under a `/share` root → 404 `detail:
    not_media_served`; the member whose URI MockMA does not know → 404 `detail:
    file_missing`. For each, called GET `/api/sync/manifest` for the same playlist
    in the same state and asserted the sync `detail` equals the manifest member's
    own `(sync, reason)` → `(False, <same token>)`. ONE classifier, asserted against
    the classifier.
  - Registered a `filesystem_local` mapping that IS `/media`-served but
    `available: false` → `404 {"error":{"type":"file_not_syncable"}}` with NO
    `detail` key, and the manifest answering `(False, None)` for the same member —
    the frozen contract names no token for that arm, and none was invented.
  - GET for a row the requester holds in NO playlist → `403
    {"error":{"type":"sync_unreachable"}}` (bare) with `MockMA.requests == []` and
    zero resolve frames → the 403 really precedes the MA call, so a probe cannot
    learn whether MA knows the item.
  - Owned by USER_A only: USER_A → 302 (control), USER_B → 403 with content exactly
    `b'{"error":{"type":"sync_unreachable"}}'`. Then the two sub-arms side by side —
    a row in nobody's playlist vs a row only in USER_B's playlist, both probed as
    USER_A → `a.status_code == b.status_code == 403` and `a.content == b.content` →
    the membership bit cannot be used to ask who holds a track.
  - Sent `X-Remote-User-Id: <the owner's id>` on USER_B's credential → still 403 →
    identity is the credential row (invariant 33 generalized to this route).
  - Indexed two tracks matching a smart rule (artist contains "Nova"), one matching
    no rule → the two rule-matching members 302 (the static probe misses; the
    unit-01 compiler answers), the non-matching row 403. Then a smart playlist with
    `sort: title asc, limit: 1` → only the top-ranked track 302s and the runner-up
    is the bare 403 → membership is byte-for-byte `get_items`' answer, LIMIT and
    sort included, because the probe asks the frozen compiler instead of
    re-deriving the rule.
  - Pinned the probe's internal ORDER by making it explode: a smart playlist whose
    `rules_json` is corrupt + the track in a static playlist +
    `monkeypatch.setattr(app.playlists.rules, "compile_items", raise)` → still 302,
    so a static hit never reaches the compiler. And the same corrupt rule set with
    NO static hit → 403, not a 500 → a rule that no longer validates is not a
    source of membership.
  - Eight un-parsable / absent path params (`999999`, `abc`, `-1`, `1.5`, `tr-1`,
    `0x10`, `9`×19, `" "`) → eight 404s with `error.type == track_not_found` and
    `len(set(bodies)) == 1` → byte-identical to each other; `MockMA.requests == []`
    → not one MA command across all eight probes.
  - Three HA arms measured separately — listener absent / MockHA `success: false` /
    MockHA SUCCESS with no `url` — → all three `503` and `len(set(bodies)) == 1`
    with `bodies[0] == b'{"error":{"type":"ha_unreachable"}}'`; a repeated request
    under the failing listener issued a SECOND resolve frame and
    `media_signing._SIGNED_CACHE == {}` → a failed signature is never cached.
  - Replaced the listener with a double raising `RuntimeError` inside `call` (a raw
    send-window failure, not `HACommandError`) with
    `raise_server_exceptions = False` → `503` with the `ha_unreachable` body → no
    500 escapes.
  - MockHA SUCCESS with `url: ""` and with `url: "http://ha.local/x\r\nX-Evil: 1"` →
    both 503, `_SIGNED_CACHE` empty, and no `X-Evil` in the response headers → the
    falsy and control-character arms of the malformed guard are both live (the
    empty arm was a real gap: it survived the first mutation pass and was pinned
    before this was called done).
  - `mock.fail = "http500"` then `"connect"` → 502/503 with
    `error.type` `ma_error` then `ma_unavailable` (the app-wide MA handler), never a
    500 and never `ha_unreachable`, with exactly one `music/item_by_uri` per arm →
    the MA attempt really happened and HA is not blamed for it.
  - Dumped all five tables before and after eight arms (302, cross-user 403,
    unowned 403, two classifier 404s, absent-row 404, un-parsable 404, unauth 401)
    → the dump compared equal → zero rows written on every branch, `file_sync_meta`
    included.
  - No credential / a wrong 40-hex key / malformed Basic → three 401s with the U2
    body byte-for-byte; the same path then answering 302 once a listener exists →
    the gate speaks rather than casting a 404 shadow. Unauthenticated with a
    GARBAGE param → 401, not 404 → the gate really runs before the param check.
  - Duality: each of the 302/401/403/404 arms fetched bare, bare with
    `X-Ingress-Path`, and prefixed with `X-Ingress-Path` → status and bytes equal
    across all three; the 503 arm equal bare vs prefixed; `/api/other/api/sync/
    file/{id}` → 404 → the middleware stayed segment-aware.
  - TTL semantics pinned FROM THE SYNC ROUTE (`monkeypatch.setattr(media_signing,
    "_SIGNED_URL_TTL_SECONDS", 0.0)`): two requests → two resolve frames, still ONE
    `music/item_by_uri` → the signed entry expired while the shared item entry held.
  - Adapter contract driven directly (no HTTP): `signed_media_url` returned `None`
    for no listener (with ZERO listener calls — eligibility gates the listener), for
    a listener raising, for SUCCESS with no `url`, and for a non-eligible item;
    returned MockHA's URL for the eligible item and cached it under
    `[item["uri"]]` — the same key `media_api` writes, which is why the two
    surfaces' entries are one. Malformed inputs (`None`, a `str`, `provider_mappings`
    as a string) → `None`, never a raise → malformed MA JSON cannot become a 500.
  - MUTATION EVIDENCE (28 valid mutations; every one killed, none survived — 27 at the
    original head, plus the round-1 `int()`-cap guard recorded under
    REVIEW ROUND 1 below). Against
    `tests/test_sync_file_redirect.py`: adapter cache key → content id (breaks the
    sharing with `media_api`); membership gate deleted; the `None` item cached (MA
    recovery could never heal); 403 gained a cause-leaking `detail`; signed TTL → 0;
    `eligible()` skipped in the adapter (HA asked for non-members); 503 gained a
    `detail`; `Location` appended with a sonduit param; `authenticate_sync` deleted;
    `reason` hardcoded instead of `member_reason`; eviction keeping the newest
    instead of the first-inserted; expiry check bypassed; the no-listener raise
    swapped to the MA message; malformed success cached; bound 256 → 257; listener
    failure swallowed to `""`; wrong resolve command type; content-id prefix
    shortened; empty `url` accepted. Against the app/db probe: owner filter dropped
    from the static join; the smart leg skipped (both `return False` before it and an
    empty loop); the smart leg's owner filter dropped; the compiled membership
    dropped from the smart probe (always true); the corrupt-rule `except` narrowed
    so it re-raises; the static probe forced to miss; `return False` → `return True`.
  - Gate runs and their verbatim tails are under GATES; the frozen file's own 39
    tests pass with the file untouched (`git diff --name-only --
    backend/tests/test_subsonic_media.py` → empty).

NOT VERIFIED — implemented but not exercised, and why
  - Real Home Assistant and real Music Assistant: no container build, no
    `docker compose up`, no live HA `media_source/resolve_media`, no real MA
    `music/item_by_uri`. Tests-only device policy (2026-10-12) — this is human
    work in this repo, not BLOCKED: no criterion of this unit is the live check
    itself. What that leaves unproven is HA's signature semantics (whether the URL
    we carry is in fact the one that authorizes the `FileResponse`) and MA's real
    `provider_mappings` shape beyond what `ma_fixtures` mirrors.
  - Whether the client's follow-up GET on the `Location` streams and resumes. Out
    of scope by design (invariant 9: the bytes path is HA's, fact 6's Range-capable
    `FileResponse`); sonduit never sees that request, so it cannot be observed from
    this side.
  - The signed URL's real-world expiry boundary (3600 s vs HA's
    `CONTENT_AUTH_EXPIRY_TIME` of 24 h). The 3600 constant is pinned, and the
    TTL-0 path is exercised, but nothing observed a real 3600 s elapse.
  - Cache pressure at the 256 bound through the SYNC route. The eviction rule is
    pinned directly against `_cache_put` (257 puts → 256 entries, first-inserted
    gone) and the bound is asserted equal through both module names, but no test
    drove 257 distinct tracks through the route itself.
  - Concurrent requests against one shared `_SIGNED_CACHE` (two clients resolving
    the same cold item at once). Both surfaces run on one event loop and the
    check-then-await window is benign (a duplicate resolve at worst), but no test
    forced the interleaving.
  - The `X-Ingress-Path` duality claim for the 503 arm under a real proxy rewrite
    (only the middleware's own segment behaviour is exercised).

DEVIATIONS — anything not done as the unit specified
  - `backend/tests/test_sync_manifest.py::test_router_exposes_both_sync_routes` and
    `backend/tests/test_sync_auth.py::test_router_carries_the_frozen_prefix_and_tag`
    both assert the sync router's route SET exhaustively, so a third route fails
    them by construction. Each was extended by exactly one set element —
    `/api/sync/file/{track_id}` — and nothing else in either test changed. This
    follows the repo's own established practice for this exact pair: unit-03 made
    the same one-element extension to unit-02's pin ("this is the extend-only
    update (the probe stays, the manifest joins it)"), and unit-02's comment
    anticipates it ("the U3-U6 route modules attach to this router later"). The
    unit's Scope names `test_subsonic_media.py` as the file that must be
    UNMODIFIED; this file is untouched, and its 39 tests pass unedited. Declaring
    it here per the protocol's "adjusting a test to match the code is a DEVIATION".
  - `media_api`'s import block re-imports SEVEN names, not the four the contract
    names. The four raising names are exactly as specified; `_CACHE_MAX_ENTRIES`,
    `_media_content_id` and `_REPO_URL` accompany them because the UNCHANGED bodies
    below read them (and the frozen tests read `media_api._CACHE_MAX_ENTRIES`).
    Importing the four and leaving the other three behind would have meant either
    duplicating constants across the two modules (two values that can drift — the
    exact failure the extraction exists to prevent) or editing the bodies (forbidden:
    "its body is unchanged"). The diff is still import lines only. Two `noqa: F401`
    marks carry the reason at the two names with no local call site.
  - The adapter keys `_SIGNED_CACHE` by the item's own `uri` (falling back to the
    composed content id when MA serialized none), not by the composed content id
    alone. The contract fixes the signature at `(request, item_dict)`, so the URI is
    read from the item; keying by content id alone would not share with what
    `media_api` stores under the row-composed URI, and the unit's stated purpose for
    the shared cache is one resolve per item across BOTH surfaces. Pinned by
    `test_signed_entry_is_shared_with_the_subsonic_redirect` (one resolve frame for
    two surfaces) and by the adapter test asserting `list(_SIGNED_CACHE) ==
    [item["uri"]]`. A constant key would hand one item's signature to every other
    item, which is why the fallback is the content id and not `""`.
  - The route reads the scan root once per request (`ma_local_scan_root(os.environ)`)
    and the adapter resolves it again inside its own `eligible()` call, because the
    frozen adapter signature `(request, item_dict)` gives it no way to accept one.
    Two reads of the same environment value in one request; `manifest.py`'s
    established "resolved once per request" discipline is honoured for the route's
    own classifier call.
  - `member_reason` is called with `file_mapping(item, scan_root)` computed in the
    route (the manifest's own call shape), so the route reads `file_mapping` in
    addition to `eligible`. Both come from `app/sync/eligibility.py` — no second
    classifier — and the invariant-32 AST pin on `eligibility.py` (never reads a
    mapping's `url` field) still passes.

GATES
  `cd backend && uv run pytest -q` (final, after every edit in this unit):
    1488 passed in 173.99s (0:02:53)   # review round 1 head; was 1486 before the two
    # round-1 pins (test_an_oversized_digit_string_is_the_same_404_not_a_500 and
    # test_mapped_mode_diverges_from_the_manifest_and_the_docstring_says_so)
    (run here as `.venv/bin/python -m pytest -q -p no:warnings`; the suppressed
    warning is the pre-existing `StarletteDeprecationWarning: Using httpx with
    starlette.testclient is deprecated` from `fastapi/testclient.py`, present on the
    untouched baseline too — with it enabled the tail reads
    "1488 passed, 1 warning")
    Baseline measured in a separate `git worktree` at `origin/develop`
    (`ff12154`, the head this branch started from), working tree untouched by this
    unit's edits:
    `1 failed, 1449 passed in 164.72s (0:02:44)`
    The one failure is the ratified visible gate:
    `tests/test_subsonic_media.py::test_signed_cache_expiry_re_resolves_without_re_querying_ma`
    — `ModuleNotFoundError: No module named 'app.ha.media_signing'`, because
    `b09cbff` retargeted that pin's monkeypatch onto the module THIS unit creates.
    It is green here, so the inherited count reconciles exactly rather than by
    assumption: 1449 inherited green + 1 inherited red-now-green + 38 new = 1488,
    with zero inherited tests modified except the two extend-only route-set pins
    declared under DEVIATIONS.
  `cd backend && uv run pytest -q tests/test_sync_file_redirect.py`:
    38 passed in 3.01s
  `cd backend && uv run pytest -q tests/test_subsonic_media.py` (the FROZEN file,
    unmodified — the extraction pin):
    39 passed in 2.33s
    and its `git diff --name-only` is empty.
  `cd backend && uv run pytest -q tests/test_subsonic_media.py` with the TTL line
    broken (`_SIGNED_URL_TTL_SECONDS = 3600.0` → `0.0`) — the spec's named mutation
    observation, Step 1:
    2 failed, 37 passed in 2.27s
    (test_caches_collapse_repeat_calls_to_one_ma_and_one_resolve,
    test_stream_transcoding_params_are_accepted_and_ignored — both at the
    `_resolve_frames` count assertion, tests/test_subsonic_media.py:802)
  `cd backend && uv run ruff check .`:
    All checks passed!
  `cd backend && uv run ruff format --check .`:
    123 files already formatted
  Frontend quartet: NOT applicable — the unit's Discipline is `backend`
    (`workflow: default`, `discipline: backend`), no `frontend/` file changed, and
    no surface the SPA consumes changed. The route joins the existing `/api/sync`
    router — a sync-client prefix outside the SPA's API set — and `app/main.py`, the
    Ingress middleware, static serving and every existing route are untouched; the
    route-table and duality OBSERVED entries confirm the existing routes' behaviour
    is unchanged. (The one shared-behaviour risk worth naming: `media_api`'s signed
    leg moved modules, and it is exercised by 39 frozen tests run UNMODIFIED.)
  `python3 scripts/check_contract_consistency.py --unit
    .ai-dlc/local-file-sync/unit-05-sync-file-redirect.md` (the contract-drift gate,
    run BEFORE implementing, per sonduit-issue-to-pr):
    WARN A corroboration: `bridge_disabled` names a response/shape field but occurs in
    exactly one file (.ai-dlc/ha-media-player-bridge/intent.md) while sitting beside a
    corroborated sibling sharing its stem -- check it against the sibling fields
    declared in the same shape, or drop it
    PASS: 1 contract-consistency finding(s) across 57 spec documents
    Resolved before coding, not ticked off: the single finding belongs to another
    intent (`ha-media-player-bridge`), names no unit-05 field, and predates this
    branch — nothing in this unit's contract, wire shape or code touches it. Raised in
    the PR body under FINDINGS (not fixed) instead of being fixed here (`.ai-dlc/` is a
    maintainer-owned file and this unit's Scope excludes docs). No unit-05 field is
    named in exactly one file, and no frozen surface is extended in prose only — the
    surfaces this unit extends are covered by the new invariant 35 (see below).
  B2 tripwire
    (`tests/test_ma_queue_client.py::test_b2_tripwire_mockma_has_no_stream_url_command`):
    green inside the full-suite run above — this unit adds no stream-URL command to
    MockMA and reintroduces no per-item full-track stream-URL assumption (invariant
    18). The redirect carries HA's URL; sonduit still never resolves a playable
    stream itself.

UNKNOWN — behaviour you could not explain
  - None outstanding. Two findings during development were explained rather than
    worked around: (a) the sync route initially appeared to skip the smart
    playlist's `limit`, which turned out to be the earlier `get_or_insert_track`
    calls reusing the SAME rows by `(provider, provider_item_id)`, so the second
    probe asked about a track that legitimately was in the top-1 — the isolated
    reproduction pinned `limit` bounding membership correctly; (b) an early
    `_item_calls` assertion compared `{"uri": ...}` against MockMA's envelope
    (`message_id`/`command`/`args`), which is why the assertion reads
    `call["args"]`.

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - The `track_id` parse is digits-only, non-negative, and bounded by the SQLite
    INTEGER ceiling. The contract says only "must parse as int (else 404)". Digits
    only is the narrowest reading that still accepts `07`; the ceiling comes from
    `app.subsonic.ids.MAX_SQLITE_INT` — the repo's documented carried-(d) rule that
    every id site bounds BEFORE binding, because an over-ceiling value would raise
    `OverflowError` at the bind and surface as the 500 the unit forbids. Reusing the
    existing constant rather than restating `2**63 - 1` keeps one bound in the tree.
  - The two absent arms are byte-identical by sharing ONE detail string
    (`_TRACK_NOT_FOUND`), so they cannot drift; the unit requires byte-equality and
    says nothing about the wording.
  - `sync_unreachable` and `ha_unreachable` are emitted BARE (no `detail`), matching
    the merged `budget_unsupported` precedent. Only `file_not_syncable` is specified
    with a `detail`; giving the other two one would either assert a single cause for
    the three-way HA fold or leak which internal arm refused.
  - MA being unreachable is NOT mapped inside the route. The contract lists no MA
    arm for this route, and the app-wide MA handler already renders the structured
    off-envelope 502/503 (invariant 23 forbids a new handler for it). Pinned rather
    than assumed: `test_ma_down_is_a_structured_off_envelope_body_never_a_500`.
  - The 404-vs-403 split discloses presence in the shared `tracks` catalog, which
    every authenticated Subsonic user can already enumerate; the gated quantity is
    the FILE. The unit's "no-existence-leak preserved between 404 arms" is read as
    the byte-equality of the two 404 arms (asserted) plus the byte-equality of the
    two 403 sub-arms (asserted), which is what makes the membership bit unqueryable.
  - The smart leg treats a stored `rules_json` that no longer validates as no
    membership rather than raising: a rules-schema change must not turn every
    download into a 500, and inventing membership from unreadable rules would be
    worse than declining. Pinned by `test_corrupt_smart_rules_are_not_a_500`.
  - Membership uses `request.state.sync_user_id` (the credential row), never a
    header — invariant 33 applied to this route exactly as `ping` and `manifest`
    do. Pinned by the spoofed-header test.
  - `app/sync/file_meta.py` gained nothing (the contract says so explicitly) and the
    one `app/db` change is `track_in_user_playlists` plus the `import json` its
    rule-decode needs; `get_track_by_id` already existed. No schema or index change:
    the probe rides the existing `playlist_items` PRIMARY KEY and
    `idx_playlists_user`.

FINDINGS (not fixed)
  - **Mapped mode: the file route can 302 a member the manifest reports
    `sync: false / file_missing`.** In D4 mode `build_manifest` gives the disk the
    last word (`app/sync/manifest.py`'s `if sync and mapped` arm): a member MA still
    lists whose file has left the share is demoted to `sync: false, reason:
    file_missing`. This route's frozen arm stops at `ma.get_item_by_uri` → U1
    `eligible(item)` and never calls `file_meta`, so the same member redirects to
    HA's signed URL. Observed on this head with `SONDUIT_MA_LOCAL_PATH=/media` and
    `SONDUIT_SYNC_MEDIA_PATH=<real empty dir>`: the manifest answers
    `{track_id: 1, sync: false, reason: file_missing}` while `GET /api/sync/file/1`
    answers 302 with the signed `location`. Filed as finding 2 of review round 1.

    Deliberately NOT fixed here, for three reasons. (1) The frozen route arm names
    only `eligible()`; the disk gate is U4's, and this unit's Scope says
    `app/sync/file_meta.py` gains nothing — importing it would be scope creep onto a
    frozen surface and would put U4's write-through cache (`file_sync_meta`, the
    table invariant 17 owns) on a route whose completion criterion is zero rows
    written per request. (2) The divergence is invisible to the intended client: a
    sync client that filters on `sync: true` before fetching never requests such a
    member. (3) It has an observable cost either way, so it is a product decision,
    not a bug fix — the reviewer's own judgment finding asked for the claim to be
    corrected rather than the behaviour gated.

    Resolved as the reviewer's option (a): the route docstring no longer claims
    cross-surface equivalence, and the asymmetry is pinned AS IT BEHAVES by
    `test_mapped_mode_diverges_from_the_manifest_and_the_docstring_says_so`, which
    asserts the manifest's `file_missing` demotion and the route's 302 in one test so
    a future session cannot quietly ship the stronger claim. For the maintainer who
    owns `invariants.md`/the spec, in the same queue as U3's two carried items:
    either the spec grows a disk gate for U5 (and `file_meta` becomes a declared
    dependency of this route, with its write path re-examined) or the sync client
    contract documents that `sync: true` from the manifest is the only gate.
  - Carried from U3, unchanged by this unit: the `available: false` member that IS
    `/media`-served has no reason token, so its 404 is token-less `file_not_syncable`
    and the manifest reports `reason: null` for the same member. No fourth value
    invented here; both arms are asserted against each other.

INVARIANTS — `.agent/invariants.md` appended, per AGENTS.md's "anything a future
session must not undo"
  - New **35** (+ its index row): the signed-URL leg has ONE implementation and ONE
    pair of caches in `app/ha/media_signing.py`, shared by IDENTITY (re-import, never
    copy) by the Subsonic redirect and the sync file route, keyed by the row-composed
    item URI on both surfaces; every HA failure arm folds to one observable per
    surface; no surface composes a URL or a query. WHY: a second copy or a second
    cache compiles clean, passes every non-identity gate, and fails as doubled
    `resolve_media`/`item_by_uri` load on the operator's Home Assistant — the failure
    is invisible per-surface, so identity and the cross-surface call-count pins are
    load-bearing. Also records that `media_api` must not import `signed_media_url`
    (its frozen tests pin the raising shape) and why the three HA arms stay folded.
    Flagged in the PR body so the reviewer sees the addition.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - None raised by this unit. B2 stays open upstream (MA 2.10.x has no stream-URL
    command) and its tripwire is green; this unit is the B3 disposition's consumer —
    it gates on the U1 classifier over `provider_mappings` and never on a top-level
    item `url`, so it does not reintroduce B3's defect (B3 is closed on the
    declared-root option; the `/media`-served check is `is_ha_served` via
    `member_reason`, and the `not_media_served` arm is exercised against a `/share`
    root).
  - One human stop remains, as it has for every unit in this intent: the live
    HA/MA smoke (NOT VERIFIED above) is host-tool work the tests-only device policy
    assigns to a maintainer. Nothing here is BLOCKED on it.

REVIEW ROUND 1 (PR #64, head b0ba21f → this head) — findings and dispositions
  One independent review (COMMENTED) raised 2 major, filed as inline comments on
  `app/sync/api.py`. Both were reproduced on this head before acting; neither was
  declined.

  - F1 (major, fact) `sync/api.py:247` — `_parse_track_id` escaped as a **500** for a
    digits-only `track_id` past `int()`'s ~4300-digit cap: `_TRACK_ID_DIGITS` accepts
    any run of ASCII digits and the over-ceiling comparison ran AFTER the conversion,
    so `int(raw)` raised `ValueError` first. That violates this unit's own completion
    criterion ("every failure branch structured-body, never a 500") and the
    parser's own docstring. Reproduced exactly as reported (4300 digits → 404, 4301 →
    500, 9000 → 500; traceback ends at `parsed = int(raw)`), and reproduced again as
    a red test before the fix. Fixed with the guard this repo already carries three
    times for this exact hazard — `parse_song_id`, `_parse_playlist_id` and
    `_resolve_removals`, the carried-(d) rule in `app/subsonic/ids.py`: the parser
    reused that discipline's `MAX_SQLITE_INT` half and not its `int()`-cap half.
    Pinned by `test_an_oversized_digit_string_is_the_same_404_not_a_500`, which probes
    0/7/999999/19-digit/4300/4301/20000-digit params and asserts `len(set(bodies)) == 1`
    over the RAW BYTES — the cardinality pin the reviewer correctly identified as the
    thing that makes an escaping-exception arm impossible rather than merely unlikely.
    Mutation-checked: deleting the `except ValueError` arm turns that one test red
    (4301 digits → 500) and nothing else. Blast radius is credential-gated, so this is
    a frozen-criterion violation, not a security finding — as filed.
  - F2 (major, judgment) `sync/api.py:268` — the route docstring asserted the file
    route "serves exactly what the manifest marks `sync: true`". In D4 mapped mode
    that equivalence does not hold: the manifest's disk arm demotes a member to
    `sync: false / file_missing` while this route, whose frozen arm stops at
    `eligible()`, still 302s it. Reproduced (see FINDINGS above). Fixed as the
    reviewer's option (a) — narrow the claim, record the divergence — because option
    (b) would have been a spec question the reviewer's own analysis already answers:
    adding a disk gate here is scope creep onto a frozen surface. The docstring now
    states what the code guarantees (row + membership + U1 `eligible()`), names the
    mapped-mode asymmetry and why it is deliberate, and points at the pinning test.
  - Items the reviewer explicitly checked and did NOT file (the seven re-imports,
    the item-URI signed-cache key and its fallback, `track_in_user_playlists`'s
    owner-scoped static probe) are recorded here so the next reader knows they were
    examined independently and not merely asserted by the PR.
