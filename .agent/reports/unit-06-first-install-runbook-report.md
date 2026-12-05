# Phase report — unit-06 `first-install-runbook` (app-distribution, 2026-12-05)

UNIT 06 (app-distribution: First-Install Runbook + Operator Duties + MVP Smoke):
COMPLETE

Issue #78. Spec: `.ai-dlc/app-distribution/unit-06-first-install-runbook.md`
(intent `.ai-dlc/app-distribution/intent.md`, F7/F9/F10 + D6/D7 and the
non-goals). Discipline: **backend**, scope **docs-only** — `docs/install-ha.md`
(new), `.agent/blockers.md` (the two pointer lines), `README.md` (the link). No
code, no tests, no config, no dependency touched. Base `develop` @ `8287b89`
(U05 / #77 merged — the runbook's Connect-button step is that unit's surface).

GO/NO-GO CHECK
  What it was: the unit's completion criteria are a document an operator can
  execute top to bottom — six frozen sections, every step a concrete command or
  exact UI path with its expected observable, no "TBD"; including the F9
  `MA_BASE_URL` decision step, the B1 allowlist value, the B3 two-curl commands
  "copied from blockers B3, not re-derived", the MA version-hold note, the
  pointer-line-only blockers diff, the README link, and the backend trio green on
  untouched code. Doc presence is **reviewed, not tested** (the repo has no
  markdown gate), so the go/no-go was a self-audit of the artifact against the
  contract, executed as checks I ran — not a belief.
  Did you run it:        YES.
  What you observed: the checks in OBSERVED, each with its output. Headline
  results: the options table has **exactly 12 rows and they are set-equal to
  `app/config.yaml`'s `options` keys** (a missing/extra option fails the
  criterion); **12** smoke sub-sections, one per frozen-contract item; **zero**
  `TBD|TODO|FIXME` matches; **all 13 relative links resolve** on disk and the 44
  code fences are balanced; the two MA curls carry literal `music/item_by_uri` /
  `config/providers/get` payloads whose expected observations match the record
  they are copied from (E1/E2/E3) rather than a re-derived variant; and the
  backend trio passes with no code touched — `1867 passed` / `All checks passed!`
  / `144 files already formatted`, byte-identical to the baseline I captured
  before writing a line.

