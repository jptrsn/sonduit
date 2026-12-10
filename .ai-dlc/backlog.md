# Sonduit — AI-DLC Intent Backlog

Sequencing for the v1 core, then post-v1 features. Mirrors §7 of `project_specification.md`.

## Process (updated 2026-11-22)

Construction now runs through the **OpenHands Software Factory**: units are
built from GitHub issues emitted from elaborated unit specs
(`scripts/emit_unit_issues.py`), serialized by the `sonduit-triage-gate` skill
(one `ready-for-dev` at a time), developed by `sonduit-issue-to-pr`, reviewed
by `sonduit-reviewer` with `sonduit-phase-report` evidence discipline
(`.agents/skills/`), and merged by the delivery watchdog. See
`docs/openhands-factory.md` (authoritative for mechanics; `docs/openhands-
handoff.md` is transition provenance). Construction is **gitflow**: units
branch `factory/issue-<n>` off `develop`, PR to `develop`, squash-merge on
green CI + an approving review; `main` receives only gated `release/v*` and
`hotfix/*` merges and has no push-triggered CI. **Elaboration is unchanged**: attended,
human-led, primary-source verified, forks human-approved before issues are
emitted. The "Resume playbook" below describes the **retired** AI-DLC
overnight pipeline — history and provenance, not the live flow.

## Next up (updated 2026-12-10 — **all 11 intents CONSTRUCTED**; the project is pre-release)

