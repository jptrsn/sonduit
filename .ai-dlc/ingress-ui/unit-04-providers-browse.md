---
status: completed
workflow: default
depends_on: [unit-03-spa-foundation]
discipline: frontend
---

# Unit 04: Providers Tree, Browse & Search (virtualized table)

The provider half of the UI (US-01, US-02; FR-1.1/FR-1.2/FR-1.6,
NFR-2): the virtualized central `VirtualTable` (D4 — the component every
later view reuses), the drawer's **expandable Providers Tree** (lazy
browse levels, 300-child cap, scope toggle + refresh), the browse view
(table mirrors the selected level, folder navigation + breadcrumbs),
the app-bar **provider search** (US-02), the `Artwork` component (D8),
and the MA-down error states (D3).

The intent's D3 (layout/panes), D4 (table + adapters + data sources),
D8 (artwork verbatim + fallback) pin this unit; do not re-derive them.
The frozen API shapes are in `src/lib/types.ts` (unit-03) — the tree and
views consume `BrowseRow`/`SearchRow`/`ProviderInfo` exactly as the
backend serves them (`backend/app/api/ma.py`).

## Scope

- `frontend/src/components/VirtualTable.tsx` (D4): `@tanstack/
  react-virtual` v3 `useVirtualizer` over the active view's rows —
  `estimateSize` a fixed row height (56 px), `overscan` ~10; renders a
  MUI `Table` with top/bottom spacer `TableRow`s + only the visible
  `TableRow`s (the standard spacer pattern — keeps MUI table semantics,
  so the review grounding stays MUI). Props: `rows`, a `columns` adapter
  (header cells + per-row cell renderer), optional `onRowContextMenu`,
  `onRowClick`, `onApproachBottom` (fires when the last visible item's
  index is within 10 of the end — the library's load-more hook, unit-05).
  Empty rows → an "empty state" `Typography`; loading/error slots are
  the parent's (the table renders only data).
- `frontend/src/components/Artwork.tsx` (D8): MUI `Avatar` wrapping
  `<img src={artwork_url}>`; `artwork_url` null → neutral placeholder
  icon; `onError` → placeholder (swallow, no console spam).
- `frontend/src/components/ProvidersTree.tsx` (D3): the drawer's
  Providers section — `GET /api/providers` on mount (and on Refresh):
  one node per **music** provider (the API already filters
  `provider_type="music"` server-side — the UI renders what it gets),
  inactive (`active: false`) rendered disabled/dimmed; out-of-scope
  (`in_scope: false`) dimmed with the scope `Switch` unchecked.
  Expanding a node fetches one level (`GET /providers/{id}/browse`
  without `path` for the top level — the client builds `path` for
  deeper levels) and renders children as nodes (folders
  (`is_folder`) expandable on demand, media leaves not); level results
  cached per `(provider, path)` (re-expansion never refetches; Refresh
  clears the cache). Levels with **> 300 children render the first 300**
  + the note row "showing 300 of N — use the table for the full level"
  (D3). Each provider node row: scope `Switch` →
  `PUT /providers/{id}/config {enabled}` (optimistic local update,
  revert on error); a Refresh icon → `POST /providers/refresh` →
  refetch the provider list. MA-down (503 `ma_unavailable` / 502
  `ma_error`) → MUI `Alert` + Retry in the tree section (D3). Selecting
  a provider node or any folder/track sets the central view to the
  browse view for that node's children (D3: tree = navigation, table =
  row features).
- `frontend/src/views/BrowseView.tsx` (D4): the central table for the
  browse adapter — columns: artwork, name (track rows show
  title/artist/album), type (folder/track/artist/album), duration
  (tracks); folder rows: click → navigate one level deeper (path stack
  grows); the fixture's `..` row (a folder pointing at the parent
  `path`) navigates up; track rows: context menu placeholder slot
  (unit-05 wires the actions). App-bar breadcrumb (in `App.tsx`): one
  clickable segment per stack level (top = provider name); the stack
  lives in router state (`/providers/:providerId` + `?path=…` query, or
  a state object — the build picks one, but the breadcrumb must be
  observable: each segment navigates to that level).
- `frontend/src/views/SearchView.tsx` + app-bar search (D3): the `AppBar`
  gains a MUI `TextField` search (visible in every view); ≥2 chars,
  300 ms debounce → `GET /api/search?q=…` → the central view switches to
  the search-results table (adapter: artwork, name, media_type,
  artist/album, provider, duration); clearing the field returns to the
  previous view; <2 chars → no fetch. MA-down → Alert + Retry in the
  results slot.
- Tests: `src/components/VirtualTable.test.tsx`,
  `src/components/Artwork.test.tsx`,
  `src/components/ProvidersTree.test.tsx`, `src/views/BrowseView.test.tsx`,
  `src/views/SearchView.test.tsx` (jsdom + testing-library, fetch
  stubbed per D9 — no msw), `frontend/e2e/browse.spec.ts`,
  `frontend/e2e/search.spec.ts`.
