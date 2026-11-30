# Unit 04 (file-meta) — report

UNIT 04 (file-meta): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of `.ai-dlc/local-file-sync/unit-04-file-meta.md`
    as settled by the maintainer's Decisions comment on #42 — the option
    `SONDUIT_SYNC_MEDIA_PATH` (+ `schema: str`, read ONCE by `create_app`) switching
    on the disk half of D3's manifest; `MIGRATIONS` version 6 creating
    `file_sync_meta(track_id PK REFERENCES tracks(id) ON DELETE CASCADE, path, size,
    mtime, sha256 NULL, updated_at)` with base STATEMENTS untouched (R7);
    `app/db/file_sync.py` (`get_meta`, `put_meta` in one `BEGIN IMMEDIATE`
    transaction, `updated_at` from `now_utc()`); `app/sync/file_meta.py`
    (`FileMetaResult`, `resolve_disk_path` confining to `realpath(media_root)`,
    `stat_and_hash` streaming 64 KiB blocks, `file_meta` → None for
    missing / escapes-the-map / not-a-file); manifest items gaining `size`,
    `sha256`, `selected` and `mtime_disk` only-on-divergence, the envelope gaining
    `total_bytes` (Σ over `sync: true`) and `selected_bytes` (Σ over the budget
    prefix), `max_bytes` becoming a real position-order prefix (option empty ⇒ the
    U3 400 `budget_unsupported` still), and `version` extending to the five-term
    record `track_id|path_token|mtime|size|sha256` that is NOT a function of
    `max_bytes` (invariant 34 as amended on develop `dbf49bc`).
  Did you run it:        YES
  What you observed: every arm driven through `TestClient` over a real temp-file
    SQLite DB with `MockMA` and a real temp-dir media share (regular files,
    directories, symlink-out, dangling symlink, `..`-out, absolute-target-out).
    Digests asserted equal to `hashlib.sha256(bytes).hexdigest()` computed in the
    test; hashlib calls counted by swapping the `hashlib` NAME inside
    `app/sync/file_meta` (so the credential gate's own hashing is untouched); MA
    calls counted from `MockMA.requests`; the write-claim checked by dumping every
    table except `file_sync_meta` before and after ten request arms. Six source
    mutations each turned a NAMED subset red and nothing else (verbatim under
    OBSERVED). `cd backend && uv run pytest -q` → **1440 passed, 1 warning**
    (1383 inherited green + 57 new in `tests/test_sync_file_meta.py`), ruff check
    and format clean. Nothing the unit owns is unobservable from the test
    environment, so COMPLETE; container/live checks are under NOT VERIFIED per the
    tests-only device policy.

STEPS (the unit's four build steps, in order)
  - Step 1 `tests/test_sync_file_meta.py` written FIRST over the temp-dir share →
    red at collection: `ModuleNotFoundError: No module named 'app.sync.file_meta'`
    (reproduced by moving `app/sync/file_meta.py` and `app/db/file_sync.py` out of
    the tree and re-running the file). Confinement fixtures built as the spec
    names them: symlink-out, `../`-out, absolute-target-out, plus a sibling-prefix
    control (`…/mediasecret` next to the map) and a two-claim control (an in-map
    file that DOES resolve/hash) so a `None`/zero-count assertion can't pass
    because the harness is blind.
  - Step 2 stat/hash/cache → `app/sync/file_meta.py` + `app/db/file_sync.py` +
    schema v6 → the digest/size/row pins went green, and the cache pin drove a
    real fix found by my own test: `os.stat` SUCCEEDS on a directory and a FIFO,
    so the first draft constructed a hash object before `open()` failed (and would
    block forever on a FIFO). `stat_and_hash` now rejects a non-regular
    `st_mode` with `IsADirectoryError` BEFORE any hash or open (the pin:
    `test_file_meta_none_for_a_missing_file_and_for_a_directory` asserts
    `hashes.calls == 0` across vanished / dangling-symlink / directory).
  - Step 3 budget → `manifest._apply_budget` + the route's gate → the position
    prefix pins went green (100/200/300: budget 0 → none; 100 → one; 250 → 1+2;
    300 → 1+2 with `selected_bytes` 300; 10 000 → all three; no budget → all
    eligible per D3), with `total_bytes` 600 in every arm (the two aggregates
    distinct by construction) and non-`sync` members never selected and never
    consuming budget.
  - Step 4 byte-identity + zero-MA → `test_manifest_build_writes_only_file_sync_meta`
    (ten arms, every other table byte-identical) and
    `test_cached_second_build_issues_no_ma_calls` (second build: zero
    `music/item_by_uri`, zero hashlib calls, version still recomputed).

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - `GET /api/sync/manifest?playlist_id=1` (Bearer KEY_A) with
    `SONDUIT_SYNC_MEDIA_PATH=<temp share>`, `SONDUIT_MA_LOCAL_PATH=/media`, and the
    mapped file written at the fixture's `details` mtime → 200 with exactly the 14
    mapped item keys and the 9 envelope keys; `items[0]` =
    `sync true, reason null, size 130, sha256 <64 lowercase hex>, selected true`,
    `mtime "1730000000"` (MA's string token, never coerced), `mtime_disk` ABSENT;
    `total_bytes == selected_bytes == st_size`; the digest equal to the test's own
    `hashlib.sha256(file_bytes).hexdigest()`; one `file_sync_meta` row with
    `path == <share>/local/Music/daft-punk/one.flac`, `size`, `mtime`, `sha256` and
    an `updated_at` matching `\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z`
    (`test_first_manifest_hashes_the_file_and_writes_the_row`, `hashes.calls == 1`).
  - Re-issued the same request → identical JSON and `hashes.calls` still 1 — the
    digest came from `file_sync_meta`, not from the file
    (`test_second_manifest_build_hashes_nothing`).
  - Cleared `MockMA.requests`, re-issued → zero `music/item_by_uri` calls with the
    same digest and version (`test_cached_second_build_issues_no_ma_calls`), i.e.
    the second build is served by U3's item cache plus the new meta cache while the
    version is still recomputed (no memo — invariant 30's lesson).
  - `os.utime`-moved the file's mtime (600 s) and lengthened its bytes while MA's
    `details` stayed `1730000000` → next manifest carried
    `mtime_disk == 1730000600` (an int) beside `mtime == "1730000000"`, a new
    `sha256`, a changed `version`, `hashes.calls == 2`, and ONE row for the track
    whose `mtime`/`sha256`/`updated_at` had moved (`test_touching_the_file_rehashes_and_carries_mtime_disk`)
    — the divergence arm and the in-place row update in one observation.
  - Wrote the file with a fractional mtime (1730000000.75) whose `int()` EQUALS
    MA's token → `mtime_disk` ABSENT (so the comparison is int-vs-int, not
    float-vs-string, which would populate the key on every such file); then
    `utime` to 1730000001.25 → `mtime_disk == 1730000001`
    (`test_mtime_disk_only_on_divergence_both_arms`). Registered a mapping whose
    `details` is `"not-a-number"` → `mtime_disk` PRESENT (an unreadable token
    cannot rule divergence out).
  - `unlink()`-ed the mapped file between two builds → second manifest answered
    `sync: false, reason "file_missing"`, `size`/`sha256` null, `selected: false`,
    no `mtime_disk`, `total_bytes == selected_bytes == 0`, `hashes.calls` unchanged,
    and the STALE row left untouched in `file_sync_meta` (never trusted)
    (`test_deleted_file_answers_file_missing_on_the_next_build`).
  - Built the five escapes-the-map arms and read them through the route: a mapping
    whose composed path is a symlink to a file outside the share, a directory
    symlink-out, `../`-out, an absolute target (`/media//etc/passwd` shape), and a
    non-`/media/` namespace → every one answered `sync: false,
    reason "file_missing"` with `hashes.calls == 0` and NO `file_sync_meta` row,
    while an in-map file in the same test hashed exactly once
    (`test_file_meta_none_means_file_missing_and_the_hash_never_ran` ×5 params,
    `test_escaped_member_reports_file_missing_and_is_never_hashed`). `resolve_disk_path`
    pinned directly for `..`-out, absolute-target-out, symlink-out, the share root
    itself, a blank root/non-str url, the sibling-prefix case
    (`…/mediasecret/x` under a map at `…/media` → None), and the dangling symlink
    that stays INSIDE the map (so `file_meta` calls it missing rather than
    escaping through the target).
  - Seeded a playlist of three eligible members with byte-exact sizes 100/200/300
    and issued `max_bytes` ∈ {0, 100, 250, 300, 10000, omitted} →
    `selected` flags [F,F,F] / [T,F,F] / [T,T,F] / [T,T,F] / [T,T,T] / [T,T,T] with
    `selected_bytes` 0/100/300/300/600/600 and `total_bytes == 600` in all six
    (the crossing member rides along: `running < limit`, so the prefix means "at
    least this many bytes" — a size TARGET, which is the boundary the spec's step 3
    asks for). With a non-syncable member sitting between two files, the middle
    member stayed `selected: false` and consumed no budget
    (`test_budget_skips_non_sync_members_and_follows_position`).
  - Issued the SAME playlist at `max_bytes=150`, `max_bytes=99999` and no budget →
    three byte-identical `version` strings, all three items carrying a non-null
    `sha256`, and `hashes.calls == 3` — every `sync: true` member hashed once
    regardless of what the budget selected, i.e. `version` is not a function of a
    caller parameter (invariant 34; `test_version_is_identical_under_any_max_bytes`).
  - Two playlists over one shared file: playlist A's first build hashed it once;
    playlist B's FIRST build hashed only its own new member
    (`hashes.calls` 1 → 2), and B's second build hashed nothing more; a file in the
    share that no playlist mentions was never read
    (`test_lazy_hash_second_playlist_shares_the_cache`).
  - Rebuilt the app over the SAME db file (`create_app(db_path=…)` again) → the same
    `version` with no re-hash, then deleted-and-rewrote the file with identical
    bytes AND identical mtime → still the same `version`: the cache lives in the
    DB, and mtime is its key by the contract's own rule
    (`test_meta_row_survives_a_rebuild_and_a_restart`).
  - Unmapped mode (`SONDUIT_SYNC_MEDIA_PATH` unset, U1's scan root set): the item
    carried EXACTLY U3's 11 keys — `size`/`sha256`/`selected`/`mtime_disk` ABSENT
    (not null), no `selected_bytes`, `total_bytes` null — and `max_bytes` ∈ {0, 1,
    999999999, -1} was 400 `{"error":{"type":"budget_unsupported"}}` with zero MA
    calls after clearing the log (`test_unmapped_mode_carries_no_disk_fields_and_refuses_a_budget`;
    the route serializes with `response_model_exclude_unset`, which is what makes
    absent ≠ null observable). The refusal sits behind the gate: an anonymous
    `max_bytes` request is 401 `sync_unauthorized`, never a 400
    (`test_budget_refusal_is_after_the_gate_and_before_the_playlist`), and the
    mapped arms are credential-gated + Ingress-dual with a spoofed
    `X-Remote-User-Id` answering 404 like a foreign playlist
    (`test_mapped_budget_still_requires_the_credential`,
    `test_mapped_manifest_is_ingress_dual`).
  - `PRAGMA table_info(file_sync_meta)` → the exact six columns in the frozen order
    with `sha256` the only nullable one; `PRAGMA foreign_key_list` → one FK
    `tracks(id)` `ON DELETE CASCADE`; inserting a row for track 7 then `DELETE FROM
    tracks WHERE id = 7` → the row was gone; inserting for track 999 →
    `FOREIGN KEY` constraint failed (FKs are ON, so the cascade is real, not
    decorative); base STATEMENTS alone on a v3-shaped file created NO
    `file_sync_meta`, `migrate()` added it and appended version 6, and a second
    `migrate()` left `sqlite_master.sql` byte-identical
    (`test_file_sync_meta_columns_and_nullability`,
    `test_file_sync_meta_fk_points_at_tracks_with_cascade`,
    `test_file_sync_meta_cascades_with_its_track`,
    `test_file_sync_meta_fk_rejects_a_track_that_does_not_exist`,
    `test_base_statements_alone_never_create_file_sync_meta`).
  - `version_token`/`manifest_version` checked against hashlib, not against the
    module: `7|/media/a.flac|1730000000|2048|<64 a>`, `9|-|-|-|-`,
    `4|/media/b.flac|-|-|<64 b>` sorted, `\n`-joined, sha1'd — including a 0-byte
    file's size rendering `-` (the contract's literal `{size or '-'}`), and
    order-independence (`test_version_record_is_the_closed_five_term_form`; the U3
    twin `test_version_builder_matches_the_frozen_formula` was updated in lockstep
    to the five terms).
  - RED EVIDENCE — six source mutations, each restored afterwards (verified by
    `diff` against the backup before the next run):
      * delete the `realpath` confinement branch → exactly 4 red, all confinement
        (symlink-out unit, 2 escaped-param arms, the route-level escaped member);
      * delete the cache-reuse branch (always re-hash) → exactly 5 red, all
        lazy-hash/count pins;
      * make the budget "fits" rather than "crosses" (`running + size <= limit`) →
        exactly 2 red: the boundary param and the position/mixed arm;
      * emit `mtime_disk` whenever meta exists (drop the divergence test) → exactly
        3 red: the shape pin, the touch arm, and the both-arms pin;
      * derive the version from SELECTED items only (the invariant-34 violation the
        Decisions comment forbids) → 25 red across the U3 suite, i.e. the version
        pins are load-bearing;
      * never return `budget_unsupported` → 6 red: the unmapped budget pin, the four
        U3 400 params, and the byte-identity arm.
  - Full suite `cd backend && uv run pytest -q` → **1440 passed, 1 warning**
    (1383 inherited + 57 new); the inherited files touched are only the pins this
    unit's frozen contract says update in lockstep (see DEVIATIONS).

NOT VERIFIED — implemented but not exercised, and why
  - The real add-on mount: the option is pointed at a temp dir in tests. The
    add-on's `map: {type: media, path: /media}` config.yaml entry is U6's scope, so
    the production pairing of this option with an actual read-only share mount was
    never run (tests-only device policy, and out of scope by the unit's Scope
    section).
  - `docker build` / `docker compose up` and any live HA/MA smoke: manual (human)
    work per the 2026-10-12 tests-only policy — not exercised here.
  - Hashing a real multi-hundred-MB FLAC: the files are small synthetic byte
    strings in tests. The 64 KiB streaming loop IS exercised (a 320 KB payload in
    `test_stat_and_hash_hashes_when_uncached_and_reuses_a_fresh_cache` spans many
    blocks), but wall-clock behaviour on library-sized files under a cold manifest
    was not measured; that is why `file_meta` runs the hash via
    `asyncio.to_thread` — the choice is visible in the code, its latency benefit
    is not measured.
  - Concurrent manifest requests racing on one track's row: `put_meta` is a single
    `BEGIN IMMEDIATE` transaction and last-writer-wins, which is correct (the
    losing writer computed the same digest for the same mtime), but the race itself
    was not exercised — `TestClient` drives requests serially.
  - A `path` column that outlives a rename of the underlying file: the cache keys on
    `mtime` (contract), so a same-mtime rename would be served stale. Pinned as
    behavior-by-contract under ASSUMPTIONS rather than exercised as a defect hunt.

DEVIATIONS — anything not done as the unit specified
  - Three existing test files were edited, all of them the pins the frozen contract
    itself declares must "update in lockstep", and none tuned to make an
    implementation failure pass:
      1. `tests/test_sync_manifest.py::test_version_builder_matches_the_frozen_formula`
         — the record is now FIVE terms (invariant 34 as amended on develop
         `dbf49bc`), the expectation re-derived from the contract text in the test
         (with `size 0` rendering `-` and an unmapped member ending `|-|-`). The
         import-surface pin `imported == {"eligibility"}` became
         `{"eligibility", "file_meta"}` — the DELEGATION for the disk half, which
         exports no eligibility primitive; the "no `/media` literal / no
         `startswith` / no `provider_domain`" half of that pin is unchanged and
         still green, so U1's single-source rule is not loosened.
      2. `tests/test_db_migrate.py` and `tests/test_repo_priorities.py` — the
         version-list pins (`[4,5] → [4,5,6]`, `SCHEMA_VERSION == 6`), which
         `test_repo_priorities.py`'s own docstring records as the duty of every
         schema bump.
      3. `tests/conftest.py` — `SONDUIT_SYNC_MEDIA_PATH` joined `_SYNC_ENV_VARS`
         (the unit's Scope names this file explicitly). It must be scrubbed too
         because `create_app` reads it at BUILD time: a dev-host export would
         silently put every `TestClient` into mapped-disk mode.
  - `build_manifest` gained two keyword-only parameters (`media_root`, `max_bytes`)
    rather than reading the environment itself, so the route supplies
    `request.app.state.sync_media_path`. The contract's "create_app reads it once at
    startup" is honoured by `application.state.sync_media_path = sync_media_path(os.environ)`
    in `create_app`; `sync_media_path` is pure over `environ` (`ma_local_scan_root`'s
    precedent) so it is directly testable. A test pins that a later `setenv` does
    NOT change a built app (`test_create_app_reads_the_media_option_once`).
  - The route declares `response_model_exclude_unset=True` for the manifest. Without
    it the response model would emit `size/sha256/selected/mtime_disk: null` and
    `selected_bytes: null` in unmapped mode, and the contract's absent-vs-null
    distinction (U3's shape staying byte-for-byte intact; `mtime_disk` absent when
    equal) would be unobservable. No frozen key changed shape: in mapped mode all
    four item keys are always present, `total_bytes`/`selected_bytes` are ints, and
    in unmapped mode the payload is exactly U3's.
  - `stat_and_hash` rejects a non-regular `st_mode` with `IsADirectoryError` before
    constructing a hash or opening the file. The contract says
    "missing / escapes-the-map / not-a-file → None" and this is how the third arm is
    made true rather than accidental (my first draft passed the directory arm only
    by `open()`'s accident, and a FIFO would have blocked the request inside
    `open`).
  - The digest computation runs through `asyncio.to_thread`. The frozen signature
    `stat_and_hash(path, cached)` stays a sync function; offloading is `file_meta`'s
    choice. Rationale in code: a cold manifest hashes every eligible member on the
    same event loop that serves the Subsonic endpoints.
  - `file_sync_meta.path` stores the RESOLVED candidate path
    (`<media_root>/<rest>`, normalized) rather than the MA url. The contract names
    the column `path` and the tests pin it as such; storing the url would let a
    mapping change silently invalidate nothing while a mount-path change
    invalidated everything.

UNKNOWN — behaviour you could not explain
  - none. (Two assertions initially failed and both were MY expectation errors, not
    code mysteries, and are recorded here so a reviewer does not re-litigate them:
    (a) a budget of 301 selecting three members — correct under "take while the
    running total has not reached the budget" (100+200=300 < 301), so the param
    became 300, the "running total reaches the budget" stop; (b) the zero-MA claim
    after the option-empty 400 arms — the earlier full builds in the same test had
    legitimately queried MA, so the log is now cleared before the refusal loop,
    which is the claim actually worth pinning.)

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - "deterministic prefix in playlist position order over `sync: true` items" is
    read as: iterate members in `position`, skip non-`sync` members entirely (they
    consume no budget), take members while the running total is strictly under the
    budget so the member that crosses it is included. Budget 0 selects nothing
    (the spec's own arm), and no budget selects every eligible member (D3's "no
    budget = all eligible items", which also makes `selected_bytes == total_bytes`
    in that arm instead of leaving the client to guess).
  - `mtime_disk` is emitted when `int(details) != int(st_mtime)`, and an
    unparseable `details` counts as divergence (the key exists to report "the file
    moved and MA has not caught up"; a token we cannot read cannot rule that out).
    Comparison is int-vs-int so a fractional `st_mtime` whose floor equals the token
    is NOT divergence.
  - `total_bytes` sums over every `sync: true` item and `selected_bytes` over the
    selected prefix; in unmapped mode both are unset (absent) alongside the four
    item keys, which is U3's shape.
  - A member that MA says is eligible but whose file the disk cannot produce
    (vanished, escaped, or not-a-file) is demoted to `sync: false, reason
    "file_missing"` and drops out of `total_bytes` — the disk gets the last word
    only on members U1 already cleared, so invariants 12/32 hold (a non-local
    member still answers `not_local_file`, and MA's absence still answers
    `file_missing`, never re-derived from a stat).
  - The cache key is (path, mtime) with a non-NULL stored digest, exactly as the
    contract states. Consequence accepted and pinned: a file replaced with
    identical bytes AND identical mtime is served from the cache, and a same-mtime
    rename would be served stale. The contract's mtime-keyed rule is what
    "lazy" costs, and `updated_at` is the diagnostic.
  - The five-term version applies in BOTH modes (unmapped members contribute
    `|-|-`), i.e. every existing client's `version` changes once on this merge.
    The invariant's WHY records that as the accepted one-time cost of the U4 merge,
    not churn.
  - The `file_missing` token is reused for "the mapping escapes the map" — the
    frozen reason vocabulary has exactly three tokens and none is about confinement;
    inventing a fourth would be a contract change (FINDINGS below).

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - none. B1 (ingress port) and B2 (per-item stream URLs) are untouched; B2's
    tripwire (`test_second_sync_issues_only_reads` / the `get_stream_url` absence
    pin) stays green in the full run, and no per-item stream URL was introduced —
    this unit reads the share directly, which is D4's whole point.

FINDINGS (not fixed)
  - The frozen reason vocabulary has no token for "the mapping points outside the
    media map", so confinement reuses `file_missing`. An operator debugging a
    mis-mounted share sees the same token as a genuinely deleted file; a distinct
    token (or a `detail`) would help, but the vocabulary is frozen — a maintainer
    decision, not this unit's.
  - `file_sync_meta` has no eviction path. Rows are only ever created or updated by
    a manifest build and removed by the FK cascade when a track is deleted, so a
    track that stays indexed while its file is deleted keeps one stale row (harmless:
    `file_meta` re-stats and re-writes it, and the manifest never trusts a row for a
    file it cannot stat). A prune-on-scan or an LRU is a real feature and belongs in
    a later unit.
  - Nothing invalidates a cached digest when the OPTION changes: pointing
    `SONDUIT_SYNC_MEDIA_PATH` at a different mount leaves old rows (keyed by track)
    that the next stat overwrites, since `path` differs — correct, but a mount
    swap transiently doubles re-hash work. Worth a note in the operator docs when U6
    ships the add-on `map:` entry.
  - `app/config.yaml` now carries the option, and the add-on's own
    `map: {type: media, path: /media}` entry is U6's (per the unit's Scope). Until
    it lands, a HA add-on install that sets the option without the mount gets the
    honest `file_missing` arm rather than a wrong digest.