Every elaborated intent in `.ai-dlc/` is merged through the factory: intents 1–9 (table at the end of Prior runs), intent 10 `app-distribution` (U1–U6 as PRs #80–#85, 2026-12-04/05; elaborated in `7d93c7f`), intent 11 `haos-root-runtime` (field report #86 → unit-01, PR #89 merged 2026-12-10 as `8ee8569`; spec chain `8bc8968`). Unit-spec statuses are synced to `completed`; the table mirrors reality. Elaboration provenance: `.agent/reports/*-elaboration-report.md`; factory mechanics and human duties: `docs/openhands-factory.md`.

**What remains is release, not construction** — all human duties, in order:

1. **Amend invariant 20** — owner edit; the verbatim replacement text is in `.ai-dlc/haos-root-runtime/unit-01-root-runtime.md`'s frozen contract. The unit PR deliberately left it (AGENTS.md reserves `invariants.md`; deviation recorded in `.agent/reports/unit-86-haos-root-runtime-report.md`).
2. **Cut 1.0.1**: `release/v1.0.1` off `develop`; bump `app/config.yaml` `version` and `app/Dockerfile` `ARG BUILD_VERSION` to `1.0.1` there — the bump rides the release branch, not `develop`, because `build-image.yaml`'s guard requires tag == config version (rationale: unit-86 report). Merge to `main`, tag `v1.0.1`; the builder re-publishes ghcr multi-arch on tag push (app-distribution U3). `main` is never an agent write.
3. **Re-run the MVP trial** (#79) against 1.0.1 on the operator's HAOS install, then close #79.
4. Optional before the cut: PR #89's two minor review findings — the `ha_options.py` except-clause rationale comment (`UnicodeDecodeError` is a `ValueError` subclass, not an `OSError` one) and the missing test pin for the present-but-unreadable WARNING branch.

After 1.0.1 the next sequencing call is the human's: post-MVP candidates sit in the Parked list below; `scrobble-ingestion` is **DEAD**. Intent 7's human smoke checklist (`docs/ha-bridge.md`) remains NOT VERIFIED.

Intent 6 `subsonic-api` was **elaborated 2026-11-02** (attended session;
report `.agent/reports/subsonic-api-elaboration-report.md`):
`.ai-dlc/subsonic-api/` holds `intent.md` (D1–D12 + "Verified external
facts" 1–12, grounded in subsonic.org, the OpenSubsonic spec repo +
built OpenAPI, MA 2.10.6 and HA core 2025.10.2 sources) and five unit
specs (`unit-01-rest-envelope-auth` [tdd] → `unit-05-rest-media`, strict
serial, backend-only). **Fact 11 was corrected during elaboration:**
`/rest/stream|download` must 302 to the **signed URL** returned by the WS
`media_source/resolve_media` command over `app.state.ha_listener` —
`?token=` query auth does **not** exist on modern HA's `/media` view
(verified from `http/auth.py`/`helpers/http.py`; human re-approved the
signed-URL flow). Do not re-litigate it, and do not add a
`HAConfig.base_url`/`HA_BASE_URL` back. **Construction run started
2026-11-02** (Resume playbook, attended; ledger
`.agent/reports/overnight-ledger-subsonic-api.md`): U1 merged as PR #24
(4 build steps + 3 review rounds, 15 findings fixed; TDD red run recorded;
final gates 745 backend passed/3-skip, ruff clean; report
`.agent/reports/unit-01-rest-envelope-auth-report.md`). Its surface:
`app/subsonic/` (envelope/auth/ids-absent-yet/router+dispatch/system),
schema v4 `subsonic_credentials` + `MIGRATIONS`, credential bootstrap from
`SUBSONIC_*` env options, the eight system endpoints, and the D1-exhaustive
`/rest/*` dispatcher (path- and method-axis: every shape answers the
subsonic envelope). U2 `unit-02-rest-catalog` merged as PR #25 (3 build
steps + 3 review rounds, 13 findings fixed; final gates 832 backend
passed/3-skip, ruff clean; report
`.agent/reports/unit-02-rest-catalog-report.md`). Its surface:
`app/subsonic/ids.py` (deterministic content-addressed ids — MB id
preferred, sha1(normalize) fallback), `catalog.py` (query-time album/artist
read model — MB-union grouping, never storage-merged, invariant 4),
`catalog_api.py` (twelve read-only endpoints: ID3 family, legacy
getIndexes/getMusicDirectory aliases, getAlbumList/getAlbumList2 with the
six fact-8 orders; owner-joined userRating; zero-MA asserted per endpoint).
U3 `unit-03-rest-annotation` merged as PR #26 (3 build steps + 3 review
rounds, 8 findings fixed; final gates 988 backend passed/3-skip, ruff
clean, U2 catalog byte-exact pins still green; report
`.agent/reports/unit-03-rest-annotation-report.md`). Its surface:
`app/subsonic/annotation_api.py` + `nowplaying.py`, `app/db/repositories.py`
`set_starred`/`starred_tracks`, schema v5 (`user_ratings.starred_at` via a
PRAGMA-guarded `MIGRATIONS` tuple), search family (search2/search3/
deprecated search), star/unstar/getStarred(2)/setRating/scrobble/
getNowPlaying. The `starred` key is now carried by every Child (gated on
non-NULL); the (c)-trigger (scrobble submission) is the sole sanctioned
`tracks` write and is fenced to a true-set so ambiguous `submission` never
counts a playback. Invariant 17 gained a CAVEAT (reentrancy-absorbed
concurrent writes; latent — gates any future `tracks` deleter/sync-prune on
pre-validation or owner-token reentrancy). U4 `unit-04-rest-playlists` is
DONE (merged as PR #27, merge commit 652c3e2; 2 build steps + 3 review
rounds, 11 findings fixed; final gates 1024 backend passed/3-skip, ruff
clean; report `.agent/reports/unit-04-rest-playlists-report.md`). Its
surface: `app/subsonic/playlists_api.py` — the five playlist methods as a
pure mapping over the frozen `app/db/playlists` surface (smart `entry` IS
the frozen `get_items`/compiler output, byte-equal order with the SPA's
`/api` items endpoint). Review-loop catches worth remembering:
descending-removal semantics resolved against the PRE-removal list (the
ascending implementation answers a different set — the pin has teeth);
ONE `duration` cast at the payload choke point (MA `media_duration` floats
ride trigger-(a) untouched — the list path had cast, the detail path
hadn't, so a REAL member duration rendered list≠detail and off the
int-typed OS table); oversized digit params (>4300 digits / >2**63-1)
answered plain-text 500s until round 3 — parse-site bounds before any bind
now answer 70 (the shared parser itself got the same bound 2026-11-04 —
see the carried-items dispositions below). U5
`unit-05-rest-media` is DONE (merged as PR #28, merge commit c3088b7;
3 build steps + 2 review rounds — round 1 request-changes, round 2
approve; 13 findings fixed; final gates 1069 backend passed/3-skip, ruff
clean; report `.agent/reports/unit-05-rest-media-report.md` with the
U5-C1..C12 adjudication appendix). Its surface: `media_api.py`
(getCoverArt/stream/download — redirects only, invariant 9's literal:
no bytes, no token in any sonduit-composed URL), public
`HAEventListener.call` (id-correlated pending table; `connected` only
after bootstrap; bounded 30s wait; failed public call does not end the
session). Review-loop catches worth remembering: `dict.popitem(last=
False)` is OrderedDict API — the bounded-cache eviction line had NEVER
executed (sticky 500 past 256 items; boundary tests now exist);
`connected` flipped before bootstrap, letting the private reader
swallow a public call's result frame (hang). Intent 6 is COMPLETE —
its full surface: Subsonic envelope/four-method auth/credentials/system
(U1), catalog ids + read-only endpoints (U2), annotations/scrobble/
now-playing + schema v5 (U3), playlists over the frozen repos (U4),
media redirects (U5). Next intents are the human's sequencing call.
Carried from intent 5 for the human: the `shuffle:false` question —
**RESOLVED 2026-11-04** (human chose option A: the client sends
`shuffle: False` on every `player_queues/play_media`; disposition recorded
under intent-5 fact 3, pins updated) — and B2 (disposition execution note
recorded at U2's merge; blocker stays open, upstream — drift tripwire
added 2026-11-04: `test_b2_tripwire_mockma_has_no_stream_url_command`).
B1 was **resolved 2026-11-04** (human chose option A): env-gated ingress
source-IP allowlist (`app/ingress_guard.py`, `SONDUIT_INGRESS_ALLOWLIST`,
off by default, loopback always, operator duty to set it on submission —
see blockers.md resolution note).
The four U2/U3 carried questions were **all dispositioned by the human on
2026-11-04** (carried-items pass, gates 1087/3 + ruff clean, all
UNCOMMITTED pending the human's commit call): (a) the artist-directory
child's `albumCount` is **intentional** — de facto Subsonic convention
(album-children carry the track count under that key; clients read the
key name), comment in `catalog_api.py`, errata note (a) in the U2 spec —
do not rename to `songCount`. (b) getArtists/getIndexes share the
**rule** (`_index_letter`), not the letter keys — per-entry rule identity
pinned by `test_indexes_and_artists_share_index_letter_rule`, accepted
dead-end drift arm included; errata note (b) in the U2 spec. (c)
`Child.duration` now gets **one `int()` cast** at the `_child` choke
point (plus the `_album` aggregate), mirroring U4's `_playlist` ruling —
floats no longer reach the wire; pins: DB stays faithful, `10.5→10`,
`212.4→212`. (d) the oversized-digit 500 class is closed **at the shared
parsers**: `parse_song_id` bounds `int()`'s ~4300-digit ValueError and
`> MAX_SQLITE_INT` with code 70, `_int_param` likewise with code 10
(invalid-rating keeps its frozen code 0), the constant lives in `ids.py`
imported by `playlists_api`; U4's per-site wraps remain as
belt-and-suspenders; reviewer controls (`setRating id="tr-"+"9"*400`,
star/scrobble/getSong same shapes, oversized count/songCount/rating)
pinned envelope-not-500.
Intent 5's decisive fact (full-track queue stream URLs are never exposed to
MA clients — playback resolves by delegating to `player_queues/play_media`,
option `replace`) is recorded in `.ai-dlc/playback-plan-api/intent.md`
("Verified external facts") and its five phase reports; do not "improve" it
back into per-item full-track URL assumptions (invariant 18 / B2 territory).

