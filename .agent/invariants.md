# Invariants — sonduit

Established facts and settled decisions. Each entry has a **WHY** — a change
that conflicts with a numbered invariant is a fact-check against that WHY, not
a style opinion. Append new entries at the end; never renumber. Code that
contradicts an invariant is either a bug or the invariant is stale — stop and
surface it, do not silently pick a side.

## Index

| # | Invariant | Area |
|---|---|---|
| 1 | SQLite always opens in WAL mode | data layer |
| 2 | Lazy insertion is the only write path into `tracks` | data layer |
| 3 | `date_added` is stamped UTC exactly once, at row creation | data layer |
| 4 | One row per `(provider, provider_item_id)`; cross-provider dedup is query-time only | data layer |
| 5 | No ORM — raw SQL via aiosqlite | data layer |
| 6 | Per-user state lives in user-scoped tables, not on `tracks` | data layer |
| 7 | `user_id` resolves from `X-Remote-User-Id`, missing header → default user | identity |
| 8 | All Music Assistant calls go through the `app/ma/` client module | architecture |
| 9 | sonduit never re-streams or buffers audio | architecture |
| 10 | All API and static routes honor `X-Ingress-Path` | architecture |
| 11 | Stack: FastAPI + aiosqlite + Pydantic v2, uv-managed, in `backend/` | stack |
| 12 | Offline sync covers local-library files only | scope guard |
| 13 | Inbound external scrobble ingestion is parked (out of v1) | scope guard |
| 14 | Ingress serving: bare path + `X-Ingress-Path` prefix, strip before routing | architecture |
| 15 | DB file at `$SONDUIT_DATA_DIR/sonduit.db`, else `/data/sonduit.db` if present, else `./data/sonduit.db` | data layer |
| 16 | All DATETIME columns store UTC ISO-8601 TEXT stamped by `app.db.now_utc()` | data layer |
| 17 | One shared aiosqlite connection is the single writer and reader | data layer |
| 18 | MA is reached only through its command API; config `MA_BASE_URL`/`MA_ACCESS_TOKEN`/`MA_STREAM_BASE_URL` from the environment, with `MA_ACCESS_TOKEN` overridable by the app-DB-stored sign-in credential (app-distribution D3, 2026-12-03) | architecture |
| 19 | Provider scope: `provider_config` tracks exactly the active MA music providers; missing row ⇒ in scope; enforced in browse/search | architecture |
| 20 | HA app options are consumed by the app itself: the image entrypoint (`app/ha_options.py`) reads `/data/options.json` and applies non-empty options to the environment before execing uvicorn | architecture |
| 21 | HA event transport: `app/ha/` is the sole HA WebSocket client (websockets asyncio API); D8 config resolution; `old_state is None` is the bootstrap/seed marker | architecture |
| 22 | A failed HA WS command (`success: false`) ends the session (→ reconnect with backoff); never a connected-but-unsubscribed session | architecture |
| 23 | App-level exception handlers are registered for specific exception classes only, never base classes (the providers.py pattern); the playlist D7 422 contract is enforced by router-local conversion | architecture |
| 24 | Static dir resolved once per app: `SONDUIT_STATIC_DIR` → `<repo-root>/frontend/dist` → `backend/app/static` | architecture |
| 25 | The SPA never sets identity headers; identity is the proxy's (supervisor-injected) input and invariant 7's resolution is the single source of truth | architecture |
| 26 | The e2e harness builds `frontend/dist` itself (in `scripts/start-e2e.mjs`) and its spec asserts the U2 placeholder is not what is being served | architecture |
| 27 | U4 frontend contracts: VirtualTable row/window rules, `onApproachBottom` once-per-`rows.length`, the `#/providers/:id?path=` stack + computed-`..` breadcrumb, tree top = path-less browse (backend defaults `{id}://`), e2e `workers: 1` | architecture |
| 28 | U5 frontend seams: the two `sonduit:*` CustomEvents are the only sanctioned cross-component refresh, stars = `rating/20` ⇄ `round(stars*20)`, Library pages of 200, stable e2e seeds | architecture |
| 29 | U6 rule editor: smart rows keep both D6 context-menu actions (no kind-gating prop), dialog is the third event publisher, all editor controls render from the live catalog, smart rules span the whole table (e2e zeroes foreign ratings) | architecture |
| 30 | The playlist mirror compares membership with a STATELESS `playlist_tracks` read — memoizing pushed URIs is forbidden (cold-boot write storm); mirror stays the intent's only MA-write surface, default off, hooks via `request_mirror_sync` on both playlist surfaces | architecture |
| 31 | A command result fire is SCHEDULED as a strong-ref task — awaiting `listener.call` inline from `handle_command` self-deadlocks the listener's sole reader; exactly one result frame per command path | architecture |
| 32 | No top-level `url` on a MA item; eligibility is `app/sync/eligibility.py` only, and only `LOCAL_TRACK_FLAT_URL` may carry a flat `url` — **OPEN: the track-mapping half of the path source is unforked (PR #53 / B3)** | architecture |
| 33 | The `/api/sync` surface is gated by `authenticate_sync`: identity is the credential row (never an `X-Remote-User-*` header), its 401 handler is registered for `SyncUnauthorized` alone, and the credential matrix may never be forked to read query params or a second secret store | architecture |
| 34 | The sync manifest is STATELESS: its `version` is the frozen sha1 over sorted `track_id\|path_token\|mtime\|size\|sha256` of all members, recomputed per request, with reasons read only from U1's rule — no server sync-state table, no widening beyond the five U4 terms, and **no dependence on a request parameter** (the version is identical under any `max_bytes`) | architecture |
| 35 | The signed-URL leg has ONE implementation and ONE pair of caches (`app/ha/media_signing.py`), shared by IDENTITY (re-import, never copy) by the Subsonic redirect and `GET /api/sync/file/{track_id}`; every HA failure arm folds to one observable per surface and no surface composes a URL or a query | architecture |
| 36 | `playback_history` has ONE writer module (`app/db/history.py`) and two deliberate failure disciplines — telemetry swallows and never moves a counter, Subsonic/Sync ride their writer's frame and do not; seed writes zero rows; `user_id` is stored as-is with honest NULL and never resolved from a header | data layer |
| 37 | `/api/stats` registers no handler, writes nothing, and takes identity only from the header; D4's affinity math and its constants live only in `app/db/history.py` and `AFFINITY_W` keys name the weights | architecture |
| 38 | `/api/library/surprise` is the same read-only surface as 37 and draws with Efraimidis–Spirakis keys `u ** (1/w)` in DRAW ORDER over the RAW affinity, flooring only the weight; it imports D4's math (never restates it) and reads candidates unpaged | architecture |
| 39 | The published image comes only from `.github/workflows/build-image.yaml`: root context + the builder's `file: "app/Dockerfile"` input, tags = config version + `latest`, `secrets.GITHUB_TOKEN` auth, the fork guard on every job, and `scripts/test_build_workflow.py` wired into `CI / gates` | build & distribution |

## Data layer

**1. SQLite always opens in WAL mode** (`PRAGMA journal_mode=WAL`, plus
`foreign_keys=ON`, sane `busy_timeout`).
WHY: NFR-1 — the event listener writes metrics while browse/search queries
read; WAL is what makes concurrent read/write safe on a home server.

**2. Lazy insertion is the only write path into `tracks`.** A row is created
only on (a) explicit playlist inclusion, (b) rating assignment, or
(c) a tracked playback/scrobble event. Browsing and searching never write
`tracks`.
WHY: US-05 / FR-2.2 — the catalog must not bloat by indexing everything the
user merely looked at; the local DB stays a lightweight, meaningful subset.

**3. `date_added` is stamped in UTC exactly once, at row creation.** It is
never rewritten on updates.
WHY: US-06 — the lazy-insert moment is the semantic anchor for
"recently added" queries; rewriting it on later updates destroys the meaning.

**4. One row per `(provider, provider_item_id)`** (unique constraint
`uq_provider_track`). Cross-provider duplicates of the same real-world track
are collapsed **at query time** via MusicBrainz IDs (fallback: normalized
title/artist/album + duration bucket) — never merged in storage.
WHY: spec §6.2 — each provider's item-ID space is its own; storage-level
merging would lose provenance and make per-provider playback impossible.

**5. No ORM.** All SQL is raw, via aiosqlite.
WHY: spec §6.6 — pragmas, WAL, and covering compound indexes must stay
explicit and tunable; an ORM hides them.

**6. Per-user state lives in user-scoped tables, not as columns on `tracks`.**
`user_ratings (track_id, user_id, rating 0–100)`; `playlists.user_id`. Global
`play_count` / `skip_count` stay on `tracks` for v1.
WHY: spec §6.1 — multi-user data model decided at the schema level now so
single-user installs are a special case of the same schema, not a migration.

**15. The database file lives at `$SONDUIT_DATA_DIR/sonduit.db` when the env
var is set, else `/data/sonduit.db` when `/data` exists (the HA Supervisor's
persistent mount), else `data/sonduit.db` relative to the CWD.**
WHY: the Dockerfile already exports `SONDUIT_DATA_DIR=/data`, so the container
needs no change; dev host runs have no `/data` and should work without env
vars. Pinning the order keeps "where is my data" answerable in every
environment without magic.

**16. All DATETIME columns store UTC as ISO-8601 TEXT (`YYYY-MM-DDTHH:MM:SS.ffffffZ`),
stamped on the Python side by `app.db.now_utc()`.**
WHY: lexicographic order equals chronological order (list ordering by
`date_added` relies on it), the value is timezone-unambiguous without SQLite
UTC-assumption quirks, and one helper keeps invariant 3 (stamp exactly once)
enforceable. `tracks.rating` (spec §4) stays in the DDL but is never written
by the repository layer; per-user ratings live in `user_ratings` (invariant 6).

**17. One shared aiosqlite connection is both the single writer and the
reader.** Write paths open explicit `BEGIN IMMEDIATE` transactions
(`Database.transaction`); autocommit is otherwise on.
WHY: aiosqlite serializes every command on a per-connection queue, and WAL +
`busy_timeout` (invariant 1) is what makes concurrent read/write safe for a
single-container sidecar (NFR-1). A writer/reader pool would add complexity
without a proven need; the unit spec's "single writer connection or queue"
is satisfied by the minimal form.
CAVEAT (U3 review, 2026-11-03): `transaction()`'s reentrancy is a
connection-state pass-through (`in_transaction` → join), so a batch frame
that straddles `await`s also absorbs any *other* request's writes opened
inside it — if the batch rolls back, those absorbed writes vanish while
their callers already saw success. Production today cannot trigger it (no
`tracks` deleter exists), but any future mid-batch failure source
(deleter, MA-sync prune) must either pre-validate to make rollback
unreachable or make `transaction()` owner-token-based before batching
writes.

## Identity

**7. `user_id` resolves from the Ingress `X-Remote-User-Id` header; a missing
header resolves to the single default user.**
WHY: Ingress single-user installs send no per-user identity; the app must
degrade to one user rather than fail.

## Architecture

**8. All Music Assistant calls go through the `app/ma/` client module.** No
other code imports httpx for MA calls.
WHY: unit-03 spec — one seam that is mockable in tests, and the single place
where MA's stream-URL/token-flow quirks get pinned down and verified against
the MA docs.

**9. sonduit never re-streams or buffers audio.** Stream URLs are short-lived
and resolved through Music Assistant per request; the playback-plan API
returns them, it does not proxy bytes.
WHY: spec §6.3 — sonduit is a metadata/sync sidecar; re-streaming would make
it a media server and pull in caching, gapless, and bandwidth concerns the
project explicitly does not want.

**10. All API and static routes honor `X-Ingress-Path`.**
WHY: Ingress serves the app under a per-install path prefix; any route that
ignores the header 404s in production while working in dev.

**14. Ingress serving: the app serves all routes at the bare path AND under
the `X-Ingress-Path` prefix; when the header is present the middleware
strips the prefix before routing, and `request.state.ingress_path`
(normalized prefix, `""` for absent/root) is the single source of truth for
absolute URL generation.**
WHY: The HA Ingress docs say the header "may be filtered to obtain the base
URL" but do not document whether the proxy rewrites the forwarded path;
production HA forwards without the prefix while local dev/curl sends the
full path with the header. Serving both shapes keeps invariant 10 true in
both environments. Later units (ingress-ui asset URLs, playback-plan stream
hints) must build absolute URLs from the header, never a hardcoded prefix.

**18. sonduit reaches Music Assistant only through its command API:
`POST {MA_BASE_URL}/api` with JSON `{"message_id", "command", "args"}` and
`Authorization: Bearer {MA_ACCESS_TOKEN}` (header omitted when the token is
empty); results come back as raw JSON. v1 commands: `providers`,
`music/browse` (path-based), `music/search`, `music/tracks/preview`.
Config: `MA_BASE_URL` (default `http://homeassistant:2291`),
`MA_ACCESS_TOKEN` (default empty), `MA_STREAM_BASE_URL` (default: base URL
with the port +2 — MA's stream server default). MA 2.10.x has no per-item
full-track stream-URL command: full-track stream URLs are queue-session
URLs minted when playback starts, so `get_stream_url` returns the item-keyed
preview token URL MA does provide (60s TTL).**
WHY: verified against the MA 2.10.6 source + music-assistant docs
(2026-10-13, unit 03) — MA 2.9+/2.10 removed the legacy REST routes in favor
of the command API, browse is path-based, and 0 of 186 API commands return a
stream URL for an arbitrary (provider, item). Fixtures in
`backend/tests/ma_fixtures.py` mirror the MA 2.10.x model shapes
(music-assistant-models 1.1.205). Intent 5 (playback plan) must build
full-playback URLs via the queue flow (`player_queues/play_media` + queue
session on `MA_STREAM_BASE_URL`), not by assuming a per-item stream-URL
endpoint — see blocker B2.

**19. Provider scope (US-01): `provider_config (provider_id, enabled,
updated_at)` tracks exactly the active MA music providers. Reconcile runs
at app start and on `POST /api/providers/refresh`: newly-active providers
are seeded as enabled, rows for providers that are no longer active are
removed, and user flags on surviving rows are preserved. A provider with
no row is in scope (default = all active). Scope is enforced at the API
layer: browse/search targeting an out-of-scope provider → 404
`provider_disabled`; unfiltered search spans the active in-scope
providers only (empty scope → empty result, no MA call).
Enable/disable is `PUT /api/providers/{id}/config` — an upsert, so scope
stays configurable before the first successful reconcile and while MA is
unreachable (scope is local state).**
WHY: US-01 — the catalog scope is a per-install user choice that must
survive restart and MA provider churn, and must be *enforced*
(browse/search only serve in-scope providers), not merely displayed.
"No row = in scope" keeps first run and the MA-down window at the
documented default without a seed flag — flipping it to out-of-scope
would empty the catalog until the first reconcile. Dropping rows for
gone providers keeps the table answerable ("which providers do we pull
from") and prevents a stale disabled flag on a vanished provider.
Startup reconcile failure only logs (unit 03 criterion 6: an unreachable
MA must never block app start).

**20. HA app options are consumed by the app itself.** The image CMD runs
the entrypoint `app/ha_options.py` (`uv run --frozen --no-sync python -m
app.ha_options`): it reads `/data/options.json` — the file the Supervisor
writes the configured options to — and applies every non-blank string
option to the environment under its own name, then `execv`s uvicorn in
the exact form the image was verified with (unit 01 report:
`uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8099`).
`--no-sync` is load-bearing, not belt-and-braces: the venv is baked by a
root-owned `RUN uv sync` layer that runs *before* `COPY backend/`, so at
runtime (uid 1000) uv's editable-install freshness check sees a stale
project and attempts a re-sync that fails with EACCES on the root-owned
`.venv` — a container restart loop observed in container verification
2026-10-13 (`--no-dev` does not fix it; the re-trigger is the project
freshness check, not the dev extras). The runtime environment is
immutable by design; the pinning test asserts the exact CMD form.
The Supervisor does **not** inject app options into the container's
environment; the HA developer docs describe the app's own script parsing
`/data/options.json` (developers.home-assistant.io/docs/apps/configuration,
"App script"; tutorial "Bonus: Working with app options"). A missing file
(dev host), an empty/blank/non-string value, or a malformed file leaves
the environment untouched — the plain env-var configuration (invariants
15/18) stays the fallback, and a broken options file never blocks app
start (unit 03 criterion 6 shape).
WHY: unit 04's "HA app options" deliverable (Settings → Apps → Sonduit)
was dead configuration without a consumer — the first round-1 review
finding F1 (major, fact). The entrypoint indirection looks removable
("just run uvicorn"); it is not — reverting the CMD to bare uvicorn
silently drops the options consumer (the pinning tests in
`tests/test_app_packaging.py` exist to make that loud).

## Stack

**11. Backend stack is FastAPI + aiosqlite + Pydantic v2, uv-managed, in
`backend/`.**
WHY: spec §6.6 — locked decision. Swapping any of these is a spec change, not
a refactor.

## Scope guards

**12. Offline file sync covers local-library files only** — what Music
Assistant can legitimately hand out. No offline download of licensed streams.
WHY: spec §6.4 — licensing; downloading Spotify/Tidal/etc. content is out of
scope, full stop.

**13. Inbound external scrobble ingestion is parked (not in v1).** No Last.fm
history pull, no scrobble webhook endpoint, no inbound scrobble API in v1.
WHY: spec §7 — the mechanism is unvalidated (Last.fm has no public webhook;
`recenttracks` polling is only a hypothesis). Building it now would freeze an
unproven design.

**21. HA event transport (intent 2, unit 01): `backend/app/ha/` is the sole
WebSocket client for the Home Assistant event bus, on the `websockets`
asyncio API (the only new runtime dependency in intent 2; invariant 11's
stack otherwise unchanged). `HAConfig.from_env()` resolution (D8):
`HA_WS_URL` override → supervisor proxy `ws://supervisor/core/websocket`
(when `SUPERVISOR_TOKEN` present) → `HA_BASE_URL` (default
`http://homeassistant:8123`) as `ws(s)://<host>/api/websocket`; token
`SUPERVISOR_TOKEN` → `HA_ACCESS_TOKEN`; no token → `enabled=False` and no
connection attempt. `HAEventListener` authenticates with
`{"type": "auth", "access_token": ...}`, bootstraps via `get_states`, then
subscribes to `state_changed`; it delivers only `media_player.*` state
changes as `(entity_id, old_state, new_state)` with the raw state dicts —
**`old_state is None` is the bootstrap/seed marker** everything downstream
keys on. With `command_callback`/`command_event_type` set, a second
`subscribe_events` on the SAME connection is part of the contract — one
subscription per event type, never a second client (intent 7 D1/D2, approved
2026-11-07) — and either subscription failing ends the session (invariant 22
unchanged). Reconnect is forever: exponential backoff 1 s → 30 s cap, constant
60 s while `auth_invalid` persists; nothing ever escapes `start()` (D7).**
WHY: intent 2 D1/D7/D8 and the verified HA WS protocol facts (2026-10-15) —
the seed marker and the domain filter are the contract the session tracker
(unit 02) and pipeline (unit 03) are built against; changing either shape
silently breaks the whole telemetry loop, and a "simpler" single retry or a
blocking start would violate D7 (HA restarts are routine; dev hosts have no
HA at all).

**22. A `success: false` result from `get_states` or `subscribe_events`
ends the HA WS session.** The listener raises (`HACommandError`), the
session maps to the `"error"` outcome, and the reconnect loop retries with
backoff. The listener never runs a connected-but-unsubscribed session;
`connected` reflects a live session only.
WHY: review round 1, finding F1 (2026-10-15) — the shipped code logged a
failed command and continued, so a failed `subscribe_events` left the
listener reporting `connected: true` while delivering zero events and
never retrying until TCP died: exactly the "connected reflects state"
failure D7/D10 exist to prevent, and the opposite of the unit-01 report's
own ASSUMPTIONS ("the session ends → reconnect with backoff"). Units 02/03
key on `connected` as the telemetry loop's liveness signal; a zombie
session would silently disable the whole loop while looking healthy.

**23. App-level exception handlers are registered for specific exception
classes only — never base classes (the `app/api/providers.py` pattern).
The playlist surface's D7 422 contract (bad name, grammar violation, bad
item payload) is enforced by router-local conversion to
`RequestValidationError` inside `app/api/playlists.py`, not by app-level
handlers.**
WHY: playlist-engine review round 1, finding F1 (2026-10-20, PR #11): the
unit shipped app-level `ValidationError`/`ValueError` handlers, and
Starlette dispatches exception handlers by MRO, so base-class handlers
answer for EVERY route — a pydantic `ValidationError` raised inside the
telemetry route (a corrupt `pipeline.counters`) answered 422 where
`app/api/telemetry.py`'s canary comment documents a 500. The local
conversion also had to re-raise `PlaylistKindError` explicitly (it is a
`ValueError` subclass) or the kind 400s would have become 422s.
Regression pin:
`tests/test_playlists_api.py::test_telemetry_counter_corruption_still_500s`
(with a re-register-and-observe negative control for the old shape). A
future "simplification" that moves the conversion back into app-level
base-class handlers silently rewrites every non-playlist route's error
semantics. (FastAPI 0.143's `RequestValidationError` inherits
`ValidationException`, not `ValueError` — a base-class `ValueError`
handler never saw it, which is how the shipped code's `isinstance` guard
went dead.)

**24. The static dir is resolved once per app by `app.main.resolve_static_dir()`
(intent 4 D2): `SONDUIT_STATIC_DIR` env (non-blank) → that path if it is a
directory (absolute or CWD-relative) → `<repo-root>/frontend/dist` where root
is `Path(__file__).resolve().parents[2]` (`/app` inside the image) →
`backend/app/static` (the committed placeholder). `create_app` mounts
`StaticFiles(html=True)` at `/` on the resolved dir behind the existing
`is_dir()` guard; the Ingress middleware and mount mechanics are untouched,
so invariants 10/14 hold for the SPA by construction.**
WHY: intent 4 D2 — the same mounted directory must be *the Vite build output*
in dev/image (where `frontend/dist` exists, including the U3 Dockerfile
stage's `/app/frontend/dist` copy) and *the stub* in un-built checkouts,
with zero new API surface and no per-deploy configuration; the env override
is the escape hatch for any other location, and a non-directory value must
fall through rather than 404 the panel. The order is the contract: swapping
steps 2/3 would serve a stale build over an operator's explicit override,
and dropping the fallback would 404 `/` on every un-built checkout (the
`tests/test_spa_serving.py` resolution + D1-parity matrix pins all three
steps and both Ingress serving shapes).

**25. The SPA never sets identity headers** (intent 4 D7, unit-03):
`frontend/src/lib/api.ts` `apiFetch` sets no `X-Remote-User-Id`,
`X-Remote-User-Name`, `X-Remote-User-Display-Name` (and no `Authorization`)
on any request it makes — the client's URL composition (`apiBase + '/api' +
path`) and error model are its only request-side contract. Identity is a
property of the HA supervisor's proxy, which adds these headers to *every*
proxied request; server-side resolution (invariant 7: missing header →
default user) is the single source of truth.
WHY: intent 4 D7 + the verified supervisor behaviour — a client-supplied
identity value could only be spoofable noise over the proxy's own headers,
and reading one server-side from a client that can also set it would split
invariant 7's source of truth into two (one of them forgeable). The pin is
`frontend/src/lib/api.test.ts` ("never sets an identity header across
request shapes", asserting on the captured `fetch` init for bare/prefixed/
deep pathnames and GET/POST shapes); a future "convenience" that forwards
the user id from the client turns per-user scoping (owner playlists,
  owner ratings) into client input instead of proxy input.

**26. The e2e harness builds what it serves** (intent 4 D10, unit-03 CI
round): `frontend/scripts/start-e2e.mjs` runs `npm run build` before
spawning uvicorn, and `frontend/e2e/app-shell.spec.ts` asserts the
placeholder marker text is absent on every page load.
WHY: uvicorn serves `frontend/dist` (invariant 24's order), but a fresh
checkout has no dist — the app then serves the U2 placeholder at
`backend/app/static/index.html`, which shares `<title>Sonduit</title>`, so
a title-only check passes on the placeholder and every later assertion
dies as "element(s) not found" pointing at app code. Observed on U3's CI
maiden flight: both shapes failed in the `e2e` job while local runs
passed — truthfully, because a local build gate had left a `dist` behind;
the harness was never observing a fresh tree (AGENTS.md's two-claim rule).
Removing the build step to "speed up e2e", or the guard because "the
title already checks it", silently reinstates the misattribution.

**27. U4 frontend contracts (intent 4, unit-04): the central table is the
one `VirtualTable` (`src/components/VirtualTable.tsx`) — fixed 56 px rows,
overscan 10, top/bottom spacer rows summing with visible rows to
`rows.length × 56`, and `onApproachBottom` fires at most once per distinct
`rows.length` when the last visible index is within 10 of the end. The
browse level stack lives in the hash route (`#/providers/:providerId` +
`?path=`); breadcrumb segments and the `..` row's up-navigation are
COMPUTED from the current path — never from the row: the `..` parent comes
from ONE shared helper, `parentBrowsePath` (`src/lib/browse.ts`), used by
BOTH `BrowseView` and `ProvidersTree` (strip the last `/` segment; null =
no-op at the provider top; never a trailing separator beyond `://`, never
below `{providerId}://`) — the fixture `..` row's own `path`/`provider` are
not trusted (the top-level `..` carries a fake `"root"`/"library"). Expanding a provider in the drawer
tree fetches `browse` WITHOUT a `path` query — the MA client fills the
default `{provider}://` (`app/ma/client.py`, pinned by intent-1 tests), so
tree and table show the same top level. E2e runs `workers: 1` because the
harness is one uvicorn + SQLite shared by all specs: any spec mutating
provider scope must restore it (unit-04's does, plus a defensive re-enable
in `search.spec.ts`).**
WHY: unit-05's Library pagination is built on exactly the
`onApproachBottom` contract (once per `rows.length`, re-arming on append —
the vitest pins in `VirtualTable.test.tsx` are its spec), and unit-05's
context menus mount into BrowseView's placeholder slot; a "cleanup" that
re-fires the hook per scroll or measures rows breaks lazy loading silently.
Reading `..` from the row would navigate to the fake `"root"` path → mock/MA
400 → 502 error state where the UI should go up. Adding a `path` param to
the tree's provider expansion duplicates the level under a second cache key
(tree/table cache divergence, criterion 6's "no refetch"). Restoring
parallel e2e workers re-introduces cross-spec races on the shared
`provider_config` (the scope-toggle spec vs the search journey, which needs
Spotify in scope).

**28. U5 frontend seams (intent 4, unit-05): cross-component refresh is the
two window CustomEvents — `sonduit:playlists-changed` (dispatched on every
playlist mutation; `PlaylistsDrawer` refetches on it; unit-06's rule editor
MUST dispatch it on create/save) and `sonduit:playlist-items-updated`
(detail `{playlistId, items}` from the add-items POST response; an open
`PlaylistView` replaces its rows from it, no extra GET). The star mapping
is frozen: display `rating / 20`, write `Math.round(stars * 20)` into
`PUT /tracks/{id}/rating`; MUI clear = rating 0. Library paging is exactly
`limit=200` + the invariant-27 `onApproachBottom` hook, stopping at
`rows.length >= total`, "N of M" header. E2e seeding rules: all specs share
one harness DB (workers: 1) — seed with STABLE track identities (lazy
insertion dedups) and per-run-stamped playlist names.**
WHY: D9 forbids a data-fetching/state library, so the events are the only
sanctioned cross-component channel — replacing them with prop-drilling or a
store silently un-links the drawer/items views from the context-menu flows
the events pin (unit-06's editor will be a third publisher). A divisor
"cleanup" (e.g. /10) breaks the frozen 0–100 ⇄ 0–5 contract both
`RatingStars.test.tsx` and the persistence e2e pin. Unstable e2e seed
titles re-grow the catalog on every reuse-server run and desync the exact
`200 of 253`-style totals that `library.spec.ts` pins (observed when the
context-menu spec indexed 3 rows before it — see the unit-05 report).

**29. U6 frontend contracts (intent 4, unit-06): a smart playlist's items
rows keep BOTH D6 context-menu actions ("New playlist with this track" +
"Add to playlist…") — the smart "read-only" governs ONLY the per-item
actions menu (no Remove/Move) and the readOnly stars; an `allowAddTo`-style
prop gating context-menu actions by playlist kind is forbidden (the U5
gate was reversed by unit-06 criterion 12 — reinstating it silently breaks
that criterion). `RuleEditorDialog` is the third publisher of
`sonduit:playlists-changed` (invariant 28) — callers must not
double-dispatch. Every rule-editor control renders from the live
`GET /playlists/rule-fields` catalog (D5 single source — no client-side
field/operator/bound lists). Smart rules evaluate across the WHOLE
`tracks` table, so e2e specs with rating conditions must deterministically
zero foreign rated rows on the shared harness DB (stable identities +
frozen PUT).**
WHY: criterion 12 is normative — the two flows mutate TARGET playlists,
never the smart computed membership (U5's spec text governed the item
menu, not the context menu); the reversal is pinned by the smart.spec
read-only case (both actions present, `item actions` absent). A second
dispatch doubles the drawer refetch and masks seam-wiring bugs.
Hardcoded lists drift from the grammar — criterion 11's e2e compares
against the live endpoint and fails on drift. Whole-table rules + the
shared workers:1 DB otherwise let specs pollute each other's memberships
(observed: library.spec's probe at rating 70 would leak into "Top
Rated").


**30. The mirror is stateful-free (intent 7, unit 04):** `MirrorCoordinator`
decides "unchanged" only from the stateless MA read
`music/playlists/playlist_tracks` — never from process memory. Memoizing
the pushed URI list (the original build design) is forbidden:
`library_items` carries no URIs, and a memoized cache leaves a cold
process blind, making every startup a delete-and-recreate of every
mirrored playlist — the write storm criterion 2 exists to prevent
(reviewer-endorsed contract call, unit-04 report Step-2 addendum). The
mirror remains the intent's ONLY MA-write surface: option-gated default
off (invariant 20), and every mutation trigger rides
`app.media_source.request_mirror_sync` — the six `/api/playlists` hook
lines (seven actions) AND the three subsonic playlist mutators (review
r1 Minor 1); a future mutating playlist path that skips the glue silently
stales MA until the next trigger. The MA-write-surface claim scopes
library/playlist mutations; `auth/token/create` is a credential-creation write
on the auth surface, reachable only from the sign-in callback
(app-distribution D5).
WHY: the write-storm regression is invisible to a warm-test process and
would ship through every gate; the subsonic bypass shipped once already
as a review finding. `test_cold_process_reconcile_writes_nothing` +
`test_second_sync_issues_only_reads` are the tripwires (both confirmed
load-bearing by mutation).

**31. Exactly one command result, fired as a task (intent 7, unit 02):**
`HaBridge.handle_command` must never `await listener.call(...)` inline —
the command arrives on the `HAEventListener`'s sole reader task, and
awaiting a response round-trip from inside it deadlocks the connection
(reviewer-confirmed; the unit-02 build discovered it live). The result
fire is scheduled (`asyncio.Task`, strong reference kept on the bridge,
drained by `HaBridge.drain()` before the listener stops). Exactly one
`sonduit_command_result` frame per command path — success, every error,
and even the malformed-event paths (the U2 `_settle` pattern pins the
no-second-frame property).
WHY: the deadlock is a hang, not a crash — it would surface only as the
HA connection freezing under a command while every test that injects via
direct `handle_command` (bypassing the reader) stays green. The
single-frame contract is what HA automations key `request_id` listeners
on; a double-fire silently duplicates automation actions.
**32. The local-file path is composed ONCE, in `app/sync/eligibility.py`:**
`posixpath.join(SONDUIT_MA_LOCAL_PATH, provider_mappings[*].item_id)` over a
`filesystem_local` mapping, with `available` gating only inside `eligible()`
(unit-03's reason attribution needs unavailable mappings visible to
`file_mapping`), and a traversal guard on `item_id` (absolute, `..`-segment,
or root-escaping ⇒ not eligible). The track mapping's `url` is NEVER a path
source — MA never sets it on tracks (2.10.13 `_parse_track_impl` @2437;
live-verified `url: null` on the wire) — and folder-level urls are
provider-relative directories; `setup_data`, where MA keeps the scan root,
is never read: models `ProviderConfig` never serializes it and
`config/providers/get_value` errors on `path` (intent-8 fact 7, live-verified
on the HA add-on 2026-11-25). Call sites use `eligible()`; reading a flat
`item.get("url")`, re-deriving the domain check, or hand-rolling the
`/media/` prefix or the join elsewhere is forbidden, as is giving a track
fixture a top-level `url`. The deterministic pick key is
`(provider_instance, item_id, details or "")` — total, per review F2. Track
fixtures carry `url: null` (the wire shape); the one sanctioned flat-`url`
fixture is `ma_fixtures.LOCAL_TRACK_FLAT_URL`, the negative control pinned
by the AST walk in `tests/test_sync_eligibility.py`.
WHY: the flat-key drift shipped through every gate because code, tests and
fixture invented the same fictional key and agreed with each other (blocker
B3, AGENTS.md's named fixture-drift trap realized); the track-`url` reading
was the second instance of the same trap, caught only by primary-source
review (PR #53 F1). The AST pin, the drift-guard fixture, and the
composition-in-one-place rule are what make the next such drift a test
failure instead of a consensus;
`test_stream_flat_url_drift_guard_answers_honest_zero` and
`test_stream_media_item_redirects_to_ha_signed_url` fail together if the
source line moves back. (Fork CLOSED 2026-11-25 together with B3 via the
approved amendment `.agent/reports/pr53-b3-fork-a-amendment-proposal.md`.)

**33. The `/api/sync` surface is credential-gated by `app/sync/auth.py::authenticate_sync`,
and the credential row is its only identity** (local-file-sync unit-02, intent-8 D1/D2):
`Authorization: Bearer <apiKey>` (the at-rest sha256 list via
`db.subsonic_credentials.get_by_api_key`) or `Authorization: Basic base64(user:pass)`
(clear or `enc:`-hex, through the **imported** `app.subsonic.auth._password_from_param` /
`_check_password`), writing `request.state.sync_user_id` / `sync_auth_method` and raising
`SyncUnauthorized` for every other case — missing, malformed, unsupported scheme,
unknown user/key, wrong secret, or a blank-`password_secret` row. Its 401 handler is
registered for `SyncUnauthorized` alone (invariant 23).
WHY: a direct sync client is outside the supervisor proxy's trust domain, so any header
identity would be forgeable — invariant 25's lesson generalized, and the reason
invariant 7's `X-Remote-User-Id` resolution must NEVER be consulted on `/api/sync/*`
(the pin records every header name the gate looks up, so "the response was right" cannot
hide a read). Importing rather than copying the subsonic password helpers is load-bearing:
two gates over one `subsonic_credentials` table that each define "a valid secret" can
drift, and the drift direction that matters is the permissive one (the blank-secret trap
is the concrete instance — `_check_password("", "")` returns True, so the blank-row
refusal must happen before any comparison in BOTH gates). A third reason the matrix may
not be forked: accepting credentials from query params (the Subsonic `u`/`p`/`apiKey`
shape) would move secrets into URLs, access logs and referrer headers.

**34. The sync manifest is STATELESS and its `version` formula is frozen**:
`sha1("\n".join(sorted(f"{track_id}|{path_token or '-'}|{mtime or '-'}|{size or '-'}|{sha256 or '-'}"))).hexdigest()`
over ALL members, computed fresh from the rows on every request by
`app/sync/manifest.py::manifest_version`, with per-member `sync`/`reason`/
`path_token`/`mtime` read from U1's rule and nowhere else (invariant 32) — no
server-side sync-state table, no memo, no per-item delta (D3, applying
invariant 30's lesson to sync; `changed` is therefore always null at this unit).
The `size`/`sha256` terms are U4's (`unit-04-file-meta.md`), pre-committed by
D3's own shape (`intent.md:278-279`); in unmapped mode both are `None` and
render as `'-'`. **The term set is closed at five.** Every `sync: true` member
is stat'd **and hashed** whenever the media map is configured — "lazy" means
files that appear in any manifest, never the whole library — because `version`
includes `{sha256 or '-'}` and must therefore be a pure function of library
state: two requests over the same files with different `max_bytes` values
answer a byte-identical `version`.
WHY: every sync client's stored copy is keyed on this hash, so widening the
formula (adding a display field, or any sixth term) or reading membership from
anything but the frozen `app.db.get_items` silently invalidates — or worse,
fails to invalidate — every client's offline library, which is a data-integrity
failure the gates cannot see. Scoping the hash to a request's budget makes the
version a function of a caller parameter, so changing your size budget would
flip every token with zero files changed and re-download every client's
library: the spurious-invalidation twin of the failure above, and invisible to
the gates for the same reason. A server-side sync-state table is the rejected
alternative and must stay rejected: it needs migration, pruning and
invalidation, and every restart is a cold-start hazard (the exact storm
invariant 30 records for the mirror). The zero-writes claim is likewise
load-bearing (invariant 2): no tracks/playlist write path is imported, and
`file_sync_meta` is the single table the build may write — U4's digest cache,
reached only through `file_meta`, and only on a cache miss or a changed file,
so a warm build performs no write at all. A grep of this module for writer
names cannot see that delegation, so the cross-table dump is the load-bearing
pin, not the grep. Its
per-member MA lookups ride `media_api._ITEM_CACHE` — sharing that dict rather
than keeping a second one is what keeps one eviction rule and one per-URI MA
budget across the redirect and sync surfaces.
ACCEPTED ONE-TIME COST: the `size`/`sha256` terms are appended unconditionally,
so every member's token changes on the U4 merge — including in unmapped mode,
where no size or hash exists and both render `'-'`. All clients re-sync once on
that release. Per `unit-04-file-meta.md:66-67` this is correct behaviour, not
churn; it is recorded here so a later session does not read the jump as the
regression this WHY warns against. (Amendment approved 2026-11-30 on #42,
together with the U4 file-meta decisions; the formula previously named three
terms, which predated D4's fork and was never updated.)

**35. The signed-URL leg has ONE implementation and ONE pair of caches**
(local-file-sync unit-05, intent-8 §6.4): `_ITEM_CACHE`, `_SIGNED_CACHE`,
`_cache_put` and `_signed_url` live in `app/ha/media_signing.py` and nowhere else,
with the semantics they were given before the move (bounded 256, first-inserted
eviction, success-only, signed TTL 3600 s — under HA's `CONTENT_AUTH_EXPIRY_TIME`
of 24 h). `app/subsonic/media_api.py` **re-imports** them (its diff was import
lines only, its body and its frozen `SubsonicError(0, ...)` envelope unchanged) and
`app/sync/api.py`'s file route reads and writes the same two dicts through those
names; `media_api` must NOT import `signed_media_url`, the sync route's
None-returning adapter, because its frozen tests pin the raising shape. The
`_SIGNED_CACHE` key is the item URI the row composes
(`{provider}://track/{provider_item_id}`) on BOTH surfaces.
WHY: a second copy of `_signed_url`, or a second `_SIGNED_CACHE`, compiles clean and
passes every gate that does not compare object identity — and its failure is not a
wrong answer, it is a doubled `media_source/resolve_media` and `music/item_by_uri`
budget per track per window, i.e. silent HA/MA load that only shows up as load on the
operator's Home Assistant. Keying the signed cache differently on the two surfaces
breaks the sharing just as quietly while each surface still looks correctly cached in
isolation; `test_signed_entry_is_shared_with_the_subsonic_redirect` (one resolve frame
serving both) and the `is`-identity assertions are the pins that make the sharing
observable. The failure-folding is the other half of the rule: three distinct HA
failures (no listener / the listener raising inside the send window / a malformed
SUCCESS) answer ONE observable per surface — error 0 for Subsonic, `None` rendered as
the bare `503 {"error": {"type": "ha_unreachable"}}` for sync, with no `detail` —
because naming the distinction on the wire would disclose which internal part is
broken, and a 500 for a backend that is merely down would fail a sync client's retry
logic (invariant 23 permits no new handler here). Nothing in the module composes a
URL: HA's `url` is carried verbatim and no sonduit query, token or header is ever
appended (invariant 9 — the bytes path stays HA's Range-capable `FileResponse`, so
sonduit must not become a proxy or re-resolve mid-download).

**36. `playback_history` (schema v8) has ONE writer module (`app/db/history.py`),
three callers, and TWO different failure disciplines.** `record` owns no
transaction and no error handling; each writer decides both:
- *telemetry* — the pipeline's `_apply_play`/`_apply_skip` insert after the
  counter write inside the same `db.transaction()` frame, **feed-origin only**
  (the `old_state is None` seed branch writes ZERO rows and still moves
  counters), wrapped `try/except Exception` + one WARNING, mirroring
  `_fire_event_sink`: a history failure can never move a counter, another
  table, or the worker's `errors`.
- *subsonic* — `scrobble`'s true-set arm inserts inside the existing batch
  frame and deliberately does **not** swallow: the row and its `(c)`-trigger
  counter move must commit or roll back together.
- *sync* — intent 8's batch, per applied item inside its own frame
  (`source='sync'`, already admissible in the CHECK so U2 needs no schema change).
`user_id` is stored AS-IS with honest NULL (facts 1-2): telemetry reads
`context.user_id` off the delivered state dict (malformed ⇒ NULL, never raises),
the Subsonic/sync writers use the **credential row's** `user_id` —
invariant 7's `X-Remote-User-Id` resolution is NEVER consulted for attribution.
WHY: the three failure modes this records are each invisible to the obvious
test, so each needs its own pin. (a) Making `seed()` attribute, or hoisting the
INSERT out of the seed fence, silently turns every HA restart/reconnect
re-announce into a play in someone's stats — invisible to any test that only
feeds live events, which is why `test_seed_moves_counters_and_writes_no_history`
asserts the counters moved as well as the empty table. (b) Folding NULL-user
into `DEFAULT_USER_ID` (or reading a header, which the supervisor injects for the
*viewing* user, not the acting one) misattributes the cat's automations to a
person and cannot be undone retroactively — D1's rejected alternative (b),
re-pinned by the honest-NULL arm matrix. (c) "Consistency" that makes the
telemetry writer raise, or makes the Subsonic writer swallow, breaks whichever
pin the change did not consider: the counter-integrity byte-compare and the
batch-atomicity crash-point probe are pinned against each other precisely
because the two arms must differ. (d) Hoisting the telemetry INSERT out of the
counter's `db.transaction()` frame — for symmetry with a helper, or to "simplify"
the frame — commits the counter in one `BEGIN IMMEDIATE` and the row in a second,
so a failure between them leaves a moved counter with no row. It is invisible to
a byte-compare between two independently built DBs (control and faulty runs both
get the hoisted shape) and to any harness that never separates the two COMMITs,
which is why the clause is pinned structurally (`BEGIN COUNTER ROW COMMIT`, both
arms) AND behaviourally by an outside connection that must still see the
pre-delivery counter at the instant the row is written. `app/db/history.py` is the table's only
writer (the `db/file_sync.py` precedent, unexported from `app/db/__init__.py`)
and ships `record` plus `KINDS`/`SOURCES` only — the read helpers are U3's, and
an early read helper is an untested surface U3 would inherit.

**37. `/api/stats` is a READ-ONLY, self-only, MA-silent surface with one
implementation of D4.** `app/api/stats.py` registers NO exception handler and
performs no write; every route resolves identity solely through
`resolve_user_id(request.headers.get(REMOTE_USER_HEADER))` — never a query
parameter, never `request.state.sync_user_id`. The affinity expression lives
ONLY in `app/db/history.py::_affinity_terms` beside its frozen constants
(`AFFINITY_W`, `AFFINITY_WINDOW_DAYS`, `AFFINITY_RECENT_DECAY_DAYS`,
`AFFINITY_ADDED_DECAY_DAYS`), and `AFFINITY_W` keys name the WEIGHTS
(`"play"`/`"skip"`), not intent D4's term names, while the response's
`components` keys are `"rating"`/`"play"`/`"recency"`/`"recency_added"`/
`"skip_ratio"`. `tracks.rating` is never consulted (invariant 16's dead
column). The window comparison is lexicographic TEXT against `now_utc()`
(invariant 16), and `log1p`/`exp` are computed in Python, not SQL.
WHY: each clause closes a failure mode that the obvious test cannot see.
(a) An app-level `ValueError`/`ValidationError` handler added "for convenience"
would rewrite error semantics for EVERY route in the app — the invariant-23
lesson — so the absence of handlers is pinned positively by
`test_stats_api.py::test_unhandled_fault_in_a_route_still_500s` (a fault inside
each route still answers 500). (b) Reading identity from a query parameter
survives every isolation test (both users' data is present in the fixture; only
a parameter-injection probe fails), and it would let any link credit another
person's listens — the shape invariant 33 already forbids on `/api/sync`.
(c) Restating the affinity math in a second place (U4's surprise sampler MUST
import it) silently forks the human-approved formula; `history.AFFINITY_W` is
the single retuning point and a test asserts the literal dict. (d) Renaming the
weight keys to the term names reads as a clarification and breaks the frozen
`components` keys the SPA renders, so dict equality — not key presence — is
pinned. (e) SQLite's math functions are a compile-time option
(`SQLITE_ENABLE_MATH_FUNCTIONS`): the dev host's driver has them, the
`python:3.12-slim` app image's driver is unverified, and a stats surface that
500s only in production is the worst place to discover that — so the window
comparison stays lexicographic TEXT (invariant 16's whole purpose) and the
transcendentals stay in Python, beside the constants they use. (f) A `days` window whose near edge used `>` instead of `>=`
is invisible except at the exactly-at-edge row, which is why that row exists in
the fixture and why the inclusive rule is stated in the helper's docstring.

**38. `/api/library/surprise` is invariant 37's surface applied to a draw.** It
registers no exception handler, performs no write, is MA-silent, and resolves
identity solely through `resolve_user_id(request.headers.get(REMOTE_USER_HEADER))`
— never a query parameter. Beyond 37 it carries four clauses of its own, each closing
a failure mode the obvious test cannot see:

(a) **It imports the affinity computation.** `app/api/surprise.py` reads candidate
scores from `history.affinity_rows` and must never restate D4's expression
(37(c) applies to U4 explicitly). `test_surprise.py` pins the wire `score` against
`GET /api/stats/affinity` for the same tracks — a local copy of the formula would be
the very defect it exists to catch.

(b) **The floor belongs to the weight, never to the wire `score`, and is applied
after the raw score is known.** `items[].score` is the RAW affinity (it can be
negative — the corpus contains one); `max(score, SURPRISE_MIN_WEIGHT)` is only the
sampling weight. Flooring *before* the draw is the tempting simplification and it is
invisible to any "the top of the list looks right" assertion, because it leaves the
heavy rows on top while flattening `date_added` — the term D5's fresh-user promise
rests on. `test_the_weights_are_the_raw_scores_with_one_floor` separates it on three
tiers over 48 seeds; the flat-floor mutant reaches ~157 of 432 heavy-tier slots
against ~266 correct.

(c) **The output is in DRAW ORDER (key DESC), not score order.** Efraimidis–Spirakis
keys `u ** (1/w)` on `random.Random(seed)`, top `limit` keys, emitted in key order. A
sort by score DESC returns a plausible, high-affinity, seed-stable list and is wrong:
it makes the sampler deterministic in the wrong way and `seed` a no-op. The pin is
behavioural (Efraimidis–Spirakis' own result — P(lead) ∝ weight — over fixed seeds),
never an assertion that recomputes `u ** (1/w)` from the implementation's own loop;
such an assertion fails only when the code disagrees with itself, so a key-DESC→ASC
flip, a `u ** w` slip, and a dropped weight all sail through it. The unseeded arm is
pinned the same way: as an EQUIVALENCE (`SystemRandom` monkeypatched to hand out a
known value ⇒ the body equals `?seed=<that value>`), which keeps the two arms one
sampler without restating the math.

(d) **The candidate read is unpaged** (`LIMIT` at `MAX_SQLITE_INT`, the repo's
bindable ceiling) and the exclusion is `user_id = :user_id AND kind = 'play'` with a
closed near edge (`occurred_at >= cutoff`). Sampling a page and returning ten of them
makes `limit=50` and `limit=10` the same product; a `kind`-blind or `user`-blind
exclusion lets a skip, or another person's listen, ghost a track; and an open near
edge is invisible except at the exactly-at-edge row, which is why `t4 EDGE7` exists.
NULL-user plays exclude nobody — 36's honest NULL, matched by no `user_id = :user_id`.

## Build & distribution

**39. The published image comes from `.github/workflows/build-image.yaml`, and its
shape is frozen by `scripts/test_build_workflow.py`** (app-distribution unit-03,
intent D2/F8). Four clauses, each closing a failure mode no other test in this repo
can see, because the workflow never runs in CI (tests-only verification policy):

(a) **The builder's Dockerfile input is `file`, not `dockerfile`.**
`home-assistant/builder/actions/build-image/action.yml@2026.09.0` has no
`dockerfile` key; GitHub silently IGNORES an unknown `with:` input, and the action's
own fallback is `file="${context}/Dockerfile"` — with `context: "."` that resolves to
`./Dockerfile`, which does not exist in this monorepo (only `app/Dockerfile`). So the
unit contract's literal `dockerfile:` spelling is not a cosmetic variant: it builds a
nonexistent file. "Correcting" the YAML back to the spec's wording is the regression
this clause exists to prevent; the spec text is the stale side (`.ai-dlc/` is
human-owned, so the mismatch is carried in the unit-03 phase report's DEVIATIONS).
Related: `context` must stay the repo root, because `app/Dockerfile` COPYs `backend/`
and `frontend/` — apps-example's `context: "./app"` is wrong here, and
`docker-compose.yml` proves root + `app/Dockerfile` is the working pair.

(b) **`app/config.yaml` `version` is the single source of truth for the image tag**,
via `helpers/info`, and `prepare` fails a `vX.Y.Z` tag push whose tag differs
(intent D2). `workflow_dispatch` publishes the config version with no tag. The three
version sources this unit aligns — `config.yaml` `version`, the pushed tag, and
`io.hass.version` — are additionally pinned by `test_app_packaging.py`; a tag must not
become a fourth.

(c) **Registry auth is `secrets.GITHUB_TOKEN` and nothing else** (no PAT secret), and
`packages: write` + `id-token: write` are granted only on the two jobs that touch
GHCR. The builder documents the token path for GHCR; adding a PAT widens the blast
radius without enabling anything.

(d) **Every job carries `if: github.repository == 'jptrsn/sonduit'`.** Without it a
fork that copies this workflow builds on its own tag pushes and attempts to push into
`ghcr.io/jptrsn/sonduit`.
