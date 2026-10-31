# Overnight pipeline — sonduit (unattended serial build → PR → review → merge)

This is the authoritative process definition for an **unattended overnight run**
of serial units: build → PR → review → (fix → re-review)\* → merge → next
unit. It is written to be executed by a **fresh session** with no other
context.

Instantiated 2026-10-12 from `kestra/overnight-pipeline-generic.md` (Obsidian
vault), which was generalized from the working `owntone-sync` instantiation.
Everything project-specific lives in the **Run configuration** below; the
process invariants, gates, ledger, contract, and prompt templates are the
generic process — do not adapt them mid-run.

**Pre-kickoff adaptations (recorded per the assumptions policy — do not
re-litigate):**

1. **Device policy is tests-only, no container** (user decision, 2026-10-12).
   Behaviour is observed through the pytest suite (mocked MA, FastAPI
   `TestClient`). Container checks (docker build / `docker compose up`) are
   manual (human) work, deferred to the morning. Unit-01's compose criterion
   is annotated in its spec and must appear in that unit's report NOT VERIFIED
   section. This makes the generic assumption "a way to observe behaviour"
   hold with the test suite as the observation, since AGENTS.md's "done
   means" does not require container observation.
2. **Step 3 (merge) carries one repo-specific addition**: after `MERGED`, the
   unit's `.ai-dlc` frontmatter status is synced `pending → completed` and
   committed to `main` (AI-DLC state sync, user decision 2026-10-12).
3. **Build work is delegated per build step, not per unit** (user decision,
   2026-10-15). Root cause it addresses: a model call that spends its entire
   output token budget on reasoning (`reasoning=16384, output=0,
   finish=length`) makes opencode treat the empty assistant message as the
   subagent's final answer — the subagent exits with an empty result and
   zero work, no error logged. It hit 6/6 whole-unit build attempts and 0/4
   short-scope tasks (see Repo facts, "Subagent empty-return signature").
   One build-step subagent per build step; each step is small enough to
   complete in a handful of model turns (≤ ~4 files incl. tests), leaves the
   gates green, and hands off via the report/ledger/git.
