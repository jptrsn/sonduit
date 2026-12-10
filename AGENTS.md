# AGENTS.md

Instructions for AI agents working in this repository.

**This file is a router, not a manual.** It carries only what you need *before
you know what you need*. Everything else lives in `project_specification.md`,
`.ai-dlc/`, and `.agent/` and should be read when the task makes it relevant —
not loaded up front.

## The project

Sonduit is a containerized Home Assistant App (sidecar service): a media
metadata, smart-playlist, and offline-sync engine in front of Music Assistant.
Playback and output are handled entirely by Music Assistant and HA media
player entities — sonduit only owns metadata, playlists, and sync. Backend:
FastAPI + aiosqlite (WAL) + Pydantic v2, uv-managed, in `backend/`. Frontend:
React + Vite + MUI SPA served by FastAPI under the Ingress path — intent 4
`ingress-ui`, in progress; `frontend/` does not exist until that run's U3
lands. Mobile clients are separate, non-interdependent projects.

## Read these, in this order

| File | When | Why |
|---|---|---|
| `project_specification.md` | **Always, before writing code** | The spec: §1 architecture, §4 schema, §5 implementation guidance, §6 settled design decisions. §6 decisions are locked — changing one requires a spec change, not a code change. |
| `.agent/invariants.md` | **Always, before writing code** | Numbered invariants, each with a WHY. A change that conflicts with an invariant is a fact-check against its WHY, not a style opinion. |
| `.agent/blockers.md` | **Always** | Open defects deliberately left unfixed. Do not re-report them as new; do not silently fix one — say so in your report. |
| `.ai-dlc/backlog.md` | Scoping work | Intent sequencing (v1 sequence + parked items). |
| `docs/openhands-handoff.md` | Auditing the transition only | Superseded by `docs/openhands-factory.md` where they differ; kept as provenance for what the repo changed. |
| `.ai-dlc/<intent>/intent.md` + `unit-NN-*.md` | Building an intent | The active intent's spec and each unit's completion criteria. |
| `.agent/verification-protocol.md` | Verifying or reporting | What counts as evidence, and the required report format. |
| `.agents/skills/` | Building via the Software Factory (issue → PR → review) | The four role skills: triage gate, issue-to-PR (developer), phase report, reviewer. |
| `docs/openhands-factory.md` | Building via the factory, or auditing it | **The mechanics**: branch model, label state machine, the stations and their settings, the two commit statuses, human duties. |
| `docs/openhands-factory-learnings.md` | **Before changing any factory config, skill, or workflow** | **Verified** behaviour of the deployed stations with file:line citations: the verdict-token contract, who may write labels, why nothing publishes `software-factory/*`, why review rounds are uncapped, what the catalog forms cannot set. Read this instead of re-deriving. |
| `.agent/overnight-pipeline.md` | **Never to execute — retired 2026-11-22** | Superseded by the OpenHands Software Factory. Kept as provenance for the process adaptations behind the invariants. |
| `.agent/reports/` | Rarely | Historical evidence of what was verified. **Not guidance** — anything still binding was promoted into `invariants.md`. |

## Never commit or push without being asked

**Stop when the work is done and say so. Do not run `git commit` or
`git push` unless you have been explicitly asked.**

"Build the unit", "fix it", "make the change" are instructions to edit files
— not to commit them, and certainly not to push. Leave the changes in the
working tree and report what you changed.

The one standing exception: the commit+push steps named in the Software
Factory flow (`docs/openhands-factory.md` — a developer agent commits and
pushes its own `factory/issue-<n>` branch, base `develop`) are the explicit
authorization required by this rule for unattended builds. They authorize that
branch and nothing else — never `main`, `develop`, `release/*` or `hotfix/*`.
The retired `.agent/overnight-pipeline.md` authorized only its own run and no
longer executes.

## Building via the Software Factory (since 2026-11-22)

Units are built from GitHub issues generated out of the elaborated AI-DLC
spec chain (`scripts/emit_unit_issues.py`). The spec chain is unchanged and
still authoritative — the issue is a pointer into it, never a replacement.
Elaboration (spec + unit specs + human-approved forks) stays attended and
human-led; the factory executes what elaboration produced.

- **Role skills** (`.agents/skills/`): `sonduit-triage-gate` (labels the
  queue, both lanes — units and `qa-defect`), `sonduit-issue-to-pr`
  (developer, unit lane + Defect mode), `sonduit-phase-report`
  (evidence), `sonduit-reviewer` (independent review + verdict).
- **Branch model is gitflow**: `main` is release-only and never an agent
  write; `develop` is the factory's base branch; units land on `develop` by
  squash merge. `release/v*` and `hotfix/*` are human branches that merge to
  both `main` and back into `develop`.
- **Label state machine**: `sonduit-unit` (script) → `ready-for-dev`
  (triage, gated) → `openhands-review` on the PR (developer) → review +
  acceptance statuses → squash merge (watchdog). The reviewer deletes
  `openhands-review` on publish; a `failure` on `software-factory/review` makes
  the developer revise and **re-apply it**, so the loop closes itself.
  `needs-human` from anyone is terminal until a human clears it.
- **Serialization is an invariant, not a preference**: at most one unit is
  in flight (triage enforces the single-`ready-for-dev` rule; units build on
  the merged interfaces of their predecessors). Do not parallelize.
