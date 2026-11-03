# Unit 05 (rest-media) — report

UNIT 05 (rest-media): COMPLETE

GO/NO-GO CHECK
  What it was: The unit's point is redirects only — sonduit never serves
    bytes and never composes a URL carrying a token (invariant 9 literal,
    12/§6.4): `getCoverArt` 302s to the stored `artwork_url` resolving
    through U2's frozen cover rules; `stream`/`download` turn the MA
    item's `/media/…` url into HA's own media-source id, resolve it over
    the EXISTING authenticated listener socket (fact 11 — the new public
    `HAEventListener.call`, never a second connection), and 302 the
    signed url VERBATIM; anything non-HA-served gets the honest error 0,
    MA-404/missing-row get 70, and no stream/download path writes a
    counter (fact 7). `HAConfig` untouched; `test_ha_config.py` green
    unmodified.
  Did you run it: YES
  What you observed: `uv run pytest -q` → 1061 passed / 3 skipped (37 new
    unit-05 tests; 1024/3 inherited from U4 untouched; the 10 existing
    listener tests + 10 config tests green unmodified), plus a personal
    TestClient probe of the full success flow (OBSERVED below). Real HA
    issuing the signed URL and serving bytes (Range), `get_url(hass)`
    host reachability, and real-Subsonic-client conformance are
    container/operator-side — NOT VERIFIED by policy (manual human
    smoke, read-only, optional).

STEPS (three fresh sub-agent sessions per the unit's default workflow;
orchestrator ran the backend trio after each; commits 4fafa44 / 1d3cf66 /
fcd66b5)
  - Step 1 getCoverArt (media_api.py 142 L, test_subsonic_media.py 16
    tests, router fifth merge) → `1040 passed, 3 skipped`.
  - Step 2 public HAEventListener.call (listener.py 268→344 L,
    ha_ws_mock extend-only, +6 listener tests) → `1046 passed, 3 skipped`
    (one unreproducible full-suite timeout flake noted; rerun 42.73s).
  - Step 3 stream/download + caches + fixtures (media_api 284 L,
    ma_fixtures extend-only +25 L, +15 tests) → `1061 passed, 3 skipped`.
  Gates at every step and final: trio green, verbatim tails below.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA)
  - Orchestrator probe (own script, MockHAServer on its own loop thread,
    connected-wait): `stream id=tr-<seeded>` → **302**, `Location` ==
    MockHA's configured signed url byte-equal
    (`http://ha.local:8123/media/local/Music/daft-punk/one.flac?sign=…`),
    `"token" not in location.lower()`; MockHA's recorded frame
    `{"type": "media_source/resolve_media", "media_content_id":
    "media-source://media_source/local/Music/daft-punk/one.flac"}` — the
    exact derivation (criterion 2 verbatim).
  - Orchestrator probe: `stream`+`stream`+`download` for the one item →
    MockMA `.requests` shows exactly ONE `music/item_by_uri` and MockHA
    one resolve (criterion 4); warm cache still 302; `play_count`/
    `skip_count`/`last_played` dump byte-identical before/after.
  - Orchestrator probe: missing row → 70; unauthenticated → 40;
    (earlier probes also caught the not-connected timing: fired before
    `listener.connected` the answer is the honest not-connected 0 — the
    branch works as pinned).
  - getCoverArt probes: album/artist `coverArt` values issued by
    getAlbum/getArtist both 302 (round-trip pin); `ca-tr` lowest-id
    member WITH artwork chosen when a lower id lacks artwork (teeth);
    NULL-artwork row → 70 while `""`-artwork 302 (is-not-None predicate);
    artist whose albums[0] lacks artwork → 70 even when a later album
    has artwork (U5-C4b asymmetry, byte-equal U2); lenient entity-id
    twins byte-equal their ca- twins; `size=bogus` inert;
    `ca-tr-<5000 digits>`/`<100 digits>` → 70 (U4-class guards mirrored;
    no 500).
  - Tests: five-branch table per path (stream/download): /media+HA →
    302 verbatim; `/share/…`, `smb://…` (test-local `_TRACKS_BY_URI`
    override), `url: None` (spotify) → honest 0 with exact message and
    MockHA NEVER consulted; MA-404 → 70 (and the item_by_uri call
    proven; None NOT cached — two calls, two MA hits); missing row → 70
    with `mock.requests == []` (no MA call at all); listener-None app →
    not-connected 0 byte-equal message; MA down (http-500 and
    connect-refused arms) → on-envelope 0 "Music Assistant is not
    reachable" (ruling extension — the app-wide MA handlers answer
    502/503 JSON, protocol-wrong under /rest, so mapped at the call
    site).
  - Public call() tests (criterion 6): concurrent `gather`ed calls while
    8 `state_changed` events inject → all results returned AND all 8
    events delivered (no starvation; the pre-queued events are the
    starvation control — any socket-reading public path would consume
    them); `fail_commands` → HACommandError to caller with the session
    ALIVE and still delivering; never-started and post-stop →
    HACommandError with zero extra auth frames; black-hole command +
    server drop → HACommandError within `wait_for(…, 2)` and pending
    tables empty.
  - Two-claim rule honored throughout: every negative probe/test carries
    a same-harness ok control.
  - Fixture regression: six existing fixture consumers (test_mock_ma_
    server, test_ma_client, test_ma_queue_client, both subsonic suites)
    re-pinned ZERO — the sanctioned `url` key additions broke no pin;
    `ha_ws_mock` headers preserved, existing behavior frozen.

