---
workflow: default
git:
  change_strategy: intent
  auto_merge: true
  auto_squash: false
announcements: []
passes: [dev]
active_pass: "dev"
iterates_on: ""
created: 2026-10-20
status: pending
quality_gates:
  - name: backend-tests
    command: "cd backend && uv run pytest -q"
  - name: backend-lint
    command: "cd backend && uv run ruff check ."
  - name: backend-format
    command: "cd backend && uv run ruff format --check ."
  - name: frontend-tests
    command: "cd frontend && npm run test:unit"
  - name: frontend-lint
    command: "cd frontend && npm run lint"
  - name: frontend-build
    command: "cd frontend && npm run build"
  - name: frontend-e2e
    command: "cd frontend && npm run test:e2e"
---

# Ingress UI: React/MUI Three-Pane SPA (Virtualized Table, Providers Tree, Rule Editor)

## Problem

Intents 1–3 shipped the entire backend: the frozen D7 playlist API
(CRUD, items, computed smart membership, `GET /playlists/rule-fields`),
the provider browse/search/scope API, telemetry status, the Ingress
middleware (invariants 10/14), and a **placeholder** static panel
(`backend/app/static/index.html` — "Scaffold shell. The Ingress UI lands
in the ingress-ui intent."). US-01…US-08 and FR-1.x are all unimplemented:
no three-pane layout, no providers tree, no virtualized table, no artwork
rendering, no star ratings, no context menus, no rule editor.

**Backend gap found during elaboration (scope guard).** The merged
backend has **no route that lists local tracks and no route that writes a
rating** (verified against `backend/app/main.py`'s router set: health,
ma, playlists, providers, telemetry). US-03 (Library view over the local
SQLite catalog) needs `GET /api/tracks`; US-04/FR-1.3 (ratings rendered as
stars, assignment = lazy-insertion trigger (b)) needs
`PUT /api/tracks/{id}/rating`. The repositories (`list_tracks`,
`set_user_rating` in `app/db/repositories.py`) already exist — only the
HTTP surface is missing. This intent ships it as a **separate backend
unit (unit-01)** with a new router, deliberately **not** an extension of
the D7 playlist contract.

## Solution

- `frontend/` — a React 19 + Vite 6 + TypeScript + MUI 7 SPA (spec §6.6),
  hash-routed, built with `base: './'` so **one build serves the bare path
  and every Ingress prefix** (D1). Served by FastAPI's existing
  `StaticFiles` mount via a small static-dir resolver that prefers the
  built `frontend/dist` over the committed placeholder (D2).
- `backend/app/api/tracks.py` — `GET /api/tracks` (paged, searchable,
  owner's rating joined) + `PUT /api/tracks/{id}/rating` (per-user,
  trigger (b)). The D7 contract is untouched.
- `app/Dockerfile` — a node build stage; the image ships the SPA.
- Test strategy (D10): **vitest** (units: api client, rule model, table,
  tree) + **Playwright** (e2e against the *real* stack: uvicorn + a
  standalone mock-MA server, both Ingress shapes). The three backend gates
  stay in force for the backend units.

## US/FR mapping

| Story / requirement | Unit(s) | How |
|---|---|---|
| US-01 (provider scope config) | U4 | drawer tree: per-provider enable/disable toggle (`PUT /providers/{id}/config`), scope refresh (`POST /providers/refresh`) |
| US-02 (expandable providers tree, browse/search) | U3, U4 | drawer tree with lazy browse levels; central table mirrors the selected level; app-bar search (`GET /api/search`) |
| US-03 (Library view, local catalog) | U1 (API), U5 | `GET /api/tracks` + virtualized Library view (incremental pages) |
| US-04 / FR-1.3 (0–100 ratings as 0–5 half-star) | U1 (API), U5 | `PUT /api/tracks/{id}/rating` + interactive MUI `Rating` (precision 0.5, value = rating/20) |
| US-05/US-06 (lazy indexing, `date_added`) | U5 (display) | backend (intent 2) already implements it; the Library view renders `date_added` |
| US-07 (static playlists, context-menu instant create) | U5 | drawer sections + row context menu: "New playlist with this track" (one `POST /playlists` with `items`), "Add to playlist…" (`POST /playlists/{id}/items`) |
| US-08 / FR-1.5 (smart playlists, nested rules, limits) | U6 | Material modal rule editor driven by `GET /playlists/rule-fields` |
| FR-1.1 (three-pane layout) | U3 (shell), U4 (tree/search) | permanent drawer / app bar / central table |
| FR-1.2 (Library + artwork) | U4 (table+artwork), U5 (library view) | inline `artwork_url` thumbnails with fallback (D8) |
| FR-1.4 (create/rename/reorder/delete static) | U5 | drawer + playlist views; reorder = per-item move (dense positions, D7) |
| FR-1.5 (smart playlists, nested rules, limits) | U6 | Material modal rule editor driven by `GET /playlists/rule-fields` |
| FR-1.6 (virtualized table) | U4 | `@tanstack/react-virtual` over every central-table view (the `VirtualTable` component U5/U6 reuse) |
| NFR-2 (UI responsiveness) | U3, U4, U5 | virtualization, lazy tree levels, debounced search, incremental pages |

## Verified external facts

Verified 2026-10-20 via docs-mcp (`home-assistant`, `home-assistant-apps`)
and the npm registry. No MA calls are made by the frontend, so MA facts
enter only where the *stored* `artwork_url` values point.

1. **HA Ingress adds `X-Ingress-Path`; path rewriting is not documented.**
   developers.home-assistant.io/docs/apps/presentation: "Ingress adds a
   request header `X-Ingress-Path` which may be filtered to obtain the
   base URL." Whether the proxy rewrites the forwarded path is *not*
   documented — which is exactly why the app serves the bare path and the
   prefixed path identically (invariant 14) and why the SPA must derive
   its URLs from the *document URL*, never from a hardcoded prefix (D1).
2. **HA Supervisor Ingress adds identity headers to every proxied
   request.** developers.home-assistant.io/docs/apps/security: "the
   supervisor then adds some headers identifying the user to every
   request: `X-Remote-User-Id`, `X-Remote-User-Name`,
   `X-Remote-User-Display-Name`." Identity therefore arrives
   server-side on every request the SPA's fetches make; the client sends
   nothing (D7).
3. **Panel entry already exists.** `app/config.yaml` declares
   `ingress: true`, `ingress_port: 8099`, `panel_icon`, `panel_title`;
   `ingress_entry` defaults to `/` (apps configuration docs, verified
   option list). No `config.yaml` change is needed for this intent.
4. **Artwork URLs are MA imageproxy URLs.** Repo-verified in intent 1
   (`app/ma/normalize.py` + `tests/ma_fixtures.py`): MA injects an opaque
   `proxy_id` into API responses; the canonical artwork URL is
   `<MA_BASE_URL>/imageproxy/<proxy_id>` (no auth in the URL; works for
   local files too). Whether the *browser* can resolve `MA_BASE_URL` is a
   deployment property (default `http://homeassistant:2291` is
   container-internal) — D8's limitation.
5. **Toolchain versions (npm registry, 2026-10-20).** react 19.3.1;
   vite latest 8.3.4 / previous-stable 6.4.4; @vitejs/plugin-react 4.7.0
   (vite-6 line); typescript latest 7.0.2 / 5.9.3 (5.x line);
   @mui/material latest 9.5.0 / v7 line 7.3.11; @tanstack/react-virtual
   3.14.21; react-router-dom 7.18.4; vitest latest 5.0.5 / 3.2.x line
   (docs-mcp pre-indexed: vitest@3.2.4); @playwright/test latest 1.64.1 /
   1.56.x line (docs-mcp pre-indexed: playwright@1.56.1); jsdom 26.1.0
   (26 line); @testing-library/react 16.3.3; @testing-library/jest-dom
   6.10.0; @testing-library/user-event 14.6.8; eslint 9.39.5;
   typescript-eslint 8.72.0; eslint-plugin-react-hooks (5.x line pinned,
   known flat-config API).

## Design decisions

**D1. One build, every path: `base: './'` + document-relative URLs +
`location.pathname` API base + hash routing.**

- Vite `base: './'` → all asset URLs in the built `index.html` are
  relative (`./assets/index-<hash>.js`). The browser resolves them
  against the *document URL*: production panel URL
  `http://ha/api/sonduit/` → `http://ha/api/sonduit/assets/…`; local bare
  `http://localhost:8099/` → `http://localhost:8099/assets/…`. The
  server receives the correct static path in all three serving shapes
  (production proxy-forwarded, prefixed+header, bare) because the
  Ingress middleware (invariant 14) already strips the prefix when
  present.
- The SPA's API base is `window.location.pathname` with trailing slashes
  stripped (`/api/sonduit` under the panel, `` bare); every fetch is
  `apiBase + '/api/…'`. This is robust whether or not the HA proxy
  forwards the prefix (fact 1) — the document URL is the same in both
  cases.
- Routing is **hash-based** (`createHashRouter`): view state lives in
  `#/<route>`, so the document path (and therefore asset resolution)
  never changes during navigation, and no server-side catch-all is
  needed for deep links — a refresh at `…/api/sonduit/#/playlists/7`
  reloads `…/api/sonduit/` and the hash restores the view.
- Known edge, accepted: a document URL *without* a trailing slash
  (`http://ha/api/sonduit`) would break relative asset resolution
  (document directory becomes `/api/`). HA's panel menu link is
  slash-terminated (`/api/<slug>/` + default `ingress_entry` `/`), which
  is the URL users actually open; the server-side duality (invariant 14)
  is unaffected either way.

WHY: the HA Ingress docs leave path forwarding unspecified (fact 1);
anchoring every browser-side URL on the document URL is the only scheme
that needs no per-deploy configuration and survives both forwarding
behaviours. A hardcoded `/api/sonduit` prefix would 404 in dev; a
`base: '/'` build would 404 in production.

**D2. Static serving: resolver prefers the built SPA, falls back to the
placeholder; no middleware change.**

- `app/main.py` gains `resolve_static_dir()`: `SONDUIT_STATIC_DIR` env
  override → `<repo-root>/frontend/dist` when it exists (root =
  `Path(__file__).parents[2]`) → `backend/app/static` (the committed
  placeholder). The existing `StaticFiles(directory=…, html=True)` mount
  at `/` and the Ingress middleware are untouched — invariants 10/14 hold
  for the SPA by construction (the existing `test_ingress_path.py` static
  tests keep passing: the SPA's `index.html` keeps the "Sonduit" title).
- `frontend/dist` is gitignored (already in `.gitignore`); the committed
  placeholder remains the fallback for un-built checkouts and for the
  current image.
- `app/Dockerfile` gains a `node:24-slim` build stage
  (`npm ci` against the committed `package-lock.json`, `npm run build`)
  whose output is copied to `/app/frontend/dist` — the same path the
  resolver computes inside the image (`/app/backend/app/main.py` →
  `parents[2]` = `/app`). Container verification of the new stage is
  manual (tests-only device policy); the resolver logic itself is tested
  with TestClient.

WHY: serving is "FastAPI under the Ingress path" (spec §1/§6.6) with zero
new API surface; the resolver is the minimal backend change that lets the
same mounted directory be *the build output* in dev/image and *a stub*
otherwise, and it is testable without a build.

**D3. The three-pane layout (FR-1.1).**

- **Left drawer** (MUI `Drawer`, permanent ≥ md, temporary below): four
  sections — *Library* (link to the Library view); *Providers* (US-02):
  one node per provider from `GET /api/providers` (inactive providers
  rendered disabled), each expandable — expansion fetches that level
  (`GET /providers/{id}/browse?path=…`, lazy, one level at a time, cached
  per path); folders expand further on demand; levels with > 300
  children render the first 300 plus a "showing 300 of N — use the table
  for the full level" note; each provider node carries a scope
  `Switch` (US-01, `PUT /providers/{id}/config`) and a Refresh action
  (`POST /providers/refresh` re-syncs scope and refetches the list);
  *Smart Playlists* and *Static Playlists*: the owner's playlists from
  one `GET /playlists` split by `is_smart`, each with a "New" affordance
  (static → name dialog; smart → the rule editor modal, U6).
- **Top app bar** (MUI `AppBar`): current view title (browse breadcrumb
  — each segment navigates to that level), the **provider search field**
  (US-02: ≥2 chars, 300 ms debounce → `GET /api/search?q=…` → central
  table switches to the search-results view; clearing returns to the
  previous view), and a refresh button for the current view.
- **Central data table** (D4): renders the active view's rows; the drawer
  tree and the table show the *same* browse data (the tree is
  navigation, the table is where row features live: artwork, stars,
  context menu, virtualization).
- MA-down states: a 503 `ma_unavailable` / 502 `ma_error` from
  providers/browse/search renders a MUI `Alert` with Retry in the affected
  pane (never a blank table).

WHY: FR-1.1 names the three panes and their contents literally; splitting
tree (navigation, bounded by the 300-cap) from table (row features,
virtualized) is what keeps both DOMs small (NFR-2).

**D4. One virtualized table, four row adapters; data sources pinned to
the frozen API (FR-1.6).**

- Row shapes (from the frozen backend, no invention):
  - `TrackRow` — the D7 playlist-item shape minus `position` (identical
    to U1's `GET /api/tracks` items): `id, provider, provider_item_id,
    title, artist, album, duration, artwork_url, play_count, skip_count,
    rating, date_added, last_played, last_skipped`.
  - `BrowseRow` — `GET /providers/{id}/browse` items (`BrowseItem`):
    folder/media_type/path/track-candidate fields.
  - `SearchRow` — `GET /api/search` items (`SearchResult`).
- One `VirtualTable` component (`@tanstack/react-virtual` v3
  `useVirtualizer`) renders the active view's rows with per-view column
  adapters: **Library** (TrackRow: artwork, title/artist/album, duration,
  plays, skips, interactive stars, added), **Browse** (BrowseRow:
  artwork, name, type, artist/album, duration — folders navigate, tracks
  get the context menu), **Search** (SearchRow: artwork, name, type,
  artist/album, provider, duration), **Playlist items** (TrackRow:
  position, artwork, title/artist/album, duration, plays, skips, stars —
  plus per-item remove/move in static).
- **Data sources** (exactly what the frozen API offers):
  - Library: `GET /api/tracks?q&limit=200&offset` — incremental pages
    appended on approach to the bottom (`offset < total`), server-side
    search via its own `q` field (300 ms debounce), `total` shown as
    "N of M".
  - Browse / search / playlist items: finite results fetched whole
    (search is server-capped at 50; smart membership ≤ `limit` ≤ 10000;
    browse levels are one level) — virtualized, no client pagination.
- No client-side filtering of playlist items in v1 (no API support);
  no server-side sort control (D7 shapes are fixed) — see D11.

WHY: the frozen API has exactly these paged/finite shapes; the table is a
dumb renderer over a view model so every view reuses one virtualizer and
one row-adapter contract (NFR-2: high-volume levels render smoothly).

**D5. Rule editor: catalog-driven, grammar-mirroring, 422s addressed by
`input` node (FR-1.5).**

- The editor loads `GET /playlists/rule-fields` **once** (module cache)
  and renders *everything* from it: the field select, the operator select
  (per field), the value input kind (`rating` → int 0–100; `count`/
  `duration` → int ≥ 0; `date` → local datetime input converted to an
  absolute ISO-8601 UTC string on save — D2's "relative expressions are
  client-side computation"; `text` → text input), the sort field select
  (`sort_fields`), the logic toggle (`logics`), and every bound
  (`max_depth`, `max_group_children`, `max_leaves`, `min_limit`,
  `max_limit`, `rating_min/max`).
- The in-memory rule tree mirrors the frozen D1 grammar exactly: root
  `{logic, conditions, limit?, sort?}`; disjoint group/leaf nodes;
  `limit`/`sort` root-only. Client-side validation enforces the same
  bounds as fast feedback — the **backend 422 remains the authority**.
- **422 surfacing:** the merged backend's grammar 422s are standard
  pydantic bodies whose entries carry the failing condition in `input`
  (verified: `tests/test_playlists_api.py::test_create_invalid_rules_422_
  naming_condition` asserts `input == {"field": "title", "op": "badop",
  "value": "x"}`). The editor walks `detail[]`: an entry whose `input` is
  a rule node (has `field`+`op`+`value` or `logic`+`conditions`) is
  matched by deep equality against the node in the editor's tree and
  highlighted; any other entry shows a snackbar with `msg`.
- Save = `POST /playlists {name, is_smart: true, rules}` (create) or
  `PATCH /playlists/{id} {rules}` (edit). On success the modal closes and
  the smart playlist's computed items view renders the membership.

WHY: the catalog is the single source of truth (intent 3 D7) — the editor
can never drift from the grammar it is checked against, and the `input`-
node addressing is exactly the contract the backend 422 shape provides.

**D6. Context menus on every track row (US-07).**

- Triggered by right-click **and** a per-row overflow `IconButton`
  (discoverability on trackpads). Menu actions, for any row that carries
  a track identity (Library rows, Browse track rows via their
  `track` candidate, playlist items):
  1. **New playlist with this track** — name dialog, then **one**
     `POST /playlists {name, is_smart: false, items: [row]}` (the frozen
     instant-create journey; the row's `provider, provider_item_id,
     title, artist?, album?, duration?, artwork_url?` become the
     `ItemPayload` — `title` is required and always present on these
     rows). The new playlist appears in the drawer; the trigger-(a)
     indexing happens server-side.
  2. **Add to playlist…** — dialog listing the owner's static playlists
     (`GET /playlists` filtered `!is_smart`), one `POST
     /playlists/{id}/items {items: [row]}`; the 200 body (updated
     membership) refetches/patches the open playlist view.
- No other actions in v1 (no delete track, no share — D11).

WHY: both flows are already one-call API journeys frozen by intent 3
(unit-03 criterion 12(i)); the menu never assembles multi-step backend
state, and re-adding an existing member is a server-side no-op
(idempotent — safe to fire from any view).

**D7. User identity: the SPA sends nothing.**

`X-Remote-User-Id` arrives server-side on every Ingress request because
the HA supervisor adds it to *every* proxied request (fact 2); server-
side resolution (invariant 7, missing → default user) is the single
source of truth. The SPA never sets identity headers (a client-supplied
value would be spoofable noise over the proxy's), never displays identity
in v1 (per-user surfacing is intent 9), and simply renders the per-user
data the API returns (owner-scoped playlists, owner's ratings).

WHY: fact 2 makes the header a property of the proxy, not the client;
duplicating it client-side could only create divergence.

**D8. Artwork: render the stored `artwork_url` verbatim, with fallback.**

An `Artwork` component (`<img src={artwork_url}>` inside a MUI `Avatar`,
`onError` → neutral placeholder icon; `artwork_url` null → placeholder
immediately). No artwork proxy endpoint in v1. **Known limitation**
(recorded, not built): `artwork_url` points at `MA_BASE_URL`
(`<base>/imageproxy/<id>`, fact 4); where `MA_BASE_URL` is a
container-internal address (the default `http://homeassistant:2291`),
the user's browser cannot resolve it and the fallback shows until
`MA_BASE_URL` is configured to a browser-reachable address. A server-side
artwork proxy is the candidate future backend gap if that proves to be
the common deployment.

WHY: the spec (FR-1.2) says artwork is "fetched via Music Assistant
provider endpoints" — the stored URL *is* that endpoint; adding a proxy
is a backend change outside this intent's scope guard, and the fallback
keeps the UI correct in the meantime.

**D9. Frontend dependency budget (the frontend's "deliberately short"
list).**

Runtime (8 — each justified): `react`, `react-dom` (spec §6.6: React);
`@mui/material` + `@mui/icons-material` (spec §6.6: MUI; icons for nav,
stars, menus); `@emotion/react` + `@emotion/styled` (MUI's required
styling engine peers); `@tanstack/react-virtual` (spec §6.6: virtual-
ization); `react-router-dom` (D1: hash routing for refresh-safe views
with zero backend catch-all).
**Explicitly excluded** (each an active decision, not an omission): no
data-fetching/state library (fetch-per-view + React state covers the
frozen API's shapes), no http client (native `fetch`), no date library
(`Intl`), no CSS framework beyond MUI, no drag-and-drop (reorder is
menu-driven, D6/D11), no i18n framework (English only, D11).
Dev toolchain (pinned majors in U3's scaffold step, lockfile
authoritative thereafter, `npm ci` in all later steps): vite **6.4.x**
(vite's own `previous` stable line), @vitejs/plugin-react **4.7.x** (the
vite-6 line), typescript **5.9.x** (5.x line — TS 7 is `latest` but the
5.x line is the ecosystem-safe choice for typescript-eslint), vitest
**3.2.x** (matches the docs-mcp pre-indexed vitest@3.2.4; the latest 5.x
line would desync review grounding), jsdom 26.x, @testing-library/react
16.x + jest-dom 6.x + user-event 14.x, eslint 9.x + typescript-eslint
8.x + eslint-plugin-react-hooks 5.x (known flat-config API),
@playwright/test **1.56.x** (matches the docs-mcp pre-indexed
playwright@1.56.1), @types/react 19.x / @types/react-dom 19.x,
@mui/material 7.x / @mui/icons-material 7.x (the v7 line — known API
surface for review grounding; v9 is `latest`), @tanstack/react-virtual
3.x, react-router-dom 7.x, react 19.x.

WHY: AGENTS.md makes the backend dependency list deliberately short and
requires justification for additions — this is the frontend's equivalent
constraint: eight runtime packages, every one mapped to a spec-locked
requirement or a named D-decision, with the exclusions stated so a
future session doesn't "conveniently" add a state manager.

**D10. Test strategy: vitest for units, Playwright e2e against the real
stack.**

- **vitest** (jsdom + testing-library) covers the pure and component
  logic: API base derivation, error/422 parsing (incl. rule-node `input`
  matching), the rule editor model + validation + catalog mapping,
  `VirtualTable` virtualization (only visible rows in the DOM, spacer
  heights, load-more trigger), providers tree (lazy levels, 300-cap,
  scope toggle, MA-down error state), star mapping (rating ⇄ 0–5 half
  stars).
- **Playwright e2e** covers behaviour only a real HTTP round trip
  proves: the stack is **uvicorn (temp DB) + a standalone mock-MA
  server** (`backend/tests/mock_ma_server.py`, a small ASGI server reusing
  `tests/ma_fixtures.py` data — no live services, AGENTS.md) started by
  `frontend/scripts/start-e2e.mjs` (mock MA on :12291, app on :18099
  with `MA_BASE_URL` pointed at the mock, `MA_ACCESS_TOKEN` empty,
  `SONDUIT_DATA_DIR` a gitignored temp dir, and the HA env vars scrubbed
  — empty `SUPERVISOR_TOKEN`/`HA_ACCESS_TOKEN` → `HAConfig.enabled =
  False`, no listener). Two ingress shapes per journey: **bare**
  (`http://127.0.0.1:18099/`) and **prefixed**
  (`http://127.0.0.1:18099/api/sonduit/` + `extraHTTPHeaders:
  {"X-Ingress-Path": "/api/sonduit"}`) — invariant 14 observed live,
  exactly the shape `tests/test_ingress_path.py` pins at the API level.
- Container verification (docker build / compose) stays manual (human)
  work — tests-only device policy; the Dockerfile node-stage criterion
  belongs in the report's NOT VERIFIED.

WHY: the SPA's point is browser behaviour over the frozen API (duality,
journeys, 422 surfacing); mocked-fetch component tests would restate the
implementation, and vitest cannot see the Ingress prefix at all.

**D11. v1 scope guards.**

- No playback UI (playback is Music Assistant's / HA media players' job;
  the playback-plan API is intent 5 and its UI comes with it), no
  telemetry UI (a "provider health / sync status page" is parked in the
  backlog), no playlist-item search/filter (no API support), no
  server-side table sorting (the D7 shapes are fixed; the frozen
  `sort` is a *smart rule* property, not a table control), no track
  deletion, no M3U/share links, no i18n, no dark-mode toggle (MUI default
  theme + system preference), no drag-and-drop reordering (per-item
  Move up / Move down menu actions — FR-1.4 "reorder" is satisfied by
  arbitrary reachable order through successive moves, dense positions
  renumbered server-side per D7).
- The smart items view renders up to the rule's `limit` (≤ 10000) in one
  fetch — acceptable at catalog scale (NFR-1); server-side pagination for
  playlist items would be a backend change (recorded, not built).

WHY: each exclusion is either another intent's slot (5/7/9), a parked
backlog item, or a backend contract the scope guard forbids extending
silently.

## Domain model

### Frontend state

- **View model** (router state): active view = `library` | `browse`
  (provider + path stack) | `search` (query) | `playlist` (id) — each
  with its fetched rows, loading/error state, and (library) page cursor.
- **Catalog cache** (module singleton): the `rule-fields` payload,
  fetched once, read-only thereafter.
- **Provider tree cache**: per-`(provider, path)` browse levels,
  fetched on expansion, invalidated by Refresh.
- **Rule editor state** (U6): the in-memory rule tree + per-node
  validation results + the highlighted-422 node reference.

### Data sources

The frozen backend surface only: D7 playlists (intent 3),
`GET /api/providers` + browse + `GET /api/search` + scope config/refresh
(intents 1/3), U1's `GET /api/tracks` + `PUT /api/tracks/{id}/rating`,
`GET /api/health` (e2e readiness only). **No MA or HA calls from the
frontend** — it talks to sonduit's API only (the task's scope guard;
invariant 8's client-side analog).

### Data gaps (rendered, not hidden)

- `artist`/`album`/`duration` may be NULL (sparse lazy-indexed rows) →
  em-dash cells.
- `artwork_url` may be NULL or unreachable (D8) → placeholder.
- A never-played track has NULL `last_played`/`last_skipped` → em dash.
- Out-of-scope providers stay visible (dimmed) in the tree; browsing
  them 404s `provider_disabled` server-side.

## Success criteria

- [ ] The SPA loads and is usable at the bare path and under an
      `X-Ingress-Path` prefix — e2e, both shapes (invariant 14).
- [ ] Three-pane layout per FR-1.1: drawer (Library / Providers tree /
      Smart Playlists / Static Playlists), app bar (title, search,
      refresh), central virtualized table (e2e + vitest).
- [ ] Providers tree browses MA lazily (one level per expansion), caps
      >300-child levels with the note, toggles scope (US-01), refreshes
      scope, renders MA-down as Alert+Retry (e2e + vitest).
- [ ] Library view lists the local catalog with artwork fallback,
      star ratings (0–5, half increments ⇄ 0–100 int), incremental
      200-row pages + total, server-side search (e2e + vitest).
- [ ] Context-menu instant create: one `POST /playlists` with `items`
      creates playlist + membership + lazy-indexed track rows (e2e over
      the real API); add-to-existing works from any view (e2e).
- [ ] Static playlists: create/rename/delete, add/remove items, reorder
      by move (dense positions reflected on refetch) (e2e).
- [ ] Rule editor: catalog-driven controls, nested ALL/ANY to
      `max_depth`, bounds enforced, limit⇒sort, emits valid grammar
      JSON; a grammar 422 is highlighted at its `input` node (vitest
      against the real 422 shape; e2e for the valid-rule journey).
- [ ] Smart playlists: create/edit via the editor, computed membership
      renders in the items view and reacts to rating changes (e2e).
- [ ] `GET /api/tracks` / `PUT /api/tracks/{id}/rating` pass the
      backend gates with per-user scoping and Ingress duality (pytest).
- [ ] All quality gates pass (backend trio + frontend quartet, per
      frontmatter).

## Context

- Spec: `project_specification.md` — §1 (architecture: "Ingress Web UI &
  iTunes-Parity Explorer" box; "served by FastAPI under the Ingress
  path"), US-01…US-08, FR-1.1…FR-1.6, NFR-2, §5 step 4, §6.6 (stack:
  React + Vite + MUI SPA; virtualization via @tanstack/react-virtual).
- Invariants: 7 (identity — D7), 10/14 (Ingress duality — D1/D2, e2e'd
  in D10), 23 (error-handler registration pattern — U1 follows the
  providers.py pattern for `track_not_found`). The run should append
  invariants for: the static-dir resolution order (D2), the SPA's
  no-identity-headers rule (D7), and the rule-fields-catalog-as-single-
  source-of-truth rule (D5).
- Frozen upstream (do not re-derive): the D7 API contract + structured
  error model + grammar 422 `input`-node shape (intent 3,
  `backend/app/api/playlists.py`), the `rule_fields_catalog()` payload
  (intent 3, `backend/app/playlists/rules.py`), the browse/search/scope
  API shapes (`backend/app/api/ma.py`, `app/api/providers.py`), the
  Ingress middleware (`backend/app/main.py`), `MockMA` + fixture data
  (`backend/tests/ma_fixtures.py`), `HAConfig.from_env()` (e2e env
  scrub, `backend/app/ha/config.py`).
- Foundation: `backend/tests/conftest.py` (TestClient + temp DB + HA env
  scrub), the three backend gates, `npm`/`node 24` on the dev host,
  docker available (manual only).
- Verification policy: **tests-only** — vitest + Playwright (uvicorn +
  mock MA) are the observation devices for SPA behaviour; pytest for the
  backend unit; container checks are manual (human) work (tests-only
  device policy, 2026-10-12) and go in NOT VERIFIED.

## Pipeline re-instantiation notes

(For the session that re-instantiates `.agent/overnight-pipeline.md`'s
Run configuration from this intent — the config file itself is not
touched by elaboration.)

- **Unit chain** (strict serial; each depends on the previous):
  U1 `unit-01-library-api` (backend) → U2 `unit-02-spa-serving`
  (backend) → U3 `unit-03-spa-foundation` (frontend) → U4
  `unit-04-providers-browse` (frontend) → U5 `unit-05-library-playlists`
  (frontend) → U6 `unit-06-smart-rule-editor` (frontend, TDD
  discipline). Branches: `ai-dlc/ingress-ui/<unit slug>`; specs:
  `.ai-dlc/ingress-ui/<unit slug>.md`.
- **Gates**: the seven commands in the frontmatter. U1–U2 touch only
  `backend/` → run the three backend gates; U3–U6 run all seven (the
  frontend directory exists from U3). CI (`.github/workflows/ci.yaml`)
  gains `frontend` and `e2e` jobs in U3.
- **External deps**: none — e2e runs the standalone mock MA; no live
  services (AGENTS.md). If a live MA/HA is ever pointed at a build, it
  holds the user's real library: read-only, never modify.
- **Review grounding**: pre-indexed docs-mcp libraries from the prior
  runs stay; this run should additionally index `@mui/material@7.3.11`,
  `@tanstack/react-virtual@3.14.21`, `react-router-dom@7.18.4`,
  `vite@6.4.4` (vitest@3.2.4 and playwright@1.56.1 are already indexed
  and match the pins in D9).
- **Prior state**: intents 1–3 fully merged (PRs #1–#11); main green at
  525 backend tests; the D7 contract, the rule-fields catalog, the
  Ingress middleware, and the placeholder static panel are shipped.
