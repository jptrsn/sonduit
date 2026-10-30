---
status: completed
workflow: default
depends_on: [unit-04-providers-browse]
discipline: frontend
---

# Unit 05: Library, Star Ratings, Static Playlists & Context Menus

The library and static-playlist half (US-03, US-04/FR-1.3, US-07/FR-1.4,
FR-1.2): the **Library view** over `GET /api/tracks` (incremental
200-row pages + server-side search, D4), the **star rating** widget
(0–5 half-stars ⇄ 0–100 int, `PUT /api/tracks/{id}/rating` — the (b)
trigger), **static playlist** management (drawer sections: create /
rename / delete; items view: remove / reorder-by-move, D7 dense
positions), and the **context menu** on every track row (US-07:
instant-create = one `POST /playlists` with `items`; add-to-existing =
`POST /playlists/{id}/items` — D6).

The intent's D4 (data sources/row shapes), D6 (context-menu flows),
D8 (artwork) pin this unit; the frozen D7 contract (unit-03 types,
`backend/app/api/playlists.py`) is normative — no new backend routes,
no new dependencies (D9's budget is closed).

## Scope

- `frontend/src/components/RatingStars.tsx` (FR-1.3): MUI `Rating`
  (`precision: 0.5`, `max: 5`, size small, in the table cell) —
  display `value = rating / 20` (the frozen 0–100 int ⇄ 0–5 half-star
  mapping: 0↔0, 10↔0.5, …, 100↔5); interactive (rows in Library and
  playlist items): a change PUTs `/tracks/{id}/rating`
  `{"rating": Math.round(stars * 20)}`; on success the local row updates
  (optimistic), on a 4xx/5xx the display reverts and a snackbar shows
  the structured error's `detail` (D4's error model). Unrated rows show
  0 (the API's COALESCE).
- `frontend/src/views/LibraryView.tsx` (US-03/FR-1.2, D4): the central
  table for the TrackRow adapter — columns: artwork, title/artist/album,
  duration, play_count, skip_count, `RatingStars` (interactive),
  `date_added` (rendered via `Intl.DateTimeFormat`, em-dash for NULL
  `last_*` columns which show when present in a tooltip/detail column —
  v1: render `date_added` + `last_played`). Data: `GET /api/tracks`
  pages of **200** (`limit=200`, `offset` cursor), appended via the
  `VirtualTable`'s `onApproachBottom` (in-flight guard; stop when
  `offset >= total`); header shows "N of M" (loaded of total); a
  dedicated search `TextField` (300 ms debounce) → `q` param, resets the
  page cursor; empty catalog → the empty-state text.