OBSERVED — actions you took and results you saw (tests, TestClient, mocked MA/HA;
  here: artifact checks + the untouched-code gate run)
  - Captured the gate baseline FIRST (`cd backend && uv run pytest -q` on the
    clean branch) → `1867 passed, 5 warnings in 217.61s`, and re-ran it after
    writing all three files → `1867 passed, 5 warnings in 210.82s`. Identical
    counts on both runs is the proof the unit touched no code; a docs-only diff
    that changed the count would mean I had edited something.
  - Scripted the options-table audit (parse the table's first backticked token
    per row, `yaml.safe_load` `app/config.yaml`) →
    `table rows: 12`, `config options: 12`, `True`,
    `missing from table: set() extra: set()`. That is the criterion
    "one row per option in `app/config.yaml`" checked mechanically, not eyeballed.
  - Counted smoke sub-sections (`grep -c '^### 5\.'`) → **12**, and mapped each
    to a frozen-contract item by hand: panel-under-ingress (invariant 14),
    `/api/health`, Status shows connected, browse, create playlist, smart
    playlist materialize, play to a MA player with `sonduit_playback` in
    developer events, B3 two-curl, sync manifest spot-check, stats rows,
    Surprise Me, whoami. None of the twelve is prose-only — each carries either a
    `curl`/`gh`/`docker` command or an exact UI path plus a `**Expected:**` result.
  - Grepped the doc for placeholders (`TBD|TODO|FIXME|XXX|<placeholder>`) →
    **zero** hits (the one `XXXXXXXX`-shaped string I had written in the MA
    provider-instance example was replaced with the record's real
    `filesystem_local--TAhKhRA2` shape, so no invented placeholder remains).
  - Resolved every relative markdown link against the filesystem → all **13**
    `OK` (incl. `../.agent/reports/pr53-b3-fork-a-amendment-proposal.md` and
    `../.ai-dlc/app-distribution/intent.md`), and the 44 ``` fences are even.
  - Checked each frozen literal is present verbatim → `172.30.32.2`, `2.10.13`,
    `2.10.14`, `gh api -X PATCH /user/packages/container/sonduit
    -f visibility=public`, `docker pull ghcr.io/jptrsn/sonduit`,
    `http://homeassistant:2291`, `d5369777_music_assistant:8095`,
    `music/item_by_uri`, `url: null`, `SONDUIT_MA_LOCAL_PATH`,
    `pr53-b3-fork-a-amendment-proposal` → all present.
  - `git --no-pager diff -- .agent/blockers.md` → exactly two hunks, both pure
    additions (`+3` lines under B1's resolution note, `+4` under B3's residual
    smoke), zero deletions, and no other line touched — the criterion "the
    `.agent/blockers.md` diff is pointer lines only" is what `git diff` shows.
  - Verified every command string I put in the doc against the repo or a primary
    source, not from memory: the two MA curls against
    `music-assistant/server` **2.10.13** `controllers/config/providers.py`
    (raw GitHub, HTTP 200 — `config/providers/get` takes **`instance_id`**, and
    `config/providers/get_value` raises `KeyError` on a missing key, which is
    precisely why curl 2's expected arm is an error and why the scan root is not
    API-observable); the sonduit URLs against the routers (`/api/health`,
    `/api/ma/status`, `/api/ma/auth/login|callback|disconnect|credential`,
    `/api/sync/ping|manifest|file/{track_id}`, `/api/stats/summary|history`,
    `/api/library/surprise`, `/api/whoami` — all read off
    `backend/app/main.py`'s include lines plus each router's own prefix, so the
    doc cannot name a route that does not exist); the header names against
    `backend/app/db/users.py` (`X-Remote-User-Id`, `X-Remote-User-Display-Name`);
    the allowlist behaviour against `app/ingress_guard.py` (comma-separated,
    exact-IP, any unparseable entry ⇒ gate OFF **with a logged error** — the
    doc quotes that log line); the `302 location:` claim against
    `docs/offline-sync.md`'s byte-pinned sample; the whoami body against
    `docs/listening-stats.md`'s (itself byte-pinned by `test_whoami_api.py`).
  - Corrected three doc claims that did not match the code as written, by going
    to the source rather than trusting my draft: the drawer has exactly three
    sections (`App.tsx` `SECTIONS` — I had implied a fourth) and the theme is
    `createTheme()` with no palette, so "dark-ish app bar" was replaced with
    structure; the provider refresh is the drawer tree's `aria-label="refresh
    providers"` button, not a "Providers screen" button; `add_items` really is
    "re-adding an existing member is a no-op" (`app/db/playlists.py:343-360`),
    which is the observable 5.5 asserts.
  - `cd backend && uv run ruff check .` → `All checks passed!`;
    `cd backend && uv run ruff format --check .` → `144 files already formatted`.
  - `python3 scripts/check_contract_consistency.py --unit
    .ai-dlc/app-distribution/unit-06-first-install-runbook.md` →
    `PASS: 3 contract-consistency finding(s) across 64 spec documents`; the 3 are
    WARN-level, all pre-existing single-mention advisories naming fields of OTHER
    units (`async_step_finish_auth`, `bridge_disabled`,
    `get_homeassistant_system_user`) — none introduced by this unit, none
    touching this contract. Triage of each is in UNKNOWN, not a silent tick.
  - `python3 scripts/test_factory_gate.py` → `ALL PASS`;
    `python3 scripts/test_build_workflow.py` → `ALL PASS` (both read-only
    structure checks; run because the runbook's §2.3/§6 make claims about
    `build-image.yaml`'s tag trigger and version guard, and those two scripts are
    the repo's own pins of that workflow's shape).

