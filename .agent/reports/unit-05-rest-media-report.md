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

## U5 adjudications (frozen rulings cited by media_api/listener)

The overnight ledger (`overnight-ledger-subsonic-api.md`) is gitignored
BY POLICY (orchestrator-local), so the U5 contract-check rulings it
carries — the ones `media_api.py` and `listener.py` cite in comments and
tests — are reproduced here as the durable record. Copied from the
ledger's "U5 START + CONTRACT CHECK (unit-05-rest-media)" section.

- U5-C1 public call(): id from `_next_id`, `asyncio.Future` per id in a
  pending dict; sends `{**message,"id"}`; awaits the future resolved by
  `_dispatch` on `type=="result"` (success false or error frame ->
  HACommandError, same message style as `_call`); not connected / no ws /
  stopped -> raise HACommandError immediately; concurrent callers fine
  (id-correlated); `_dispatch` never blocked on a reply — it never awaits
  a read itself (the loop owns the read).
- U5-C2 derivation VERBATIM: url `"/media/<rest>"` ->
  `"media-source://media_source/<rest>"`; only url that is a str AND
  startswith("/media/") takes the resolve branch.
- U5-C3 caches: two module-level bounded insertion-ordered dicts in
  media_api, `_CACHE_MAX_ENTRIES=256` (eviction of the FIRST-inserted
  entry); item cache keyed uri -> MA item (ONLY SUCCESS cached — a MA-404
  None is not cached so recovery re-queries; criterion 4 pins only the
  success double-call; documented judgment); signed-url cache keyed uri ->
  (url, expires_at monotonic), `_SIGNED_URL_TTL_SECONDS=3600` (HA
  CONTENT_AUTH_EXPIRY_TIME 3600*24, fact 11), expired entry re-resolves
  (test monkeypatches the TTL constant).
- U5-C4 getCoverArt: authenticate first; require(id); size
  accepted-ignored. ca-tr-<id>: parse (malformed -> 70), get_track_by_id,
  RULE: key PRESENT and non-null (U2 key-present precedent, R2 probe),
  falsy-but-present ("" -> ca-tr-) follows _child/_cover_of
  (is-not-None); 302 Location=artwork_url. ca-al-/ca-ar-: resolve through
  the SAME U2 id space (fetch_albums/fetch_artists match by .id), cover =
  U2's coverArt computation (album lowest-id member with artwork / artist
  first album) — import/reuse the exact helper, no restatement; missing
  entity or null cover -> 70. Lenient entity ids: tr-<id>/al-…/ar-…
  accepted and resolve the same way (documented tolerance, subsonic.org
  legacy). 302 = Response(status_code=302, headers={"Location": …}), no
  body; tests use follow_redirects=False.
- U5-C4b exact cover rules (catalog.py confirmed): album cover_art =
  "ca-"+album.id iff any member artwork_url is-not-None; artist
  cover_art = albums[0].cover_art (so an artist whose FIRST album lacks
  artwork has cover_art None even if a later album has one — byte-equal
  U2, so getCoverArt(ca-ar-<that>) is 70 — pin this asymmetry).
  getCoverArt(ca-al-<X>) -> album.id==X, cover member = LOWEST tracks.id
  among members with artwork_url is-not-None -> 302 that row's
  artwork_url; ca-ar-<X> -> artist.id==X -> delegate to its albums[0]
  (None cover_art -> 70); ca-tr-<n> -> row artwork_url. Strip "ca-" then
  match the entity id in U2's id space — same predicate as U2; a
  getCoverArt of any coverArt a catalog endpoint just issued MUST 302,
  pin round-trip.
- U5-C5 stream/download single shared impl; params maxBitRate/format/
  timeOffset/estimateContentLength accepted-ignored; counter-free
  (tracks dump invariance all branches). Branch order: authenticate ->
  parse_song_id (malformed -> 70) -> row (missing -> 70 BEFORE any MA
  call — pin mock.requests empty) -> uri -> item cache or ONE
  get_item_by_uri (None -> 70) -> url shape: /media/ -> listener None? ->
  0 "Home Assistant is not connected — file playback requires it"
  (help_url set; HACommandError from call() ALSO maps here — HA not
  usefully connected — documented ruling); else signed-cache hit or WS
  resolve -> 302 Location VERBATIM; anything else (non-str, "", /share/,
  smb://, nfs://, streaming item) -> 0 "this file is not served by Home
  Assistant — playback of this item is delegated to Music Assistant".
  Exact messages verbatim, em dash included; tests assert message
  equality.
- U5-C6 fixtures (extend-only, header preserved): LOCAL_TRACK +"url":
  "/media/local/Music/daft-punk/one.flac"; LOCAL_TRACK_OUTSIDE (copy
  shape) +"url": "/share/nas/music/two.flac"; SPOTIFY_TRACK +"url": None;
  _TRACKS_BY_URI registers the new fixture ids; smb-style url covered by
  per-test instance override; existing consumers byte-identical.
- U5-C7 MockHAServer: answers media_source/resolve_media with
  configurable dict (default the spec's signed URL shape, mime
  audio/flac), records last request payload per type; unknown command ->
  silence (existing convention).
- U5-C8 no counter writes: no update_playback_stats import in media_api
  at all (grep test) + dump pin.
- U5-C9 help_url value (spec leaves it open, "help_url=…"): no
  URL-creative freedom taken — both D8 error 0s carry help_url = the
  project's own repo URL "https://github.com/jptrsn/sonduit" (the known
  git remote; envelope renders helpUrl). Pinned by test; a spec change
  can re-point it trivially.
