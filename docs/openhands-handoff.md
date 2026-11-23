# OpenHands Software Factory — transition handoff (sonduit)

Written 2026-11-22. This document tells the first OpenHands session what it
must verify and configure on its side to run sonduit's builds through the
Software Factory, and records what changed in the repo during the transition.

> **Superseded on mechanics — 2026-11-23.** `docs/openhands-factory.md` is now
> authoritative for how the factory runs. The onboarding checklist below asked
> for a deployment shape this Agent Canvas does not provide (per-role agent
> profiles, three least-privilege tokens, a docs-mcp-only reviewer profile,
> per-repository stations), and its "Onboarding" section was executed against
> the real platform rather than the docs. Read this file for what the repo
> changed during the transition and for the human-duties list; read
> `docs/openhands-factory.md` for what actually runs — its
> "Deviations from the handoff checklist" table reconciles the two line by
> line. Kept as provenance, like `.agent/overnight-pipeline.md`.

Ground truth for the factory mechanics: the OpenHands Software Factory docs
(`docs.openhands.dev/openhands/usage/use-cases/software-factory`) — four
automations (triage, developer, reviewer, watchdog), three scoped
fine-grained tokens, label-driven handoffs, deterministic merge — **as
actually deployed**, which is `docs/openhands-factory.md`.

## What changed in this repo (the transition commit)

| File | Role |
|---|---|
| `.agents/skills/sonduit-triage-gate/SKILL.md` | the serial label gate — the **serialization mechanism lives here** |
| `.agents/skills/sonduit-issue-to-pr/SKILL.md` | developer build discipline (spec-chain read order, build steps, gates, never-list, escalation) |
| `.agents/skills/sonduit-phase-report/SKILL.md` | verification protocol + report template (OBSERVED/NOT VERIFIED discipline) |
| `.agents/skills/sonduit-reviewer/SKILL.md` | independent review contract + `VERDICT:` line + statuses |
| `scripts/emit_unit_issues.py` | emits one `sonduit-unit` issue per elaborated unit spec (never `ready-for-dev`) |
| `AGENTS.md` | routes agents to the skills; records the label state machine |
| `.agent/overnight-pipeline.md` | **retired banner**; body kept as provenance |
| `.ai-dlc/backlog.md` | process note; Resume playbook marked history |

GitHub labels created: `sonduit-unit` (blue), `ready-for-dev` (green),
`openhands-review` (purple), `needs-human` (red).

## What the AI-DLC layer still owns (do not let the factory erode it)

The spec chain is unchanged and authoritative: `project_specification.md` §6
(locked decisions) → `.ai-dlc/<intent>/intent.md` (D-decisions + Verified
external facts + success criteria) → unit specs (frozen contract, Scope,
Build steps, Completion Criteria) → `.agent/invariants.md` (numbered
contract) → `.agent/blockers.md` (do-not-re-report list). Issues are
projections of the unit specs; on any mismatch an agent must escalate
(`needs-human`), never reconcile locally. **Elaboration stays attended and
human-led** — the factory executes what elaboration produced and nothing
else.

## Label state machine (the whole queue protocol)

```
[emit script] ──► sonduit-unit
[triage, gated] ──► ready-for-dev        (at most ONE at a time — serialization)
[developer]     ──► PR on factory/issue/<n> + openhands-review label on the PR
[reviewer]      ──► native review + exact-head review/test statuses
[watchdog]      ──► merge (deterministic: current head + acceptance statuses + green Actions)
[any agent]     ──► needs-human  (terminal until a human clears it)
```

CI (`.github/workflows/ci.yaml`) runs all seven gates on every PR — the
watchdog's green-Actions condition therefore subsumes the full quality-gate
set. No gate logic is duplicated into the automations.

## Onboarding — first OpenHands session

Work top to bottom; ask the human before changing any Canvas configuration.

