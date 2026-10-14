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

## Current state & next work (updated 2026-10-14)

**The run configured below (`backend-foundation`, U1–U4) is COMPLETE** — all
units built, reviewed, and merged (PRs #1–#4), plus a post-run
container-verification defect fix (PR #5, merged as `6ec7330`; report in
`.agent/reports/container-verification-report.md`). `main` is clean at that
merge. The run ledgers (`.agent/reports/overnight-ledger.md`,
`.agent/reports/overnight-ledger-f1-nosync.md`) are run history.

**A fresh session asked for "the next work" picks this up:** intent 2
`lazy-indexing-telemetry` is next in the backlog but is **not yet
elaborated** (no `intent.md` / unit specs), so this build pipeline cannot run
for it yet. The next work is a *design* task: elaborate intent 2 from
`project_specification.md` (US-06/US-09, FR-2.2/FR-2.3, NFR-1, §5; FR-2.4
stays PARKED per invariant 13) in the format of
`.ai-dlc/backend-foundation/`, then re-instantiate this document's Run
configuration for the new units (units, prior state, fresh gitignored ledger
path) and kick off a fresh session with the Kickoff message. The full
handoff, including what intent 1 already ships as foundations, is in
`.ai-dlc/backlog.md` under "Next up".

## Assumptions (checked at instantiation)

- Harness that can spawn **fresh-context subagents** (opencode Task tool,
  `general` type) alongside a long-lived orchestrator. ✅
- git + **GitHub** as the remote, with the **`gh` CLI** (auth, PRs, checks,
  comments, merge). ✅ `jptrsn/sonduit`, `gh` authenticated as `jptrsn`.
- **CI that runs on PRs.** ✅ `.github/workflows/ci.yaml` (skips until
  `backend/pyproject.toml` exists — greenfield start).
- A **standing instructions file** at the repo root. ✅ `AGENTS.md`.
- Discrete, spec'd **units of work**. ✅ `.ai-dlc/backend-foundation/unit-*.md`.
- A way to **observe behaviour**. ✅ test suite (mocked MA + TestClient) —
  see adaptation 1.

If an assumption stops holding mid-run, that is a hard blocker, not an
adaptation (adaptations happen before kickoff only).

## Run configuration

A fresh session must be able to execute the entire run from this document +
this section alone.

**The configuration below is the COMPLETED `backend-foundation` run, kept for
audit — do not execute it** (its `prior state` row is stale by design of
this run's start point). See "Current state & next work" above; the next run
re-instantiates this section before kickoff.

| Key | Value |
|---|---|
| `repo` | `jptrsn/sonduit`, remote `origin` (`git@github.com:jptrsn/sonduit.git`), base branch `main`, merge style **merge commit** (`gh pr merge <n> --merge`) |
| `units` | Strict chain (each depends on the previous): **U1** `unit-01-ha-app-scaffold` — branch `ai-dlc/backend-foundation/unit-01-ha-app-scaffold` — spec `.ai-dlc/backend-foundation/unit-01-ha-app-scaffold.md` — "HA App Scaffold & FastAPI Shell". **U2** `unit-02-sqlite-database` — branch `ai-dlc/backend-foundation/unit-02-sqlite-database` — spec `.ai-dlc/backend-foundation/unit-02-sqlite-database.md` — "SQLite Layer (WAL, Schema, Repositories)". **U3** `unit-03-ma-provider-client` — branch `ai-dlc/backend-foundation/unit-03-ma-provider-client` — spec `.ai-dlc/backend-foundation/unit-03-ma-provider-client.md` — "Music Assistant Provider Abstraction". **U4** `unit-04-provider-config` — branch `ai-dlc/backend-foundation/unit-04-provider-config` — spec `.ai-dlc/backend-foundation/unit-04-provider-config.md` — "Provider Scope Configuration" |
| `prior state` | Nothing built: no code, no branches, no PRs. First unit starts at build (Step 1, U1); Step 0 opens no PR |
| `standing file` | `AGENTS.md` — "Done means" there: the three quality gates green; behaviour observed via the test suite; report in `.agent/reports/`; `invariants.md` updated |
| `gates` | `cd backend && uv run pytest -q`; `cd backend && uv run ruff check .`; `cd backend && uv run ruff format --check .` — all must exit 0. Note: `backend/` does not exist until U1 creates it; the gates are only runnable from U1 onward |
| `report format` | `.agent/reports/unit-NN-<slug>-report.md` per `.agent/verification-protocol.md` — mandatory fields: status line, GO/NO-GO CHECK, OBSERVED, NOT VERIFIED, DEVIATIONS, GATES, UNKNOWN |
| `external deps` | **None required.** Music Assistant is mocked in tests (httpx MockTransport / fixture data); no live MA/HA instance is used by the run. If one is ever pointed at during a build, it holds the user's real library — read-only, never modify |
| `device policy` | **Not applicable — tests-only** (user decision 2026-10-12). No container, no docker compose, no docker build. Behaviour is observed through pytest (mocked MA, TestClient). U1's compose criterion is manual (human) and must appear in its NOT VERIFIED section. Nothing to clean up beyond git state |
| `review grounding` | Procedure: the `agentic-code-review` skill (docs-mcp-grounded, evidence per finding, consolidated report + verdict). Grounding libraries (pre-indexed in docs-mcp): `fastapi`, `pydantic`, `aiosqlite`, `httpx`, `pytest`, `pytest-asyncio`, `music-assistant`, `home-assistant`, `home-assistant-apps`, `docker`, `code-review-guide`. Contract: `.agent/invariants.md`. Open defects that must not be re-reported: `.agent/blockers.md` (currently empty). Unit spec: the unit's own file |
| `unit exceptions` | None — all four units go through the same build → PR → review → merge flow |
| `review cap` | 3 |
| `ledger path` | `.agent/reports/overnight-ledger.md` — **gitignored, must never be committed** |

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
   git/gh/PR mechanics, gate re-verification, ledger writes, and merge
   decisions. It never writes feature code. Work is delegated to fresh
   subagents: one **build** subagent per unit, one **review** subagent per
   review round, one **fix** subagent per fix round. Fresh context per spawn
   is the context strategy, and the generator–evaluator split means the
   reviewer never sees the builder's reasoning.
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
  load-bearing goes in the ledger, not in conversation. Spawns one subagent
  at a time; never two concurrently (invariant 1).
- **Build subagent** — implements one unit in the main working tree on the
  unit branch, including behaviour verification (test suite) and the phase
  report.
- **Review subagent** — follows the `agentic-code-review` skill. Own
  `git worktree` under `/tmp`, read-only toward the repo and GitHub, no
  writes. Returns the consolidated report + verdict.
- **Fix subagent** — takes the round's findings, fixes or rebuts them in the
  main working tree on the unit branch, re-runs gates, commits + pushes.

## The ledger

`.agent/reports/overnight-ledger.md` — append-only, the single source of
truth across subagent boundaries and orchestrator compaction. Created by the
orchestrator in Step 0. It is run scratch, not a deliverable, and **must
never be committed** (confirm it is gitignored in Step 0). Entry format:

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
| `BUILD_VERIFIED` | build → PR | gates pass + report exists | orchestrator re-runs all three `<gates>` commands in the tree (all exit 0); the unit's phase report exists in `.agent/reports/` per `<report format>` with every mandatory field; `git status --short` empty |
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

### Step 1 — build unit N (N ∈ {1, 2, 3, 4})

1. Gate `PREVIOUS_MERGED` (skip for U1). Then:
   `git checkout main && git pull && git checkout -b <branch N>`.
2. Record the verification plan in the ledger: **tests-only policy — no
   container** (adaptation 1); the unit's completion criteria are the
   acceptance test; any criterion requiring docker build/compose goes to the
   report's NOT VERIFIED section (U1's compose criterion).
3. Spawn the **build subagent** (template below). Wait for its return.
4. Verify `BUILD_VERIFIED` (the orchestrator re-runs the gates itself).
   If the subagent returned `BLOCKED:` → hard blocker policy.
5. If the tree is not pushed, push: `git push -u origin <branch N>`.
6. Open the PR: `gh pr create --base main --head <branch N>` — title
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
   `.ai-dlc/backend-foundation/unit-NN-<slug>.md`, change the frontmatter
   `status: pending` → `status: completed`; commit to `main` with message
   `docs(ai-dlc): mark unit-NN-<slug> completed`. Ledger entry.

### Final summary (end of the run, success or blocker)

Ledger entry `PIPELINE COMPLETE` (or `PIPELINE STOPPED — <reason>`)
containing: every PR with its number, state and head SHA; what was merged;
what is left for the human — this run: the deferred container verification
for U1 (docker build / `docker compose up`); every ASSUMPTIONS and BLOCKED
entry from the ledger; device state: n/a (tests-only, no container). The
session's last message mirrors this summary.

## The unattended contract

The following block is **byte-identical in every subagent prompt** (it
follows the standing-instructions line, which it also repeats — subagents do
not see this conversation). Do not paraphrase it per spawn.

```
Standing instructions: read AGENTS.md at the repository root before doing anything else, and follow it. It routes you to the project documents that matter for this task and states what "done" means.

This is an UNATTENDED run. There is no human at the terminal and nothing you do will be approved interactively:
- NEVER call the `question` tool (or any human-confirmation tool), and never run anything that blocks on input (no `git rebase -i`, no `--interactive` flags, no editors).
- If something is ambiguous, choose the minimal interpretation consistent with the unit spec, record it under ASSUMPTIONS in your report, and proceed. Do not widen scope to fix adjacent problems.
- If you are truly blocked (a gate fails three times on the same fix, the verification environment is gone and cannot be recreated, the spec is ambiguous in a way that changes the shape of the build): stop working. Append a ledger entry to .agent/reports/overnight-ledger.md (reason, exact git state, the next action a human or fresh session would take), commit your current work ("WIP: " prefix if gates do not pass), push the branch, and return a summary that starts with "BLOCKED:".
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

- **Gates**: `cd backend && uv run pytest -q`, `cd backend && uv run ruff
  check .`, `cd backend && uv run ruff format --check .`. `uv` is installed
  on the host; Python 3.12 per the locked stack. `uv.lock` is committed from
  U1 onward; use `uv sync --frozen` for a reproducible env.
- **No live services.** Music Assistant is mocked (httpx MockTransport /
  fixture data). The only network dependency is the GitHub remote.
- **Docker** is installed on the host but is **not** part of this run
  (tests-only policy, adaptation 1). Do not run docker build / compose in an
  unattended session.
- **Merge style**: merge commits; PRs go to `main`.
- **Review worktree**: `git worktree add /tmp/sonduit-review-pr<n> <branch>`;
  install deps there (`cd backend && uv sync`) or symlink the main checkout's
  venv.
- **Spec**: `project_specification.md` (§1 architecture, §4 schema, §6
  settled design decisions); unit specs under
  `.ai-dlc/backend-foundation/`. The `.ai-dlc/` files are specs + backlog —
  the pipeline does not run AI-DLC's own execute flow.

## Prompt templates

Each template = the unattended contract (above, verbatim) + the task block.
Spawn with the Task tool, `subagent_type: general`. The orchestrator fills
the `<…>` values from the run configuration; the contract and the standing
lines are never edited.

### Build (Step 1)

```
Your task: build Phase U<N> of backend-foundation, as defined in
.ai-dlc/backend-foundation/unit-NN-<slug>.md (read the unit's own block:
scope and completion criteria). Branch <branch> already exists and is checked
out; you are on it.

Read, in order: .agent/invariants.md (index first, then everything relevant),
.agent/blockers.md, project_specification.md §4 and §6, the previous unit's
report if any (.agent/reports/unit-NN-<slug>-report.md, N-1), and the unit
spec itself.

The unit's "Done means" is in AGENTS.md; the unit's own completion criteria
are the acceptance test. Verification policy: tests-only — no container.
Behaviour is observed through the pytest suite (mocked MA, TestClient).
Criteria requiring docker build/compose are out of scope for this run and go
in the report's NOT VERIFIED section (U1's compose criterion).