- `frontend/src/components/PlaylistsDrawer.tsx` (US-07, FR-1.4): the
  drawer's Smart/Static sections — one `GET /playlists` (split by
  `is_smart` client-side), each entry showing `name` + `track_count`;
  per-section "New" (static → name dialog 1–200 chars, blank rejected
  client-side, `POST /playlists {name, is_smart: false}`; smart → unit-
  06's editor, placeholder button for this unit); per-entry overflow
  menu: Rename (dialog, `PATCH /playlists/{id} {name}`), Delete (confirm
  dialog, `DELETE /playlists/{id}`); selected playlist highlighted;
  the list refetches after every mutation (and `updated_at`-driven
  `track_count` changes are visible — no local count bookkeeping).
- `frontend/src/views/PlaylistView.tsx` (FR-1.4): the central table for
  a playlist (static **and** smart — smart's computed membership renders
  read-only: no per-item remove/move, no "Add to" beyond the context
  menu's new-playlist action… precisely: static gets the item actions;
  smart's rows are read-only) — static columns: position (1-based
  display of the dense 0-based `position`), artwork, title/artist/album,
  duration, plays, skips, `RatingStars`; per-row overflow menu
  (static only): Remove (`DELETE /playlists/{id}/items/{track_id}` →
  refetch), Move up / Move down (`PATCH /playlists/{id}/items
  {track_id, position: current ∓ 1, clamped}` → refetch). The 200/204
  responses drive the refetch; a 404/400 renders a snackbar (structured
  error `detail`).
- `frontend/src/components/TrackContextMenu.tsx` (D6, US-07): MUI `Menu`
  on right-click **and** a per-row overflow `IconButton` (wired by
  `VirtualTable`'s `onRowContextMenu`/actions slot in the Library,
  Browse (track rows), and Playlist views) — items, only for rows with
  a track identity:
  1. **New playlist with this track** — name dialog (1–200 chars), then
     **one** `POST /playlists {name, is_smart: false, items: [item]}`
     (the D6 instant-create; `item` = the row's
     `{provider, provider_item_id, title, artist?, album?, duration?,
     artwork_url?}` — browse track rows use their `track` candidate's
     fields); success → snackbar + drawer list refetch + navigation
     offer (the new playlist is selected).
  2. **Add to playlist…** — dialog listing the owner's **static**
     playlists (`GET /playlists` filtered `!is_smart`; empty → the
     "no static playlists" hint + create affordance), one
     `POST /playlists/{id}/items {items: [item]}`; success → the 200
     body (updated membership) replaces the open static playlist view's
     rows (no extra GET); a 400 `smart_playlist_readonly` is impossible
     from the UI (smart playlists are not listed) but is handled by the
     generic snackbar.
- Tests: `src/components/RatingStars.test.tsx`,
  `src/views/LibraryView.test.tsx`, `src/components/PlaylistsDrawer.test.tsx`,
  `src/views/PlaylistView.test.tsx`, `src/components/TrackContextMenu.test.tsx`
  (jsdom + testing-library, fetch stubbed), `frontend/e2e/library.spec.ts`,
  `frontend/e2e/playlists.spec.ts`, `frontend/e2e/context-menu.spec.ts`.
- No backend changes. No new dependencies.

## Build steps

(The overnight pipeline builds one step per build step, gates green
after each step; criteria numbers refer to Completion Criteria below.)

- **Step 1 — `RatingStars`**
  (`src/components/RatingStars.tsx`, `src/components/RatingStars.test.tsx`):
  the 0–100 ⇄ 0–5 half-star mapping + the PUT round trip. Covers
  criteria 1, 2 (vitest half).
- **Step 2 — `LibraryView`**
  (`src/views/LibraryView.tsx`, update `src/App.tsx` route wiring,
  `src/views/LibraryView.test.tsx`, `frontend/e2e/library.spec.ts`):
  incremental pages, total, search. Covers criteria 3, 4, 2 (e2e half).
- **Step 3 — Static playlist drawer**
  (`src/components/PlaylistsDrawer.tsx`, update `src/App.tsx`,
  `src/components/PlaylistsDrawer.test.tsx`,
  `frontend/e2e/playlists.spec.ts`): drawer CRUD (New/Rename/Delete,
  track_count, refetch-after-mutation). Covers criterion 5.
- **Step 4 — Static playlist items view**
  (`src/views/PlaylistView.tsx`, update `src/App.tsx`,
  `src/views/PlaylistView.test.tsx`, extend `frontend/e2e/playlists.spec.ts`):
  items table (position display, remove, move up/down). Covers
  criterion 6.
- **Step 5 — Context menus**
  (`src/components/TrackContextMenu.tsx`, wire into the three views,
  `src/components/TrackContextMenu.test.tsx`,
  `frontend/e2e/context-menu.spec.ts`): D6's two flows. Covers
  criteria 7–10.

## Completion Criteria

- [ ] Star mapping (vitest, table-driven): display values
      `0→0, 10→0.5, 20→1, 40→2, 70→3.5, 100→5`; an interactive change to
      3.5 issues `PUT /tracks/{id}/rating` with exactly `{"rating": 70}`;
      a 422/404 response reverts the display and shows the structured
      `detail` in a snackbar (tests).
- [ ] Rating persists (e2e, OBSERVED): rate a library row 3.5 → the row
      shows 3.5; reload the page → still 3.5 (the default user's
      `user_ratings` row, read back through `GET /api/tracks`) (e2e).
- [ ] Library pagination (vitest): initial render issues exactly one
      `GET /api/tracks` with `limit=200&offset=0`; triggering
      `onApproachBottom` issues `offset=200`; the loop stops at
      `offset >= total` (a 250-row stub → 2 fetches, no third); the
      header shows "200 of 250" then "250 of 250"; a debounced search
      reset issues `offset=0` with the `q` param and a fresh `total`
      (tests).
- [ ] Library (e2e, OBSERVED): one `POST /playlists` with 250 generated
      `items` (titles "Track 1"…"Track 250") → the Library view (fresh
      navigation) shows 200 rows + "200 of 250"; scrolling to the bottom
      loads the remaining 50 (total row count 250); searching "Track 1"
      shows exactly the titles containing it (the LIKE semantics,
      ≥1 row, all matching) (e2e).
- [ ] Static playlist CRUD (e2e, OBSERVED): New "Road Trip" → appears
      under Static Playlists with `track_count` 0; rename to "Road Trip 2"
      → reflected on refetch; delete (confirm) → gone; a blank name in
      the create dialog never issues a request (vitest: the disabled
      submit / client-side 1–200-char validation) (e2e + tests).
- [ ] Items view (e2e): a static playlist with 3 items renders them in
      dense `position` order (1-based display); Remove on the middle
      item → the survivors renumber (1,2,3 → 1,2); Move down on the
      first item swaps it with the second (assert the DOM order **and**
      the re-fetched API membership agrees — the server's dense
      renumbering is observed, not assumed) (e2e).
- [ ] Context-menu instant create (e2e, OBSERVED — the intent's core
      journey): right-click the "Midnight City" browse track row → menu
      with the two D6 actions; "New playlist with this track" + name
      "From Browse" → the drawer's Static section shows "From Browse"
      with `track_count` 1 → opening it shows the Midnight City row
      (title, M83, album, 245 s, artwork placeholder) — **and** the
      Library view (fresh navigation) now contains "Midnight City": the
      trigger-(a) lazy indexing fired through the single
      `POST /playlists {items: […]}` round trip (e2e, no direct DB
      access — the Library list is the observation).
- [ ] Add-to-existing (e2e): from the Library, context-menu a seeded
      "Track N" row       → "Add to playlist…" → the dialog lists only
      **static** playlists (the `!is_smart` filter — "From Browse"
      present; when unit-06's smart playlists exist later, the dialog
      still must not list them) → select "From
      Browse" → the 200 updated membership is shown on re-opening the
      playlist (the track appears exactly once); repeating the add keeps
      `track_count` unchanged (server-side idempotency observed) (e2e).
- [ ] Overflow-button parity (vitest): the per-row `IconButton` opens
      the same menu as the right-click (same two items, same handlers)
      (tests).
- [ ] All quality gates pass (backend trio + frontend quartet).