Intent 7 `ha-media-player-bridge` was **elaborated 2026-11-07** (attended
session; report `.agent/reports/ha-media-player-bridge-elaboration-report.md`):
`.ai-dlc/ha-media-player-bridge/` holds `intent.md` (D1–D7 + "Verified
external facts" 1–13, grounded in HA core 2025.10.2, HA supervisor, HA
apps/media-source/websocket docs, MA server 2.10.6 and
music-assistant-models 1.1.205) and five unit specs
(`unit-01-ha-command-transport` [tdd] → `unit-02-play-playlist-service` →
`unit-03-playback-events` → `unit-04-media-source-mirror` →
`unit-05-integration-surface`, strict serial, backend-only; `status:
approved`). **The three forks were approved by the human 2026-11-07 as
specced: D1** inbound transport = second `subscribe_events` on the
existing `HAEventListener` (rejected: `hassio.addon_stdin` — second inbound
transport outside `app/ha/`, `stdin: true`, untestable lifecycle); **D3**
command whitelist (`play_playlist`, `sync_playlists`) + result-event
taxonomy (MA player id as the player param, v1); **D5** the §6.5 media-
source **wording bend** — an add-on cannot register a HA media source
(fact 7) and `/media` m3u files are MIME-filtered out of existence (fact
8), so playlists reach the HA media browser by an opt-in **mirror into MA
builtin playlists** (the flow MA's own `save_as_playlist` uses, fact 10),
option `SONDUIT_MA_PLAYLIST_MIRROR` default off. Fact 5 (the supervisor's
proxied Core session is admin — `config/auth/list` is `@require_admin`) is
a source-proven inference whose live confirmation is U5's manual smoke
checklist. Do not re-litigate the rejected alternatives without new
evidence. **Construction run started 2026-11-08** (unattended; ledger
`.agent/reports/overnight-ledger-ha-media-player-bridge.md`): U1
`unit-01-ha-command-transport` merged as PR #30 (merge `1dc949b`; 2 build
steps + 2 review rounds — r1 request-changes (1 major: mock fire_event
coverage gap), r2 approve; 8 findings fixed; final gates 1107 backend
passed/3-skip, ruff clean; report
`.agent/reports/unit-01-ha-command-transport-report.md`). Its surface:
`app/ha/events.py` (frozen `sonduit_command`/`sonduit_command_result`/
`sonduit_playback`), listener `command_callback`/`command_event_type`
(second `subscribe_events`, same connection — now recorded in invariant
21; half-configured pair raises), `MockHAServer` per-type subscriptions +
recorded `fire_event` + `send_command_event`. U2
`unit-02-play-playlist-service` merged as PR #31 (merge `baabef7`; 2 build
steps + 1 review round — APPROVE no majors, 2 minors + 2 nits fixed/accepted;
`HaBridge` router over the frozen seam with the D3 taxonomy, single
result fire scheduled as a task — inline await self-deadlocks the sole
reader, reviewer-confirmed — `HaBridge.drain()` at shutdown, main.py wiring
behind `ha.enabled`; gates 1141 passed/3-skip, ruff clean; report
`.agent/reports/unit-02-play-playlist-service-report.md`). U3
`unit-03-playback-events` merged as PR #32 (merge `1aab9bb`; 2 build steps
+ 2 review rounds — r1 request-changes (1 major: D4 payload's omit-when-NULL
branch unpinned, a `row.get()` mutation emitting `artist:null` passed the
whole suite), r2 approve after mutation-verified closure; `event_sink` on
`TelemetryPipeline` fired post-write/post-increment under a bounded
`wait_for`, two no-row paths fire nothing, sink in `create_app` gated by
`SONDUIT_HA_PLAYBACK_EVENTS`; `test_pipeline.py` green unmodified; gates
1157 passed/3-skip, ruff clean; report
`.agent/reports/unit-03-playback-events-report.md`). U4
`unit-04-media-source-mirror` merged as PR #33 (merge `c9e760f`; 3 build
steps — S3 built in the main session on the documented sub-agent
empty-return fallback — + 1 review round (APPROVE, no majors; 2 minors +
5 nits all closed post-approval; 8 mutation probes); the intent's only
MA-write surface: 6 extend-only client methods (command strings verbatim
from fact 9; `playlist_tracks` arg name source-verified against server
@2.10.6 — the public docs page is wrong), `MirrorCoordinator`
(marker-matched reconcile, delete-and-recreate on any drift, coalescing
`request_sync`, per-playlist failure isolation) whose **stateless**
`playlist_tracks` membership read — an orchestrator contract call over
the build's memoized-push design, reviewer-ACCEPTED — makes a cold
process converge to zero writes (the binding criterion-2 wording is
"reads only, zero write commands"; the spec's older "only the
library_items reads" phrasing is superseded); triggers = hook lines on
all seven `/api/playlists` mutating actions **and** the three subsonic
playlist mutators (shared `app.media_source.request_mirror_sync` glue;
subsonic metadata-only updates trigger nothing), startup sync scheduled
not awaited, `sync_playlists` command action (`ok` immediately, sync
backgrounded; D3 `disabled` when off) via a per-action `_REQUIRED_FIELDS`
schema that left unit-02's pinned validation matrix green unmodified;
`SONDUIT_MA_PLAYLIST_MIRROR` default off through the sibling-option
parse (unparseable → one named WARNING + off; off ⇒ coordinator never
constructed, zero `music/playlists/*`/`tasks/get` commands observed
anywhere, DB byte-identity across syncs); gates 1212 passed/3-skip, ruff
clean; report `.agent/reports/unit-04-media-source-mirror-report.md`). U5
`unit-05-integration-surface` merged as PR #34 (merge `794b8c1`; 3 build
steps + 1 review round — APPROVE, no majors; 1 minor + 2 nits closed
post-approval; 10 mutation probes incl. result-fire no-op/double-fire,
shuffle exact-dict, second-sync write, sneaky UPDATE byte-compare, and
a dropped-user probe that exposed the self-referential marker-set count,
since fixed as a literal `marker_for` set pin); add-on options
`SONDUIT_HA_PLAYBACK_EVENTS: "true"` / `SONDUIT_MA_PLAYLIST_MIRROR:
"false"` (string-typed schema, WHY comments, defaults = code defaults,
invariant 20); the full-bridge acceptance journey as ONE test through
real `create_app` (MockHAServer + MockMA, container-exact env — API seed
→ play_playlist with event user context → frozen intent-5 queue args →
telemetry-driven play/skip playback events → exact counters with zero
command-row writes → sync_playlists markers for every user → zero-write
second sync → exactly-6-frames cap); `docs/ha-bridge.md` = the three
copy-paste automations + all eight error_type members + D4 restart
caveat (intent wording) + fact-2 identity note as-the-code-does + the
NOT-VERIFIED manual smoke checklist (facts 5/13 live confirmation —
human/container work under the tests-only device policy); pre-existing
~10 s listener-stop teardown per live-listener TestClient test recorded
as a FINDING (reproduced unmodified, not fixed — follow-up candidate);
gates 1216 passed/3-skip, ruff clean; report
`.agent/reports/unit-05-integration-surface-report.md`). **Intent 7
construction complete 2026-11-10: five units, five PRs, six review
rounds total (two request-changes rounds — U1 mock-coverage, U3
omit-when-NULL — both closed by mutation-verified fixes); the intent's
open tail is purely human: the `docs/ha-bridge.md` smoke checklist on
real HAOS (facts 5/10/13 live confirmation).**

