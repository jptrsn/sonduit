---
status: pending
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
  exactly 100%), `stats-history` (rows: Artwork + title/artist +
  relative-time formatter — a local `formatRelative(iso)` util, no new
  dependency).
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
3. `stats.spec.ts` (e2e on the harness): seed a user's history through
   the backend (stable identities per invariant 28's seed rule), open
   `#/stats` via the drawer, assert top-list content + history ordering +
   window switch.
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
