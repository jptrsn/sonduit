# Unit 04 (media-source-mirror) — report

## Step 1 — MA client playlist/task methods + mock

UNIT 04 STEP 1 (client + mock): COMPLETE

- files:      backend/app/ma/client.py (extend-only: five methods appended
              + module task-poll consts), backend/tests/ma_fixtures.py
              (extend-only: MockMA playlist/task handlers over an in-memory
              store + task_running_polls knob), backend/tests/
              test_ma_client.py (11 new tests appended; existing untouched)
- commit:     pending (orchestrator)

GO/NO-GO CHECK
  What it was:        the client half of the U4 frozen contract — five
                      methods each issuing EXACTLY their pinned MA command
                      with the pinned arg set, raw dicts unchanged, over an
                      in-memory MockMA playlist store with the fact-12
                      is_safe_name rejection and the fact-9 BackgroundTask
                      poll path.
  Did you run it:     YES
  What you observed:  tests/test_ma_client.py 29 passed (18 existing + 11
                      new); full suite 1169 passed / 3 skipped (baseline
                      1157 + 12 new cases — the param x3); ruff check clean;
                      ruff format --check clean (106 files).

OBSERVED — actions you took and results you saw (tests)
  - test_playlist_library_items_issues_pinned_command: seeded one playlist
    via playlist_create, then playlist_library_items(provider="builtin") →
    exactly ONE new request, body["command"] == "music/playlists/
    library_items", args EXACTLY {"provider": "builtin", "search": None,
    "limit": 500, "offset": 0} (full pinned set); result == the raw Playlist
    dict {item_id, name, provider, uri} — no "uris" leak (fact 11 shape);
    provider="spotify" → [] (store filter honored).
  - test_playlist_library_items_honors_limit_offset: limit=1/offset=1
    pinned in args and sliced to ["B"].
  - test_playlist_create_returns_created_playlist: command
    "music/playlists/create_playlist", args EXACTLY {"name": "Road Trip"}
    (media_types/provider omitted → builtin per fact 9); returned dict
    carries int item_id + uri builtin://playlist/<id>; store holds it.
  - test_playlist_create_rejects_unsafe_name (parametrized "a/b", "c\\d",
    "x..y"): each raises MAAPIError and mock.playlists stays [seeded id]
    (fact 12 is_safe_name: rejects /, \, ..).
  - test_playlist_add_tracks_returns_background_task: command
    "music/playlists/add_playlist_tracks", args EXACTLY {"db_playlist_id",
    "uris"}; returns {"id", "status"} with status "success" (default knob);
    store's ordered uris list == the appended URIs.
  - test_playlist_add_tracks_missing_playlist_raises: db id 9999 →
    MAAPIError.
  - test_task_get_returns_task_dict: command "tasks/get", args EXACTLY
    {"task_id"}; returns {"id", "status": "success"}.
  - test_task_get_poll_sequence_transitions_running_to_success:
    MockMA(task_running_polls=2) → add returns status "pending", then three
    task_get polls give ["running", "running", "success"].
  - test_playlist_remove_deletes: command "music/playlists/remove", args
    EXACTLY {"item_id": <db id>}; store empty afterwards, listing [].
  - test_playlist_remove_missing_raises: id 1234 → MAAPIError.
  - Regression: full suite green INCLUDING the B2 tripwire
    (test_b2_tripwire_mockma_has_no_stream_url_command) — no stream-URL
    command was added to MockMA; get_stream_url in client.py untouched.

  MA source re-check (raw GitHub music-assistant/server @2.10.6, this
  session): tasks/get = controllers/tasks/controller.py:138-141
  get_task(task_id); create_playlist/add_playlist_tracks registered at
  controllers/music/media/playlists.py:80-92 (builtin default :160-173);
  library_items/remove registered at controllers/music/media/base.py:198-234
  (remove_item_from_library(item_id, recursive=True)); is_safe_name =
  helpers/security.py:33-35 rejects /, \, .. — all match the brief verbatim.