4. **Build steps execute in the main session, per the per-build-step plan;
   reviews and fix rounds remain fresh subagents** (standing process).
   Origin: user decision 2026-10-19 (it superseded the delegation half of
   adaptation 3 — the per-build-step *plan* was kept); confirmed end-to-end
   by the playlist-engine run (2026-10-19/20, U1–U3 merged, PRs #9–#11);
   made standing by the 2026-10-21 ingress-ui re-instantiation. Root cause:
   the active model's output budget (`limit.output` 16384) is **immutable**,
   and even one build step from the per-step plan (U1/S1, grammar +
   validation) exceeded one model call — two consecutive build-step
   subagents returned empty with the documented signature
   (`reasoning=16384, output=0, finish=length`). The main session builds
   instead: incrementally (one file/increment per model turn, affected tests
   after each increment, all applicable gates green before the per-step
   commit + push), with compaction as context grows. The per-build-step plan
   (Step 1) is unchanged and remains the step checklist. Review and fix
   rounds remain fresh subagents (they are short-scope and never failed:
   0/4 short-scope tasks, all prior reviews clean). This amends invariant
   3's "never writes feature code" for build steps only.

## Current state & next work (updated 2026-10-21 — ingress-ui run re-instantiated)

**Intent 2 `lazy-indexing-telemetry`** is COMPLETE: **U1 merged (PR #6,
`be5153e`)**, **U2 merged (PR #7, `4e2f12c`)**, **U3 merged (PR #8,
`12d8df6`)** — all under the per-build-step flow (adaptation 3); each
review r1 was APPROVE, with minor findings fixed pre-merge. The full run
record is the ledger (`.agent/reports/overnight-ledger-lazy-indexing.md`,
ends PIPELINE COMPLETE); per-unit evidence is in the three phase reports.
No work remains for that intent.

**Intent 3 `playlist-engine`** (`.ai-dlc/playlist-engine/`: `intent.md`
with the rule grammar + compilation semantics, the field×operator matrix,
the CRUD/API contract (D1–D8), plus three unit specs) is **COMPLETE**:
**U1 merged (PR #9, `2e40b5b`)**, **U2 merged (PR #10, `2d736f2`)**,
**U3 merged (PR #11, `f637a51`)** — built in the main session per
adaptation 4 (the 2026-10-19 run stopped at U1/S1 on the immutable
output-budget blocker; resumed as a main-session build, 2026-10-19/20).
Each unit went build → PR → review → (fix → re-review) → merge; the full
run record is the ledger
`.agent/reports/overnight-ledger-playlist-engine.md` (ends "ALL UNITS
DONE"); per-unit evidence is in the three phase reports. main is at 525
tests green. **Container verification (docker build / compose up) is the
one deferred manual item** — recorded in each phase report's NOT VERIFIED
(tests-only device policy).

**Next: intent 4 `ingress-ui`** — the consumer of the D7 API contract
intent 3 froze. Elaborated 2026-10-20 (`.ai-dlc/ingress-ui/`: `intent.md`
with design decisions D1–D11, the Verified external facts, the frontend
`quality_gates` frontmatter, and six unit specs; merged as `2b4a783`). The
run configuration below is the **live `ingress-ui` run**, re-instantiated
2026-10-21 from the elaborated intent: the six-unit chain, the seven gates
with per-unit applicability, a fresh ledger, and the frontend
review-grounding libraries pre-indexed in docs-mcp. It starts with the
Kickoff message in a fresh session.

The previous run (`backend-foundation`, U1–U4) is COMPLETE: all units built,
reviewed, and merged (PRs #1–#4), plus a post-run container-verification
defect fix (PR #5, merged as `6ec7330`; report in
`.agent/reports/container-verification-report.md`). Its run configuration is
superseded by the one below and preserved in git history (commit `15ee939`).
The run ledgers (`.agent/reports/overnight-ledger.md`,
`.agent/reports/overnight-ledger-f1-nosync.md`,
`.agent/reports/overnight-ledger-lazy-indexing.md`,
`.agent/reports/overnight-ledger-playlist-engine.md`) are run history.

## Assumptions (checked at instantiation)

- Harness that can spawn **fresh-context subagents** (opencode Task tool,
  `general` type) alongside a long-lived orchestrator. ✅
- git + **GitHub** as the remote, with the **`gh` CLI** (auth, PRs, checks,
  comments, merge). ✅ `jptrsn/sonduit`, `gh` authenticated as `jptrsn`
  (re-verified 2026-10-21).
- **CI that runs on PRs.** ✅ `.github/workflows/ci.yaml` — currently the
  `gates` job (backend trio); U3 adds the `frontend` and `e2e` jobs
  (node 24) to the workflow.
- A **standing instructions file** at the repo root. ✅ `AGENTS.md`.
- Discrete, spec'd **units of work**. ✅
  `.ai-dlc/ingress-ui/unit-*.md` (intent 4, elaborated 2026-10-20).
- A way to **observe behaviour**. ✅ pytest suite (real temp-file SQLite —
  U1–U2's observation device — mocked MA in the `client` fixture,
  TestClient) + from U3, vitest (jsdom + testing-library) and Playwright
  e2e against the real stack (uvicorn + the standalone mock MA, both
  Ingress shapes — intent D10) — see adaptation 1.
- **node + npm on the host** (required by the frontend gates and the e2e
  gate). ✅ node v24.16.0 / npm 11.13.0 (re-verified 2026-10-21; the
  Dockerfile stage uses `node:24-slim`).

If an assumption stops holding mid-run, that is a hard blocker, not an
adaptation (adaptations happen before kickoff only).

## Run configuration

A fresh session must be able to execute the entire run from this document +
this section alone.

**The configuration below is the live `ingress-ui` run**
(re-instantiated 2026-10-21 from the elaborated intent in
`.ai-dlc/ingress-ui/`, merged as `2b4a783`). It supersedes the completed
`playlist-engine` configuration (2026-10-19), which is preserved in git
history (commit `55f8fcd`), which in turn superseded the
`lazy-indexing-telemetry` configuration (commit `2b06543`), which in turn
superseded the `backend-foundation` configuration (commit `15ee939`).

| Key | Value |
|---|---|
| `repo` | `jptrsn/sonduit`, remote `origin` (`git@github.com:jptrsn/sonduit.git`), base branch `main`, merge style **merge commit** (`gh pr merge <n> --merge`) |
| `units` | Strict chain (each depends on the previous): **U1** `unit-01-library-api` — branch `ai-dlc/ingress-ui/unit-01-library-api` — spec `.ai-dlc/ingress-ui/unit-01-library-api.md` — "Library Catalog + Rating API (`GET /api/tracks`, `PUT /api/tracks/{id}/rating`)" — backend discipline. **U2** `unit-02-spa-serving` — branch `ai-dlc/ingress-ui/unit-02-spa-serving` — spec `.ai-dlc/ingress-ui/unit-02-spa-serving.md` — "SPA Static Serving (resolver + Ingress parity)" — backend discipline. **U3** `unit-03-spa-foundation` — branch `ai-dlc/ingress-ui/unit-03-spa-foundation` — spec `.ai-dlc/ingress-ui/unit-03-spa-foundation.md` — "SPA Scaffold (toolchain, shell, api client, e2e harness, packaging)" — frontend discipline (creates `frontend/`; CI gains the `frontend`/`e2e` jobs here). **U4** `unit-04-providers-browse` — branch `ai-dlc/ingress-ui/unit-04-providers-browse` — spec `.ai-dlc/ingress-ui/unit-04-providers-browse.md` — "Providers Tree, Browse & Search (virtualized table)" — frontend discipline. **U5** `unit-05-library-playlists` — branch `ai-dlc/ingress-ui/unit-05-library-playlists` — spec `.ai-dlc/ingress-ui/unit-05-library-playlists.md` — "Library, Star Ratings, Static Playlists & Context Menus" — frontend discipline. **U6** `unit-06-smart-rule-editor` — branch `ai-dlc/ingress-ui/unit-06-smart-rule-editor` — spec `.ai-dlc/ingress-ui/unit-06-smart-rule-editor.md` — "Smart Playlists — Catalog-Driven Rule Editor (Material Modal)" — frontend discipline, **TDD discipline** per its spec frontmatter (each build step starts from the step's failing tests) |
| `prior state` | Intents 1 (`backend-foundation`, PRs #1–#5), 2 (`lazy-indexing-telemetry`, PRs #6–#8), and 3 (`playlist-engine`, PRs #9–#11) are fully merged to `main`; the suite is **525 backend tests green (re-verified 2026-10-21 at re-instantiation)**. The frozen D7 playlist API contract + structured error model + grammar 422 `input`-node shape, the `rule_fields_catalog()` payload, the provider browse/search/scope API, the Ingress middleware (invariants 10/14), the TestClient + temp-file-DB + mocked-MA fixtures, and the placeholder static panel are shipped. Nothing of intent 4 is built: no `app/api/tracks.py`, no `resolve_static_dir()`, no `frontend/`, no `backend/tests/mock_ma_server.py`, no Dockerfile node stage, no CI frontend/e2e jobs. First unit starts at build (Step 1, U1); Step 0 opens no PR |
| `standing file` | `AGENTS.md` — "Done means" there: the three quality gates green; behaviour observed via the test suite; report in `.agent/reports/`; `invariants.md` updated |
| `gates` | Seven commands (the intent frontmatter's `quality_gates`): backend trio — `cd backend && uv run pytest -q`; `cd backend && uv run ruff check .`; `cd backend && uv run ruff format --check .` — and frontend quartet — `cd frontend && npm run test:unit`; `cd frontend && npm run lint`; `cd frontend && npm run build`; `cd frontend && npm run test:e2e`. **Applicability**: U1–U2 touch only `backend/` → the three backend gates only; U3–U6 run **all seven** (`frontend/` exists from U3). CI (`.github/workflows/ci.yaml`) gains the `frontend` and `e2e` jobs in U3 (re-instantiator's choice, recorded here: **independent of the `gates` job** — no dependency, all three run on PRs), so `CI_GREEN` covers them from U3 onward. **No unit this run adds a backend dependency** — `uv.lock` is untouched, no `uv sync` needed. U3 commits `frontend/package-lock.json`; every later step uses `npm ci` (never `npm install`). The `test:e2e` gate needs the Playwright chromium browser: `~/Library/Caches/ms-playwright` currently holds `chromium-1228` — if the pinned @playwright/test 1.56.1 wants a different revision, the gate's error names the exact one-time `npx playwright install` command (run in `frontend/`) |
| `report format` | `.agent/reports/unit-NN-<slug>-report.md` per `.agent/verification-protocol.md` — mandatory fields: status line, GO/NO-GO CHECK, OBSERVED, NOT VERIFIED, DEVIATIONS, GATES, UNKNOWN |
| `external deps` | **None — none at all.** The SPA (U3–U6) talks only to sonduit's own API (intent "Data sources"); e2e runs the **standalone mock MA** — `backend/tests/mock_ma_server.py` (built in U3: a small ASGI server reusing `tests/ma_fixtures.py` data, port 12291) under uvicorn, started by `frontend/scripts/start-e2e.mjs` (app on 18099, HA env scrubbed) — no live services (AGENTS.md). The `client` test fixture still carries the mocked MA (httpx MockTransport / `ma_fixtures.py`, unchanged, from intent 1/2 conftest). If a live MA/HA instance is ever pointed at a build, it holds the user's real library — read-only, never modify |
| `device policy` | **Not applicable — tests-only** (standing, user decision 2026-10-12). No container, no docker compose, no docker build. Observation: pytest (U1–U2, real temp-file SQLite + TestClient) and vitest + Playwright e2e (U3–U6, uvicorn + the standalone mock MA, both Ingress shapes — intent D10). Exactly one unit criterion defers to the report's NOT VERIFIED section on container grounds: U3's Dockerfile node stage (file-shape check only; `docker build` is manual (human) work). The e2e data dir `frontend/.e2e-data/` is gitignored and wiped on start. Nothing else to clean up beyond git state |
| `review grounding` | Procedure: the `agentic-code-review` skill (docs-mcp-grounded, evidence per finding, consolidated report + verdict). Grounding libraries (pre-indexed in docs-mcp): as-is from the prior runs — `fastapi`, `pydantic`, `aiosqlite`, `httpx`, `pytest`, `pytest-asyncio`, `music-assistant`, `home-assistant`, `home-assistant-apps`, `docker`, `code-review-guide`, `websockets` — plus this run's additions, pre-indexed 2026-10-21: `@mui/material@7.3.11`, `@tanstack/react-virtual@3.14.21`, `react-router-dom@7.18.4`, `vite@6.4.4`; and `vitest@3.2.4`, `playwright@1.56.1` (already indexed; match the D9 pins). Contract: `.agent/invariants.md`. Open defects that must not be re-reported: `.agent/blockers.md` (B1 ingress port, B2 full-track stream URLs). Unit spec: the unit's own file |
| `unit exceptions` | None — all six units go through the same build → PR → review → merge flow (the per-unit gate applicability is the `gates` value, not an exception) |
| `review cap` | 3 |
| `ledger path` | `.agent/reports/overnight-ledger-ingress-ui.md` — **gitignored (the `.agent/reports/overnight-ledger*.md` pattern, confirmed in `.gitignore` 2026-10-21), must never be committed** |

## Process invariants — do not re-litigate mid-run

1. **Serial pipeline.** Per unit: build → PR → review → (fix → re-review)\* →
   merge → next unit. Running the next unit's build in parallel with the
   current unit's review is **rejected for unattended runs**: fixes and the
   next build can touch the same files, and a moving base under an in-flight
   build is exactly the integration-failure class this pipeline exists to
   avoid.
2. **Soft-only unattended guard.** No harness permission/config changes. The
   protection against a hung session is the **Unattended contract** below,
   embedded byte-identical in every subagent prompt. (Harness-specific hang
   vectors — e.g. a `question` tool, interactive prompts — are covered by the
   contract. A doom-loop/recovery prompt means a human is needed, which is
   itself a hard blocker.)
3. **Orchestrator/subagent split.** The fresh session (orchestrator) does all
   git/gh/PR mechanics, gate verification, ledger writes, and merge
   decisions. Standing exception (adaptation 4): **build steps are
   implemented by the orchestrator in the main session** — the immutable
   model output budget makes build-step subagents unsafe (see adaptation 4)
   — with the per-build-step plan (Step 1) as the step checklist and the
   gates re-run by the orchestrator after every step. Review and fix remain
   fresh subagents (one per round): they are short-scope, they never
   failed, and they keep the generator–evaluator split at the boundary that
   matters — the reviewer is a fresh context that sees only the diff, the
   spec, and the report, never the builder's reasoning.
4. **Review rounds are capped** (3). A final "changes requested" verdict at
   the cap is a hard blocker, not another round.
5. **Commit + push are authorized** at the points this document names. That
   is the explicit ask AGENTS.md requires; it does not authorize commits
   elsewhere (the orchestrator must not commit unrelated files).
6. **Every unit runs the same flow.** Per-unit exceptions are recorded in the
   run configuration — never invented mid-run. (There are none this run.)

## Kickoff

Paste this as the entire first message of a fresh session started at the repo
root, and nothing else:

```
Read .agent/overnight-pipeline.md and execute it from the start, using the run configuration in its Run configuration section. This is the unattended overnight run it defines. Do not ask me questions — the document contains the assumptions policy.
```

## Roles

- **Orchestrator** — this session. Stays at the repo root on `main` (or the
  active unit branch during its loop). Keeps its context small: everything
  load-bearing goes in the ledger, not in conversation. Implements build
  steps directly and incrementally (adaptation 4). Spawns one subagent at a
  time; never two concurrently (invariant 1).
- **Build-step subagent** — superseded by adaptation 4: build steps are
  implemented by the orchestrator in the main session (see Step 1). The
  Build step template below is retained as the authoritative statement of a
  step's scope, verification, and handoff — it is now the main session's
  per-step checklist, not a spawn prompt.
- **Review subagent** — follows the `agentic-code-review` skill. Own
  `git worktree` under `/tmp`, read-only toward the repo and GitHub, no
  writes. Returns the consolidated report + verdict.
- **Fix subagent** — takes the round's findings, fixes or rebuts them in the
  main working tree on the unit branch, re-runs gates, commits + pushes.

## The ledger

`<ledger path>` from the Run configuration (this run:
`.agent/reports/overnight-ledger-ingress-ui.md`) — append-only, the
single source of truth across subagent boundaries and orchestrator
compaction. Created by the orchestrator in Step 0. It is run scratch, not a
deliverable, and **must never be committed** (confirm it is gitignored in
Step 0). Entry format:

```
## <UTC timestamp> — <STEP NAME>
- actor:      orchestrator | build | review | fix
- state:      branch=<b> head=<sha> pr=<n+state> device=none
- did:        <what happened, incl. any deviations>
- next:       <the exact next action, imperative>
```

Rules: the orchestrator appends after **every** gate, and never lets a
decision or state live only in its own context. Each subagent appends its own
final entry before returning. A session resuming after a crash reads this
document, then the ledger, and continues from the latest `next:` — see
**Crash recovery** below.

## Hard gates

An agent must never advance past a failed gate (no judgment calls). The
orchestrator enforces each by running the check itself, not by trusting the
subagent's summary.

| Gate | Between | Condition | How it is checked |
|---|---|---|---|
| `RUN_UNIQUE` | start | no other orchestration running | ledger absent, or last entry > 2 h old. If present and < 30 min old with `next:` not `PIPELINE COMPLETE` → stop and write a ledger entry saying so |
| `PREVIOUS_MERGED` | unit start | prior unit's PR merged | `gh pr view <n> --json state -q .state` → `MERGED` (not applicable for U1 — it is first) |
| `STEP_VERIFIED` | build step k → k+1 | step increment landed + gates green | orchestrator re-runs all applicable `<gates>` commands for the unit (per the run configuration's applicability; all exit 0); a new commit exists on the unit branch; the report has a `## Step k` section; `git status --short` empty |
| `BUILD_VERIFIED` | build → PR | gates pass + report exists | orchestrator re-runs all applicable `<gates>` commands in the tree (per the run configuration's applicability; all exit 0); the unit's phase report exists in `.agent/reports/` per `<report format>` with every mandatory field; `git status --short` empty |
| `PR_OPEN` | build → review | PR exists with the report referenced | `gh pr view <n> --json number,url` |
| `REVIEW_POSTED` | review → decision | report posted on the PR | `gh api repos/jptrsn/sonduit/issues/<n>/comments` shows it |
| `REVIEW_PASSED` | review → merge | verdict APPROVE, no blocker/major | reviewer's verdict (see template) |
| `CI_GREEN` | merge | PR checks green | `gh pr checks <n>` — one re-run on red; still red = hard blocker |
| `MERGED` | unit end | PR merged | `gh pr view <n> --json state -q .state` → `MERGED` |

## Pipeline steps

### Step 0 — preflight

1. Create the ledger (confirm it is gitignored). Check `RUN_UNIQUE`.
2. `git fetch origin && git checkout main && git pull`. Confirm
   `git status --short` is empty (if not: stop — hard blocker, unknown state).
3. Confirm `gh auth status` works and `gh pr view` can see the repo.
4. `<cfg:prior state>` names no pushed unit without a PR — open nothing.
5. Proceed to **Step 1** for U1.

### Step 1 — build unit N (N ∈ {1..6}), per build step

1. Gate `PREVIOUS_MERGED` (skip for U1). Then:
   `git checkout main && git pull && git checkout -b <branch N>`.
2. Record the verification plan in the ledger: **tests-only policy — no
   container** (adaptation 1); the unit's completion criteria are the
   acceptance test. Observation device per unit: U1–U2 — the pytest suite
   (real temp-file SQLite + TestClient; the `client` fixture carries the
   mocked MA; neither unit makes MA/HA calls); U3–U6 — vitest (jsdom +
   testing-library, fetch stubbed per D9) + Playwright e2e against the real
   stack (uvicorn + the standalone mock MA, both Ingress shapes — intent
   D10). One criterion defers to the report's NOT VERIFIED section on
   container grounds: U3's Dockerfile node stage (manual (human)
   `docker build`).
3. **Build-step plan.** If the unit spec has a `## Build steps` section, use
   it as the plan (verify it covers every completion criterion; note any
   gap in the ledger). Otherwise derive the plan from the unit spec's Scope
   + Completion Criteria: each step = one coherent increment (≤ ~4 files,
   tests included) mapped to the criteria it satisfies, with the full suite
   green after each step. A step that would need more than ~4 files, or
   whose test surface is a criterion matrix of its own, is split further.
   Record the plan (step id, subject, files, criteria) in the ledger. The
   plan is a record, not a contract: step k may adjust the shape of later
   steps (ledger entry); completed steps are never reopened.
4. **For each step k = 1..K:**
   a. Implement step k directly in the main working tree (adaptation 4).
      The step's scope, verification policy, and handoff requirements are
      the Build step template's Scope / Verify / Handoff paragraphs. Work
      incrementally: one file or increment per model turn, run the
      affected tests after each increment, all applicable gates green
      before the step's commit + push. If a step proves too large for one clean pass,
      split it further in the ledger (the plan is a record, not a contract;
      completed steps are never reopened).
   b. Verify `STEP_VERIFIED` (gates re-run, new commit on the unit branch,
      report `## Step k` section, `git status --short` empty). Failure
      handling (main session): a gate that fails three times on the same
      fix → hard blocker policy; an explicit stuck state is recorded as a
      ledger BLOCKED entry → hard blocker policy.
   c. Ledger entry: step k, commit SHA, criteria covered, gate results.
5. **Finalize the phase report.** The orchestrator composes the mandatory
   fields from the step sections + its own gate runs: status line;
   GO/NO-GO CHECK (every completion criterion → the OBSERVED entry that
   covers it); NOT VERIFIED (consolidated from the step sections + the
   tests-only policy); DEVIATIONS (consolidated); GATES (the
   orchestrator's own final verbatim runs); UNKNOWN; ASSUMPTIONS
   (consolidated); BLOCKERS.
6. Verify `BUILD_VERIFIED` (gates re-run green; report complete with every
   mandatory field; `git status --short` empty).
7. If the tree is not pushed, push: `git push -u origin <branch N>`.
8. Open the PR: `gh pr create --base main --head <branch N>` — title
   `Phase U<N>: <subject from the phase report>`, body: 2–3-line summary,
   "Full report: `.agent/reports/unit-NN-<slug>-report.md`", and the one-line
   behaviour-verification claim (what the test suite observed). Gate
   `PR_OPEN`.

### Step 2 — review loop for the unit's PR

1. Round = 1. Spawn the **review subagent** (template below) for the PR.
2. Post its full report as a PR comment (orchestrator does the `gh` write —
   the reviewer stays read-only). Gate `REVIEW_POSTED`.
3. If verdict is `APPROVE` → exit the loop (gate `REVIEW_PASSED`).
4. If verdict is `CHANGES_REQUESTED`:
   - if round = 3 → hard blocker (cap reached);
   - else spawn the **fix subagent** with the round's findings, wait, verify
     gates pass in the tree (the fix subagent also commits + pushes),
     round += 1, back to step 1.

### Step 3 — merge (every unit)

1. Gate `CI_GREEN`.
2. `gh pr merge <n> --merge` (merge commit — repo convention, matches the
   AI-DLC setting `auto_squash: false`).
3. Gate `MERGED`. Ledger entry with the merge SHA.
4. `git checkout main && git pull`.
5. **AI-DLC state sync** (adaptation 2): in
   `.ai-dlc/ingress-ui/unit-NN-<slug>.md`, change the frontmatter
   `status: pending` → `status: completed`; commit to `main` with message
   `docs(ai-dlc): mark unit-NN-<slug> completed`. Ledger entry.

### Final summary (end of the run, success or blocker)

Ledger entry `PIPELINE COMPLETE` (or `PIPELINE STOPPED — <reason>`)
containing: every PR with its number, state and head SHA; what was merged;
what is left for the human — this run: the U3 Dockerfile node-stage
container build (manual (human) work, in that unit's NOT VERIFIED)
— COMPLETED 2026-10-30 attended, addendum in
`.agent/reports/container-verification-report.md`;
everything else tests-only; every ASSUMPTIONS and BLOCKED entry from the
ledger; device state: n/a (tests-only, no container).
The session's last message mirrors this summary.

## The unattended contract

The following block is **byte-identical in every subagent prompt** (it
follows the standing-instructions line, which it also repeats — subagents do
not see this conversation). Do not paraphrase it per spawn.

```
Standing instructions: read AGENTS.md at the repository root before doing anything else, and follow it. It routes you to the project documents that matter for this task and states what "done" means.

This is an UNATTENDED run. There is no human at the terminal and nothing you do will be approved interactively:
- NEVER call the `question` tool (or any human-confirmation tool), and never run anything that blocks on input (no `git rebase -i`, no `--interactive` flags, no editors).
- If something is ambiguous, choose the minimal interpretation consistent with the unit spec, record it under ASSUMPTIONS in your report, and proceed. Do not widen scope to fix adjacent problems.
- If you are truly blocked (a gate fails three times on the same fix, the verification environment is gone and cannot be recreated, the spec is ambiguous in a way that changes the shape of the build): stop working. Append a ledger entry to .agent/reports/overnight-ledger-ingress-ui.md (reason, exact git state, the next action a human or fresh session would take), commit your current work ("WIP: " prefix if gates do not pass), push the branch, and return a summary that starts with "BLOCKED:".
```

## Hard blocker policy

A hard blocker stops the pipeline. It is not a failure to retry silently.
Triggers: `RUN_UNIQUE` tripped; `git status` not clean at Step 0; a subagent
returns `BLOCKED:`; a gate fails after the allowed retries; the review cap
(3 rounds) is reached; disk space < 5 GB; a doom-loop/recovery prompt appears
(a human is needed — that is the definition of the blocker). (No external-
dependency trigger applies: this run has no external deps.)

On a hard blocker, the orchestrator: (1) appends a ledger entry with the
full state and the exact next action; (2) leaves every branch committed and
pushed; (3) no containers to clean up (tests-only policy); (4) ends the run
with the final summary naming the blocker. It does not attempt the next unit.

## Repo facts (so subagents do not re-derive them)

- **Gates**: the seven commands in the run configuration's `gates` — the
  backend trio (`cd backend && uv run pytest -q`, `cd backend && uv run ruff
  check .`, `cd backend && uv run ruff format --check .`) for every unit;
  the frontend quartet (`cd frontend && npm run test:unit`, `cd frontend &&
  npm run lint`, `cd frontend && npm run build`, `cd frontend && npm run
  test:e2e`) from U3 onward (per-unit applicability in the run
  configuration). `uv` is installed on the host; Python 3.12 per the locked
  stack; `uv.lock` is committed from intent 1 onward — use `uv sync
  --frozen` for a reproducible env. node v24.16.0 / npm 11.13.0 on the host
  (re-verified 2026-10-21); `frontend/package-lock.json` is committed from
  U3 onward — `npm ci`, never `npm install`.
- **Gate hang triage (observed 2026-10-21):** a gate command that produces
  **no output** for > 2 minutes is a stall, not a slow suite (the backend
  suite is ~35 s, and uv's "Waiting for lock" / download progress goes to
  stderr, which is invisible behind a pipe — run gates with output
  visible). Observed root-cause class: a host-wide network blip overlapping
  another uv process on the host (each opencode session's `uvx` MCP wrapper
  keeps `~/.cache/uv/.lock` open; with the network down, its index lookups
  retry for a long time). Triage, in order: (1) `lsof ~/.cache/uv/.lock`
  for other sessions' uv/uvx processes; (2) probe the network
  (`curl -s -o /dev/null -w '%{http_code}' --max-time 15 https://pypi.org/simple/`);
  (3) re-run the affected gate bypassing uv — backend trio: `cd backend &&
  .venv/bin/python -m pytest -q` (same interpreter and packages, no uv env
  check or lock) — a venv-direct run is valid gate evidence; record it as
  such in the ledger. Do not kill other sessions' uvx/MCP processes.
- **No live services — none needed this run.** The SPA (U3–U6) talks only
  to sonduit's own API; e2e runs a **standalone mock MA**
  (`backend/tests/mock_ma_server.py`, built in U3 — a small ASGI server
  reusing `tests/ma_fixtures.py` data, port 12291) under uvicorn, started
  by `frontend/scripts/start-e2e.mjs` — no live MA/HA. U1–U2 make no MA/HA
  calls either (local catalog + static serving); the `client` test fixture
  still carries the mocked MA (httpx MockTransport / `ma_fixtures.py`,
  from intents 1/2) and the intent-2 telemetry loop stays disabled under
  the conftest env scrub. If a live MA/HA instance is ever pointed at a
  build, it holds the user's real library — read-only, never modify. The
  only other network dependency is the GitHub remote.
- **Docker** is installed on the host but is **not** part of this run
  (tests-only policy, adaptation 1). Do not run docker build / compose in
  an unattended session. U3 adds the Dockerfile `node:24-slim` frontend
  stage; its container build is the one deferred manual item (that unit's
  NOT VERIFIED).
- **Merge style**: merge commits; PRs go to `main`.
- **Review worktree**: `git worktree add /tmp/sonduit-review-pr<n> <branch>`;
  install deps there (`cd backend && uv sync`) or symlink the main checkout's
  venv; from U3, also `cd frontend && npm ci` (the e2e gate is
  self-contained — playwright's `webServer` starts uvicorn + the mock MA —
  and uses the host's shared `~/Library/Caches/ms-playwright` browser
  cache).
- **Subagent empty-return signature (diagnosed 2026-10-15):** a model call
  that spends its entire output token budget on reasoning (`tokens:
  reasoning=16384, output=0`, `finish: "length"`) makes opencode treat the
  resulting empty assistant message as the subagent's final answer — the
  subagent exits with an empty result, zero work, and no error logged
  anywhere (`length` is a normal finish reason). It hit 6/6 whole-unit build
  attempts and 0/4 short-scope tasks (probes, read-only diagnostics,
  reviews, a fix round), always at the first big open-ended generation step
  of a large context. Mitigation: per-build-step delegation (Step 1) keeps
  each spawn's scope and context small. If a subagent returns empty: inspect
  its last assistant message in `~/.local/share/opencode/opencode.db`
  (`message` table: `json_extract(data,'$.tokens')`, `json_extract(data,
   '$.finish')`) before retrying. The budget at stake is `limit.output`
   (16384) for the active model in `~/.config/opencode/opencode.json` —
   **immutable** (user decision 2026-10-19; hence adaptation 4, which moves
   build work to the main session). The signature now applies to Review and
   Fix subagent spawns (they remain subagents): if one returns empty, apply
   the same check + one-retry rule that Step 1 used to.
- **Spec**: `project_specification.md` (§1 architecture, §4 schema, §6
  settled design decisions); this run's intent spec
  `.ai-dlc/ingress-ui/intent.md` (design decisions D1–D11: one-build-
  every-path duality, static-dir resolver, three-pane layout, virtualized
  table data sources, rule-editor model + 422 `input`-node surfacing,
  context-menu flows, no-identity-headers, artwork fallback, frontend
  dependency budget, test strategy, v1 scope guards — plus the five
  Verified external facts: HA Ingress headers / path forwarding, supervisor
  identity headers, MA imageproxy URLs, npm registry pins) and unit specs
  under `.ai-dlc/ingress-ui/`. The `.ai-dlc/` files are specs + backlog —
  the pipeline does not run AI-DLC's own execute flow.
- **Suite state at kickoff**: 525 backend tests green at main (re-verified
  2026-10-21 at re-instantiation); the schema (v2) is frozen — no unit this
  run adds schema DDL (U1's two routes are thin wrappers over the existing
  `list_tracks`/`set_user_rating` repositories; the D7 contract is
  untouched).

## Prompt templates

Each template = the unattended contract (above, verbatim) + the task block.
The Review and Fix templates are spawned with the Task tool,
`subagent_type: general`. The **Build step template is not spawned this
run** — per adaptation 4 its Scope / Verify / Handoff paragraphs are the
main session's per-step checklist (Step 1.4a). The orchestrator fills the
`<…>` values from the run configuration; the contract and the standing
lines are never edited.

### Build step (Step 1, per step — main-session checklist per adaptation 4, not a spawn)

```
Your task: implement build step <k> of <K> for Phase U<N> (<unit slug>) of
ingress-ui: <step subject, verbatim from the unit spec's
Build steps section>. Branch <branch> is checked out; steps 1..<k-1> are
committed and pushed (their report sections describe what already exists).

Read, in order — only what this step needs:
1. The unit spec's Build steps section + the completion criteria this step
   must satisfy: .ai-dlc/ingress-ui/unit-NN-<slug>.md
2. .agent/invariants.md — the index first, then only the invariants the
   unit spec or this step cites.
3. The D-decisions the unit spec cites: .ai-dlc/ingress-ui/intent.md
   (the D-decisions D1–D11 are the contract; the intent's Verified external
   facts — HA Ingress headers / path forwarding, supervisor identity
   headers, MA imageproxy URLs, npm registry pins — are the external
   fact-check source).
4. The existing code of the files you will touch or call, and the previous
   step's report section: .agent/reports/unit-NN-<slug>-report.md

Scope: implement ONLY step <k> — <files this step creates/modifies, verbatim
from the plan>. Do not implement later steps. Do not refactor files owned by
earlier steps except where this step's spec requires it (then record it as a
DEVIATION). Verification policy: tests-only — no container; behaviour is
observed through (U1–U2) the pytest suite (real temp-file SQLite + TestClient
— these units make no MA/HA calls, so their tests need no service mocks) and
(U3–U6) vitest (jsdom + testing-library, fetch stubbed per D9) + Playwright
e2e against the real stack (uvicorn + the standalone mock MA, both Ingress
shapes — intent D10). The one container-bound criterion this run (U3's
Dockerfile node stage) is NOT VERIFIED — manual (human) work.

Verify: all applicable `<gates>` green (run configuration `gates` +
applicability: U1–U2 the backend trio — `cd backend && uv run pytest -q`,
`uv run ruff check .`, `uv run ruff format --check .`; U3–U6 all seven,
adding `cd frontend && npm run test:unit`, `npm run lint`, `npm run build`,
`npm run test:e2e`). Then commit AND push to origin <branch> (commit
message explains why, per AGENTS.md; this pipeline's commit+push steps are
the explicit authorization AGENTS.md requires).

Handoff (file-based — the next step's session sees only these): append a
"## Step <k> — <subject>" section to
.agent/reports/unit-NN-<slug>-report.md (create the file with the header
"# Phase report — unit-NN-<slug>" if it does not exist): files created/
modified; OBSERVED entries for this step's new tests (action → result,
citing the completion criteria they cover); ASSUMPTIONS; DEVIATIONS; the
commit SHA. invariants.md / blockers.md updated if this step required it.
Append a ledger entry. Leave git status clean.

Return (and only this):
- SUMMARY: one line
- FILES: created/modified
- GATES: each gate command's result, verbatim tails
- OBSERVED: the OBSERVED entries' one-line distillate (action → result)
- ASSUMPTIONS: list, or "none"
- DEVIATIONS: list, or "none"
- BLOCKERS: anything you raised in .agent/blockers.md, or "none"
```

### Review (Step 2, per round)

```
Your task: an independent code review of PR <n> (<url>) on jptrsn/sonduit.
Load the `agentic-code-review` skill and follow it.

Repo facts: checkout at /Users/oblivious/Documents/sonduit (do all work in
your own worktree: git worktree add /tmp/sonduit-review-pr<n> <branch>;
cd backend && uv sync there, or symlink the main checkout's venv; from U3
also cd frontend && npm ci). The diff is `gh pr diff <n>` — never the
worktree's branch state. Quality gates to run in the worktree: the backend
trio (cd backend && uv run pytest -q, uv run ruff check ., uv run ruff
format --check .) and, U3–U6, the frontend quartet (cd frontend && npm run
test:unit, npm run lint, npm run build, npm run test:e2e — the e2e gate is
self-contained: playwright's webServer starts uvicorn + the mock MA) — the
unit's behaviour verification is already recorded in the phase report —
cite it, do not re-run it. Grounding libraries are pre-indexed in docs-mcp:
fastapi, pydantic, aiosqlite, httpx, pytest, pytest-asyncio,
music-assistant, home-assistant, home-assistant-apps, docker,
code-review-guide, websockets, @mui/material, @tanstack/react-virtual,
react-router-dom, vite, vitest, playwright.

Repo-specific review focus: .agent/invariants.md is a contract — a finding
that conflicts with a numbered invariant is a fact-check against the
invariant's WHY, not a style opinion. .agent/blockers.md lists open defects
that are deliberately unfixed; do not re-report them as new. Unit spec:
.ai-dlc/ingress-ui/unit-NN-<slug>.md. The intent's design decisions D1–D11
(.ai-dlc/ingress-ui/intent.md) pin the one-build-every-path duality (D1),
the static-dir resolver (D2), the three-pane layout (D3), the table data
sources (D4), the rule-editor model + 422 `input`-node surfacing (D5), the
context-menu flows (D6), the no-identity-headers rule (D7), the artwork
fallback (D8), the dependency budget (D9), the test strategy (D10), and the
v1 scope guards (D11) — treat them as settled; a finding that contradicts
them must bring its own primary-source evidence. The intent's five Verified
external facts (HA Ingress headers / path forwarding, supervisor identity
headers, MA imageproxy URLs, npm registry pins) are the external-behaviour
fact-check source.

You are read-only toward the repo and GitHub: no edits to tracked files, no
push, no merge, no gh writes (no PR comments — the orchestrator posts your
report). Every finding needs evidence (file:line, a gate result, or a
concrete failure scenario); drop findings you cannot evidence.

Return the skill's consolidated report (findings table with severity, type,
file:line, evidence, suggested fix) plus, on the last line, exactly:
VERDICT: APPROVE   (no blocker/major findings)
or
VERDICT: CHANGES_REQUESTED  (at least one blocker or major)
```

### Fix (Step 2, per round)

```
Your task: address the review findings below on branch <branch> (checked out
in the main working tree; it is clean and pushed). For each finding: fix it,
or rebut it with evidence (cite the invariant, the spec line, or a test) — a
documented rebuttal counts as handled. Do not fix anything not on the list.

FINDINGS (round <r>):
<orchestrator pastes the blocker/major findings verbatim>

Verification policy: tests-only — no container. Any behaviour change is
observed by extending or re-running the unit's observation device per its
completion criteria (U1–U2 the pytest suite; U3–U6 the vitest suite
and/or the e2e specs) — append the evidence to the phase report's OBSERVED
section.

Before returning: all applicable gates pass in the tree; each finding's resolution
appended to the phase report under a "## Review round <r>" heading; committed
AND pushed; a final ledger entry appended.

Return (and only this):
- PER-FINDING: finding id → fixed (commit SHA) | rebutted (evidence)
- GATES: each gate's result, verbatim tails
- OBSERVED: what you observed, or "not applicable"
- ASSUMPTIONS: list, or "none"
```

## Crash recovery

If the orchestrator session dies mid-run, start a fresh session with the
Kickoff message. It will: read this document; read the run's ledger
(`<ledger path>` from the Run configuration); check `RUN_UNIQUE` (a ledger
whose last
entry is < 30 min old with `next:` not `PIPELINE COMPLETE` means another run
may be live — stop); inspect `git status`, open PRs and `gh pr checks` to
establish ground truth; then continue from the latest `next:`. Nothing in the
pipeline is resumable only from conversation — the ledger plus git/PR state
is the complete state.

## Why this is shaped this way (for future readers)

- **File-based handoffs** (ledger + reports + PR comments), not
  conversation, because subagents have fresh context and the orchestrator
  compacts — anything that matters must survive both.
- **Fresh subagent per role** rather than one long session, because a
  multi-hour build in one context is where models lose coherence and start
  wrapping up early; the handoff artifacts (report, invariants, ledger)
  carry state instead of the window.
- **Build delegation is per build step, not per unit** because the one
  failure class observed on this stack is a single model call that exhausts
  its output token budget on reasoning and emits nothing (see Repo facts);
  small scope per spawn keeps both the context and the size of any single
  generation below that failure threshold, and makes a retry cheap.
- **Build work moved to the main session (adaptation 4)** because the output
  budget proved immutable and even one per-plan build step (U1/S1) exceeded
  a single model call (two consecutive empty returns, signature confirmed).
  Incremental main-session building — small turns, gates between
  increments, compaction as context grows — removes the
  single-big-generation failure class structurally, while the per-step
  plan, gates, reports, and ledger keep crash recovery and the
  fresh-context review split intact.
- **The orchestrator re-runs gates itself** because a subagent's "all green"
  is a claim, and the standing rule in this repo is that claims are
  verified against the code (AGENTS.md).
- **Serial** because the alternatives each cost a class of failure (see
  Process invariants, 1).
