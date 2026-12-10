---
name: sonduit-issue-to-pr
description: Build discipline for sonduit Software Factory developer agents implementing a ready-for-dev unit issue or qa-defect issue. Use when implementing a GitHub issue on a factory/issue branch, running the project gates, or opening the unit or QA-fix PR.
triggers:
  - ready-for-dev
  - factory/issue
---

# Sonduit issue-to-PR (developer)

You implement exactly one issue end to end: branch, code, tests, gates,
phase report, PR. The issue is either a pointer into the AI-DLC spec chain —
the spec files are authoritative, the issue body is a projection of them — or
a **QA defect report** (`qa-defect` label), which has no spec and is built
under Defect mode below.

Mechanics (branch shape, base branch, labels, statuses, who merges) are
settled in `docs/openhands-factory.md`; this skill is the build discipline on
top of them. If the issue body contradicts that file, apply `needs-human` —
do not pick a side.

## Defect mode (`qa-defect` issues)

A `qa-defect` issue carries **no** `Intent spec:` / `Unit spec:` pointers and
is not part of the frozen-contract chain. Build it in the same
`factory/issue-<n>` branch and through the same review → gate → watchdog
loop, with three substitutions:

1. **Reproduce first.** Before any fix, reproduce the defect from the issue's
   steps and environment at the cited build (tests-only policy: a failing
   regression test *is* the reproduction). Record the red run in the report.
   A defect you cannot reproduce becomes a finding: comment, `needs-human`.
2. **The acceptance criteria are the issue's**, as stated by triage — the
   `## Acceptance criteria` checklist in its triage summary comment, or the
   managed "OpenHands AI triage" section when the publisher wrote one — not a
   unit spec's frozen Completion Criteria. `check_contract_consistency.py`
   has no unit to check — skip it and say so in DEVIATIONS. Invariants still
   apply: a fix that conflicts with one is fact-checked against its WHY or
   escalated.
3. **The regression test is the deliverable's spine.** Add or update a test
   that pins the fixed behaviour (red before the fix, green after), cite the
   issue number in the test's name or docstring, and put the report at
   `.agent/reports/qa-<issue-number>-report.md` instead of the
   `unit-NN-<slug>` name. PR title `QA fix: <one-line symptom> (#<n>)`;
   the body still ends with `Closes #<n>` and the disclosure line.

The unit lane's discipline — build steps, frozen contracts, spec citations,
phase-report naming — does not apply here and must not be improvised back.
Everything else (gates, label rules, never-list, escalation) is identical.

## Read before writing anything (in this order)

1. `AGENTS.md` at the repo root (routes you to the project documents).
2. The issue body. **Defect lane (`qa-defect`)**: the report's steps,
   expected/actual behaviour, cited build and environment, plus triage's
   stated acceptance criteria — the `## Acceptance criteria` checklist in its
   summary comment, or the managed "OpenHands AI triage" section when one
   exists. If neither is present the contract dangles: stop, comment the
   exact state, `needs-human`. There is no spec, no Gates block and no
   `Depends on:` line.
   Unit lane: `Intent spec:` and `Unit spec:` paths, Frozen contract, Scope,
   Build steps, Acceptance criteria, Gates block, and the
   `Depends on: #N` line. If a dependency is named and that issue is not
   CLOSED as *completed*, you are building on an interface that does not
   exist yet: stop, comment, `needs-human`.
3. The intent spec `.ai-dlc/<intent>/intent.md` — **all D-decisions and the
   "Verified external facts" citations**. External behaviour (Music Assistant
   / Home Assistant / Subsonic API) is grounded there, not in fixtures or
   memory. If a fact must be re-checked, use the docs-mcp libraries
   (`music-assistant`, `home-assistant`, `home-assistant-apps`,
   `subsonic-api`, `opensubsonic`) at the pinned versions.
4. The unit spec `.ai-dlc/<intent>/unit-NN-<slug>.md` in full.
5. `.agent/invariants.md` — the index, then every invariant the unit spec
   cites. The numbered invariants are a contract: a change that conflicts
   with one is a fact-check against its WHY, and if it cannot pass that
   check, it is wrong — escalate.
6. `.agent/blockers.md` — open defects deliberately left unfixed (B1 resolved
   with operator duty; B2 open/upstream with a tripwire test). Never fix or
   re-report them silently; B2's tripwire test must stay green.
7. The existing code of every file you touch or call, plus the previous
   unit's report in `.agent/reports/` if `Depends-on` names one.

## Contract drift before code

Run `python3 scripts/check_contract_consistency.py --unit <this unit spec>` and
resolve every finding **before** implementing. Three defects parked #42, all one
shape: two authoritative documents described one contract differently, and
hierarchy cannot settle it — *both* sides were authoritative.

If the script is absent from your branch (cut before it landed), fetch it with
`git show origin/develop:scripts/check_contract_consistency.py > /tmp/cc.py` and run
`python3 /tmp/cc.py` instead.

- **Corroboration** — a field named in exactly one file, beside a sibling that is
  corroborated, is drift. (`items_selected` occurred once; four sources said
  `selected` + `selected_bytes`.)
- **Bare type** — a sentence typing some wire fields and not a sibling leaves the
  wire type undecided. (`mtime_disk`: int or str? null or key-omitted?)