1. **Four automations configured** (Automate → Templates, per the SF docs):
   - *GitHub Issue Triage* → profile `factory-triage`. Its prompt must defer
     to the repo skill `sonduit-triage-gate`: acceptance criteria come from
     the issue body (mirrored from the unit spec) — never invented; at most
     one `ready-for-dev` in the repo at any moment.
   - *GitHub Issue to PR* → profile `factory-developer`; Trigger label
     `ready-for-dev`; Branch prefix `factory/issue`; PR mode *Ready for
     review*; max concurrent conversations **1** if the form exposes a cap.
   - *GitHub Code Review* → profile `factory-reviewer`; Trigger label
     `openhands-review`; review tone strict.
   - *GitHub Delivery Watchdog* → no profile (deterministic); developer
     token; same `factory/issue` prefix.
   - Check frequency `*/5 * * * *` for all four.
2. **Tokens/profiles least-privilege** (SF docs table): triage = Contents
   read + Issues rw; developer = Contents/Issues/PRs rw + Actions/Statuses
   read; reviewer = Contents/Actions read + Issues/PRs/Statuses rw. Each
   profile selects only its own secret; disable model switching and
   sub-agents. Triage and developer get **no MCP servers**; the reviewer
   profile is scoped to the docs-mcp server only (review grounding against
   the indexed libraries named in `sonduit-reviewer`).
3. **Labels exist**: `sonduit-unit`, `ready-for-dev`, `openhands-review`,
   `needs-human` (already created 2026-11-22 — verify, don't re-create).
4. **Skills are discovered**: the four `.agents/skills/sonduit-*` skills
   appear in the available-skills catalog (Customize → Skills). If edited,
   start new conversations — the catalog rebuilds per conversation.
5. **Sandbox toolchain**: the run environment must provide `uv` (Python
   3.12; `uv sync --frozen`), node 24 (`npm ci`), `gh`, and Playwright
   chromium (`npx playwright install --with-deps chromium`) for frontend
   units — mirror the steps in `.github/workflows/ci.yaml`. With
   per-conversation Docker, bake these into a custom image rather than
   installing per run.
6. **`openhands-review` ownership**: confirm on the first pilot PR who
   applies it to the PR. The `sonduit-issue-to-pr` skill tells the developer
   to; if the factory-developer template also does, record the actual
   behaviour here.
7. **Probe run (no code)**: create a throwaway issue titled "triage probe",
   label it `sonduit-unit` with an empty body, and `Run now` on triage.
   Expected: triage escalates it to `needs-human` (no spec pointers, no
   acceptance criteria) and does **not** apply `ready-for-dev`. Then close
   the probe.
8. **Turn on all four** only after 1–7 pass. Leave them on; the serialization
   invariant makes idle polling harmless.

## Human duties (never delegated to an automation)

- Elaborate the intent (attended, primary-source verified, forks approved) —
  per `AGENTS.md` and the backlog's elaboration protocol.
- Emit issues from the elaborated chain:
  `python3 scripts/emit_unit_issues.py --intent <slug> --dry-run` → read →
  re-run without `--dry-run`. Issues are emitted unlabelled beyond
  `sonduit-unit`; triage releases them one at a time.
- Watch `needs-human` escalations; clearing one is a human decision.
- Post-merge bookkeeping: unit spec frontmatter `status: pending →
  completed`, backlog row update (`.issue-map.json` under `.ai-dlc/<intent>/`
  records slug → issue number).
- Own `invariants.md`, `blockers.md`, and spec changes — including approving
  any invariant a developer PR proposes to append.
- Manual (human) verification: docker build/compose and live HA/MA smoke
  checklists (the tests-only device policy, 2026-10-12, is unchanged).

## Pilot

First factory-built intent: the next backlog candidate the human elaborates
(`local-file-sync` or `multi-user-ui-stats`). Success bar, judged against the
intent-6/7 ledgers: per-unit acceptance criteria all mapped to OBSERVED
entries, review findings caught before merge (expect ≥1 round), seven gates
green at merge, NOT VERIFIED honestly listing the human items, exactly one
unit in flight throughout.

## Kickoff prompt (paste into the new Canvas conversation on `jptrsn/sonduit`)

```
Read AGENTS.md, then docs/openhands-handoff.md, then execute the
"Onboarding — first OpenHands session" checklist against this repository.
Load the sonduit-triage-gate skill before judging any queue behaviour.
Ask me before changing any Canvas automation configuration. When done,
report: the four automations' exact settings (trigger labels, branch
prefix, profiles, token secret names), the skills catalog state, the
toolchain check results, and the outcome of the triage probe.
```