Intent `scrobble-ingestion` (the un-parking attempt for "External scrobble
ingestion (inbound-only)") was **elaborated 2026-11-10** (attended
session; report `.agent/reports/scrobble-ingestion-elaboration-report.md`)
and the outcome was **PARKED POST-MVP by the human (2026-11-10): Last.fm
has no webhook API, so ingestion is polling-only — not worth shipping in
MVP.** It was never sequenced as an intent number; no construction, no
forks answered, and the spec's FR-2.4 PARKED marker and invariant 13
stand untouched (the feature stayed parked — correctly). The elaboration's
**validation result stands: GO on feasibility** (the stop-branch was
evaluated, not skipped): documented `user.getRecentTracks` polling is the
only sanctioned inbound route — the complete last.fm method index contains
**no webhook/push mechanism** (fact 2), the method needs **no
authentication** beyond an api key (fact 1), and the ToS permits
non-commercial use under a **100 MB total storage cap** (facts 9–11). The
spec + unit chain is **retained as the post-MVP un-parking head start**:
`.ai-dlc/scrobble-ingestion/` (`intent.md` D1–D12 + "Verified external
facts" 1–12 from last.fm's own pages + live keyless probes; four
strict-serial backend-only specs U1 tdd client → U2 tdd repositories/
matching → U3 ingest cycle → U4 poller/options/docs/journey; all
`status: parked`; docs-mcp `lastfm-api` indexed). Key design positions
validated there, to keep when un-parking: GET-only no-outbound pin,
update-only ingest (zero INSERTs into `tracks` — invariant 2), guarded
"only when newer" UPDATE (FR-2.4 verbatim, invariant 16 stamp shape),
sha256-hashes-only storage (ToS 4.3.4), default-off credential-gated
poller, zero new dependencies. **F1/D1 (credential scope — api key only,
session-key/password rejected) and F2/D3 (sibling multi-match — all
provider copies) were never answered — they are the first questions at
un-parking, together with a re-verification of the facts (external APIs
drift; re-validate per AGENTS.md's primary-sources rule at that time).**
Do not re-litigate the rejected alternatives without new evidence.

**Resume playbook (fresh session, "continue the pipeline" — the flow the
user authorized 2026-10-30 for intent 4, re-instantiated per intent):**
branch `ai-dlc/<intent-slug>/unit-01-<unit>` from `main`; read the unit
spec + `intent.md` (all D-decisions **and the "Verified external facts"
citations** — external behaviour is grounded there, not in fixtures or
memory) + `.agent/invariants.md` (all of it; the intent's spec names the
load-bearing ones) first; delegate build steps **serially** (pipeline
invariant 1) to fresh-context **opencode `task` sub-agents** — the qwen
orchestrator is an entirely different thing and is NOT authorized here —
**one unit-spec step per agent**, strict file-ownership lists and the
frozen interfaces (models, command names, route shapes, fixture ids)
quoted verbatim in the brief (no question tool — unattended; no git
operations; build files in ≤~120-line increments — single huge writes get
the session killed); if a step needs two modules' design decisions at once
it was mis-specified — stop, don't split mid-flight. Orchestrator owns
contracts (spec-vs-code conflicts and criterion-over-scope-list rulings are
recorded in the ledger BEFORE spawning the brief, as in U2/U3/U4),
integration fixes, gate re-runs (personally: backend trio for backend
units, all seven for frontend-touching units), per-step commits (no
sub-agent commits), `gh pr create`, the fresh-agent review loop
(`agentic-code-review` skill reviewer per round, diff via `gh pr diff`,
read-only to GitHub, `VERDICT:` line, round cap 3, findings fixed by a
fresh fix-sub-agent + disposition posted via `gh pr comment`), CI via
`gh pr checks --watch`, merge `gh pr merge --merge`, then the
unit-frontmatter `pending→completed` sync commit + backlog + ledger
(`.agent/reports/overnight-ledger-<intent-slug>.md`, gitignored, host-
persistent). Never: new dependencies (D8.6 — none planned; `package.json`
edits forbidden), commits outside this flow, work outside the repo dir (use
the bash tool's `workdir` parameter — never `cd` elsewhere, never `$HOME`/
glob paths), container checks of build units (manual (human) per the
tests-only device policy — N/A expected anyway, no Dockerfile change),
silent blocker edits.
e2e gotchas that cost real time in intent 4 (still true): Playwright kills
its own webServer at run end, so a true reuse-server check needs
`node scripts/start-e2e.mjs` held across runs; all spec seeds use STABLE
track identities + stamped playlist names (invariant 28); MUI Rating
clear-clicks need explicit clientX/Y.

What the merged surface gives intent 7 (and later): the full intent 1–6
stack — plus intent 6's `app/subsonic/` surface, the public
`HAEventListener.call` (id-correlated, safe under the subscribe loop —
intent 7's `fire_event` rides it) and `MockHAServer` (extend-only: its
U1 adds per-event-type subscriptions + `fire_event` recording), and:
`app/ma/` client + queue seam (U1) and `MockMA`/`mock_ma_server` (both
extendable; existing commands' behaviour is a regression criterion),
`app/playback/plan.build_plan` (read-only plan; zero writes — invariant 2)
and `session.start_playback` (intent 7's reuse point; its docstring pins the
seam), the D6 route contract + U2's frozen `PlanItem`/queue-snapshot shapes,
`app/db/` repos incl. `priorities` (schema v3) and the invariant-4 dedup key
(`find_sibling_tracks`), the rule compiler + `get_items` (smart membership),
provider scope (invariant 19), Ingress duality (10/14), the structured
error model (specific-class handlers only — invariant 23), the whole SPA
(library/browse/search/playlists + launch + now-playing), and the e2e
harness (uvicorn + standalone mock MA, both Ingress shapes).

## Prior runs

Intent 5 `playback-plan-api` was **done**: U1–U5 merged as PRs #19–#23
(2026-11-01) under the per-build-step flow (ledger
`.agent/reports/overnight-ledger-playback-plan-api.md`, ends INTENT 5 DONE)
plus five phase reports. Final gates at merge: backend 660 passed/3-skip,
ruff check + format clean; frontend 305 unit + lint + build + 38 e2e (both
Ingress shapes). Notable review-loop catches: U4's criterion-1 Search-row
coverage claim was unbacked (SearchView wired, criterion-over-scope-list
ruling) and U5's IDLE guard was dead code (wire value is `'idle'`).
Carried for the human: B2 open (disposition note at U2 merge), the
`shuffle:false` spec question (U2 report), the suggested e2e search-row
journey (backlog candidate); `intent.md status` left `pending` per
precedent (intents 2–4 likewise — the human closes it).

Intent 4 `ingress-ui` was **done**: U1–U6 merged as PRs #12–#18
(2026-10-30) under the per-build-step flow (ledger
`.agent/reports/overnight-ledger-ingress-ui.md`); final gates at merge:
backend 546/3-skip trio clean, frontend 223 unit + lint + build + 32 e2e
(both shapes, fresh + reused-server). The manual (human) U3
`node:24-slim AS frontend` container-stage check completed attended
2026-10-30 — addendum in `.agent/reports/container-verification-report.md`.

Intent 2 `lazy-indexing-telemetry` is **done**: U1/U2/U3 merged as PRs
#6/#7/#8 (2026-10-16) under the per-build-step flow. The full run record
is `.agent/reports/overnight-ledger-lazy-indexing.md` (ends PIPELINE
COMPLETE) plus the three phase reports.

Intent 3 `playlist-engine` was **elaborated** 2026-10-19.
`.ai-dlc/playlist-engine/` holds `intent.md` — US-07/US-08, FR-1.4,
FR-1.5 (backend half: grammar, validation, storage, evaluation — the
Material rule editor itself is intent 4), FR-2.2 trigger (a) (static
membership only — the smart-playlist half resolves by construction, see
D5), NFR-1/NFR-2 — plus three unit specs (U1 rule engine: grammar +
JSON→SQL compiler, TDD; U2 static playlist repos + lazy-insertion trigger
(a); U3 playlist API surface for `ingress-ui`). The intent pins the rule
grammar and its JSON→SQL compilation semantics (D1, D4), the
field×operator matrix against `tracks` columns incl. the per-owner rating
interpretation and the NULL rule (D2), the nesting/limit bounds and
limit-requires-sort determinism rule (D3), the trigger-(a) semantics
through `get_or_insert_track` (D5), the per-user CRUD surface with dense
positions (D6), and the API contract incl. `GET /playlists/rule-fields`
(D7). No "Verified external facts" section: the intent makes no MA/HA
calls, so there is no external behaviour to pin.

**No new runtime dependency, no schema delta** — `playlists`,
`playlist_items`, `idx_playlists_user` and `idx_smart_playlist_filter`
already exist from intent 1 (schema v2), verified during elaboration.

| # | Slug | Summary | Status |
|---|------|---------|--------|
| 1 | `backend-foundation` | FastAPI scaffold, HA app packaging, SQLite WAL schema, MA provider abstraction, provider config | **done** (PRs #1–#5 merged, 2026-10-13/14) |
| 2 | `lazy-indexing-telemetry` | HA playback event listener, metrics pipeline, lazy-insertion routine | **done** (PRs #6–#8 merged, 2026-10-16) |
| 3 | `playlist-engine` | Static playlist CRUD + smart playlist JSON→SQL rule compiler | **done** (PRs #9–#11 merged, 2026-10-20) |
| 4 | `ingress-ui` | React/MUI three-pane Ingress UI, virtualized table, rule editor, context menus | **done** (PRs #12–#18 merged, 2026-10-30; manual container item closed) |
| 5 | `playback-plan-api` | Provider-agnostic playback plan + MA queue delegation (stream-URL resolution), per-user source preference | **done** (PRs #19–#23 merged, 2026-11-01) |
| 6 | `subsonic-api` | Full Subsonic-compatible API layer | **done** (U1–U5 merged 2026-11-02/03 as PRs #24–#28) |
| 7 | `ha-media-player-bridge` | Playlists as HA media sources, `play_playlist` service, playback events | **construction complete** (U1–U5 merged 2026-11-09/10 as PRs #30–#34: `1dc949b`, `baabef7`, `1aab9bb`, `c9e760f`, `794b8c1`; NOT VERIFIED human smoke checklist lives in `docs/ha-bridge.md`) |
| 8 | `local-file-sync` | Manifest-based offline sync of local-library files to clients | **done** (U1–U6 merged 2026-11-25→2026-12-01 as PRs #53, #61–#65) |
| 9 | `multi-user-ui-stats` | Per-user surfacing, affinity score + "Surprise me", listening stats | **done** (U1–U6 merged 2026-12-01/02 as PRs #66, #68–#72) |
| 10 | `app-distribution` | HA store repo layout, ghcr image pipeline, config UI parity, MA connection truth + sign-in credential, first-install runbook | **done** (U1–U6 merged 2026-12-04/05 as PRs #80–#85) |
| 11 | `haos-root-runtime` | Root runtime for HAOS — field report #86's `/data` bind-mount crash + silent option-drop; options WARNING (D2) | **construction complete** (PR #89 merged 2026-12-10 as `8ee8569`; 1.0.1 release cut + #79 trial re-run stay human; invariant-20 amendment pending owner edit) |

## Parked (explicitly out of v1 sequence)

- **External scrobble ingestion (inbound-only)** — **DEAD (human decision 2026-11-24)**: Last.fm announced charging for API access, retiring the concept outright — the 2026-11-10 "PARKED POST-MVP" state (polling-only, no push; validated feasible then deprioritized) no longer has an un-parking path. The spec chain `.ai-dlc/scrobble-ingestion/` is deleted (never committed); the elaboration report is retained as the historical record with a DEAD banner (`.agent/reports/scrobble-ingestion-elaboration-report.md`). Invariant 13's no-v1 contract stands (dead ⊃ parked); FR-2.4 and spec §7 updated to DEAD. Do not re-open without evidence non-commercial API access is available again.
- Read-only playlist share links
- M3U import/export
- Lyrics display (client)
- Scheduled playback (time-based playlist rotation, wake sequences)
- DB export/import (migration)
- Provider health / sync status page
