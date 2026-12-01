# Unit 06 (integration-surface) — report

UNIT 06 (integration-surface): COMPLETE

GO/NO-GO CHECK
  What it was: the frozen contract of `.ai-dlc/local-file-sync/unit-06-integration-surface.md`:
    `POST /api/sync/scrobbles` (`app/sync/scrobbles.py` + route in `app/sync/api.py`) calling
    `authenticate_sync` FIRST; body `{"items": [{"event_id": str 1..64, "track_id": int,
    "event": "played"|"skipped"}]}` under StrictStr/StrictInt (bool/float/string `track_id`,
    wrong-case/unknown/missing `event`, bad `event_id` → 422; >500 items → 422; empty list →
    the 200 identity); per item in REQUEST order ONE transaction — unseen `(user_id, event_id)` +
    existing `tracks` row → imported `update_playback_stats` (the ONLY counter writer) + the
    `sync_scrobble_events` insert (`applied_at` = `now_utc()`, invariant 16) → `applied += 1`;
    seen key → `duplicated += 1` with NO counter move; missing row → `track_not_found` rejection
    with NOTHING applied and — D6's explicit rejection — no lazy (c)-trigger insert; uniqueness
    PER USER. `schema.py` MIGRATIONS version 7 / `SCHEMA_VERSION = 7` with the frozen PRAGMA
    shape and PK `(user_id, event_id)`. `app/config.yaml` `map:` gains `- type: media` /
    `path: /media` (no `read_only` key — fact 5's default). B1 widening (D7):
    `app/ingress_guard.py`'s option parse comma-separated (trimmed, empties dropped, single
    value byte-identical — the pre-existing pins green UNMODIFIED, new multi-value pins added);
    docs record the operator duty. `docs/offline-sync.md` (new) with copy-paste samples for the
    four endpoints, the manifest semantics, the resume note, the credential story, the
    non-eligible reasons table, and the NOT-VERIFIED manual checklist. `backend/tests/
    test_sync_journey.py`: ONE test through real `create_app` (MockMA + CONNECTED MockHA + temp
    media dir + env exact to the container shape) — seed → playlist → manifest (eligible +
    budget) → per-file 302 → offline replay batch (apply, then REPLAY byte-identical) → counters
    exactly the expected amounts → tables beyond `tracks`-counters + the two sync tables
    unchanged (invariants 2/6).
  Did you run it:        YES
  What you observed: every arm driven through `TestClient`; the journey ran against a real temp
    SQLite DB with the credential row created by the lifespan's options bootstrap
    (SUBSONIC_USERNAME/PASSWORD/API_KEYS exported as the invariant-20 bridge would), never by a
    direct `upsert_bootstrap`. The first batch post answered exactly
    `{"applied":2,"duplicated":0,"rejected":[]}` byte-for-byte and the replay exactly
    `{"applied":0,"duplicated":2,"rejected":[]}`, with the replay's claim pinned as a
    FULL-NINE-TABLE dump equality (`tracks`, `playlists`, `playlist_items`, `user_ratings`,
    `provider_config`, `user_provider_priority`, `subsonic_credentials`, `file_sync_meta`,
    `sync_scrobble_events`) against the pre-replay snapshot — not a play_count delta. The D6
    rejection holds under the allow-insert probe (§OBSERVED). The 302's `Location` equals HA's
    signed URL byte-equal with no body and neither `sonduit` nor the API key in it. The manifest
    leg answers the docs' sample as the actual response (frozen inputs; `version`
    `ad58de0b…5b4a`, `size` 230, `sha256` `8180a583…4991`).
    `cd backend && uv run pytest -q` → **1530 passed** (42 of them new on this branch), ruff
    check + format clean; the frontend quartet green on untouched code (test:unit 305/305,
    eslint clean, build ok, Playwright 38/38). The base at `origin/develop` (`372827b`) is green
    at **1488 passed**; the reconciliation is 1488 + 31 (scrobbles) + 2 (journey) + 7 (ingress
    multi-value) + 2 (packaging map/options) = 1530. Nothing the unit owns is unobservable from
    the test environment, so COMPLETE; container/live HA-MA smoke is under NOT VERIFIED per the
    tests-only device policy.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - Posted a two-event batch for two seeded members through `TestClient` → `200` with content
    `b'{"applied":2,"duplicated":0,"rejected":[]}'`; `tracks.play_count/skip_count` moved exactly
    (1,0) on the played member and (0,1) on the skipped one, `last_played`/`last_skipped` each
    stamped once (the other `NULL`), and `sync_scrobble_events` carried exactly the two rows
    with `applied_at` matching the invariant-16 shape.
  - Re-posted the identical batch → `{"applied":0,"duplicated":2,"rejected":[]}` and a dump of
    all nine tables byte-equal to the pre-replay snapshot — replay moved NOTHING (§GO/NO-GO).
  - Monkeypatched `app/sync/scrobbles._track_exists` to answer "exists" (the allow-insert probe
    completion criterion 2 demands) → `test_reject_holds_under_insert_probe` goes RED: the
    batch attempted to move a counter for a track with no row, i.e. the rejection is
    load-bearing, not decoration. Un-probed, the same test shows reject + zero writes.
  - Monkeypatched `app.db.repositories.update_playback_stats` to raise a sentinel → the batch
    fails exactly where counters move (the route never falls back to raw UPDATEs), and reading
    `app/sync/scrobbles.py` shows its only SQL is the seen-check SELECT, the event INSERT, and
    the exists-check SELECT — no UPDATE of its own.
  - Posted the same `event_id` under a second credential (second bootstrap key) → applied
    independently both times; the direct-DB pin shows the `(user_id, event_id)` PK refuses the
    duplicate only WITHIN a user.
  - Drove the strictness arms: `track_id: true` → 422 (never silently `1`), `track_id: "5"`,
    `track_id: 5.0`, `event: "PLAYED"`, `event: "finished"`, missing `event`/`event_id`,
    `event_id: ""`, 65-char `event_id`, int `event_id` — every one 422; the 64-char `event_id`
    and 500-item batch pass; the 501-item batch is 422; a body without the `items` key is 422;
    `{"items": []}` is the 200 identity result.
  - Mixed batch (new + duplicate + unknown track) → `{"applied":1,"duplicated":1,"rejected":
    [{"event_id":"ghost","error":"track_not_found"}]}` and the DB shows exactly that trace: one
    counter move, one event row, still zero `tracks` rows — the rejected key is NOT burned and
    applied siblings kept their writes (no whole-batch rollback).
  - Migration: fresh DB applies v7 once — `[3,4,5,6,7]` in `schema_version` — the PRAGMA shape
    of `sync_scrobble_events` matches the frozen statement (columns, PK order, NOT NULLs), a
    second `migrate()` re-stamps nothing and re-writes nothing, and the base statements alone
    never create the table. `test_db_migrate`'s second-run-no-op pattern extended to the v7 tuple.
  - `migrate()` over a rewound file records each applied version exactly once, now including 6
    and 7 (`test_repo_priorities`' version-list pin followed the documented bump duty).
  - Ingress: ran the pre-existing `test_ingress_guard.py` pins → the 13 originals green with
    their assertions UNMODIFIED (only the module-level import line joined `resolve_allow_ips` —
    see DEVIATIONS); the new arms observed: `172.30.32.2, 10.0.0.7` allows each listed peer (via
    the real middleware, foreign peer 403 before routing — a `/api/sync/ping` from a foreign
    peer is a bare 403 with no auth attempted), whitespace trimmed, empty entries dropped, `""`
    forces the gate off, any unparseable entry leaves the gate OFF with a logged error (caplog)
    rather than half-active, and a single value behaves byte-identically to the pre-widening
    gate (`resolve_allow_ip` keeps answering the single-value pins; it returns None for
    multi-value).
  - `app/config.yaml`: the packaging parser (the invariant-20 surface) reads `map:` as the two
    entries `[{type: data, path: /data}, {type: media, path: /media}]` with NO `read_only` key
    present anywhere in the block; `SONDUIT_SYNC_MEDIA_PATH` keeps its exact `""` default and
    `str` schema (the U4 pin re-read, not re-authored).
  - The journey test through real `create_app`: credential row created by the LIFESPAN from the
    exported options (`subsonic_credentials` shows the one `(default, journey)` row before any
    request); `app.state.sync_media_path` resolved to the temp share (mapped mode); the manifest
    body equals `docs/offline-sync.md`'s sample field-for-field (seeded ids 1/2, playlist id 1,
    `version` = the frozen `ad58de0b…` sha1, the streaming member `not_local_file` /
    `selected: false`, `total_bytes == selected_bytes == 230`); `since_version` re-post answers
    `changed: None, items: None`; the 100-byte budget arm lets the crossing member ride
    (`selected: true`, `selected_bytes: 230`); the file route answers a bare `302` with
    `location == HA_SIGNED_URL` verbatim and `content == b""`, and the streaming member answers
    `404 file_not_syncable` whose detail IS the manifest's reason. The call budget came out
    exactly two `music/item_by_uri` (one per member, shared caches respected) and one
    `resolve_media` frame. The docs' scrobble samples (first/replay/mixed/empty) were asserted
    as the actual wire bytes, and a companion test greps `docs/offline-sync.md` itself so the
    docs cannot drift from the pins silently.
  - Gates (verbatim tails under GATES): full backend suite green; the frontend quartet green
    with no frontend file touched by this branch (`git status` shows no `frontend/` entries).