- **QA defects are a second intake lane** (`qa-defect` label, filed by the
  operator through `.github/ISSUE_TEMPLATE/qa-defect.yml`): triage verifies
  the report, sets the issue type to `Bug`, assesses the applied priority
  (the reported severity is advisory), and releases `ready-for-dev` **without
  waiting for the unit lane** — gitflow keeps defect fixes independent, they
  merge to `develop` and ride the next `release/v*`. Triage's defect lane and
  the developer's Defect mode carry the rules.
- **Human duties**: emit issues from elaborated specs, approve forks before
  emitting, file QA defects through the `qa-defect` issue template, close the
  merged issue as *completed*, sync unit
  `status: pending → completed` + the backlog, re-add `openhands-review` only
  when a review was skipped on red CI, and own `invariants.md` / `blockers.md`
  / spec changes.
  Full list in `docs/openhands-factory.md`.


## How to work here

**Confirm scope before editing.** State what you understand the task to be
and what you intend to change, then proceed. Most waste comes from confident
work on a misread task.

**Stay in scope.** Raise adjacent problems in your report rather than fixing
them. If you deviate from what was asked, say so explicitly — deviation is
often right, silent deviation never is.

**Verify claims against the code.** Instructions you are given, including
from this file, may be stale. Check before building on them.

**When something looks wrong in `invariants.md`, stop and say so.** Do not
silently change it.

**Ask before adding a dependency.** The dependency list in
`backend/pyproject.toml` is deliberately short.

## Done means

- `cd backend && uv run pytest -q` → passes
- `cd backend && uv run ruff check .` → clean
- `cd backend && uv run ruff format --check .` → clean
- Once `frontend/` exists (intent 4's U3 onward), frontend changes also run
  the frontend gates — `cd frontend && npm run test:unit` / `npm run lint`
  / `npm run build` / `npm run test:e2e` — as defined in the active intent's
  `quality_gates` frontmatter (`.ai-dlc/<intent>/intent.md`).
- The behaviour you changed was **observed** — in this repo, via the test
  suite (mocked Music Assistant, FastAPI `TestClient`). If a completion
  criterion requires a container (docker build / `docker compose up`), that
  check is manual (human) work, excluded from unattended runs: record it in
  the report's NOT VERIFIED section. If the unobservable criterion is the
  *point* of the task, the task is **BLOCKED**, not complete — say so
  plainly.
- A report in `.agent/reports/` using the template in
  `.agent/verification-protocol.md`
- `.agent/invariants.md` updated with anything a future session must not undo

Green gates are not evidence that anything works. A test that exercises the
behaviour is.

## Tests

The suite (in `backend/tests/`) is derived from invariants and spec
requirements, not from the implementation. If you add a test, cite the
invariant or requirement it guards. A test that merely restates current
behaviour is worse than none.

**A failing test is a finding.** Report it; do not adjust the test to match
the code without saying so.

## Services and the host

- **No live services are required.** Music Assistant is mocked in tests
  (httpx MockTransport / fixture data). The app's MA base URL and access
  token come from environment with sane defaults, or from the Music Assistant
  sign-in credential stored in the app DB (intent 10 / app-distribution D3).
- **Docker is available on the dev host but container verification
  (docker build / `docker compose up`) is manual (human) work**, excluded
  from unattended runs (tests-only device policy, decided 2026-10-12).
- If a live Music Assistant / Home Assistant instance is ever used for
  manual verification, it holds the user's real, curated library: **read
  freely, never modify** (no deletes, no edits). Induce failure cases from
  sonduit's side instead.
- **Host toolchain**: `uv` (backend, Python 3.12) and node 24 / npm
  (frontend, from intent 4's U3). `backend/uv.lock` and
  `frontend/package-lock.json` are committed — use `uv sync --frozen` and
  `npm ci`, never `npm install`.

## Traps that are worth paying for up front

**A negative test result is a claim about two things: the feature and the
test.** Before concluding absence, confirm the harness can see a
known-present thing.

**A thread reply you post with GraphQL shows up as a review with an empty
body.** Answering review comments one thread at a time
(`addPullRequestReviewThreadReply`, the flow the `github` skill prescribes)
creates one `COMMENTED` review *object* per reply whose top-level `body` is
`""` — the substance lives in the child comment. Four answered findings
therefore look like four junk reviews. Read `/pulls/N/comments` before calling
any review empty, and check `comments ÷ reviews` to tell a batched review (one
object, many inline comments) from per-thread replies. These objects cannot
affect the merge gate: `factory-gate.yaml` filters on `REVIEWER_LOGIN` *and*
`commit_id == head`.

**Never cite a test in a spec or invariant without checking the ref you are
committing to.** `git grep -l "def test_x" origin/develop` — a test that exists
only on an open PR's head is a forward reference, and `develop` then documents
coverage it does not have. That is the same drift class
`scripts/check_contract_consistency.py` exists to catch. Prefer naming no test
at all in a frozen WHY: a rename silently orphans the sentence.

**Running more than one agent at once? Give each its own git worktree.** Two
sessions sharing a working copy will clobber each other.

```
git worktree add ../sonduit-<task> -b <task>
```

**Mocked MA responses are fixture data, not the real API shape.** When a unit
touches MA API behaviour (stream URLs, tokens, browse shape), verify against
the `music-assistant` docs in docs-mcp — fixtures drift.

## Commit messages

When you have been asked to commit (see the rule above), explain *why*, not
what — the diff shows what. Where a change is non-obvious or looks like
something a future reader would "tidy up", say what breaks if they do.
