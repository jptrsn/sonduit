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
created: 2026-11-24
status: approved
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

# Multi-User UI & Stats: Per-User History, Affinity + "Surprise me", Listening Stats

## Problem

Spec §6.1 (LOCKED) deferred the one missing piece of the multi-user model
with an explicit appointment: "Global `play_count`/`skip_count` stay on
`tracks` for v1; **per-user event history is a later intent (needed for
per-user affinity)**." That later intent is this one. Today the app is
multi-user for ratings/playlists (invariant 6) and single-user for
everything else: the telemetry loop increments global counters and drops
who listened, the Subsonic `frequent`/`highest` lists are the only
per-user views that exist, and there is no affinity, no "Surprise me",
no listening stats, and no surfacing of any of it in the SPA (backlog #9's
summary: "Per-user surfacing, affinity score + 'Surprise me', listening
stats").

The attribution mechanism is the design's load-bearing fact and it is
source-verified (facts 1–2): HA stamps every state change with a `context`
carrying `user_id`, the serialized state dicts delivered to sonduit's
existing `HAEventListener` include it (invariant 21 already delivers the
raw dicts), and user-initiated service calls carry the acting user's id.
No new HA surface is needed — the truth is already on the wire; nothing
reads it yet.

**Dependencies (serialization is invariant):** this intent is built AFTER
`local-file-sync` merges (backlog order 8 → 9; U2 of this intent edits
intent 8's `app/sync/scrobbles.py`). Do not emit before intent 8's last
unit closes.

## Solution

- **Schema v8 `playback_history` (D1, human fork):** the §6.1 table —
  `(id, user_id NULL, track_id, kind 'play'|'skip', source
  'telemetry'|'subsonic'|'sync', occurred_at)` — a user-scoped table, not
  columns on `tracks` (invariant 6), stamped `now_utc()` (invariant 16).
  `user_id` stores the HA user id **as-is** with honest NULL when HA
  gives no user (automation-driven/originless changes) — folded-into-
  `default` is rejected (it would silently credit one person's stats with
  the cat's automations; fact 2).
- **Three writers, one shape (D2):**
  - *telemetry*: `SessionTracker.Transition` gains `user_id` (from the
    state dicts' `context.user_id` — facts 1/2); the pipeline's
    `_apply_play`/`_apply_skip` insert one history row after the counter
    write (same post-write position as the intent-7 `event_sink`; a write
    failure is logged and NEVER moves counters — invariants 6/13's
    sibling pin). **Feed-origin only** — bootstrap/seed transitions
    (the `old_state is None` marker, invariant 21) never write history
    (a restart re-announce is not a play — pin).
  - *subsonic*: `scrobble` (submission=true only, the (c)-true-set fence)
    writes the cred user's row (`source='subsonic'`).
  - *sync*: intent 8's batch inserts the cred user's row per APPLIED item
    inside the same transaction (`source='sync'`); duplicated/rejected
    items write nothing (pin).
- **Stats API (D3), self-only, Ingress identity:** `GET
  /api/stats/summary?days=30`, `GET /api/stats/history?limit`, `GET
  /api/stats/affinity?limit&offset` — all resolve the user via
  invariant 7 (header → default), return the requesting user's rows only
  (NULL-user rows surface nowhere — they exist for the future operator,
  not for guessing), zero MA calls (NFR-1), pure SQL over history +
  `user_ratings` + `tracks`.
- **Affinity (D4, human fork — the frozen formula):** computed, never
  stored (mirrors invariant 30's statelessness instinct; the corpus is a
  lazy-indexed home-server subset, so compute-per-request is the honest
  cost). Weights are a decision, pinned by test, documented as tunable:
  `score = 0.45·rating_norm + 0.30·play_norm + 0.15·recency + 0.10·recency_added
  − 0.10·skip_ratio` (definitions in D4).
- **"Surprise me" (D5, human fork):** `GET /api/library/surprise?limit&seed`
  — weighted sampling without replacement ∝ `max(score, ε)` over
  unplayed-recently tracks, seed-deterministic (tests), zero writes.
- **SPA (D6, human fork — surfacing scope):** a drawer "Listening stats"
  view (top artists/albums/tracks as MUI `LinearProgress` bars — no new
  dependency; recent history list; window selector), a Library-view
  `sort=affinity` option, a Library-toolbar **Surprise me** button feeding
  the existing VirtualTable/context-menu flow, and a `GET /api/whoami`
  header chip (server-side header read — invariant 25 stays intact: the
  SPA never sets identity).
- **Zero new dependencies** backend or frontend (AGENTS.md rule); **no
  user/credential management UI** (D7, human fork — deferral argued).

## US/FR mapping

| Story / requirement | Unit(s) | How |
|---|---|---|
| §6.1 per-user event history (the deferred half, LOCKED model) | U1, U2 | schema v8 + the three writers; tracks untouched (invariant 6) |
| §6.1 affinity + "Surprise me" | U3, U4 | frozen formula (D4) + weighted sampler (D5) |
| Backlog #9 listening stats | U3, U5 | summary/history endpoints + StatsView |
| US-09 (metrics) | U1 | history NEVER moves counters (post-write insert; failure pin, invariants 6/13 shape) |
| US-03/US-04 (surfacing) | U5, U6 | stats view, affinity sort, Surprise me, whoami chip |
| US-10 / sync telemetry | U2 | batch rows gain `source='sync'` history — the per-user half of what intent 8 applied globally |
| Invariant 7 (identity) | U3, U4, U6 | header resolution on /api; whoami reads the proxy headers server-side |
| Invariant 25 | U6 | the SPA still sets no identity header (existing pin untouched); whoami is the server's read |
| Invariant 2 | U1–U4 | stats paths write only `playback_history`; scrobble/sync keeps its sanctioned (c) behavior |
| Invariant 16 | U1–U3 | every `occurred_at` from `now_utc()` |
| Invariant 17 | U1, U2 | history inserts inside the existing transactions |
| Invariant 13 | U1 | own-client events only (the intent-6 D6 boundary, cited); no external ingestion smuggled |
| Invariants 10/14 | U3, U4, U6 | all new routes ride the Ingress middleware; duality pinned |
| NFR-1 / NFR-2 | U3–U5 | pure SQLite reads; top-N SQL with LIMIT; virtualized rows reused |

## Verified external facts

Verified 2026-11-24, HA core = 2025.10.2 (raw GitHub at tag; docs-mcp
`home-assistant` indexed for review grounding).

1. **Delivered state dicts carry `context`.** `homeassistant/core.py`
   @2025.10.2: `Context.__slots__ = ("_cache", "id", "origin_event",
   "parent_id", "user_id")` with `user_id` defaulting to `None` (lines
   1243–1257); `State._as_dict` includes `"context":
   self.context._as_dict` (≈1899–1910); the WS event frame serializes
   through `event.json_fragment` (`websocket_api/messages.py:152`), so
   the `old_state`/`new_state` dicts that `HAEventListener` already
   delivers (invariant 21's contract — the raw state dicts) include
   `context: {id, parent_id, user_id}`. No listener change is needed to
   *see* the user — only to *use* it.
2. **User-initiated changes carry the acting user; originless changes
   carry None.** `websocket_api/commands.py` @2025.10.2:
   `handle_call_service` → `context = connection.context(msg)` (line
   ≈263) — a UI/voice/service-call-driven `media_player` change stamps
   the authenticated connection's user id; `Context()` (the default any
   automation/system path may produce) has `user_id=None` (fact 1's
   class). **Attribution is therefore "best-effort truth": record it
   when HA says who, NULL otherwise** — inventing a user is the failure
   mode this fact forbids.
3. **`config/auth/list` exists behind admin and returns
   `{id, username, …}`.** `homeassistant/components/config/auth.py`
   @2025.10.2: `WS_TYPE_LIST = "config/auth/list"`, `@require_admin`
   `websocket_list` → `[_user_info(u) …]` with `_user_info` starting
   `{"id": user.id, "username": ha_username, …}` (lines 11–46, 159–173).
   Reachable through the supervisor-proxied session **iff** that session
   is admin (intent-7 fact 5 — the same inference whose live confirmation
   remains NOT VERIFIED). This intent does not depend on it (D7 defers
   user administration); recorded so the deferral is evidenced, not
   accidental.
4. **The two identity surfaces share one namespace.** The supervisor
   injects `X-Remote-User-Id` = the viewing HA user's id (intent-4 D7's
   verified proxy behaviour, invariant 7), and `context.user_id` (facts
   1–2) is the acting HA user's id — the same `users` id space, so a row
   written from a state change attributes to the same user the SPA sees
   via the header. (`resolve_user_id` normalizes header values only;
   history stores raw ids — U1 pins that they match.)

## Design decisions

Forks marked **(human fork)** need explicit approval before emission.

**D1 (human fork) — schema v8 `playback_history`, as-is user ids.**
```sql
CREATE TABLE IF NOT EXISTS playback_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,               -- HA user id as-is; NULL when HA has no user
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('play','skip')),
    source TEXT NOT NULL CHECK (source IN ('telemetry','subsonic','sync')),
    occurred_at DATETIME NOT NULL
);
CREATE INDEX idx_playback_history_user_time ON playback_history(user_id, occurred_at);
CREATE INDEX idx_playback_history_track ON playback_history(track_id);
```
Arrives via `MIGRATIONS` version 8 (R7 pattern; base STATEMENTS untouched).
Rejected: (a) columns on `tracks` (invariant 6 — this is exactly per-user
state); (b) folding NULL-user into `DEFAULT_USER_ID` (fact 2 — silent
misattribution); (c) an events table with raw payloads (the five columns
are every consumer's need; raw-context storage is privacy-negative and
spec-silent). Retention: unbounded in v1 (home-server scale — even an
obsessive household writes tens of thousands of rows a year); a retention
option is future work, documented, **not** smuggled in (fork G-retention
below).

**D2 — the three writers.** Telemetry: `Transition` (frozen dataclass in
`sessions.py`) gains `user_id: str | None` populated from the state dict
that produced the transition (`_play`/`_skip` already hold it), and
`feed`-origin transitions only (seed → `user_id=None` AND no history —
the seed pin: seeding a playing state writes counters as today but zero
history rows). Pipeline: after `_apply_play`/`_apply_skip` commit the
counter (same `db.transaction()` frame), one INSERT; an INSERT failure is
logged and swallowed exactly like `_fire_event_sink` handles sink failure
(the invariants-6/13 byte-compare test shape: a forced history failure
leaves counters + all other tables identical). Subsonic `scrobble`:
`submission=true` only (the U3-of-intent-6 true-set fence;
`submission=false` → now-playing ring, zero rows). Sync batch (U2 of THIS
intent, editing intent 8's `scrobbles.py`): the applied arm inserts the
history row inside its existing per-item transaction — `duplicated` /
`rejected` arms stay write-free (intent-8 pin extended).
WHY one table/three writers instead of per-source tables: every consumer
(stats/affinity/surprise) reads across sources; source is a column so
audit is cheap and the fence per writer is testable.

**D3 — stats API (self-only).** `GET /api/stats/summary?days=30` (clamp
1–365): `{window_days, plays, skips, top_artists: [{name, plays}],
top_albums: [{album, artist?, plays}], top_tracks: [{track_id, title,
artist?, album?, plays}]}` — top-N (default 10, clamp 1–50) over the
user's `play` rows joined `tracks`; `GET /api/stats/history?limit`
(default 50, clamp 1–200): most-recent-first the user's rows with the
track projection (+ `kind`, `source`, `occurred_at`); `GET
/api/stats/affinity?limit&offset` (limit default 50 clamp 1–200):
 `[{track_id, title, artist?, album?, score, components:
 {rating, play, recency, recency_added, skip_ratio}}]` ordered
score DESC, `tracks.id` ASC tie-break. Standard `{"error": {...}}`
model, specific-class handlers (invariant 23), Ingress-dual (10/14),
zero MA calls asserted (command log empty). NULL-user rows: visible to
nobody via these routes (pin: seeding NULL-user rows changes no user's
summary).

**D4 (human fork) — the frozen affinity formula.** Over the user's
history rows within `W = 90 days` (constant, `AFFINITY_WINDOW_DAYS`),
plus `user_ratings` (the user's own, and `starred_at` is ignored —
star ≠ affinity, frozen star/rating separation intent-6 D6):
- `rating_norm = own_rating / 100` (0 when unrated — invariant 16's
  never-written `tracks.rating` column is NOT consulted);
- `play_norm = log1p(plays) / log1p(max_plays_over_user)` (0 when the
  user has zero plays → the whole user is 0-weight on this term; NOT
  global max — per-user normalization keeps a light listener's taste
  visible);
- `recency = exp(−age_days(last_play)/30)`, 0 when never played;
- `recency_added = exp(−age_days(date_added)/60)` — the cold-start term:
  new rows (never played, unrated) still float;
- `skip_ratio = skips / (1 + plays)` over the window;
- `score = 0.45·rating_norm + 0.30·play_norm + 0.15·recency +
  0.10·recency_added − 0.10·skip_ratio` ∈ [−0.10, 1.0].
Computed in one SQL pass per request (per-user history is bounded; the
idx_playback_history_user_time index makes it a range scan;
no cache — staleness is per-request fresh, the invariant-30 lesson
again). Rejected: stored score columns (staleness machinery, migration
weight), MA's `is_track_popular` (MA's own global analytics —
cross-provider, wrong namespace, and an MA call per surface vs NFR-1's
zero-MA rule). The weights are the decision the human approves; they
live as named module constants (single place to retune after real use).

**D5 (human fork) — "Surprise me" semantics.** `GET
/api/library/surprise?limit=10&seed=…` (`limit` clamp 1–50): candidates =
the user's `tracks` rows (lazy-indexed subset — the whole product runs on
this premise, US-05) EXCLUDING tracks the user has a `play` history row
for within the last `SURPRISE_EXCLUDE_DAYS = 7`; weight =
`max(affinity_score, SURPRISE_MIN_WEIGHT = 0.05)` (unplayed/unrated
tracks keep the date_added recency term + the floor — a brand-new user
gets a diverse-but-fresh set, documented); **without-replacement**
weighted sampling (Efraimidis–Spirakis key `u^(1/w)` with
`random.Random(seed)` — deterministic under `seed` for tests, seeded by
`urandom` otherwise; stdlib only). Returns the frozen `TrackOut` row
shape (the D4-shape list_tracks uses) + `score`. Zero writes (rejected:
temp-playlist creation — invariant-2 byte-identity across the call is
the pin; playing a surprise row uses the EXISTING per-row playback flow,
which is intent 5's seam, untouched). NULL-user plays do NOT exclude (a
cat's play must not ghost tracks from a person's surprises — pin).

**D6 (human fork) — SPA surfacing.** Drawer item "Listening stats" (new
view `#/stats`, route + `StatsView`): window selector (7/30/90/365 — the
summary `days` param), three top-lists (MUI `List` + `LinearProgress`,
normalized widths; `data-testid`s per existing e2e conventions), recent
history list (title/artist + `occurred_at` relative — small local
formatter, no new dep; the Artwork cell was dropped by human decision
2026-12-02 on issue #49 — the D3 history projection ships no
`artwork_url` and no backend change was ratified for it). Library toolbar "Surprise me" button
fetches `/api/library/surprise?limit=10` (random seed unless Shift-click
= `seed=42` for e2e determinism — documented in the e2e spec, not in UI
copy) and renders the result rows through the existing VirtualTable +
context-menu components (invariants 27/28/29 contracts: the rows ARE
TrackOut-shaped so `TrackContextMenu` works unchanged; the view is
ephemeral — a "Clear" restores Library). Library sort control gains
`affinity` (`GET /api/tracks?sort=affinity` → additive query param on
the existing endpoint, delegating to the affinity builder; default
`date_added` unchanged — existing pins untouched). Header chip: `GET
/api/whoami` → `{user_id, display_name: str | None, is_default: bool}`
from the server-side header read (invariant 7/25 — the SPA pin "never
sets an identity header" stays green; a new vitest pin asserts the SPA
never SENDS the name header either). Rejected: affinity column on every
table (per-row cost + noise; sort + surprise surface it), a global stats
dashboard for admins (no admin model exists — D7).
Refresh discipline: reuses the two sanctioned `sonduit:*` CustomEvents
where relevant (history updates lazily on open — no new event channels;
invariant 28's lesson against a fourth channel).

**D7 (human fork) — no user/credential management UI; deferral stands.**
Intent 6 D2/D9 pointed "per-user credential management" at intent 9; this
elaboration REDEFERS with evidence: multi-user per-credential story needs
the HA user directory (fact 3 — reachable only behind the admin-proxy
inference still NOT VERIFIED live), and building it behind an unconfirmed
fact while inventing a credential CRUD surface doubles the unverified
surface for zero MVP value (single-user installs — the assumed install —
see the bootstrapped `default` credential). `createUser` etc. stay
error-0/absent (intent-6 D9). Approved alternative if the human insists:
a read-only "Users seen so far" list (distinct `user_id`s across
playlists/ratings/history) — cheap, no admin dependency; recorded as the
minimal option.

**D8 — unit decomposition (six serial units; U1 tdd).**
U1 `unit-01-playback-history` (schema v8 + Transition.user_id + the three
telemetry/subsonic writers + seed/failure pins; **tdd** — the history
shape U2–U4 read) → U2 `unit-02-sync-history` (intent-8 `scrobbles.py`
history insert) → U3 `unit-03-stats-api` (D3/D4) → U4
`unit-04-surprise-me` (D5) → U5 `unit-05-spa-stats` (frontend: StatsView;
discipline frontend) → U6 `unit-06-spa-surprise-whoami` (frontend:
Surprise me, affinity sort, whoami, docs, journey). Strict serial
`depends_on`; U2's build additionally requires intent 8 merged (its
file does not exist before that). Gates: backend trio U1–U4, all seven
U5–U6.

## Domain model

- `backend/app/db/schema.py`: MIGRATIONS version 8 (D1); `SCHEMA_VERSION
  = 8`; the `test_db_migrate` no-op pattern extends.
- `backend/app/db/history.py` (new, U1): `record(db, user_id, track_id,
  kind, source)` (validates kind/source enums at the boundary; one
  statement — callers own the transaction), `recent(db, user_id, limit)`,
  `window_counts(db, user_id, days)`, `top_artists/albums/tracks(...)`,
  `affinity_rows(db, user_id, limit, offset)` (the D4 SQL),
  `recently_played_set(db, user_id, days)`.
- `backend/app/telemetry/sessions.py` (extend, U1): `Transition` gains
  `user_id: str | None`; `feed` populates from the state's `context`;
  `seed` leaves `None` + returns a `Transition` the pipeline marks
  no-history (the mechanism, ratified on triage #45 Q2: `_dispatch`'s
  existing `old_state is None` seed branch threads a `seed: bool` to
  `_apply_play`/`_apply_skip`; `ingest` unchanged — it is the listener's
  enqueue callback).
- `backend/app/telemetry/pipeline.py` (extend, U1): history INSERT after
  the counter write in `_apply_play`/`_apply_skip`, origin-gated,
  failure-logged-and-swallowed.
- `backend/app/subsonic/annotation_api.py` (extend, U1): the
  submission-true branch records `source='subsonic'`.
- `backend/app/sync/scrobbles.py` (extend, U2): applied arm records
  `source='sync'` inside its transaction.
- `backend/app/api/stats.py` (new, U3) + `backend/app/api/library_extra.py`
  (new, U4 — or one router; unit spec decides, ownership lists per unit):
  routes `/api/stats/*`, `/api/library/surprise`, `/api/whoami` (U6),
  `sort=affinity` on `/api/tracks` (U6 — the existing endpoint gains an
  optional param, its own module stays in scope for that diff only).
- `frontend/src/views/StatsView.tsx` + components (U5),
  `frontend/src/views/LibraryView.tsx` toolbar/sort (U6),
  `frontend/src/lib/api.ts` additive functions (no fetch-shape change),
  drawer/route wiring (U5/U6).
- `docs/listening-stats.md` (U6): the endpoints, the formula (the
  constants table), the attribution reality (fact 2's NULL arms —
  automations don't count toward anyone), NOT-VERIFIED manual checklist
  (multi-user real-HA attribution).

## Success criteria

- [ ] U1: history rows land with the exact user from a state's
      `context.user_id` (feed), `NULL` when context.user_id is absent,
      `seed` writes zero history (pin: counters move, history byte-
      identical); forced history-INSERT failure → counters + every other
      table identical (invariants 6/13 shape); subsonic `scrobble`
      (submission=true) writes the cred-user row, `submission=false`
      writes nothing; v8 migration applies once + no-op rerun; `tracks`
      shape untouched (invariant 6). (pytest)
- [ ] U2: the sync batch's applied items write `source='sync'` rows
      inside the same transaction (crash-mid-batch: no applied counter
      without its history row — the transaction pin); duplicated/rejected
      arms byte-identical (intent-8 pins extended, not replaced). (pytest)
- [ ] U3: summary/top-N/history/affinity observed against seeded fixtures
      (user A ≠ user B ≠ NULL — the isolation pins); `days` clamp;
      affinity = the frozen formula computed by hand in the test (an
      independent re-implementation asserts the SQL matches it);
      zero-MA-call assertions; duality; invariant-23 handler discipline.
      (pytest)
- [ ] U4: `seed` determinism (two calls, same seed, same list; different
      seed differs on a seeded corpus), without-replacement (no
      duplicates in one call, limit > candidates → all candidates),
      7-day exclusion (a played track ghosts out; NULL-user plays do
      not — pin), weight floor keeps a fresh user non-empty, zero
      writes (full-table byte-compare), limit clamp. (pytest)
- [ ] U5: StatsView renders the three top-lists + history + window
      selector against the harness (vitest + e2e); MUI `LinearProgress`
      widths normalize (longest = 100%); no new dependency
      (`package.json` untouched — pin the diff). (vitest, e2e)
- [ ] U6: Surprise-me button renders TrackOut rows through VirtualTable
      + context menu (e2e, `seed=42` determinism); affinity sort matches
      `/api/stats/affinity` order (e2e compare against the live
      endpoint — invariant 29's drift rule); whoami chip shows the
      harness header identity; the SPA never sets an identity header
      (existing pin green extended to the new calls); docs checklist
      matches observable behavior. (vitest, e2e, all seven gates)
- [ ] Regression: the whole existing suite green (telemetry pipeline's
      byte-identity pins with the new INSERT origin-gated; intent-6/7/8
      scrobble/sync pins); B2 tripwire green; container checks N/A
      (no Dockerfile/config.yaml change in this intent) — record.

## Context

- Spec: §6.1 (the deferred half — this intent closes it, the table shape
  is D1's and needs the human's approval), §6.6 stack (no new deps),
  US-03/04/09/10.
- Invariants binding: 2 (only sanctioned writes move counters), 6 (the
  whole point — user-scoped table), 7/25 (identity sources), 13 (own
  clients only, cited), 16/17, 23, 27/28/29 (frontend seams: rows,
  events, the whole-table rule — e2e seeds zero foreign ratings for any
  affinity-dependent assertions), 30 (statelessness instinct — affinity
  computed, not stored).
- Frozen reused: `SessionTracker`/`Transition` semantics, the pipeline's
  `_apply_*` transaction frames, `update_playback_stats` (the (c)-
  trigger boundary — history is the SIBLING write, never a counter
  writer), `list_tracks`' D4 row shape (TrackOut reuse), conftest client
  (temp DB + mocked MA + HA scrub), VirtualTable/TrackContextMenu/
  RatingStars, `resolve_user_id`.
- NOT VERIFIED (human): attribution on real HA (voice assistants,
  automations, HA restarts — which origins carry which users; the
  checklist in docs/listening-stats.md), multi-user real-install stats
  (fact 4's namespace equality is source-verified; the live confirmation
  rides the same real-install session), `config/auth/list` remains
  untouched (D7).
- Blockers: B1/B2 untouched (no routes added outside `/api/stats`,
  `/api/library/surprise`, `/api/whoami`; no stream-URL surface).

## Pipeline re-instantiation notes

- **Build order:** AFTER `local-file-sync` merges (U2 edits its file;
  the factory's serialization plus the emit gate's `Depends on:`
  enforce queue order — emit only after intent 8's last issue closes).
- **Unit chain** (strict serial): `unit-01-playback-history` →
  `unit-02-sync-history` → `unit-03-stats-api` → `unit-04-surprise-me` →
  `unit-05-spa-stats` → `unit-06-spa-surprise-whoami`. Factory branches
  `factory/issue-<n>` off `develop`.
- **Gates**: backend trio U1–U4; seven U5–U6 (frontend units).
- **Review grounding**: docs-mcp `home-assistant` (facts 1–3), `fastapi`,
  `pytest`, `playwright`, `vitest` per the active unit.
- **Forks: ANSWERED 2026-11-24 (attended session) — all approved as
  specced.** D1 (playback_history; user ids as-is, honest NULL — never
  folded into `default`), D4 (frozen affinity formula + named constants),
  D5 (Surprise me: weight ∝ max(affinity, 0.05), 7-day self-play
  exclusion, seed-deterministic, zero writes), D6 (SPA surfacing:
  Listening stats view, affinity sort, Surprise-me toolbar button,
  whoami chip), D7 (user/credential management UI DEFERRED again, with
  the admin-proxy evidence; the minimal "users seen so far" list stays
  available as a future option). `status: approved`. Do not re-litigate
  the rejected alternatives without new evidence.