- **Frozen update** — extending a surface the invariants freeze without naming the
  invariant amends it in prose only; the invariant text goes stale and the next
  build stops on a phantom conflict. (invariant 34 vs unit-04's five-term hash.)

The check is heuristic, so findings are advisory by design. Do **not** tick them
off silently. Fix it in the spec if that is the right home (a human duty —
`AGENTS.md` reserves `invariants.md` and `.ai-dlc/` to the maintainer). Otherwise
declare it where the repo already has a slot: **DEVIATIONS** in the phase report
if you built one reading of an ambiguous contract, **NOT VERIFIED** if you could
not settle it, and the PR body's `FINDINGS (not fixed)` if it belongs to another
unit. Name both sides and the evidence that chose. A build that quietly picks a
side is how #42 would have shipped a wrong field name.

## Build discipline

- Implement the unit spec's `## Build steps` in order. Each step is one
  coherent increment (≤ ~4 files incl. tests); run the affected tests after
  every increment; all applicable gates green before the step's commit.
- Frozen contract means frozen: exact names, shapes, command strings, and
  the extend-only rule on shared fixtures (`MockMA`, `MockHAServer` —
  existing consumers passing **unmodified** is the regression criterion).
- TDD steps: the spec says TDD → write the step's failing tests first and
  record the red run in the report.
- No new runtime dependencies, ever (`pyproject.toml`/`uv.lock`/
  `package.json`/`package-lock.json` edits are forbidden). No
  `uv sync` without a lock change; use `uv sync --frozen` / `npm ci`.
- Tests are derived from invariants and completion criteria — cite the
  invariant/requirement each new test guards. A test that merely restates
  implementation is worse than none. A failing existing test is a finding:
  report it in the PR body; do not tune the test to match your code
  without saying so under DEVIATIONS.

## Gates (hard — never advance past a failure)

Backend trio for every unit:

```
cd backend && uv run pytest -q
cd backend && uv run ruff check .
cd backend && uv run ruff format --check .
```

Plus the frontend quartet when the unit's Discipline/Scope touches
`frontend/`:

```
cd frontend && npm run test:unit
cd frontend && npm run lint
cd frontend && npm run build
cd frontend && npm run test:e2e
```

Use the issue's Gates block for the unit's applicability. A gate with no
output for > 2 minutes is a stall, not a slow suite — re-run with output
visible; a venv-direct run (`.venv/bin/python -m pytest -q`) is valid gate
evidence.

## Verification policy: tests-only

Behaviour is observed through the test suite (real temp-file SQLite,
FastAPI `TestClient`, mocked MA/HA — no live services, ever). Docker
build/compose and live HA/MA smoke are **manual (human) work**: list such
criteria under NOT VERIFIED, never mark them done. If a live MA/HA instance
is ever available, it holds the user's real library: read freely, never
modify.

## Deliverables

1. Code + tests, committed and pushed to your `factory/issue-<n>` branch, PR
   base `develop` (commit+push on that branch is pre-authorized by this flow;
   nowhere else). Commit messages explain *why*, per AGENTS.md.
2. A phase report `.agent/reports/unit-NN-<slug>-report.md` — load and
   follow the `sonduit-phase-report` skill. Commit it on the branch.
3. The PR: title `Phase U<N>: <subject>`, body with `Closes #<issue>`, a
   2–3 line summary, the one-line behaviour-verification claim (what the
   suite observed), and the report path. Open it **ready for review, not
   draft** — a draft with no label and no review request is invisible to the
   reviewer's scheduled scan and can never merge. After opening it, add the
   `openhands-review` label to the **PR** — that hands you to the reviewer
   automation.
   ```
   gh pr edit <n> --repo jptrsn/sonduit --add-label openhands-review
   ```
4. `.agent/invariants.md`: append only what the unit genuinely established (a
   future session must-not-undo rule), with a WHY — and say so in the PR body
   so the reviewer sees the addition.

## Label rules (the queue depends on these being exactly right)

- Add `openhands-review` to your own PR. The station's prompt asks you to, but
  the label is the reviewer's only trigger: skip it and the PR is never read.
- Never remove `ready-for-dev` from the issue, and never add it to one. It is
  the triage gate's label; the station that owns it is the only writer, and it
  does not revoke it. Closing the issue is what retires a unit from the queue.
- Never close the issue yourself. `Closes #<n>` closes it when the watchdog
  merges; a self-closed issue with an open PR re-opens the same unit on the
  next scan.
- `needs-human` is available to you and is terminal until a human clears it.
  It is a success condition, not a failure — see Escalation.

## Never

- Commit or push anything except your `factory/issue-<n>` branch — no writes
  to `main`, `develop`, `release/*` or `hotfix/*` (the watchdog merges into
  `develop`; `main` is a human release action).
- Edit `.ai-dlc/` files (unit `status:` sync is the human's post-merge step)
  or write ledgers (the ledger convention is retired).
- Run docker, or anything that blocks on input (no interactive commands).
- Widen scope: adjacent problems found go into the PR body under a
  `FINDINGS (not fixed)` heading, not into code.

## Escalation

Spec ambiguity, an invariant you cannot satisfy, a gate failing 3× on the
same fix, or a criterion unobservable in the test environment: stop. Push
what you have (WIP commit), comment on the issue with the exact state and
the next action a human would take, apply `needs-human`, and end. An honest
stop is a success; a silent workaround is the failure mode this repo was
built to prevent.
