# Report — intent 9 `multi-user-ui-stats` elaboration (2026-11-24)

UNIT multi-user-ui-stats (elaboration): COMPLETE — **all human forks
answered 2026-11-24; `intent.md` `status: approved`; issues emitted to
GitHub, U1 pinned behind `local-file-sync` U6's issue so the cross-intent
build order is station-enforced.**

GO/NO-GO CHECK
  What it was: produce `.ai-dlc/multi-user-ui-stats/intent.md` + six unit
  specs for backlog #9 ("Per-user surfacing, affinity score + 'Surprise
  me', listening stats") — the per-user event history §6.1 (LOCKED)
  explicitly deferred to "a later intent (needed for per-user affinity)" —
  grounded in **primary sources** (raw GitHub at HA core 2025.10.2), not
  memory or fixtures; invariants respected (2, 6, 7/25, 13, 16/17, 23,
  27/28/29, 30 — each cited at its decision); **zero new dependencies**
  backend or frontend (top-lists on MUI `LinearProgress`, sampler on
  stdlib `random`; the `package.json` diff-empty pin exists to prove it);
  quality_gates = the seven (U1–U4 backend trio, U5–U6 all seven —
  frontend units); Completion Criteria phrased as OBSERVED behaviour;
  strict-serial split with frozen contracts.
  Did you run it:        YES
  What you observed:
  - The attribution facts (the design's load-bearing wall): delivered
    state dicts already carry `context` (`core.py` `State._as_dict`
    includes `context._as_dict`; `Context.__slots__` — `user_id` defaults
    None); `handle_call_service` stamps `connection.context(msg)` — the
    acting user; originless changes carry None. The truth is **already on
    the wire** — invariant 21's listener delivers the raw state dicts, so
    no transport change, only threading. `config/auth/list` (require_admin,
    `{id, username, …}`) verified but NOT used (D7 deferral); the
    two-identity-surfaces-share-one-namespace claim pinned as a pin
    obligation on U1, not assumed.
  - Forks put to the human — **all answered 2026-11-24 "as specced
    (Recommended)" except D7, deferred again with consent**: **D1**
    `playback_history` schema v8 with as-is user ids and honest NULL
    (folded-into-`default` rejected — misattribution of automation plays);
    **D4** the frozen affinity formula
    (0.45·rating + 0.30·per-user-normalized play + 0.15·recency +
    0.10·date_added-recency − 0.10·skip-ratio, 90-day window, named
    constants — MA's own popularity rejected: wrong namespace + NFR-1's
    zero-MA rule; stored scores rejected: staleness machinery, and
    invariant 30's statelessness instinct); **D5** Surprise me (weight
    ∝ max(score, 0.05), excludes only the user's own 7-day plays —
    NULL-user plays ghost nothing; Efraimidis–Spirakis under
    `random.Random(seed)`; zero writes, temp-playlist rejected); **D6**
    SPA surfacing as specced (no fourth event channel — invariant 28);
    **D7** user/credential management UI deferred again with evidence
    (depends on intent 7 fact 5's still-unconfirmed admin-proxy
    inference; the read-only "users seen so far" list recorded as the
    cheap future option).
  - Contract is complete: schema v8 + attribution threading + the
    feed-vs-seed rule (U1, TDD — restart re-announces never count as
    plays) and the Subsonic-scrobble writer; the sync-batch writer
    (U2 — **hard prerequisite: intent 8 merged**; builds on its
    `scrobbles.py` transaction); stats/affinity with an independent
    pure-Python formula re-implementation pinning the SQL (U3); the
    sampler with determinism/exclusion/floor pins (U4); StatsView (U5);
    Surprise-me UI + affinity sort + whoami + docs + journey (U6).
  - Emission validated: `--dry-run` renders 6 clean bodies; real emission
    assigned numbers; U1's body carries the cross-intent
    `Depends on: #<n> (unit-06-integration-surface)` line so the factory
    cannot build intent 9 before intent 8 lands (the emit script's
    dependency map is per-intent; this line is a deliberate manual
    addition, recorded here as the session's one body edit).
  NOT VERIFIED (honest list — human work per the tests-only policy):
  attribution on real HA (voice assistant / automations / restarts —
  which origins carry which users; checklist in U6's
  `docs/listening-stats.md`); multi-user real-install stats;
  `config/auth/list` untouched (D7) — its admin-proxy reachability
  remains intent 7 fact 5's open live question.
  Deviations: none beyond the recorded ones (the manual U1
  `Depends on:` edit above; intent 6's "credential management is intent
  9's UI" promise formally re-deferred rather than kept — surfaced, with
  evidence, not silent).
GATES
  n/a for elaboration (no code change); every unit spec carries its
  OBSERVED criteria and gates.