- U5-C10 listener.call() failures: media_api wraps the
  `await listener.call(...)` in except Exception (HACommandError AND the
  step-2 deviation's raw websockets/OSError window between pre-check and
  send) -> the NOT-CONNECTED error 0 — nothing from HA may surface as a
  500 (D1). SubsonicError is re-raised (none originate there).
- U5-C11 caches are module-level dicts in media_api; the test file clears
  them in an autouse fixture (cross-test isolation); TTL + max-size
  module constants so tests can monkeypatch.
- U5-C12 fixtures: add "url" to the LOCAL_TRACK/SPOTIFY_TRACK LITERALS
  per spec; LOCAL_TRACK copies feed MA listings — if an existing listing
  pin breaks on the sanctioned key addition, update THAT pin and record
  it in the report (spec: the whole suite green is the regression
  criterion; the addition is mandated).

### Round-1 dispositions (review-fix pass, this appendix's second half)

- F1 (BLOCKER, fixed): `_cache_put` evicted with
  `cache.popitem(last=False)` — OrderedDict API; on plain dicts it raises
  `TypeError: dict.popitem() takes no keyword arguments` and the
  eviction line had NEVER executed (no test crossed 256). Now
  `cache.pop(next(iter(cache)))`; docstring updated (re-putting an
  EXISTING key keeps its original position — fine for a count bound).
  Tests: unit (257 puts -> bound, first gone, last present), LIVE
  item-cache and signed-cache (256 poison entries + a real stream ->
  302, cache bounded), and the re-put-at-capacity position pin.
- F2 (MAJOR, fixed): `_connected = True` was set BEFORE
  `await self._bootstrap(ws)`; the private `_call` is the sole reader
  during bootstrap and its ignore-arm discards result frames whose id
  isn't the bootstrap id — a public `call()` issued in the window
  registered a future whose answer was swallowed (hang until teardown).
  `_connected = True` now follows a successful `_bootstrap`; the window
  answers `HACommandError("not connected")` (media_api maps to the
  not-connected 0). Existing-suite `connected` timing check: every
  pre-existing assertion polls `connected` or waits on
  `subscribed_count` — none asserted it before bootstrap completion;
  `test_telemetry_app.py:91` asserts `connected is True` after polling
  `counters.plays == 1`, whose write path goes through the aiosqlite
  thread and therefore trails the local loopback subscribe RTT that now
  precedes `connected = True` (observed stable, 8x repeat of the
  listener+telemetry+media trio).
- F4 (minor, fixed): `return await fut` was unbounded (half-open session
  = hang forever). Added module constant `_CALL_TIMEOUT_SECONDS = 30.0`;
  the wait is `asyncio.wait_for(fut, _CALL_TIMEOUT_SECONDS)` and its
  TimeoutError raises
  `HACommandError(f"HA WS command {type!r} timed out after {_CALL_TIMEOUT_SECONDS}s")`
  (finally-pop unchanged; the builtin TimeoutError spelling is required
  by the repo's ruff UP041). Test: black-hole command without drop,
  monkeypatched 0.2s -> HACommandError "timed out", session still
  connected, subsequent well-formed call works.
- F5 (minor, fixed): the ruling-extension message "Music Assistant is
  not reachable" also covered MAAPIError(401/403) (MA REACHABLE, auth
  broken). Reworded the spec-unpinned message to
  "Music Assistant is not available" (constant `_MA_UNAVAILABLE`);
  the byte-equal test updated for both arms (http-500 and
  connect-refused).
- F6 (nit, fixed): `ha_ws_mock.MockHAServer` extended (extend-only) with
  `resolve_media_echo: bool = False` — when True the resolve_media
  answer's url embeds the requested `media_content_id`; test gathers
  four calls with distinct cids and requires each result to carry its
  OWN cid (teeth proven by temporarily mutating `_resolve_pending` to
  LIFO — the test fails on the crossed results — then reverting).

