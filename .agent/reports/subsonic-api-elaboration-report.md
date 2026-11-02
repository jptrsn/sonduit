# Report — intent 6 `subsonic-api` elaboration (2026-11-02)

UNIT subsonic-api (elaboration): COMPLETE

GO/NO-GO CHECK
  What it was: produce `.ai-dlc/subsonic-api/intent.md` + five unit specs
  covering every decision the task named — Subsonic/OpenSubsonic endpoint
  behaviour grounded in **primary sources** (the way intent 5 did for MA
  2.10.6), not memory or fixtures; auth model settled (the four documented
  mechanisms, per-user credentials); the `/rest/*` vs Ingress duality
  (invariant 14) settled; every surface classified read-only-over-repos
  or honestly-refused; §6 LOCKED decisions untouched (§6.7 "expose the
  existing metadata" survives literally — no spec change needed);
  invariants respected (2, 4, 5, 6, 7, 8, 9, 10, 12, 14, 16, 17, 20, 21,
  23, 25, 28 — each cited at its decision); AGENTS.md ask-before-adding-
  a-dependency satisfied with **zero** new dependencies (stdlib
  `hashlib`/`secrets`, httpx/FastAPI/Pydantic already present);
  quality_gates per unit (backend trio — no unit touches `frontend/`);
  Completion Criteria phrased as OBSERVED behaviour; build steps sized
  one-per-fresh-sub-agent-session (standing rule restated in "Pipeline
  re-instantiation notes"); backlog "Next up" updated.
  Did you run it:        YES
  What you observed:
  - All six design forks put to the human and answered 2026-11-02, then
    the whole contract + unit chain explicitly approved ("Approve — write
    the specs"): Q1 media = 302 to HA for `/media/` file items + honest
    error 0 otherwise (rejected: MA full-track serving — physically
    impossible, facts 9/10; byte-proxy — invariant 9; 30s-preview redirect
    — a lie); Q2 auth = schema-v4 `subsonic_credentials` (recoverable
    password secret + hashed API keys, operator bootstrap via options);
    Q3 stars = schema-v5 `user_ratings.starred_at`; Q4 formats =
    JSON+JSONP, `f=xml` → error 0; Q5 = both API families (legacy as thin
    aliases); Q6 `getCoverArt` = 302 to the MA artwork URL. All six are
    D-decisions with WHYs in `intent.md`.
  - **Mid-session correction, then re-approval:** after the initial
    approval, source-verification of the D8 redirect against HA core
    2025.10.2 (OBSERVED #5) proved the contract's `?token=` query-auth
    claim false. It was surfaced to the human per AGENTS.md; the human
    re-approved replacing it with the WS `media_source/resolve_media`
    signed-URL flow over the existing `ha_listener` (302 to HA's signed
    URL verbatim; drops `HAConfig.base_url`, the `HA_BASE_URL` option,
    and every sonduit-composed token URL). Fact 11, D8, U5 and the
    backlog all record the correction and its provenance; re-litigation
    is fenced off in both files.
  - Contract is complete: envelope/auth/system (U1, tdd), catalog both
    families (U2), search/star/rate/scrobble/now-playing + schema v5
    (U3), five playlist endpoints over the frozen repos (U4), media
    redirects (U5). Each unit spec quotes its frozen shapes verbatim and
    owns exactly its route module + test file + one `include_router`
    line; U1 additionally owns the `MIGRATIONS` mechanism + bootstrap.

OBSERVED — actions you took and results you saw (primary sources, source reads, gate runs)
  - Fetched subsonic.org's API reference (api.jsp) → pinned the auth
    params (`p` clear/`enc:`+hex, `t`=`md5(password+salt)`, `s`,
    `apiKey`), required common params (`u,v,c` → error 10), the error
    code set (0,10,40,50,70 + the OS 41–44), `scrobble` `submission`
    default, `star`/`setRating` id-vs-albumId/artistId params, and the
    role list clients gate on (D2/D3/D6/D9).
  - Downloaded the OpenSubsonic spec repo's raw endpoint markdowns and
    its built `openapi.json` (453 KB) into the session scratchpad →
    pinned required response fields (`Child{id,isDir,title}`, `AlbumID3
    {id,name,songCount,duration,created}`, `ArtistID3{id,name}`,
    playlist `{id,name,songCount,duration,created,changed}`,
    `openSubsonicExtensions` shape), envelope `error.helpUrl`,
    `serverUrl` no-trailing-slash, `type`/`serverVersion`/`openSubsonic`
    on every response, `getScanStatus {scanning,count}`, the stream-
    must-not-count rule, and `getCoverArt`'s id = the **coverArt** id
    (facts 3/6/7/8/12).
  - Indexed both into docs-mcp (`subsonic-api`, `opensubsonic`; both
    scrape jobs completed 2026-11-02) — review-round grounding for the
    construction phase.
  - Read MA 2.10.6 source (raw `music-assistant` at the 2.10.6 tag) →
    webserver registers ONLY `/preview`, `/api`, `/api-docs*`
    (`controllers/webserver/controller.py:327–341`); `PREVIEW_TOKEN_TTL
    = 60` and the preview is "a 30 seconds preview audioclip"
    (streams/controller.py:1711); every stream-server route
    (`/flow`, `/single`, `/source`, `/command`, `/announcement`) is
    session-gated (streams/controller.py:521–545); `filesystem_local`
    items carry `url` = the raw filesystem path (`url=artist_path` :2733,
    `url=album_dir` :3266). Together: MA physically cannot serve a full
    local track to a Subsonic client (facts 9/10) — the Q1 rejections.
  - Read HA core 2025.10.2 source → `LocalMediaView` at
    `GET /media/{source_dir_id}/{location:.*}` (`media_source/
    local_source.py:277–334`, registered `media_source/__init__.py:79–80`),
    a `HomeAssistantView` whose gate is `KEY_AUTHENTICATED`
    (`helpers/http.py:60`); `components/http/auth.py` `auth_middleware`
    (211–244) accepts **only** `Authorization: Bearer` or `?sign=`-signed
    requests (`async_validate_signed_request` 175–198) — **no `?token=`
    path exists**; the canonical external-playback URL is the WS command
    `media_source/resolve_media` (`media_source/http.py`
    `websocket_resolve_media`) returning
    `media_player/browse_media.py::async_process_play_media_url` (35–65:
    signs HA-pointing paths; `/media/` not in `PATHS_WITHOUT_AUTH` 27–31)
    via `http.auth.async_sign_path` with `expires` default
    `CONTENT_AUTH_EXPIRY_TIME = 3600 * 24` (`media_player/const.py:15`);
    the HA frontend comment "Resolved URLs are signed and valid for 24
    hours" (frontend `src/data/media_source.ts`). This killed the
    original D8 and grounds the re-approved one (fact 11).
  - Read the existing seams the contract builds on: `main.py` (Ingress
    middleware → `request.state.ingress_path`, router-include point,
    `app.state.ha_listener`), `db/{schema,database,repositories,
    playlists,users}.py` (`SCHEMA_VERSION` 3, idempotent `migrate()`,
    the rating/`update_playback_stats`/playlist primitives), `ma/client.py`
    (`get_item_by_uri`), `ha/listener.py` (auth+`_call` id-correlation),
    `tests/{conftest,ma_fixtures,ha_ws_mock}.py` — no duplication; every
    decision cites the primitive it reuses.
  - Ran the full gate suite as the elaboration baseline (nothing in
    `frontend/` or `backend/` touched by this session — `.md` files
    only): see GATES tails; matches the intent-5 close baseline exactly
    (660/3-skip, 305, 38) — a clean foundation for U1's red run.

NOT VERIFIED — implemented but not exercised, and why
  - (Elaboration produces specs, not code — nothing is implemented.)
  - Real HA issuing a signed URL and `LocalMediaView` serving bytes
    (Range, token auth) end-to-end: container/operator-side —
    manual (human) read-only smoke only; tests mock the WS command.
  - Reachability of the signed URL's host from a LAN client (`get_url
    (hass)` operator config): NOT-VERIFIED, recorded in intent.md.
  - Real Subsonic-client conformance (Symfonium / Ultrasonic / DSub):
    never claimable from `TestClient`; recorded as the first manual
    acceptance step for U5's report.
  - Supervisor/container parse of the new `SUBSONIC_*` `app/config.yaml`
    options (invariant 20 consumer): container checks are manual (human)
    per the tests-only device policy.
  - `X-Forwarded-Proto`/`X-Forwarded-Host` + Ingress `serverUrl`
    composition behind a real reverse proxy: tests cover the header
    shapes only.

DEVIATIONS — anything not done as the unit specified
  - The human-approved contract text was amended mid-session (fact 11
    `?token=` → WS signed-URL) **with the human's explicit re-approval**
    — the only change to an approved decision; recorded in fact 11, D8,
    unit-05, and the backlog so it reads as history, not drift.
  - `f` param default is `json`, not subsonic.org's documented `xml`
    (xml is refused with error 0) — recorded in D4 as an accepted
    deviation; JSONP is supported for the few legacy callers.
  - `scrobble`'s `time` param is accepted-and-ignored (stamp is
    `now_utc()`, invariant 16) — recorded in unit-03 as a deviation
    against the spec param.
  - Report named `<intent>-elaboration-report.md` per the intent-3/4/5
    precedent rather than the `unit-NN-` template (this is not a unit
    report); structure follows the template sections.
  - No commits: five new `.ai-dlc/subsonic-api/*.md`, one report, and
    two backlog edits sit in the working tree, per the AGENTS.md rule.

GATES
  uv run pytest -q:          `660 passed, 3 skipped, 1 warning in 36.42s`
                             (1 warning pre-existing — matches intent-5
                             baseline)
  uv run ruff check .:       `All checks passed!`
  uv run ruff format --check .: `78 files already formatted`
  npm run test:unit:         `Tests  305 passed (305)`
  npm run lint:              clean (eslint, no output)
  npm run build:             `✓ built in 1.38s` (pre-existing chunk-size
                             advisory only)
  npm run test:e2e:          `38 passed (1.2m)`
  (baseline at main @ 7f3e251 — this session added only markdown;
  frontend gates run anyway per the intent-5 report precedent)

UNKNOWN — behaviour that could not be explained
  - none