NOT VERIFIED — implemented but not exercised, and why
  - Real HA issuing a signed URL and serving the bytes (Range requests),
    and signed-URL host reachability (`get_url(hass)` operator config) —
    container/operator-side (tests-only device policy); optional manual
    (human) smoke, read-only.
  - Real Subsonic-client conformance (Symfonium/Ultrasonic/DSub) — never
    claimed from tests.
  - Malformed SUCCESS result (resolve result not-dict / empty non-str
    url → not-connected 0): implemented per documented decision but
    unexercised — MockHA only ever answers well-formed successes and
    ha_ws_mock was outside the step-3 agent's ownership (orchestrator
    may ask the reviewer to probe it).
  - MA-down branch counter-dump (no counter import exists; static pin +
    code path; not dumped).

DEVIATIONS — anything not done as the unit specified
  - `LOCAL_TRACK_OUTSIDE` provider is `"local"` (verbatim spec uri
    `local://track/f-2`): the brief's "provider LOCAL" would have made
    the uri `local--1://track/f-2`, which COLLIDES with the frozen
    intent-1 "No Metadata" dispatch — the verbatim uri won (fixture
    comment records why).
  - MA-down (non-404 `MAError`) → third on-envelope message
    "Music Assistant is not reachable" — spec-pinned two messages for
    two branches; MA-down is unpinned and the app-wide MA handlers'
    502/503 JSON is protocol-wrong under /rest. Documented
    ruling-extension (ledger U5 note); a spec change can re-pin it.
  - `help_url` for both D8 error 0s = the project's own git-remote URL
    `https://github.com/jptrsn/sonduit` (ledger U5-C9; spec left the
    value open; no URL invented beyond the known remote).
  - Public-call session policy: a failed PUBLIC command raises to its
    caller and does NOT end the session (bootstrap's end-session-on-
    failure posture is unchanged) — spec said only "raise
    HACommandError"; tearing down telemetry over a transient resolve
    failure contradicts the listener's purpose. Pinned by test.
  - Step-3 tests run MockHAServer on a dedicated event-loop thread:
    TestClient's blocking request needs the server making progress on
    another loop while the handler awaits `listener.call` (the predicted
    hang shape otherwise); teardown on every path.
  - TestClient under starlette 1.7.0 defaults `follow_redirects=True`,
    so the 302 tests build their own `follow_redirects=False` clients
    (conftest untouched).
  - Signed-url malformed-success result maps to the NOT-CONNECTED 0
    (HA-side contract break ≈ HA not usefully answering).
  - Item cache stores successes only (MA-404 None not cached, so
    recovery re-queries); the spec pins only the success double-call.

GATES
  uv run pytest -q: `1061 passed, 3 skipped, 1 warning in 46.79s`
  uv run ruff check .: `All checks passed!`
  uv run ruff format --check .: `99 files already formatted`

UNKNOWN — behaviour you could not explain
  - one full-suite run timed out at 300s during Step 2 verification with
    zero output; immediate and repeated reruns completed in ~43s with
    identical state (16 listener tests alone in 1.43s). Unreproducible;
    recorded rather than hidden.