ASSUMPTIONS
  - Task-poll consts (interval 0.5 s / timeout 30 s) live in client.py as
    module consts TASK_POLL_INTERVAL_SECONDS / TASK_POLL_TIMEOUT_SECONDS
    (+ TASK_DONE/FAILED/IN_FLIGHT_STATUSES frozensets) per the step's
    "task polling consts" ownership; the client itself contains NO polling
    logic — S2's MirrorCoordinator imports them and owns the loop. S2
    should import these rather than re-declare.
  - MockMA error convention for the new handlers follows the fixture's
    existing simplification (1): plain-text HTTP 400 (client maps to
    MAAPIError), not MA's real uniform 500.
  - create_playlist/library_items return the store dict MINUS the internal
    "uris" key (fact 11 Playlist shape); create's immediate task status is
    "pending" when the running-polls knob is set, "success" otherwise;
    tasks/get on an unknown task id is a 400 → MAAPIError (unpinned by the
    brief; matches MA raising for an unknown id).
  - library_items mock also filters `search` as case-insensitive name
    substring (MA's LIKE %search%) — beyond the brief's minimum, harmless
    to S1/S2 which pin provider/limit/offset.

DEVIATIONS
  - None beyond the assumptions above (all inside the brief's stated
    ownership: extend-only client methods, extend-only fixture handlers,
    appended tests).

## Step 2 — MirrorCoordinator reconcile

UNIT 04 STEP 2 (coordinator half of the frozen contract): COMPLETE

- files:      backend/app/media_source/__init__.py (NEW — package marker,
              exports MirrorCoordinator/MirrorError/sanitize),
              backend/app/media_source/mirror.py (NEW — sanitize/marker_for/
              parse_marker, MARKER_PREFIX, MirrorError(MAError),
              MirrorCoordinator with request_sync coalescing + sync_once
              reconcile + bounded _await_task over the client.py consts),
              backend/app/db/playlists.py (ADDITIVE ONLY — appended
              list_all_user_ids at end of file; no existing line touched),
              backend/tests/test_media_source_mirror.py (NEW — 25 cases).
- commit:     pending (orchestrator)

GO/NO-GO CHECK
  What it was:        the D5 reconcile — sonduit playlists → MA builtin
                      playlists over MockMA's store: create / drift
                      delete+recreate / stray-remove / idempotent-zero-
                      writes, the fact-12 sanitizer, the bounded task poll,
                      failure isolation, and coalescing — driven through
                      the client.py S1 methods (imported, not duplicated).
  Did you run it:     YES
  What you observed:  tests/test_media_source_mirror.py 25 passed (ran the
                      file 3x — stable); full suite 1194 passed / 3
                      skipped (baseline 1169 + 25); ruff check clean;
                      ruff format --check clean (109 files).

OBSERVED — per criterion (tests are the evidence)
  1. Convergence: test_sync_converges_store_to_desired — after sync_once()
     the MockMA store holds EXACTLY the 3 expected markers (alice static
     "Road Trip" 2 tracks + smart "Smart Picks" + bob "Workout"); static
     URIs byte-equal to seed order ([local--1://track/t1,
     spotify--s://track/t2], fact 11 form); smart membership == the same
     direct get_items call (expected built through
     list_all_user_ids→list_playlists→get_items); all provider "builtin".
     test_task_poll_pending_to_success additionally pins listing→store
     convergence with the slow knob.
  2. Idempotence: test_second_sync_issues_only_the_listing_read — command
     log slice after the first sync is the SET {"music/playlists/
     library_items"} — zero create/add/remove/tasks/get; summary all
     unchanged [1,2,3].
  3. Drift: test_rename_recreates_and_preserves_membership (PATCH rename ⇒
     remove(old db id, pinned in the log) + create(new marker) + add;
     membership preserved); test_membership_drift_recreates (POST items ⇒
     new MA item id, old gone, URIs extended);
     test_deleted_playlists_stray_is_removed_next_sync (DELETE playlist ⇒
     next sync playlist_remove of the stray, store empty).
     test_defense_filter_and_stray_removal: non-sonduit builtin playlist
     injected into the store is NEVER touched; non-conforming "sonduit · "
     name removed as stray; marker-named provider≠builtin item left alone
     (provider=builtin listing scoping).
  4. Hostile names: test_sanitize_is_total_deterministic_and_safe
     (parametrized a/b, c\d, x..y, "....", "/ \ ..", "", marker-shaped,
     "..", "a/./b"): sanitize safe against a local is_safe_name
     re-implementation (fact 12), idempotent, marker round-trips its id;
     test_hostile_names_sync_as_clean_markers (the three names sync,
     markers clean); test_unsafe_create_surfaces_as_logged_failure_and_
     sync_continues: sanitize monkeypatched to identity (the spec's
     "fixture bypassing sanitize" path), MockMA's fact-12 400 ⇒ one
     WARNING line naming the marker, failed summary entry (HTTP 400 in
     the error text), the other playlist still created, rejected create
     left NOTHING in the store; test_remove_error_is_logged_and_the_
     sync_continues: playlist_remove raising MAAPIError is logged,
     stage="remove" in the summary, the other removals/creates continue.
  5. Task paths: test_task_poll_pending_to_success — MockMA(task_running_
     polls=2): 9 tasks/get (3 playlists × running,running,success — the
     exact sequence S1 pins for the knob), sync completes;
     test_add_task_failed_is_logged_and_other_playlists_still_sync —
     task_get monkeypatched FAILED for the second add ⇒ MirrorError
     (asserted MAError subclass) logged per-playlist, AAA still created,
     command log for ZZZ is exactly create+add (+ its one failing poll),
     no remove; test_add_task_timeout_raises_mirror_error_shape — status
     forever "running" with TASK_POLL_TIMEOUT_SECONDS=0 ⇒ MirrorError
     ("did not finish") recorded, zero polls burned, sync returns summary.
     test_mirror_error_is_in_the_ma_error_family pins the shape.
  6. Multi-user: test_same_named_playlists_across_users_get_distinct_
     markers — alice+bob "Mix" ⇒ two distinct markers via #<id>; URIs
     match each owner's get_items; list_all_user_ids == ["alice","bob"]
     (distinct, ordered).
  7. Zero writes (invariant 2): test_sync_writes_nothing_to_the_sonduit_db
     — full SELECT dumps of tracks/playlists/playlist_items/user_ratings
     (seeded incl. a user_rating) byte-identical before, between and after
     two sync_once() runs.
  8. Coalescing: test_request_sync_coalesces_to_one_extra_run — first sync
     held mid-flight behind an asyncio.Event, three request_sync() calls
     DURING it return without blocking (gate provably still unset), the
     run completes with EXACTLY one coalesced re-run (2 starts/2 finishes
     counting wrapper + exactly 2 library_items commands in the log).
  Regression: full suite green (the S1 client/mock tests and the B2
  tripwire untouched and passing).

ASSUMPTIONS
  - MA's library_items does NOT carry a playlist's track URIs (fact 11
    Playlist shape — and S1's committed test pins the listing dict
    WITHOUT the internal "uris" key, so the mock cannot surface them
    either). The frozen contract's "identical name AND identical ordered
    URI list ⇒ untouched" is therefore judged against the coordinator's
    `_pushed` cache: the (marker, ordered-URIs) it last pushed per
    sonduit playlist id. Consequences (documented, D5-compatible):
    same-instance repeat syncs are zero-write (criterion 2 as specified);
    any name/membership/order drift relative to the last push is
    delete-and-recreate; a cold-start coordinator re-creates (unknown ⇒
    drift), which also reconciles away MA-side edits (D5
    source-of-truth). No client method exists to read a playlist's
    current tracks (playlist_tracks was not in S1's committed set), and
    client.py/ma_fixtures are outside this step's ownership — flagged for
    the orchestrator.
  - The task poll follows the frozen pseudocode verbatim: it polls
    task_get even when add already returned a done status (hence one
    tasks/get per immediate-success add).
  - Failure isolation catches the MAError family (MAAPIError/
    MirrorError) around each playlist's remove-old+create+add+wait unit
    and around each stray removal; DB/structural errors propagate.
    MockMA appends add uris synchronously, so a "FAILED" task's create+
    add are observed in the store (asserted precisely, not assumed away).
  - Option gating (invariant 20) lives at construction (S3 main.py never
    builds the coordinator when SONDUIT_MA_PLAYLIST_MIRROR is off), so
    request_sync carries no enabled flag — per the brief's stated design
    choice for S3.
  - list_all_user_ids is imported from app.db.playlists directly
    (app/db/__init__.py re-exports are not this step's file).

DEVIATIONS
  - The _pushed cache (see ASSUMPTIONS) is the one interpretive addition
    the frozen contract's URI comparison requires given the committed
    client surface — no sonduit-DB or MA-protocol change involved.
  - No ma_fixtures knob was needed: the create-rejection uses the
    monkeypatched-sanitize injection path (the brief's preferred
    route); stray/rejection pre-seeding injects directly into
    mock.playlists.

### Step 2 addendum — orchestrator contract call (supersedes the `_pushed` ASSUMPTION above)

The spec's step-3 "identical ordered track-URI list" test is unsatisfiable
from the frozen five client methods (library_items carries no URIs — fact
11). The build resolved it with an in-memory `_pushed` cache; that makes
the idempotence criterion hold only per-instance — the D5 startup trigger
would delete+recreate EVERY mirrored playlist on every boot (a write
storm). Orchestrator replaced it with the stateless `playlist_tracks`
read (intent fact 9's verified command; the client section is
"extend-only, command strings verbatim from fact 9", so this is inside the
contract; MA source @2.10.6 `playlists.py:126-132` pins the arg name
`provider_instance_id_or_domain` — the public docs page's
`provider_instance_or_domain` is wrong; source wins per the AGENTS
fixtures-drift rule). Consequences: criterion 2's wording reads
"reads only, zero write commands" (library_items + per-playlist
playlist_tracks); NEW cold-process test pins zero writes for a fresh
coordinator; client + mock + tests extended accordingly (gates 1196/3-skip).
Flagged for review round 1: this is a spec-wording deviation accepted by
the orchestrator with the reasoning above.
