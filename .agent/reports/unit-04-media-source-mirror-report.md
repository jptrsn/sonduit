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