NOT VERIFIED — implemented but not exercised, and why
  - **Executing this runbook end-to-end on the operator's HAOS instance.** That
    is the MVP trial itself, and it is human work on the distribution-duties
    issue **#79**. Nothing in `docs/install-ha.md` has been run against a real
    install: this repo's policy is tests-only (2026-10-12), so every
    `**Expected:**` line is the answer a test-pinned route or a cited primary
    source says you should see, not an observation. The doc says so in its own
    NOT VERIFIED section, which lists this first.
  - **§2's four human gates** (repo public, `repository.yaml`, tag pushed by tag,
    ghcr package public + the anonymous `docker pull`). The `gh`/`docker` commands
    and their expected outputs are documented from GitHub's package-visibility
    behaviour (intent F10) and the workflow's own guard text — I never ran them,
    and the ghcr package may not exist until the first build.
  - **§4.1's `MA_BASE_URL` decision on a live instance.** `http://homeassistant:2291`
    is `backend/app/ma/config.py`'s default; `http://d5369777_music_assistant:8095`
    is what the B3 amendment observed on its instance (intent **F9**, amendment
    §5). Which one answers on the trial box is unexercised, and the container-name
    suffix is per-install — the doc tells the operator to keep whichever produced
    MA's login page.
  - **The live MA/HA smoke steps** in §5 — panel under real ingress, the sign-in
    round trip (that MA's login page renders, that the `sonduit` token appears in
    MA Settings → Profile), `sonduit_playback` firing on a real event bus, the
    mirror surfacing in the HA media browser, the signed-URL `302` + `Range`
    resume, LAN reachability of the signed host, and the whoami chip under a real
    supervisor proxy. All are mocked HA/MA in the suite; the live halves belong to
    #79 (and to the pre-existing checklists in `docs/ha-bridge.md`,
    `docs/offline-sync.md`, `docs/listening-stats.md`, which the runbook links
    instead of duplicating).
  - **§5.8's two curls against the real library** — B3's residual operator smoke.
    Only the two synthetic MP3s under `/media/sonduit-fork-test` were ever
    observed; real filenames, multi-disc layouts and CUE sheets are untested.
  - **`docker build` / `docker compose up`** of `app/Dockerfile` and the compose
    file — manual (human) work under the same tests-only policy.
  - **Whether the doc is actually executable by a human.** The repo has no
    markdown gate ("Doc presence is reviewed, not tested" — unit spec Scope), so
    executability is the reviewer's judgement call and, ultimately, the
    trial's. My self-audit covers structure, literals and link/command validity
    against sources; it cannot cover operator comprehension.
  - **The MA add-on's installed version on the trial box.** The repo pins facts at
    2.10.13 and cannot assert what is installed today; #79's duty is to read it
    from Settings → Apps → Music Assistant and report it.

