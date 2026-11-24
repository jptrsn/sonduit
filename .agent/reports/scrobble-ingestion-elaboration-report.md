# Report — intent 8 `scrobble-ingestion` elaboration (2026-11-10)

UNIT scrobble-ingestion (elaboration): COMPLETE — **PARKED POST-MVP by
human decision 2026-11-10** (see OUTCOME below; no forks answered, no
construction, no pipeline re-instantiation).

**DEAD (2026-11-24, human decision):** Last.fm has announced charging for
API access, so the polling-only ingestion concept is retired permanently —
the "un-parking head start" is revoked. The spec chain
`.ai-dlc/scrobble-ingestion/` was deleted (it was never committed); this
report stands as the historical record of the validation. Invariant 13's
no-v1 contract stands unchanged (dead is stricter than parked); FR-2.4 and
the backlog/spec §7 parked entries carry the DEAD status. Do not re-open
without new evidence that non-commercial API access is available again.

GO/NO-GO CHECK
  What it was: produce `.ai-dlc/scrobble-ingestion/intent.md` + four unit
  specs for the parked "External scrobble ingestion (inbound-only)" item —
  and FIRST validate the mechanism against **primary sources** (FR-2.4's
  open question: no public webhook → `recenttracks` polling); if
  infeasible or ToS-blocked, report honestly and **stop** rather than
  inventing a substitute. Every external claim (API shapes, auth, errors,
  ToS) from last.fm's own pages or live keyless probes — never memory,
  never fixtures. Zero new dependencies (checked `backend/pyproject.toml`
  first: httpx present; the rest stdlib — `hashlib`/`xml.etree`/`asyncio`).
  Secret handling settled as a D-decision with its own fork (F1). Strict-
  serial backend-only unit split (no frontend need — the four frontend
  gates run as untouched-code regressions). quality_gates = the seven.
  Completion Criteria phrased as OBSERVED behaviour. Adjacent parked items
  bundled only if the validated feature were too thin — it is not, and
  none are (stated explicitly in intent.md Problem + DEVIATIONS below).
  Backlog "Next up" updated to elaborated/awaiting-approval. No
  construction, no commits. §6 LOCKED decisions untouched (none is in
  conflict; §6.1/§6.2 are consumed as-is — global counters, §6.2 matching
  order with its documented degradation).
  Did you run it:        YES
  What you observed:
  - **Feasibility verdict: GO — not ToS-blocked, with conditions the
    design satisfies.** Documented polling of `user.getRecentTracks` is
    the sanctioned inbound mechanism (facts 1–8); the ToS permits
    non-commercial use under a 100 MB storage cap and rate-limit
    obedience (facts 9–11); the "no public webhook API" premise is
    confirmed by primary evidence (fact 2). NO-GO did not trigger; the
    spec's "stop rather than invent" branch was evaluated, not skipped.
  - Two design forks put to the human (in intent.md, `status: proposed`
    until answered): **F1 (D1)** credential scope = `LASTFM_API_KEY` +
    `LASTFM_USERNAME` only, api-key-no-session (rejected: the
    `auth.getToken`/`getSession` flow — it exists for WRITE methods, would
    store the operator's Last.fm **password** for a read-only feature;
    restricted-history users get the logged error + docs instruction —
    the keyless-unobservable behaviour sits on the NOT-VERIFIED list);
    **F2 (D3)** sibling multi-match = update **all** provider copies of a
    matched track (rejected: first-row-only — arbitrary provider
    preference, conflicts with invariant 4's "collapse at query time").
    The un-parking itself (invariant 13 + spec §7/FR-2.4 flip) is the
    third human action; per the invariant header's rule it is a human
    edit on approval, never a silent build-time change.
  - Contract is complete: client+fixtures (U1, tdd — GET-only surface,
    documented-XML parse, fact-3 error shapes, no-secret-logging pins) →
    schema v6 + repository primitives + matching (U2, tdd — guarded
    "only when newer" UPDATE, `INSERT OR IGNORE` freshness, §6.2 matching
    with the no-duration degradation) → ingest cycle (U3 — cursor/pagination/
    dedup/per-event transaction) → poller + options + wiring + docs +
    full-journey acceptance (U4). Each unit quotes its frozen shapes
    verbatim and owns exactly its files (intent-6/7 precedent).
  - The task's honesty gates held: FR-2.4's "no outbound push" became a
    **pin** (every recorded request across the suite is GET
    `method=user.getrecenttracks`), not a comment; invariant 2's
    insert-prohibition is pinned by zero-created byte-compare criteria
    (update-only, D2 — structural evidence: a Last.fm event carries no
    `(provider, provider_item_id)`, an insert would fabricate an
    unplayable row); invariant 16's stamp shape is pinned via
    `external_uts_to_iso` against the exact `now_utc()` regex.
  - No blocker touched: B1 resolved (operator duty unchanged), B2
    open/upstream — this intent neither re-reports nor touches either
    (no stream-URL surface anywhere).

OBSERVED — actions you took and results you saw (primary sources, source reads, gate runs)
  - Fetched last.fm's `user.getRecentTracks` method page → pinned
    `user`+`api_key` required, `limit` default 50 **max 200**, `page`,
    `from`/`to` as UNIX seconds "in the UTC time zone",
    **"This service does not require authentication"**, the XML sample
    (`recenttracks@user/page/perPage/totalPages`; `track` children
    `artist[@mbid]`, `name`, `mbid`, `album[@mbid]`, `url`, `date@uts`,
    `streamable`, `nowplaying="true"`), and the 14-code error set incl.
    16/26/29 (facts 1/4/6/7/8).
  - Fetched the last.fm/api overview → enumerated the **complete** method
    index (album/artist/auth/chart/geo/library/tag/track/user; the
    scrobbling pair `track.scrobble`/`track.updateNowPlaying` is
    **outbound**; love/tag writes outbound) → **no webhook/subscribe/
    callback/push method exists** → FR-2.4's premise confirmed, and ToS
    2.6 ("only use web services as documented … must not gather any other
    data … in any other way") makes documented polling the only lawful
    inbound route (fact 2).
  - Fetched last.fm/api/tos → captured verbatim: 2.2 registered-user,
    2.6 documented-interfaces-only, 2.7 attribution duty attaches to
    **pages displaying** Last.fm Data (v1 displays none — no routes, no
    UI), 3.1/3.2 non-commercial-only, 4.3.4 **Reasonable Usage Cap 100 MB
    total** + "implement suitable caching in accordance with the HTTP
    headers", 4.4 rate limits "in our sole discretion" (**no published
    numeric limit — folklore 5 req/s is NOT quoted anywhere in the
    spec**), 9.3 delete-on-termination → drove D6 (store only
    sha256 hashes + ints + our-derived counters; never strings/URLs/
    images/response bodies; bounded backfill; droppable tables) and D7
    (one request per cycle, default 300 s, exponential backoff, ≥ 900 s
    cooldown on code 29/11) (facts 9–11).
  - **Live keyless probes of the real endpoint** (harmless GETs,
    `curl -s -w HTTP_STATUS` against `https://ws.audioscrobbler.com/2.0/`):
    missing `api_key` → **HTTP 400**, JSON body
    `{"message":"Invalid parameters - Your request is missing a required parameter","error":6}`,
    XML body `<lfm status="failed"><error code="6">…</error></lfm>`;
    `api_key=invalidkey123` → **HTTP 403**, body
    `{"message":"Invalid API key - You must be granted a valid key by last.fm","error":10}`.
    Two different statuses for two error classes ⇒ the client parses the
    **body** and treats status as secondary (fact 3 — OBSERVED, not
    remembered folklore). Also observed: no `format` param ⇒ XML (fact 5).
  - Fetched `last.fm/api/account/create` → redirects to login ⇒ the key
    is issued only to a **registered user** (consistent with ToS 2.2/2.6);
    the form itself is behind auth ⇒ operator duty recorded in
    `docs/scrobble-ingest.md` (U4), not asserted beyond the ToS text.
  - docs-mcp `list_libraries` → no Last.fm coverage existed ⇒
    `scrape_docs` indexed **`lastfm-api`** (job 1432fd28-8cea-49b6-9fec-
    15f520e2aafa, completed 2026-11-10T17:39Z, include-patterns scoped to
    overview/index/ToS/getRecentTracks/scrobbling/auth/REST pages) —
    construction-phase review grounding, same pattern as intent 6
    (`subsonic-api`/`opensubsonic`) and intent 7.
  - Read the internal seams the contract builds on (no duplication; every
    decision cites its primitive): `db/schema.py` (SCHEMA_VERSION 5 +
    `MIGRATIONS`/`_GuardedColumn` → the v6 tuple plan, v4's
    "new table via MIGRATIONS" pattern), `db/database.py` (`now_utc()`
    :27–34 = the exact stamp regex `external_uts_to_iso` must byte-match;
    `transaction()` reentrancy + the invariant-17 CAVEAT quoted into
    U3's criterion), `db/repositories.py` + `subsonic/annotation_api.py`
    (the (c)-trigger scrobble's documented boundary — "moves only
    play_count/last_played and inserts nothing" — adopted verbatim as
    U2's `apply_external_plays` boundary), `telemetry/pipeline.py` (worker
    isolation + `counters` dict → poller/`run_cycle` shapes), `main.py`
    (:91–99 "both set" env guard → `LastFmConfig.enabled`; lifespan stop
    ordering → poller stops with the pipeline group before
    `database.close()`), `app/config.yaml` (options+schema blocks,
    `password` schema-type precedent), `ha_options.py` (names-only logging
    → D1's no-secret-logging discipline), `tests/conftest.py`
    (`_subsonic_env_scrubbed` → `_lastfm_env_scrubbed`),
    `ma/client.py:59` + `tests/ma_fixtures.py:808–816` (transport-injection
    constructor + `MockTransport` fixture pattern → `LastFmClient` /
    `MockLastFm` frozen shapes), `pyproject.toml` (dependency list — httpx
    present ⇒ **zero new dependencies**, AGENTS.md rule satisfied without
    asking).
  - Ran all seven gates as the elaboration baseline (this session added
    only `.md` files — six new under `.ai-dlc/scrobble-ingestion/`, this
    report, backlog edits): see GATES tails; backend matches the intent-7
    close baseline exactly (1216 passed/3-skip) — a clean foundation for
    U1's red run.

NOT VERIFIED — implemented but not exercised, and why
  - (Elaboration produces specs, not code — nothing is implemented.)
  - **The authenticated success path is key-unobservable in this
    session**: live element optionality beyond the documented sample,
    whether a `nowplaying` entry carries `date` today (the 2008 doc
    sample shows one with), `from`/`to` inclusivity (`>` vs `>=`), and
    the HTTP statuses of error classes 8/16/26/29 — mocked in U1 against
    fact-1-faithful XML; **live-account smoke checklist is U4's**
    (`docs/scrobble-ingest.md`), mirroring intent 7's fact-5 pattern.
  - Restricted-history behaviour ("share listening info" disabled on the
    operator's account): keyless-unobservable; D1's rejection of
    session-key auth assumes the public-history path and documents the
    error-surface fallback — a smoke item, and a standing fork-reopen
    trigger if operators hit it.
  - Real rate-limit thresholds: ToS 4.4 publishes **no number** (fact 11)
    — the design bounds itself (1 request/cycle, ≥ 60 s floor, ≥ 900 s on
    code 29/11) and respects whatever the real limit is; observed live
    politeness = smoke item.
  - SQLite `strftime('%s', <stored 'Z'-suffixed stamp>)` (the D4 window
    arm of `apply_external_plays`): SQLite accepts the `Z` suffix, and
    U2 Step 2's window-boundary tests run on a real `db` fixture —
    recorded here as a build-time observation obligation rather than an
    elaboration claim.
  - Container parse of the five new `app/config.yaml` options
    (invariant-20 consumer) and the whole Supervisor-side flow: manual
    (human), as for every options addition (tests-only device policy).
  - ToS 4.3.4's "caching in accordance with the HTTP headers": we cache
    nothing, so there is nothing to mis-cache; header values themselves
    were not observable keyless.

DEVIATIONS — anything not done as the unit specified
  - **No parked item bundled** — explicit, not silent: the validated
    feature (client, config/secrets, schema v6, dedup, matching, guarded
    reconcile, poller, five options, operator doc, journey) is a full
    intent; every adjacent park item (share links, M3U, lyrics, scheduled
    playback, DB export, provider health page) touches other surfaces.
    The poller deliberately gets **no** status UI (that is the parked
    health-page item — D11).
  - The FR-2.4 one-liner grew two documented sub-decisions, both recorded
    rather than absorbed silently: D2 **update-only** (with the structural
    evidence — no `(provider, provider_item_id)` on an external event;
    insert-on-ingest would need a NEW decision, deliberately not spec'd)
    and D4's optional same-listen **dedup window** (default `"0"` — the
    FR-2.4 rule alone is the floor; the double-count caveat for locally-
    counted plays that other devices also scrobble is documented).
  - D4's counter rule is the spec's own "only when newer" made atomic in
    SQL; `skip_count`/`last_skipped` are deliberately NOT ingested (the
    recenttracks feed cannot distinguish a skip — inventing one would be
    the "invented substitute" the task forbids).
  - Backlog §7-mirroring table left untouched (its numbering is the
    human's spec-§7 property); the "intent 8" label is recorded in the
    Next-up paragraph as "the human's §7 numbering call at approval".
  - Report named `<intent>-elaboration-report.md` per the intent-3/4/5/6/7
    precedent rather than the `unit-NN-` template (this is not a unit
    report); structure follows the template sections.
  - No commits: six new `.ai-dlc/scrobble-ingestion/*.md`, this report,
    and the backlog edits sit in the working tree, per the AGENTS.md rule.

GATES
  uv run pytest -q:            `1216 passed, 3 skipped, 1 warning in 137.91s`
                               (1 warning pre-existing — matches the
                               stated baseline)
  uv run ruff check .:         `All checks passed!`
  uv run ruff format --check .: `110 files already formatted`
  npm run test:unit:           `Test Files 22 passed (22) / Tests 305
                               passed (305)`
  npm run lint:                clean (eslint, no output)
  npm run build:               `✓ built in 1.28s` (pre-existing chunk-size
                               advisory only)
  npm run test:e2e:            `38 passed (1.2m)`
  (baseline at main @ c0fd31e, clean tree before this session — this
  session added only markdown; frontend gates run per the
  intent-5/6/7 report precedent)

UNKNOWN — behaviour that could not be explained
  - none

## OUTCOME — human decision (2026-11-10)

The human **parked the feature post-MVP**: "Since there's no webhook,
let's park this … It's not worth including in MVP since it won't work on
push." The feasibility GO above stands (it was the task's honest
validation, and the GO/NO-GO gate was about feasibility, not product
priority); the park is a sequencing decision on a different axis —
polling-without-push doesn't earn MVP scope. Consequences, as applied:

- **Nothing locked moved:** invariant 13 (parked) and spec FR-2.4's
  PARKED marker stand unchanged — the elaboration never edited either,
  and with the park they are simply still true. The spec §7 table was
  never touched; the "intent 8" label from the task brief did not
  survive into §7 numbering (no un-parking happened).
- **No construction, no commits.** The spec chain is retained, all six
  files flipped `status: parked` (`intent.md` carries a PARKED banner),
  as the post-MVP un-parking head start; the backlog "Next up" restored
  to the intent-7 COMPLETE posture with the park recorded, and the
  Parked-list entry rewritten to post-MVP wording.
- **Standing duties at un-parking** (recorded in `intent.md`, the
  backlog paragraph, and the Parked entry): answer forks F1/D1
  (credential scope) and F2/D3 (sibling multi-match) — both never
  answered — and **re-verify facts 1–12 against last.fm's primary
  sources first** (they are dated 2026-11-10; external APIs drift,
  AGENTS.md). The docs-mcp `lastfm-api` index is kept for that re-run.
- The elaboration's verified design positions (GET-only pin, update-only
  ingest, guarded "only when newer" UPDATE, hashes-only storage,
  default-off poller, zero new dependencies) are preserved verbatim in
  the spec chain so the un-parking session starts from evidence, not
  from scratch.
