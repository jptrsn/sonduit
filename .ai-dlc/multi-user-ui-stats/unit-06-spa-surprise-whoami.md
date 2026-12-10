---
status: completed
workflow: default
depends_on: [unit-05-spa-stats]
discipline: frontend
---

# Unit 06: Surprise Me UI + Affinity Sort + Whoami — Docs, Journey, Close

Closes the intent (D5/D6): the Library toolbar Surprise-me flow, the
`sort=affinity` option, the whoami chip + endpoint, the user docs, and
the end-to-end stats journey. Last frontend unit — all seven gates.

## Frozen contract

- `GET /api/whoami` (in `app/api/stats.py` or a new one-line router —
  unit owner's choice, ownership list rules): `{"user_id": str,
  "display_name": str | None, "is_default": bool}` — server-side reads
  of `X-Remote-User-Id` / `X-Remote-User-Display-Name` (the intent-4 D7
  header family, read per invariant 7/25 — the SPA NEVER sends them;
  the vitest pin extends to the whoami call asserting it sets no
  identity header), `is_default = user_id == DEFAULT_USER_ID`.
- `GET /api/tracks` (extend): optional `sort=affinity` → the U3
  `affinity_rows` total order, page-mapped to the existing `TrackOut`
  list shape (`{items, total}` unchanged — `total` = the user's row
  count regardless of sort). Default `date_added` behavior byte-identical
  (existing pins UNMODIFIED).
- `frontend/src/views/LibraryView.tsx`: toolbar `surprise-me-button` →
  fetch `/api/library/surprise?limit=10` (default: random seed; e2e uses
  `&seed=42` via a documented `?seed=` passthrough the button reads from
  the URL — e2e determinism without UI copy) → renders items through the
  existing VirtualTable + TrackContextMenu (TrackOut rows — U4's shape
  pin makes this pure reuse); `surprise-clear-button` restores the
  library; toolbar sort control gains the `affinity` option (maps to
  `sort=affinity`).
- Header chip `whoami-chip`: display_name (fallback user_id, fallback
  "Sonduit" when `is_default`); reads whoami once per load.
- `docs/listening-stats.md`: the stats/surprise/whoami endpoints with
  copy-paste samples; the affinity constants table (the five weights +
  three day-constants, "tune here"); the attribution reality (fact 2 —
  automations/originless changes carry no user, NULL rows are invisible
  everywhere, HA restarts never inflate counts — the seed rule); the
  Surprise-me semantics (7-day exclusion, weight floor, seed param for
  automation/testing); NOT-VERIFIED checklist (real-HA multi-user
  attribution: voice-assistant play lands under the acting user,
  automation play lands nowhere; `config/auth/list` untouched).
- `frontend/e2e/stats-journey.spec.ts`: seed → stats view → sort by
  affinity matches `/api/stats/affinity` order (live-endpoint compare —
  invariant 29's drift rule) → Surprise-me (seed=42) renders rows →
  a row's existing play flow still opens the PlayerPicker (seam reuse
  proof, no new playback code).

## Scope

`stats.py`/`surprise.py` (whoami + the tracks sort param — the
`app/api/tracks.py` diff is the sort param only), `LibraryView.tsx` +
test, `App.tsx`/header chip component + test, `api.ts` (whoami fn),
`docs/listening-stats.md`, the two e2e specs.

## Build steps

1. Backend first: whoami arms (three header shapes: absent → default;
   id only; id + display name) + the `sort=affinity` param (matches
   `/api/stats/affinity` order; default-sort pins untouched; paging
   slices).
2. vitest: whoami chip renders each identity arm (fetch-mocked);
   LibraryView surprise renders rows + Clear restores; sort control
   emits `sort=affinity` (query spy); the identity-header pin extended.
3. e2e: the journey spec above; plus the stats.spec extension for sort.
4. `docs/listening-stats.md`; every documented sample response
   byte-matches a test fixture (the intent-7 U5 docs rule).
5. Full seven gates at intent close (the four frontend gates are load-
   bearing here — U5/U6 are frontend units).

## Completion Criteria

- whoami identity arms observed (server-side header read — the
  invariant-25 suite stays green UNMODIFIED plus the extended pin).
- `sort=affinity` order equals the stats endpoint's order on the harness
  corpus (live-compare, not fixture); default sort byte-identical.
- Surprise-me renders U4's rows through the UNCHANGED row components
  (the TrackContextMenu props contract holds — no new props); Clear
  restores; seed=42 determinism observed in e2e.
- Journey green both Ingress shapes; docs samples byte-match tests;
  package.json still untouched; seven gates green; B2 tripwire green;
  no `config.yaml`/Dockerfile change (container checks N/A — record).