NOT VERIFIED — implemented but not exercised, and why
  - The real `map: {type: media, path: /media}` mount: Supervisor's parse of the new entry and
    the actual `/media` read-only mount (container check — tests-only device policy, 2026-10-12;
    it is the first item of the docs' manual checklist, and the packaging test pins only our own
    parse of the YAML).
  - Signed-URL issuance and Range resume against REAL Home Assistant (the journey pins the 302
    to MockHA's answer; whether HA's `/media` honours `Range` with 206 on that URL, and whether
    the digest of the reassembled file matches the manifest, are checklist items).
  - LAN reachability of the signed URL's host from a sync client's network (tests cannot see
    routing).
  - The B1 widening under the Supervisor: real LAN peer IPs 403/passing with a two-entry option
    (the middleware arms run through real ASGI peers in tests; the Supervisor's option bridge
    delivering the comma value is the container check riding the same checklist).
  - Offline replay against a real client (crash-retry duplicates across reconnects) — the queue
    semantics are pinned at the route; the client end is the checklist's last item.

DEVIATIONS — anything not done as the unit specified
  - `tests/test_ingress_guard.py`: the contract says the pre-existing pins stay "green
    UNMODIFIED"; the file's import line grew (`resolve_allow_ips` joined
    `peer_allowed, resolve_allow_ip`). No pre-existing assertion changed — the 13 originals pass
    as authored; the widening keeps `resolve_allow_ip` as the back-compat single-value view
    (multi-value → None, pinned) precisely so those pins never have to move.
  - Route-table pins in `test_sync_manifest.py` and `test_sync_file_redirect.py` extended with
    `/api/sync/scrobbles`: those tests' own docstrings prescribe the extend-only duty ("the
    U3-U6 route modules attach to this router"), the same update unit-05 made when the file
    route joined. `test_sync_auth.py` carries the same four-route pin (it was written to be
    extended).
  - The docs' manifest sample: rather than hand-typing volatile values, the journey MAKES the
    sample reproducible (file bytes, `os.utime` for `mtime_disk`, a SCOPED `playlists.now_utc`
    patch for `updated_at`, insertion order for ids 1/2) so the acceptance criterion "every
    sample response byte-matches a test pin" holds on the manifest too. The run-stamped fields
    (`applied_at`, `last_played`/`last_skipped`) stay shape-pinned by the invariant-16 regex —
    byte-pinning a wall clock would be a tautology. The docs' "volatile fields" caveat was
    narrowed to match (it now says every value is the journey's actual answer).
  - `mtime_disk` in the docs sample is `1764576000` (the frozen `os.utime` value) while MA's
    details token for the fixture stays `1730000000` — the divergence arm (disk ≠ token, the
    case `mtime_disk` exists for) is live in the sample rather than simulated by drift.
  - Playwright's chromium browser had to be installed into this environment (`npx playwright
    install chromium`) to run the e2e gate; no repo or config change.

GATES
  cd backend && uv run pytest -q:
    1530 passed, 1 warning in 170.40s (0:02:50)
  cd backend && uv run ruff check .:
    All checks passed!
  cd backend && uv run ruff format --check .:
    126 files already formatted
  cd frontend && npm run test:unit:
    Test Files  22 passed (22)
         Tests  305 passed (305)
  cd frontend && npm run lint:
    (eslint . — no output, exit 0)
  cd frontend && npm run build:
    ✓ built in 1.37s
  cd frontend && npx playwright test --reporter=line:
    38 passed (1.4m)
  (the lone pytest warning is the pre-existing StarletteDeprecationWarning from fastapi's
  TestClient shim, present on the base run too — not from a new file)

UNKNOWN — behaviour you could not explain
  - none. (The first full-suite run showed two failures — the two extend-only route pins, which
    are the documented extension duty, resolved by extension — and three SPA-serving skips,
    traced to my local `frontend/dist` build existing during the run; removing the ignored build
    artifact restored the CI-equivalent state and all three run green again. Both were
    understood before proceeding, per the harness-can-see-a-known-thing rule.)

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - "every sample response byte-matches a test pin": samples that CAN be made deterministic are
    byte-pinned (see DEVIATIONS); the wall-clock stamps are shape-pinned instead of
    frozen-globally, because freezing `now_utc()` app-wide would make the "stamped at apply
    time" claim vacuous — instead the journey pins the SHAPE of every stamp plus the pairing
    between an event's `applied_at` and the counter stamp it moved (<5 s drift).
  - The scrobble transaction boundary: one transaction per item covering counter-update +
    event-insert together (never half-applied), no batch-wide atomicity — the mixed-batch
    observation (applied sibling survives a rejecting ghost) is the pin.
  - The journey's MA call budget (two `music/item_by_uri`, one `resolve_media`) is asserted as
    "no re-fetch beyond one per member through the shared caches", not as a frozen number that
    would break if a cache moved modules.
  - Strictness lives at the pydantic boundary (`app/sync/api.py`), so `app/sync/scrobbles.py`
    treats its inputs as already-validated keys — the frozen contract names StrictInt/StrictStr
    on the body, and the route module is where every other sync body validates.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - B1 (widening): shipped as D7 prescribes — comma-separated exact IPs, single value
    byte-identical, no CIDR (D7 rejects subnet matching). The OPERATOR duty from B1's resolution
    note STANDS and is recorded in three places: `docs/offline-sync.md` (the credentials section
    + the checklist item), `app/config.yaml`'s option comment, and this report. A sync client
    connecting directly requires its exact IP in the option; an empty option still reopens B1.
  - B2: untouched. Nothing in this unit reintroduces a per-item stream-URL assumption — the
    scrobble path never fetches stream URLs and never mints `tracks` rows (D6); B2's MockMA
    tripwire (`test_ma_queue_client.py::test_b2_tripwire_mockma_has_no_stream_url_command`) is
    green in the suite run above.
  - No new blockers opened by this unit.