DEVIATIONS — anything not done as the unit specified
  - **The frozen contract says the B3 two-curl commands are "the exact commands
    from blockers B3 with `SONDUIT_MA_LOCAL_PATH` set to the real scan root" and
    "copied from blockers B3, not re-derived" — `.agent/blockers.md` B3 contains
    no curl commands.** Its whole text is prose: "re-run the two-curl check
    against the real library once MA holds it; confirm the real scan root is
    under `/media`", and the closure record's parenthetical says what the two
    curls must show (`music/item_by_uri` expect `url:null` + relative `item_id`;
    the declared scan root sits under `/media`). `git log -S curl --
    .agent/blockers.md` finds no commit that ever removed any, so this was never
    a deletion — the pointer is locational imprecision. Resolution: the two
    commands' **shapes** come from the primary source that does record the
    observation, `.agent/reports/pr53-b3-fork-a-amendment-proposal.md` §2 (facts
    E1/E2 for curl 1, E3 for curl 2) + §5 (add-on `d5369777_music_assistant`,
    webserver `:8095`, JSON-RPC `POST /api`), and the **expected observations are
    that record's words** — not a re-derived variant. I additionally pinned the
    command payloads against MA 2.10.13 source (`config/providers/get` arg name,
    `get_value`'s `KeyError`) so the literal commands cannot be wrong in a way the
    record cannot see. Flagged here rather than escalated: the observable the
    criterion cares about is fully determined by existing records, and the human
    pointer line in B3 now names §5.8 as the duty's home.
  - **The frozen contract's "(B3 amendment ran live on 2.10.14)" contradicts every
    record in this repository**, which says the add-on observed on 2026-11-25 was
    **2.10.13** (amendment §2 heading + §5 inventory, invariant 32, B3's closure
    text), and `grep -rn 2.10.14 .` in the repo hits only that contract line.
    #79's own checklist independently says the *installed* add-on is 2.10.14.
    The runbook therefore states the hold as: facts pinned **2.10.6/2.10.13**-class,
    live-verified on **2.10.13**, a version jump re-opens them (with the
    amendment's refresh procedure), plus a quoted note naming the 2.10.14
    discrepancy and telling the operator to read and report the installed version
    on #79. I did **not** assert "MA 2.10.x current" as the runbook's own claim,
    because that is unverifiable from here, and I did not silently reproduce
    "ran live on 2.10.14" as fact.
  - `README.md` step 3 read "the full first-install runbook … is
    `docs/install-ha.md` (lands with unit U06 of this intent)" — U02's deliberate
    forward reference. The frozen contract asks only that README "links this doc",
    so I converted the code-span into a real relative link
    ([`docs/install-ha.md`](docs/install-ha.md)) and dropped the now-false
    "(lands with unit U06)" clause. Nothing else in README changed.
  - The two blockers pointer lines are `- Operator duty tracked in the runbook: …`
    bullets appended **inside** B1's and B3's existing entries (after B1's
    RESOLUTION NOTE and after B3's residual-smoke paragraph), not new top-level
    sections — the contract says the entries "gain a pointer line", and the file's
    own header forbids renumbering. Additions only; `git diff` shows no deletion
    and no edited existing line.
  - **No `invariants.md` addition.** The skill says append what the unit genuinely
    established; this unit established no code-level must-not-undo rule (it
    changed no code, no surface, no wire shape). The two durable facts a future
    session would want — B3's curls live in the amendment report, and the
    2.10.14-vs-2.10.13 discrepancy — are recorded in DEVIATIONS above and in the
    PR body, and `invariants.md`/`blockers.md` are human-owned files.

GATES (commands run, exit status, verbatim tail)
  cd backend && uv run pytest -q
    → exit 0: `1867 passed, 5 warnings in 210.82s (0:03:30)`
      (run with `frontend/dist` ABSENT — `frontend/` was never built in this
      session, which is why there are no skips. Baseline captured on the clean
      branch BEFORE any edit: `1867 passed, 5 warnings in 217.61s` — identical,
      proving no code touched. For comparison with U05's report, which ran with
      `dist` built: `1864 passed, 3 skipped` — the 3 are `test_spa_serving.py`'s
      dist-conditional skips, so 1867 and 1864+3 are the same suite.)
  cd backend && uv run ruff check .
    → exit 0: `All checks passed!`
  cd backend && uv run ruff format --check .
    → exit 0: `144 files already formatted`
  Frontend quartet: **not applicable** — `frontend/` is untouched (diff is
    `docs/install-ha.md`, `.agent/blockers.md`, `README.md`, this report), and no
    backend surface the SPA consumes moved: no route, no schema, no middleware,
    no static serving changed. The re-run trigger in the issue's Gates block
    ("if this unit changes backend surface the SPA consumes") did not fire, and
    `git diff --stat -- backend frontend` is empty.
  python3 scripts/check_contract_consistency.py --unit
      .ai-dlc/app-distribution/unit-06-first-install-runbook.md
    → exit 0: `PASS: 3 contract-consistency finding(s) across 64 spec documents`
      (3 WARN-level, all pre-existing, all other units' fields — see UNKNOWN)
  python3 scripts/test_factory_gate.py            → exit 0: `ALL PASS`
  python3 scripts/test_build_workflow.py           → exit 0: `ALL PASS`

UNKNOWN — behaviour you could not explain
  - The three `check_contract_consistency.py` WARNs
    (`async_step_finish_auth`, `bridge_disabled`, `get_homeassistant_system_user`)
    are single-mention advisories about field names owned by the
    app-distribution/ha-media-player-bridge intents' own verified-facts sections.
    They predate this branch (present on the clean base) and are advisory by
    design; I did not touch them — fixing them means editing human-owned spec
    files, and each belongs to its own unit's fact-check, not a docs unit.
  - Whether the Supervisor's app store offers a downgrade path for the rollback
    sentence in §6. The HA apps docs available here document reinstall/update
    flows, not a documented "keep previous version" guarantee for **apps** (as
    opposed to add-ons), so §6 phrases rollback as the conservative route
    (tag the previous version; migrate-forward is one-way) instead of asserting a
    UI affordance I could not confirm. Worth a human line on #79 if the trial
    needs it.

ASSUMPTIONS — ambiguities resolved by minimal interpretation
  - "each step with the expected observable result" → one `**Do:**` /
    `**Expected:**` pair per numbered step, where the expectation is a literal
    command output, a byte-pinned response body, or a named UI element — never
    "it works". Where a response body was already byte-pinned by a test
    (`/api/health`, `/api/ma/status`, `/api/sync/ping`, `/api/whoami`, the sync
    manifest) I quoted the pinned shape rather than paraphrasing it.
  - "`SONDUIT_SYNC_MEDIA_PATH` / `SONDUIT_MA_LOCAL_PATH` set-up for offline sync
    per `docs/offline-sync.md`" → the runbook gives the values (`/media`,
    MA's scan root) and the two-mounts-describe-one-share rule, and defers the
    semantics (version hashing, the reason table, budget behaviour) to
    `docs/offline-sync.md` rather than restating them — that page is
    test-byte-pinned and restating it here would create a second source of truth.
  - "B3 residual two-curl check … with `SONDUIT_MA_LOCAL_PATH` set to the real
    scan root" → implemented as the two MA-side curls (the residual check's own
    subject) **plus** the sonduit-side manifest probe that makes the option's
    effect observable (`path_token` under `/media` vs `not_media_served`), since
    the option value itself has no other operator-visible consequence.
  - `<app-host>` is used as the placeholder for the container's LAN address in the
    curl steps, with the ingress route named as the alternative: the doc cannot
    know the operator's address, and the smoke checks must work both bare and
    under ingress (invariant 14) — which is itself one of the things being
    smoke-tested.
  - "stats rows appear" / "Surprise Me returns items" → asserted through the
    routes' own contract (`plays`/`skips` + top-lists; `items` with a possibly
    negative raw `score`, seed-stable, 7-day exclusion), because invariant 37/38
    make both surfaces read-only and MA-silent; there is no UI assertion to make
    that isn't already in the frontend's own tests.

BLOCKERS — anything raised in .agent/blockers.md or escalated
  - **B1** (resolved with operator duty): this unit ships the operator's half of
    it as §4.4 — `172.30.32.2` plus the sync client's exact LAN IP,
    comma-separated, one exact IP per entry with no CIDR (D7), and the
    gate-OFF-with-logged-error behaviour for an unparseable or empty option. Gains
    a pointer line. Not re-reported, not "fixed".
  - **B3** (closed): this unit ships its **residual operator smoke** as §5.8.
    Gains a pointer line. Not re-opened; the two curls' expected observations are
    the closure record's, and the MA version hold in §1 exists precisely so the
    facts B3 closed on are not silently invalidated mid-trial.
  - **B2** (open, upstream): not touched. §4's `MA_STREAM_BASE_URL` row states the
    honest current state (nothing shipped composes a URL from it; the queue-session
    form is B2's territory, invariant 18) so an operator does not set it expecting
    an effect. B2's tripwire test was not run selectively but is in the 1867.
  - Nothing escalated to `needs-human`: both spec-vs-record mismatches above were
    resolvable from primary sources this repo already contains, and neither
    changes what the operator does. They are declared, not resolved locally in
    the spec chain (`.ai-dlc/` is human-owned and untouched).

## Review round 1 (review `6204385928`, COMMENTED, head `2ba42c27`, 2026-12-05T16:32Z)

Six findings, five accepted and fixed, one corrected-and-fixed. All three majors
were verified against the code **before** editing — none of the doc's claims was
kept or changed on the reviewer's assertion alone.

- **FINDING 1 (major, §4.3 credentials): fixed.** Reproduced the reviewer's
  result against the real module (`inspect.getfile` → this worktree's
  `app/main.py`, fixture `tests/ma_fixtures.MockMA`, `create_app` + `TestClient`,
  fresh DB) and extended it to two arms the reviewer did not run:
  `A) SUBSONIC_API_KEYS only -> 401 {"error":{"type":"sync_unauthorized",…}}`
  `B) all three set          -> 200 {"ok":true,"user_id":"default"}`
  `C) username+key, no pass  -> 401 …`   (the AND in `app/main.py:103`)
  `D) row exists, key <32    -> 401 …` + the log line
  `SUBSONIC_API_KEYS entry for sonduit is shorter than 32 characters; skipped`.
  D is the second, independent way the step can 401, which is why §4.3 now also
  states the ≥32-character admission rule and how to split the two causes. §4.3
  rewritten to set all three options (with the exact `bootstrap skipped` WARNING
  to look for), and the `SUBSONIC_USERNAME`/`SUBSONIC_PASSWORD`/`SUBSONIC_API_KEYS`
  rows in §4's table now say what the code enforces instead of "Empty until you
  test a Subsonic client".
- **FINDING 2 (major, §2.2 wrong ref): fixed, with the mechanism corrected.**
  Accepted that curling `develop` proves nothing about what gets cloned. The
  reviewer's fix ("the Supervisor clones the default branch — never `develop`")
  is **half right**, and the primary source settles it:
  `supervisor/validate.py:40` is `RE_REPOSITORY = ^(?P<url>[^#]+)(?:#(?P<branch>[\w\-]+))?$`
  and `supervisor/store/git.py:62-78` clones with `branch=self.branch` — so with
  **no `#branch` suffix `branch is None` and git clones HEAD**, i.e. whatever the
  repo's default branch currently is. This repo's default branch **is** `develop`
  (`GET /repos/jptrsn/sonduit` → `default_branch: develop`), so a bare paste
  clones exactly the ref §2.2 was curling. §2.2 now (a) derives the ref from
  §3.1's paste instead of asserting one, (b) makes the operator *read* it with
  `git ls-remote --symref … HEAD`, and (c) documents the trap the reviewer's
  `#main` suggestion would have walked into: `main` is `cb367322`, a
  pre-factory-transition commit with **no `repository.yaml` and no `app/`**
  (`GET /contents/repository.yaml?ref=main` → **404**), so `#main` before #79's
  release merge installs nothing. Verified on the GitHub API, not inferred.
- **FINDING 3 (major, §5.8 unobtainable token): fixed.** Confirmed
  `app/ma_auth.py:310-317` — `GET /api/ma/auth/credential` returns
  `{connected, created_at}` and never the token — so on the primary path there is
  nothing to read out of the app. The prereq now asks for what the check actually
  needs (a long-lived token **belonging to the MA account that owns the scanned
  library**, created in MA's Settings → Profile), says explicitly that this is
  *neither* the `MA_ACCESS_TOKEN` option *nor* the Connect-button token, and
  names the failure mode the reviewer identified: a wrong-account token can
  answer curl 1 with a refusal/empty browse, which per §1 would be misread as
  "MA changed under the pinned facts" and trigger a needless re-pin.
- **FINDING 4 (minor, `$MA`/`$MA_TOKEN` undefined): fixed.** The prereq is now a
  numbered list whose step 3 assigns both variables (`MA=http://<ma-host>:8095`,
  `MA_TOKEN=<long-lived token from step 2>`), matching the `<app-host>`
  convention the doc already states.
- **FINDING 5 (minor, `is_default` condition): fixed.** Confirmed
  `app/api/whoami.py:64` is `is_default=user_id == DEFAULT_USER_ID`. The clause is
  replaced with what the code does: `false` for **any** named proxy-supplied id
  (on the very first request), `true` only when no `X-Remote-User-Id` arrives.
- **FINDING 6 (nit, unreproducible grep claim): fixed.** The reviewer is right —
  `grep -rn 2.10.14 .` on this branch also hits this report and `docs/install-ha.md`
  itself, which makes the original sentence unfalsifiable as written. Replaced
  with the revision-scoped form, which is exact and reproducible:
  `git grep -c 2.10.14 8287b89` → **one** file, the unit-spec line. (Measured:
  7 hits in this report, 3 in the runbook, 1 in the spec.)

- **GATES re-run tails** (after all five edits, on head `1b3536e`):
  `cd backend && uv run pytest -q` → `1867 passed, 5 warnings in 203.42s (0:03:23)`;
  `uv run ruff check .` → `All checks passed!`;
  `uv run ruff format --check .` → `144 files already formatted`;
  `python3 scripts/check_contract_consistency.py --unit <this spec>` →
  `PASS: 3 contract-consistency finding(s) across 64 spec documents` (exit 0,
  same 3 pre-existing WARNs for other units' fields);
  `python3 scripts/test_factory_gate.py` → `ALL PASS`;
  `python3 scripts/test_build_workflow.py` → `ALL PASS`;
  `uv run pytest tests/test_app_packaging.py -q` → `14 passed`.
  `git diff --name-status 2ba42c2..HEAD` = `docs/install-ha.md` + this report
  only, so the frontend quartet stays N/A — but the re-run, not that assertion,
  is what establishes the counts are unchanged. Re-run once more on the final
  round-1 head: `1867 passed, 5 warnings in 205.40s (0:03:25)` /
  `All checks passed!` / `144 files already formatted`.
- **OBSERVED additions:** the four-arm `/api/sync/ping` table in FINDING 1 (real
  `create_app`, real `MockMA`, four env permutations) and the two GitHub-API
  probes in FINDING 2 (`default_branch`, `repository.yaml?ref=main` → 404) are
  new behaviour evidence for claims the first pass asserted from reading alone.
- **No invariant, blocker, or frozen-contract text touched.** `.ai-dlc/`,
  `.agent/invariants.md` and `.agent/blockers.md` are unchanged in this round —
  the B1/B3 pointer lines from round 0 stand.