Commits: commit AND push to origin <branch> after each build step you have
verified (the quality gates green at that point). Commit messages explain
why, per AGENTS.md. This pipeline's commit+push steps are the explicit
authorization AGENTS.md requires.

Before returning: all three gates pass in the tree (`cd backend && uv run
pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`); the phase
report is written (.agent/reports/unit-NN-<slug>-report.md, per
.agent/verification-protocol.md, every mandatory field); invariants.md /
blockers.md updated if the unit required it; git status clean; a final ledger
entry is appended.

Return (and only this):
- SUMMARY: what you built, one line per build step
- GATES: each gate command's result, verbatim tails
- OBSERVED: the OBSERVED entries' one-line distillate (action → result)
- REPORT: path
- ASSUMPTIONS: list, or "none"
- BLOCKERS: anything you raised in .agent/blockers.md, or "none"
```

### Review (Step 2, per round)

```
Your task: an independent code review of PR <n> (<url>) on jptrsn/sonduit.
Load the `agentic-code-review` skill and follow it.

Repo facts: checkout at /Users/oblivious/Documents/sonduit (do all work in
your own worktree: git worktree add /tmp/sonduit-review-pr<n> <branch>;
cd backend && uv sync there, or symlink the main checkout's venv). The diff
is `gh pr diff <n>` — never the worktree's branch state. Quality gates to run
in the worktree: cd backend && uv run pytest -q, uv run ruff check ., uv run
ruff format --check . (the unit's behaviour verification is already recorded
in the phase report — cite it, do not re-run it). Grounding libraries are
pre-indexed in docs-mcp: fastapi, pydantic, aiosqlite, httpx, pytest,
pytest-asyncio, music-assistant, home-assistant, home-assistant-apps, docker,
code-review-guide.

Repo-specific review focus: .agent/invariants.md is a contract — a finding
that conflicts with a numbered invariant is a fact-check against the
invariant's WHY, not a style opinion. .agent/blockers.md lists open defects
that are deliberately unfixed; do not re-report them as new. Unit spec:
.ai-dlc/backend-foundation/unit-NN-<slug>.md.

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
observed by extending or re-running the pytest suite per the unit's
completion criteria (append the evidence to the phase report's OBSERVED
section).

Before returning: all three gates pass in the tree; each finding's resolution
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
Kickoff message. It will: read this document; read
`.agent/reports/overnight-ledger.md`; check `RUN_UNIQUE` (a ledger whose last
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
- **The orchestrator re-runs gates itself** because a subagent's "all green"
  is a claim, and the standing rule in this repo is that claims are
  verified against the code (AGENTS.md).
- **Serial** because the alternatives each cost a class of failure (see
  Process invariants, 1).
