---
status: completed
workflow: default
depends_on: [unit-04-surprise-me]
discipline: frontend
---

# Unit 05: SPA Stats View — Drawer Entry, Top Lists, History, Window Selector

Intent D6's first half (human fork on scope): the "Listening stats" view.
Frontend discipline — the four frontend gates run per unit (plus backend
trio as untouched-code regressions).

## Frozen contract

- `frontend/src/views/StatsView.tsx` (new): hash route `#/stats`, drawer
  item (the three-pane drawer's Library/Playlists family — invariant 1's
  FR-1.1 surface; follow `PlaylistsDrawer`/router patterns), `data-testid`
  conventions per the existing specs:
  `stats-window-selector` (7/30/90/365 → the `days` param),
  `stats-top-artists|albums|tracks` (rows: name + count +
  `LinearProgress` width normalized to the list max — the longest bar is
  exactly 100%), `stats-history` (rows: title/artist + relative-time
  formatter — a local `formatRelative(iso)` util, no new dependency;
  NO Artwork cell — human decision 2026-12-02 on issue #49: the shipped
  D3 history projection (`HistoryItemOut`, U3) carries no `artwork_url`
  and the cell is dropped rather than amended in; `StatsView` does not
  import `Artwork` and no backend file changes).
- `frontend/src/lib/api.ts` (extend): `getStatsSummary(days)`,
  `getStatsHistory(limit)` — additive `apiFetch` calls (the invariant-25
  pin stays green: still no identity headers; the request-shape test
  extends to cover them).
- Window state is local `useState` (no fetch library — D9/28's rule; no
  new CustomEvent channel — invariant 28's two events remain the only
  cross-component refresh; the view refetches on open + window change).
- `frontend/package.json`/`package-lock.json` MUST NOT change (no new
  dependency — AGENTS.md rule; the reviewer diffs this).

## Scope

`StatsView.tsx` + its test, drawer/router wiring lines, `api.ts` + its
test extension, `frontend/e2e/stats.spec.ts` (new), any small shared
formatter util + unit test.

## Build steps

1. `api.test.ts`: the two new functions hit the right paths/prefix shapes
   (bare/prefixed) and never set identity headers (the existing pin
   pattern).
2. `StatsView.test.tsx` (vitest, MSW-less fetch mock per the repo's
   convention): renders the three lists + history against fixture JSON;
   bar normalization (max = 100%); window selector issues the refetch
   with the chosen `days`; empty-state copy on an empty window.
3. `stats.spec.ts` (e2e on the harness): the harness is seeded through
   the frozen paths only — `frontend/scripts/start-e2e.mjs` gains
   `SUBSONIC_USERNAME` / `SUBSONIC_PASSWORD` / `SUBSONIC_API_KEYS` so the
   production bootstrapper (`app/main.py::_bootstrap_subsonic_credentials`)
   writes the sync credential row for `default` (no backend code change);
   the spec seeds stable tracks through the frozen one-POST static
   journey, then seeds the user's history through the backend with
   `POST /api/sync/scrobbles` (Basic auth) carrying stable `event_id`s —
   the `(user_id, event_id)` PK dedup IS invariant 28's stable-identity
   idempotency, so a reuse-server re-seed is a zero-write `duplicated`
   (assert `applied + duplicated == N`, never `applied == N` alone; no
   per-run user_id — the shared DB must never grow). The page runs
   headerless → `resolve_user_id(None)` = `default` sees the rows;
   cross-user isolation is observed with one context sending
   `X-Remote-User-Id: e2e-foreign-user` → the empty state while the
   headerless context shows content. Open `#/stats` via the drawer;
   assert top-list content + history ordering + window switch — the
   switch pins the refetch request shape (the chosen `days` param) and
   the render; `occurred_at` is server-stamped `now_utc()` (invariant 16)
   so every seeded row sits inside every window and per-window count
   deltas stay pinned by `test_stats_api.py` (U3).
4. Relative-time formatter unit test (minute/hour/day arms; UTC-ISO in,
   locale-independent output pinned).

## Completion Criteria

- vitest green for the new + extended files; `npm run lint` + `npm run
  build` clean; e2e green (both Ingress shapes per the harness's
  existing matrix); `package.json` diff-empty (pin).
- Invariants: 25 (identity-header pin extended), 27/28 (no new
  event/refresh channel; virtualization untouched — the top-lists are
  bounded LIMITs, no VirtualTable needed), 29 untouched.
- Backend trio green untouched.