## Review round 1
Reviewer (fresh sub-agent, scratch worktree at ca5c320): verdict
**request-changes** — one blocker, one major, both unprobed lines; all four
ruling-extensions judged defensible; token/byte discipline, five-branch
split, getCoverArt fidelity, uri-cache authorization analysis, teardown
semantics, extend-only fixtures: clean. Gates: pytest 1064 collected all
green (3 spa runs in scratch tree), ruff clean.
- FINDING F1 (blocker·fact, `dict.popitem(last=False)` — OrderedDict API on a plain dict): **fixed** (e38adf8). Orchestrator reproduced the sticky 500 live (256 poison entries + stream → TypeError; every later cache-miss 500s). Fix `pop(next(iter(cache)))`; 4 red-first tests (unit 257-put, LIVE both caches prefill-256 → 302, re-put-at-capacity). The frozen ≤256 clause was never OBSERVED before this round — recorded.
- FINDING F2 (major·fact, `_connected = True` before `_bootstrap` → public call in the window hangs, private reader swallows its result frame): **fixed** (e38adf8). Connected flips only after bootstrap (aligns with the property's own docstring and invariant 22's posture); gated-`get_states` regression test: window → `HACommandError("not connected")` within wait_for(2), pending empty; release → result. `connected`-timing sweep: no existing test required re-timing.
- FINDING F3 (minor, ledger citations dangling — file gitignored by policy): **rebutted+fixed-in-part** — committing the ledger violates the local-ledger policy; the U5-C1..C12 rulings are now FOLDED into this report (appendix), so every code citation resolves in-tree.
- FINDING F4 (minor·judgment, unbounded `await fut`): **fixed** (e38adf8) — `_CALL_TIMEOUT_SECONDS = 30.0` module constant, `wait_for` → `HACommandError(... timed out ...)`; black-hole-no-drop test (monkeypatched 0.2s), session survives, next call works.
- FINDING F5 (nit·fact, "not reachable" misdiagnoses MA 401/403): **fixed** (e38adf8) — our own spec-unpinned message reworded "Music Assistant is not available"; both arms byte-equal pinned.
- FINDING F6 (nit·judgment, correlation pinned by identical results): **fixed** (e38adf8) — `resolve_media_echo` knob (extend-only); 4 concurrent calls with distinct cids assert per-id results; mutation (LIFO `_resolve_pending`) fails it, reverted grep-confirmed.
- Orchestrator verification: diff reviewed line-by-line (eviction, connected-flip placement, timeout wrap, message reword); live boundary probes (both caches) 302 + bounded; trio after `uv sync --frozen`: `1068 passed, 3 skipped` / clean / clean.
- UNKNOWN update: the suite hangs (>300s, zero output) only when a PREVIOUS killed-but-orphaned pytest instance is still alive (concurrent suites contend); two back-to-back clean runs after orphan cleanup: 49.28s / 44.68s, both 1068/3. Operational note: kill orphans before re-running.

## Review round 2
Reviewer (fresh sub-agent, worktree at e38adf8): verdict **approve**.
Round-1 fixes F1/F2/F4/F5/F6 all re-verified by reading AND independent
probes (re-ran the LIFO mutation proof; late/duplicate result frames
ignored without asyncio warnings; single `_connected = True` write,
bootstrap-failure retry path green). Fresh adversarial pass found no
exploitable defect: uri-keyed caches are self-consistent (uri IS the
shared MA/HA identity — judge), signed-cache trust within the frozen
TTL design, CR/LF Location cannot split headers (transport abort only),
ignored params provably never read, no listener thread/task leaks
(my clean full-suite 45.51s). Report NOT-VERIFIED note on the
malformed-SUCCESS arms CLOSED by the reviewer's probe (answers the not-
connected 0 as documented).
- FINDING F7 (minor·judgment, control-char Location → bare transport abort): **fixed** (orchestrator, follow-up commit) — `_redirect` refuses CR/LF stored artwork as 70 (D1 completeness: DB-sourced malformed is the client's wrong id); `_signed_url` extends its malformed-SUCCESS check to control chars (HA-side break → not-connected 0, consistent with the empty/non-str ruling). Red-first (control-char seed failed pre-guard), clean-row control 302 in the same state.
- Gates after fix: `1069 passed, 3 skipped` / `All checks passed!` / `99 files already formatted`.

FINAL STATE: round 1 request-changes (blocker+major fixed e38adf8), round 2
approve (+F7 hardening). Intent 6 unit sequence complete; U5 is the last
unit.