- No backend changes. No new dependencies (D9's budget is closed).

## Build steps

(The overnight pipeline builds one step per build step, gates green
after each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — `VirtualTable` + `Artwork`**
  (`src/components/VirtualTable.tsx`, `src/components/Artwork.tsx`,
  `src/components/VirtualTable.test.tsx`,
  `src/components/Artwork.test.tsx`): virtualization + artwork
  fallback. Covers criteria 1–4.
- **Step 2 — `ProvidersTree`**
  (`src/components/ProvidersTree.tsx`, update `src/App.tsx` drawer
  wiring, `src/components/ProvidersTree.test.tsx`): lazy levels, cache,
  cap, scope toggle, refresh, MA-down. Covers criteria 5–8.
- **Step 3 — Browse view + breadcrumbs**
  (`src/views/BrowseView.tsx`, update `src/App.tsx` routes/breadcrumb,
  `src/views/BrowseView.test.tsx`, `frontend/e2e/browse.spec.ts`):
  level navigation, `..` row, breadcrumbs. Covers criteria 9, 10.
- **Step 4 — App-bar search**
  (`src/views/SearchView.tsx`, update `src/App.tsx` AppBar,
  `src/views/SearchView.test.tsx`, `frontend/e2e/search.spec.ts`):
  debounce, results view, clear-to-return. Covers criteria 11, 12.

## Completion Criteria

- [ ] Virtualization (vitest): with 1000 rows in a fixed-height test
      container, the DOM contains only the visible window's rows plus
      overscan (assert `getAllByRole('row')` count ≪ 1000 and that it
      grows on scroll); the top spacer + bottom spacer heights sum with
      the visible rows to the virtualizer's total size (rows never
      overlap, nothing missing) (tests).
- [ ] `onApproachBottom` (vitest): fires once when the visible window's
      last index is within 10 of the end, does not re-fire while
      `rows.length` is unchanged, fires again after the parent appends
      rows (the contract unit-05's library pagination builds on) (tests).
- [ ] `Artwork` (vitest): `artwork_url` present → `<img>` with exactly
      that src; null → placeholder, no `<img>`; a simulated `onError`
      → placeholder (tests). **e2e evidence**: the mock MA's
      imageproxy URLs (`http://127.0.0.1:12291/imageproxy/…` — the mock
      does not serve images) render the placeholder, never a broken-
      image icon (D8's fallback observed live).
- [ ] Tree listing (vitest, stubbed `GET /providers`): all providers
      listed; inactive ones disabled (no expand control); out-of-scope
      ones dimmed with the switch unchecked (tests).
- [ ] Lazy levels (vitest): expanding a provider fetches exactly one
      level (assert the fetch: `providers/{id}/browse` without `path`
      for the top level); expanding a folder fetches with its full
      `path`; re-expanding a cached level performs **no** fetch;
      Refresh clears the cache (next expansion refetches) (tests).
- [ ] 300-cap (vitest): a stubbed level with 350 children renders 300
      child nodes + the "showing 300 of 350" note row (tests).
- [ ] Scope + refresh (vitest): toggling the switch calls
      `PUT /providers/{id}/config` with `{enabled: false}` (and `true`
      back) and updates the node state; the Refresh icon calls
      `POST /providers/refresh` and refetches the provider list; a
      failed PUT reverts the local state (tests). **e2e**: toggling
      Spotify off in the real tree → the switch persists after
      reload; browsing Spotify while out of scope is impossible
      (node not expandable) — and the backend's `provider_disabled`
      404 path is exercised by the e2e navigating a *direct* browse URL
      shape the table uses (assert the error state renders).
- [ ] MA-down (vitest): a stubbed 503 `{"error": {"type":
      "ma_unavailable", …}}` on providers/browse renders the `Alert`
      with a working Retry (retry re-issues the fetch) in the affected
      section (tests).
- [ ] Browse view (vitest + e2e): selecting Local Files → the central
      table shows its top level (Music folder + the "No Metadata" track
      from the fixture); clicking the Music folder → the level with
      "Midnight City"; the breadcrumb shows `Local Files / Music` and
      clicking `Local Files` returns to the top level; clicking the
      fixture's `..` row from a deep level navigates to the parent
      (tests + e2e).
- [ ] Browse row shape (e2e, OBSERVED): the "Midnight City" track row
      renders its title, artist (M83), album, duration (245 → formatted),
      and the artwork placeholder (mock imageproxy unreachable, D8) —
      i.e. the fixture data is visibly flowing through the frozen
      `BrowseItem` shape into the table.
- [ ] Search (vitest): <2 chars → no fetch; typing "Da" (≥2) after 300
      ms debounces to exactly one `GET /api/search?q=Da`-shaped fetch;
      results render the stubbed `SearchRow`s; clearing the field
      returns to the previous view without a fetch (tests).
- [ ] Search (e2e): typing "Daft" in the real app-bar field → results
      include the Daft Punk artist, the Random Access Memories album,
      and the Get Lucky track from the mock MA (the US-02 search
      journey, observed live).
- [ ] All quality gates pass (backend trio + frontend quartet).
